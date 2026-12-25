"""Real start-up checks. Every line on the boot screen is the result of one of these."""
import re
import threading
import time
from datetime import datetime

import requests

from .agents import agents
from .bus import core, publish
from .config import WORKSPACE, log, settings, store, vault
from .llm import PROVIDERS, llm
from . import briefing
from .voice import voice

STEPS = [("core", "Initializing AETHRON Core"), ("net", "Establishing Neural Connection"),
         ("ai", "Connecting to AI Gateway"), ("agents", "Activating Agent Workforce"), ("memory", "Loading Memory Systems"),
         ("voice", "Initializing Voice Interface"), ("cloud", "Checking Cloud Link"), ("sync", "Synchronizing System Modules")]


class Boot:
    def __init__(self):
        self.results = {}
        self.finished = False
        self.play = False          # the window was opened again and owes its introduction
        self.lock = threading.Lock()

    def _report(self, id_, status, detail):
        """status: ok, warn (works with limits), off (not set up or switched off), fail"""
        with self.lock:
            if id_ in self.results and self.results[id_]["status"] != "run":
                return
            self.results[id_] = {"status": status, "detail": detail}
        publish("boot_step", id=id_, status=status, detail=detail)

    # ---- checks ----
    @staticmethod
    def _core():
        probe = WORKSPACE / ".probe"
        probe.write_text("ok")
        probe.unlink()
        return "ok", "Storage and settings ready"

    @staticmethod
    def _net():
        for url in ("https://www.cloudflare.com/cdn-cgi/trace", "https://www.google.com/generate_204"):
            try:
                if requests.get(url, timeout=4).status_code < 400:
                    return "ok", "Internet connected"
            except requests.RequestException:
                pass
        return "fail", "No internet. Local commands still work"

    @staticmethod
    def _ai():
        ready = llm.order()
        if not ready:
            return "off", "No AI key yet. Add a free one on the API keys screen"
        good, bad = [], []

        def probe(pid):
            try:
                slot = llm.slots(pid)[0]
                url = llm.base(pid) + ("/key" if pid == "openrouter" else "/models")
                r = (requests.get("https://generativelanguage.googleapis.com/v1beta/models", headers={"x-goog-api-key": llm.key(pid, slot)}, timeout=5) if pid == "gemini"
                     else requests.get(url, headers=llm.headers(pid, slot), timeout=5))
                (good if r.status_code < 400 else bad).append(PROVIDERS[pid]["name"])
                if r.status_code < 400 and pid != "openrouter":
                    llm.list_models(pid)
            except requests.RequestException:
                bad.append(PROVIDERS[pid]["name"])
        ts = [threading.Thread(target=probe, args=(p,), daemon=True) for p in ready]
        [t.start() for t in ts]
        end = time.time() + 6
        [t.join(max(0, end - time.time())) for t in ts]
        if good:
            return ("ok" if not bad else "warn"), "Connected: " + ", ".join(good) + (f". Not answering: {', '.join(bad)}" if bad else "")
        return "fail", "AI connection unavailable: " + (", ".join(bad) or "no answer in time")

    @staticmethod
    def _agents():
        n = len(agents.active())
        return ("ok", f"{n} agents on standby") if n else ("off", "Every agent is switched off")

    @staticmethod
    def _memory():
        n = store.all("SELECT COUNT(*) AS n FROM memory")[0]["n"]
        return "ok", f"{n} saved fact{'' if n == 1 else 's'}, {len(store.docs('job'))} scheduled"

    @staticmethod
    def _voice():
        notes = []
        if settings["voice_in"]:
            end = time.time() + 5
            while voice.mic_error == "Not started" and time.time() < end:
                time.sleep(0.1)
            notes.append("Microphone muted by you" if settings["mic_muted"] else "Microphone ready" if voice.mic_ok else voice.mic_error.rstrip("."))
        else:
            notes.append("Microphone switched off")
        try:
            import sounddevice as sd
            sd.query_devices(None, "output")
            speaker = True
        except Exception:
            speaker = False
        notes.append("speaker ready" if speaker else "no speaker found")
        ok = voice.mic_ok and speaker
        return ("ok" if ok else "off" if not settings["voice_in"] and speaker else "warn"), ", ".join(notes)

    @staticmethod
    def _cloud():
        from .phone import phone
        if vault.get("discord"):
            end = time.time() + 5
            while phone.discord.state in ("off", "connecting") and time.time() < end:
                time.sleep(0.1)
            return ("ok", "Phone link online") if phone.discord.state == "on" else ("fail", "Discord not reachable. It will retry")
        if vault.get("whatsapp") or settings["phone_page"]:
            return "ok", "Phone link ready"
        if not vault.get("telegram") and not settings["ntfy_on"]:
            return "off", "Phone link not set up"
        try:
            requests.get("https://api.telegram.org" if vault.get("telegram") else "https://ntfy.sh/v1/health", timeout=5)
            return "ok", "Phone link online"
        except requests.RequestException:
            return "fail", "Phone link not reachable. It will retry"

    def _sync(self):
        end = time.time() + 7
        while time.time() < end and any(self.results.get(i, {}).get("status", "run") == "run" for i, _ in STEPS[:-1]):
            time.sleep(0.05)
        bad = [label for i, label in STEPS[:-1] if self.results.get(i, {}).get("status") in ("fail", "warn")]
        return "ok", "All modules in step" if not bad else "Ready. System check shows: " + ", ".join(re.sub(r"\.+$", "", b).lower() for b in bad)

    def run(self):
        """Every check runs at the same time and none can hold up the start for more than 8 seconds."""
        with self.lock:
            self.results = {i: {"status": "run", "detail": ""} for i, _ in STEPS}
            self.finished = False

        def one(id_):
            try:
                status, detail = getattr(self, "_" + id_)()
            except Exception as e:
                status, detail = "fail", str(e)[:120] or type(e).__name__
            self._report(id_, status, detail)
        if settings["briefing"] and settings["city"]:
            threading.Thread(target=briefing.gather, daemon=True).start()
        ts = [threading.Thread(target=one, args=(i,), daemon=True) for i, _ in STEPS]
        [t.start() for t in ts]
        end = time.time() + 8
        [t.join(max(0, end - time.time())) for t in ts]
        for i, _ in STEPS:
            self._report(i, "fail", "No answer in time")
        core.set_online(self.results["ai"]["status"] in ("ok", "warn"))
        self.finished = True
        summary = self.summary()
        publish("boot_done", summary=summary, greeting=greeting(self.results))
        log("Start-up finished: " + summary)

    def summary(self):
        """What the user needs to know, or simply that everything is ready. Single services that are not set up are not a fault."""
        ai, net = self.results["ai"]["status"], self.results["net"]["status"]
        if not llm.order():
            return "Ready. Add one free AI key to put the agents to work"
        if net != "ok" and ai != "ok":
            return "Ready. Waiting for the internet"
        return "All systems ready" if ai in ("ok", "warn") else "Ready. The AI service is not answering yet"


def greeting(r):
    """Says only what the checks confirmed."""
    lang, h = settings["greeting_language"], datetime.now().hour
    name = settings["address"].strip() or settings["user_name"].strip()
    ai, n = r.get("ai", {}).get("status") in ("ok", "warn"), len(agents.active())
    net, mic = r.get("net", {}).get("status") == "ok", voice.mic_ok
    part = 0 if 5 <= h < 12 else 1 if 12 <= h < 17 else 2
    clock = datetime.now().strftime("%I:%M").lstrip("0")
    clock += "" if lang == "ur" else " AM" if h < 12 else " PM"
    if lang == "ur":
        s = [("صبح بخیر", "دوپہر بخیر", "شام بخیر")[part] + (f"، {name}۔" if name else "۔"), f"ابھی {clock} بجے ہیں۔ میں ایتھرون ہوں، آپ کا ذاتی اے آئی اسسٹنٹ۔"]
        if net or ai:
            s.append("تمام سسٹم تیار ہیں۔")
        if ai:
            s.append(f"میرا انٹیلیجنس انجن جڑ چکا ہے اور {n} ایجنٹ آپ کے حکم کے منتظر ہیں۔" if n else "میرا انٹیلیجنس انجن جڑ چکا ہے۔")
        else:
            s.append(("اے پی آئی کیز کی اسکرین پر ایک مفت کی شامل کر دیں، پھر میرے ایجنٹ کام شروع کر دیں گے۔" if not llm.order() else "اے آئی سروس نے ابھی جواب نہیں دیا۔ عام حکم میں سنبھال سکتا ہوں۔") if net else "انٹرنیٹ نہیں ہے، مگر کمپیوٹر کے عام حکم میں سنبھال سکتا ہوں۔")
        s.append("بتائیے، کہاں سے شروع کریں؟")
    elif lang == "roman":
        s = [("Subah bakhair", "Dopahar bakhair", "Shaam bakhair")[part] + (f", {name}." if name else "."), f"Abhi {clock} hue hain. Main AETHRON hoon, aap ka personal AI assistant."]
        if net or ai:
            s.append("Tamam systems tayyar hain.")
        if ai:
            s.append(f"Mera intelligence engine connect ho chuka hai aur {n} agents aap ke hukm ke muntazir hain." if n else "Mera intelligence engine connect ho chuka hai.")
        else:
            s.append(("API keys screen par aik free AI key add kar dein, phir mere agents kaam shuru kar denge." if not llm.order() else "AI service ne abhi jawab nahi diya. Main koshish jari rakhta hoon, aam commands chal rahi hain.") if net else "Internet nahi hai, lekin computer ke aam kaam main kar sakta hoon.")
        s.append("Bataiye, kahan se shuru karein?")
    else:
        s = [("Good morning", "Good afternoon", "Good evening")[part] + (f", {name}." if name else "."), f"It is {clock}, and I am AETHRON, your personal artificial intelligence."]
        if net or ai:
            s.append("All systems are ready.")
        if ai:
            s.append("My intelligence engine is connected" + (f", and {n} agents are standing by." if n else "."))
            s.append("Give me the goal, and I will put the team to work.")
        else:
            s.append(("Add one free AI key on the API keys screen, and my agents start working." if not llm.order() else "The AI service has not answered yet. I keep trying, and everyday commands work already.") if net
                     else "There is no internet connection, but I can still run everyday commands on this computer.")
        s.append("Where do we start?" if mic else "Type a command, and we can start.")
    from .config import store as st
    last = next((m for m in st.docs("mission", 10) if m["status"] == "stopped" and time.time() - m["created"] < 3 * 86400), None)
    if last and settings["setup_done"]:
        s.insert(-1, {"ur": f"پچھلا کام ادھورا ہے: {last['title'][:60]}۔ کہیے: پچھلا کام جاری رکھو۔", "roman": f"Pichla kaam adhoora hai: {last['title'][:60]}. Kahein: pichla kaam jari rakho."}.get(lang, f"One job is unfinished: {last['title'][:60]}. Say, continue the last work."))
    return " ".join(s)


def monitor():
    """Keeps the online state honest after start-up."""
    was = None
    while True:
        time.sleep(30)
        try:
            net = boot._net()[0] == "ok"
            online = any(net or re.search(r"//(127\.|localhost|192\.168\.|10\.)", llm.base(p)) for p in llm.order())
            if boot.finished:
                core.set_online(online)
            if was is not None and net != was:
                publish("notice", text="Internet is back." if net else "Internet connection lost. Local commands still work.", level="info" if net else "error")
            was = net
            publish("net", online=net)
        except Exception:
            pass


boot = Boot()
BOOT_LABELS = [{"id": i, "label": re.sub(r"\.+$", "", t)} for i, t in STEPS]
