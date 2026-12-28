"""System check: tries every part for real and says what to do when something does not work."""
import sys
import threading
import time

import numpy as np
import requests

from . import __version__, system
from .bus import publish
from .config import log, settings, vault
from .llm import PROVIDERS, llm

PARTS = [("net", "Internet"), ("mic", "Microphone"), ("speaker", "Speaker"), ("wake", "Hey Aethron"), ("live", "Live voice"), ("ai", "AI services"),
         ("agent", "An agent using a tool"), ("hear", "Speech recognition"), ("speak", "Speaking voice"), ("phone", "Phone link")]


class Doctor:
    def __init__(self):
        self.rows, self.running = {}, False

    def start(self):
        if self.running:
            return
        self.running, self.rows = True, {i: {"status": "wait", "text": ""} for i, _ in PARTS}
        publish("doctor", doctor=self.snapshot())
        threading.Thread(target=self._run, daemon=True).start()

    def snapshot(self):
        return {"running": self.running, "rows": [{"id": i, "name": n, **self.rows.get(i, {"status": "", "text": ""})} for i, n in PARTS]}

    def _run(self):
        def one(i):
            self.rows[i] = {"status": "run", "text": "Checking"}
            publish("doctor", doctor=self.snapshot())
            t = time.time()
            try:
                status, text = getattr(self, "_" + i)()
            except Exception as e:
                status, text = "fail", str(e)[:260] or type(e).__name__
            self.rows[i] = {"status": status, "text": text, "secs": round(time.time() - t, 1)}
            publish("doctor", doctor=self.snapshot())
        ts = [threading.Thread(target=one, args=(i,), daemon=True) for i in ("net", "wake", "ai", "agent", "speak", "phone")]
        [t.start() for t in ts]
        for i in ("mic", "speaker", "live"):
            one(i)
        [t.join(120) for t in ts]
        one("hear")
        self.running = False
        publish("doctor", doctor=self.snapshot())
        log("System check: " + ", ".join(f"{n} {self.rows[i]['status']}" for i, n in PARTS))

    # ---- the parts ----
    @staticmethod
    def _net():
        t = time.time()
        for url in ("https://www.google.com/generate_204", "https://www.cloudflare.com/cdn-cgi/trace"):
            try:
                requests.get(url, timeout=6)
                ms = (time.time() - t) * 1000
                return ("ok", f"Connected, {ms:.0f} ms") if ms < 1500 else ("warn", f"Connected but slow, {ms:.0f} ms. Answers will take longer.")
            except requests.RequestException:
                pass
        return "fail", "No internet connection."

    @staticmethod
    def _mic():
        from .voice import voice
        if settings["mic_muted"]:
            return "fail", "You muted the microphone. Press the microphone button in the command bar."
        if not settings["voice_in"]:
            return "off", "The microphone is switched off in Settings."
        if not voice.mic_ok and not voice.open_mic():
            return "fail", voice.mic_error
        got, end = [], time.time() + 3
        while time.time() < end:
            if voice.recent:
                got.append(float(np.max(np.abs(voice.recent[-1].astype(np.float32)))) / 32768)
            time.sleep(0.05)
        top = max(got, default=0)
        if top < 0.0004:
            if sys.platform == "darwin":
                from .mac import MIC
                return "fail", MIC
            return "fail", "Windows hands over only silence. Open Windows Settings, Privacy, Microphone, and allow desktop apps."
        return ("ok", f"Sound arrives, loudest {top * 100:.1f}%") if top > 0.01 else ("warn", f"Very quiet, loudest {top * 100:.2f}%. Speak during this check, or raise the level in Windows sound settings.")

    @staticmethod
    def _speaker():
        import sounddevice as sd
        try:
            d = sd.query_devices(None, "output")
        except Exception:
            return "fail", "Windows reports no speaker. Connect one, or choose it in Windows sound settings."
        return "ok", d["name"]

    @staticmethod
    def _wake():
        from .voice import voice
        if not settings["wake_word"]:
            return "off", "Switched off in Settings."
        if not voice.wake:
            return "fail", voice.wake_error or "Not started."
        return ("ok", "New engine, on this computer" + (f", knows your voice ({len(settings['wake_learned'])} samples)" if settings["wake_learned"] else ". Teach it your voice on the Voice screen for the best result.")) if voice.wake.engine == "neural" else ("warn", "Only the older engine runs here. Run the installer again.")

    @staticmethod
    def _live():
        from .voice import voice
        v = voice.live
        if settings["voice_mode"] == "classic":
            return "off", "You chose the step-by-step voice."
        if not v.wanted():
            return "fail", "Needs a free Gemini key: API keys screen, Google Gemini."
        v.fail_until, v.rest, v.bad = 0, {}, {}
        said, v.latency = v.last_said, 0
        v.tell("[AETHRON] Connection test. Say only: ready.").result(40)
        if v.state != "ready":
            return "fail", v.error
        end = time.time() + 15
        while time.time() < end and not v.latency and v.last_said == said:
            time.sleep(0.05)
        if not v.latency and v.last_said == said:
            return "fail", "Connected, but no answer came."
        return "ok", f"{v.model}, first sound after {v.latency:.1f} s"

    @staticmethod
    def _ai():
        out, good = [], 0
        for pid in llm.order():
            for slot in llm.slots(pid):
                ok, text = llm.test(pid, slot)
                good += ok
                out.append(f"{PROVIDERS[pid]['name']}{f' key {slot + 1}' if len(llm.slots(pid)) > 1 else ''}: {text}")
        if not out:
            return "fail", "No key yet. One free Gemini key is enough to start."
        return ("ok" if good == len(out) and good > 1 else "warn" if good else "fail"), ". ".join(out) + ("" if good > 1 else ". Add a second free service, so that one can take over from the other.")

    @staticmethod
    def _agent():
        from .agents import agents
        from .brain import run_agent
        if not llm.order():
            return "fail", "Needs an AI service."
        a = agents.get("sentinel") or agents.active()[0]
        steps = []
        real, stop = threading.Event(), threading.Event()
        from .bus import subscribe
        subscribe(lambda e: steps.append(e["tool"]) if e["type"] == "activity" and e.get("who") == a["name"] and not real.is_set() else None)
        t = time.time()
        text = run_agent(a, "Use the system_status tool once, then answer in one short sentence with the memory use in percent.", stop)
        real.set()
        if not steps:
            return "warn", f"{a['name']} answered without using its tool: {text[:100]}"
        return "ok", f"{a['name']} used {len(steps)} tool and answered in {time.time() - t:.0f} s: {text[:110]}"

    @staticmethod
    def _speak():
        from .voice import voice
        x, rate = voice.synthesize("Voice check.")
        return "ok", f"{voice.TTS.get(voice.tts_now, voice.tts_now)}, {len(x) / rate:.1f} s of sound"

    @staticmethod
    def _hear():
        from .voice import RATE, voice
        x, rate = voice.synthesize("Open Chrome and show me the weather in Lahore.")
        n = int(len(x) * RATE / rate)
        pcm = (np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x) * 20000).astype(np.int16)
        t = time.time()
        text, engine = voice.transcribe(pcm)
        ok = "chrome" in text.lower() or "lahore" in text.lower()
        return ("ok" if ok else "warn"), f"{engine} heard: {text[:80] or 'nothing'} ({time.time() - t:.1f} s)"

    @staticmethod
    def _phone():
        from .phone import phone
        s, good, bad = phone.status(), [], []
        w = s["whatsapp"]
        if w["on"]:
            (good if w["state"] == "on" and w["linked"] else bad).append("WhatsApp" + ("" if w["linked"] else ": write any message to your agent once") + (f": {w['error']}" if w["error"] else ""))
        if s["telegram"]:
            (good if s["bot"] and s["linked"] and not s["error"] else bad).append("Telegram" + (f": {s['error']}" if s["error"] else "" if s["linked"] else ": send the code to your bot"))
        if s["ntfy"]:
            good.append("ntfy")
        if not good and not bad:
            return "off", "Not set up."
        return ("ok" if good and not bad else "warn" if good else "fail"), "Linked: " + ", ".join(good) + (". " if good else "") + ". ".join(bad) if good else ". ".join(bad)

    def report(self):
        """Plain text to send for help. It contains no keys."""
        s = settings
        lines = [f"AETHRON {__version__} on {system.OS_NAME}, {time.strftime('%Y-%m-%d %H:%M')}"]
        for i, n in PARTS:
            r = self.rows.get(i, {})
            lines.append(f"[{r.get('status', '-'):4}] {n}: {r.get('text', '')}" + (f" ({r['secs']} s)" if r.get("secs") else ""))
        lines.append(f"voice_mode={s['voice_mode']} stt={s['stt_engine']} tts={s['tts_engine']} speak={s['speak']} muted_mic={s['mic_muted']} muted_voice={s['voice_muted']} access={s['access']} quality={s['quality']}")
        lines.append("services: " + ", ".join(f"{p}x{len(llm.slots(p))}" for p in llm.order()))
        from .config import store
        lines.append("Last problems:")
        for r in store.all("SELECT ts,who,text FROM log WHERE level IN ('error','warn') ORDER BY id DESC LIMIT 15"):
            lines.append(f"  {time.strftime('%H:%M:%S', time.localtime(r['ts']))} {r['text'][:200]}")
        text = "\n".join(lines)
        for name in vault.names:
            k = vault.get(name)
            if k and len(k) > 6:
                text = text.replace(k, "[key]")
        return text


doctor = Doctor()
