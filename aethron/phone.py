"""Phone link. WhatsApp and Telegram work both ways (updates, commands, approvals, voice notes); ntfy sends updates only."""
import re
import secrets
import threading
import time

import requests

from . import approvals, system, tasks
from .agents import agents
from .brain import brain
from .bus import publish
from .config import log, settings, vault
from .discord_link import Discord
from .remote import Remote
from .whatsapp import WhatsApp

BLOCKED = ("Telegram cannot be reached from this internet connection. Most networks in Pakistan block it, so the token itself is probably fine. "
           "Use Discord or the phone page instead. This link starts by itself on a network where Telegram opens.")


class Phone:
    API = "https://api.telegram.org"

    def __init__(self):
        self.code = ""
        self.bot = ""
        self.error = ""
        self.offset = 0
        self.http = requests.Session()
        self.wake = threading.Event()
        self.whatsapp = WhatsApp(self)
        self.remote = Remote(self)
        self.discord = Discord(self)

    def start(self):
        approvals.listeners.append(self._approval)
        approvals.told.append(lambda text: settings["notify"].get("approvals") and self.send(text))
        threading.Thread(target=self._loop, daemon=True, name="telegram").start()
        self.whatsapp.start()
        self.discord.start()

    def status(self):
        return {"telegram": bool(vault.get("telegram")), "bot": self.bot, "linked": bool(settings["telegram_chat"]),
                "name": settings["telegram_name"], "code": self.code, "error": self.error,
                "whatsapp": self.whatsapp.status(), "discord": self.discord.status(), "remote": self.remote.status(), "ntfy": settings["ntfy_on"], "topic": settings["ntfy_topic"]}

    def _push(self):
        publish("phone", phone=self.status())

    def _tg(self, method, timeout=20, files=None, **data):
        url = f"{self.API}/bot{vault.get('telegram')}/{method}"
        try:
            r = self.http.post(url, data=data, files=files, timeout=timeout) if files else self.http.post(url, json=data, timeout=timeout)
            j = r.json()
        except (requests.RequestException, ValueError):
            raise ConnectionError(BLOCKED) from None   # never show the token
        if not j.get("ok"):
            raise ValueError(j.get("description", "Telegram refused the request"))
        return j["result"]

    def connect(self, token):
        found = re.search(r"\d{6,}:[\w-]{30,}", token)            # the whole BotFather message may be pasted
        if not found:
            raise ValueError("This does not look like a bot token. It looks like 123456789:AAE… and comes from BotFather.")
        token = found[0]
        old = vault.get("telegram")
        vault.set("telegram", token)
        try:
            self.bot = self._tg("getMe")["username"]
        except ConnectionError:                                      # not the token's fault: keep it and go on trying
            self.bot = ""
        except Exception as e:
            vault.set("telegram", old)
            raise ValueError("Telegram refused this token. In BotFather send /mybots, choose the bot, then API Token, and copy the new one." if "nauthorized" in str(e) or "Not Found" in str(e) else str(e)) from None
        settings.update({"telegram_chat": 0, "telegram_name": ""})
        self.code, self.offset, self.error = f"{secrets.randbelow(10**6):06d}", 0, "" if self.bot else BLOCKED
        self.wake.set()
        self._push()
        return self.status()

    def unlink(self):
        vault.set("telegram", "")
        settings.update({"telegram_chat": 0, "telegram_name": ""})
        self.bot = self.code = self.error = ""
        self._push()

    def ntfy(self, on):
        if on and not settings["ntfy_topic"]:
            settings.update({"ntfy_topic": "aethron-" + secrets.token_urlsafe(15).replace("_", "x").replace("-", "y")})
        settings.update({"ntfy_on": bool(on)})
        self._push()
        return self.status()

    # ---- sending ----
    def send(self, text, buttons=None):
        """Returns a confirmation, or an empty string when nothing is linked or everything failed."""
        from .privacy import health
        if health():                                          # phone services have not signed for patient data
            text, buttons = "AETHRON has news for you. Open it on your computer.", None
        sent = []
        if vault.get("telegram") and settings["telegram_chat"]:
            try:
                extra = {"reply_markup": {"inline_keyboard": [buttons]}} if buttons else {}
                parts = [text[i:i + 3900] for i in range(0, len(text), 3900)][:4]
                for i, part in enumerate(parts):
                    self._tg("sendMessage", chat_id=settings["telegram_chat"], text=part, **(extra if i == len(parts) - 1 else {}))
                sent.append("Telegram")
            except Exception as e:
                log(f"Phone update failed: {e}", level="warn")
        try:
            if self.discord.send(text, buttons[0]["callback_data"][2:] if buttons else ""):
                sent.append("Discord")
        except Exception as e:
            log(f"Discord update failed: {e}", level="warn")
        try:
            if self.whatsapp.send(text + ("\n\nAnswer yes or no." if buttons else "")):
                sent.append("WhatsApp")
        except Exception as e:
            log(f"WhatsApp update failed: {e}", level="warn")
        if self.remote.runner and (self.remote.seen or not sent):
            if not buttons:
                self.remote.say(text)
            if self.remote.seen:
                sent.append("the phone page")
        if settings["ntfy_on"] and settings["ntfy_topic"]:
            try:
                requests.post("https://ntfy.sh/" + settings["ntfy_topic"], data=text[:3500].encode(),
                              headers={"Title": "AETHRON"}, timeout=10).raise_for_status()
                sent.append("ntfy")
            except requests.RequestException as e:
                log(f"ntfy update failed: {type(e).__name__}", level="warn")
        return f"Sent to the phone by {' and '.join(sent)}." if sent else ""

    def notify(self, kind, text):
        if settings["notify"].get(kind):
            threading.Thread(target=self.send, args=(text,), daemon=True).start()

    def _approval(self, item):
        if settings["notify"].get("approvals") and self.discord.linked and settings["dc_voice"]:
            threading.Thread(target=self.discord.knock, args=(item,), daemon=True).start()
        if item.get("question"):
            if settings["notify"].get("approvals"):
                threading.Thread(target=self.send, daemon=True, args=(f"{item['who']} asks:\n{item['title']}\n\nWrite the answer, or send it as a voice message.",)).start()
        elif settings["notify"].get("approvals"):
            text = f"{item['who']} asks for approval\n{item['title']}\n\n{item['detail'][:1200]}"
            threading.Thread(target=self.send, daemon=True, args=(text, [
                {"text": "Allow", "callback_data": "y:" + item["id"]}, {"text": "Don't allow", "callback_data": "n:" + item["id"]}])).start()

    # ---- receiving ----
    def _loop(self):
        while True:
            if not vault.get("telegram"):
                self.wake.wait(5)
                self.wake.clear()
                continue
            try:
                if not self.bot:
                    self.bot = self._tg("getMe")["username"]
                    if not settings["telegram_chat"] and not self.code:
                        self.code = f"{secrets.randbelow(10**6):06d}"
                    self._push()
                for u in self._poll():
                    self.offset = u["update_id"] + 1
                    try:
                        self._update(u)
                    except Exception as e:
                        log(f"Phone message problem: {e}", level="warn")
                if self.error:
                    self.error = ""
                    self._push()
            except Exception as e:
                if str(e) != self.error:
                    self.error = str(e)
                    self._push()
                time.sleep(8)

    def _poll(self):
        """Long poll: Telegram answers at once when a message arrives, otherwise after 25 seconds."""
        try:
            j = self.http.post(f"{self.API}/bot{vault.get('telegram')}/getUpdates", timeout=40,
                               json={"offset": self.offset, "limit": 20, "timeout": 25}).json()
        except (requests.RequestException, ValueError):
            raise ConnectionError(BLOCKED) from None
        if not j.get("ok"):
            raise ValueError(j.get("description", "Telegram refused the request"))
        return j["result"]

    def _reply(self, text):
        self._tg("sendMessage", chat_id=settings["telegram_chat"], text=text[:3900] or "Done.")

    def _update(self, u):
        cb = u.get("callback_query")
        if cb:
            if cb["message"]["chat"]["id"] != settings["telegram_chat"] or cb["from"]["id"] != settings["telegram_chat"]:
                return
            yes, id_ = cb["data"].split(":", 1)
            ok = approvals.answer(id_, yes == "y")
            self._tg("answerCallbackQuery", callback_query_id=cb["id"], text=("Allowed" if yes == "y" else "Not allowed") if ok else "No longer waiting")
            return
        msg = u.get("message") or {}
        chat = msg.get("chat", {})
        text = (msg.get("text") or msg.get("caption") or "").strip()
        if chat.get("type") != "private":
            return
        if chat["id"] != settings["telegram_chat"]:
            m = re.fullmatch(r"(?:/start |/link )?(\d{6})", text)
            if not settings["telegram_chat"] and self.code and m:
                if secrets.compare_digest(m.group(1), self.code):
                    self.code = ""
                    settings.update({"telegram_chat": chat["id"], "telegram_name": chat.get("first_name", "")})
                    self._push()
                    log(f"Phone linked: {chat.get('first_name', '')}")
                    self._reply("Linked. I will send updates here. Send me any command, or a voice note. /help shows more.")
                else:   # one guess per code
                    self.code = f"{secrets.randbelow(10**6):06d}"
                    self._push()
            return
        if msg.get("voice"):
            text = self._voice_note(msg["voice"])
            self._reply(f"I heard: {text}")
        self.command(text, self._reply, self._send_file)

    def _voice_note(self, v):
        from .voice import voice
        path = self._tg("getFile", file_id=v["file_id"])["file_path"]
        try:
            r = self.http.get(f"{self.API}/file/bot{vault.get('telegram')}/{path}", timeout=30)
        except requests.RequestException:
            raise ConnectionError("The voice note could not be downloaded.") from None
        return voice.transcribe_file(r.content, "note.ogg")

    def send_file(self, path):
        from .privacy import refuse
        refuse("Sending files to the phone")
        done, why = [], []
        for name, on, fn in (("Discord", self.discord.linked, self.discord.send_file), ("WhatsApp", vault.get("whatsapp") and settings["wa_user"], self.whatsapp.send_file), ("Telegram", vault.get("telegram") and settings["telegram_chat"], self._send_file), ("the phone page", self.remote.runner and self.remote.seen, self.remote.give)):
            if on:
                try:
                    fn(path)
                    done.append(name)
                except Exception as e:
                    why.append(f"{name}: {str(e)[:100]}")
        return f"File sent by {' and '.join(done)}." if done else f"FAILED: the file was not sent. {'; '.join(why)}"

    def _send_file(self, path):
        with open(path, "rb") as f:
            self._tg("sendDocument", timeout=60, chat_id=settings["telegram_chat"], files={"document": (path.name, f)})

    def command(self, text, reply, send_file):
        """One command from a phone, whichever way it came."""
        from .privacy import health, locked
        if health() or locked():
            return reply("Commands by phone are paused, because AETHRON is locked or protects health data. Use your computer.")
        text = text.strip()
        low = text.lower()
        if low in ("/help", "/start"):
            reply("Write any command in English, Urdu or Roman Urdu.\n/status  computer and tasks\n/screenshot  see the screen\n"
                        "/mission <goal>  start a mission\n/agents  the team\n/stop  stop everything")
        elif low == "/status":
            s = system.stats()
            run = tasks.running()
            reply(f"Processor {s['cpu']:.0f}%, memory {s['ram']:.0f}%, disk {s['disk']:.0f}%"
                        + (f", battery {s['battery']}%" if s["battery"] is not None else "") + "\n"
                        + ("\n".join(f"{agents.get(t['agent'])['name'] if agents.get(t['agent']) else t['agent']}: {t['title']}" for t in run)
                           or "No tasks running."))
        elif low == "/screenshot":
            send_file(system.save_screenshot())
        elif low == "/agents":
            reply("\n".join(f"{a['name']}, {a['role']}" for a in agents.active()))
        elif low == "/stop":
            brain.ask("stop everything", "phone", reply=reply)
        elif low.startswith("/mission "):
            from .missions import missions
            m = missions.start(text[9:])
            reply(f"Mission started: {m['title']}")
        elif text:
            brain.ask(text, "phone", reply=reply)


phone = Phone()
