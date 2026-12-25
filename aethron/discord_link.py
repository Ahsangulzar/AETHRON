"""Phone link through a Discord bot: free, official, from anywhere, and no personal account can be closed for it.

The bot answers one person only, the one who sent it the code from the Phone screen. AETHRON calls Discord, so nothing
on this computer is opened to the internet."""
import asyncio
import json
import re
import secrets
import threading
import time

import requests

from . import approvals
from .config import WORKSPACE, log, settings, vault

API = "https://discord.com/api/v10"
GATEWAY = "wss://gateway.discord.gg"
DIRECT = 1 << 12                       # direct messages only; Discord shows a bot their content without a special permission
SAFE_FILES = 10 * 1024 * 1024


class DiscordError(Exception):
    def __init__(self, text, status=0):
        super().__init__(text)
        self.status = status


class Discord:
    def __init__(self, phone):
        self.phone, self.http = phone, requests.Session()
        self.state, self.error, self.bot, self.app_id = "off", "", "", ""
        self.code, self.seen, self.wake = "", [], threading.Event()
        self.tries = 0

    def start(self):
        threading.Thread(target=lambda: asyncio.run(self._loop()), daemon=True, name="discord").start()

    def status(self):
        on = bool(vault.get("discord"))
        return {"on": on, "state": self.state, "linked": on and bool(settings["dc_user"]), "name": settings["dc_name"], "bot": self.bot, "error": self.error, "code": self.code if on and not settings["dc_user"] else "",
                "invite": f"https://discord.com/oauth2/authorize?client_id={self.app_id}&scope=bot&permissions=0" if self.app_id else ""}

    def _call(self, method, path, timeout=20, token="", **kw):
        for turn in range(4):
            try:
                r = self.http.request(method, API + path, headers={"Authorization": "Bot " + (token or vault.get("discord")), "User-Agent": "DiscordBot (AETHRON, 1.5)"}, timeout=timeout, **kw)
            except requests.RequestException as e:
                raise DiscordError(f"Discord did not answer ({type(e).__name__})") from None
            if r.status_code == 429 and turn < 3:
                try:
                    wait = float(r.json().get("retry_after", 1))
                except (ValueError, AttributeError):
                    wait = 2
                time.sleep(min(20, wait + 0.2))
                continue
            if r.status_code == 401:
                raise DiscordError("Discord refused this token. On the Bot page press Reset Token and copy the new one.", 401)
            if r.status_code >= 400:
                try:
                    text = r.json().get("message", "")
                except (ValueError, AttributeError):
                    text = ""
                raise DiscordError(f"Discord: {text or r.status_code}", r.status_code)
            return r.json() if r.content else None
        raise DiscordError("Discord asks for a pause", 429)

    # ---- linking ----
    def connect(self, token):
        token = re.sub(r"^Bot\s+", "", token.strip())
        if not re.fullmatch(r"[\w-]{18,}\.[\w-]{4,}\.[\w-]{20,}", token):
            raise ValueError("This does not look like a bot token. Copy it from the Bot page: it has three parts with dots between them.")
        try:
            me = self._call("GET", "/users/@me", token=token)
        except DiscordError as e:
            raise ValueError(str(e)) from None
        if not me.get("bot"):
            raise ValueError("This token belongs to a person, not to a bot. Discord closes accounts used that way, so AETHRON does not take it.")
        vault.set("discord", token)
        settings.update({"dc_user": "", "dc_name": "", "dc_channel": "", "dc_last": ""})
        self.bot, self.app_id = me["username"], me["id"]
        self._new_code()
        self.error, self.state = "", "connecting"
        self.wake.set()
        self.phone._push()

    def _new_code(self):
        self.code, self.tries = f"{secrets.randbelow(10 ** 6):06d}", 0

    def unlink(self):
        vault.set("discord", "")
        settings.update({"dc_user": "", "dc_name": "", "dc_channel": "", "dc_last": ""})
        self.state, self.error, self.bot, self.app_id, self.code = "off", "", "", "", ""
        self.phone._push()

    # ---- sending ----
    @property
    def linked(self):
        return bool(vault.get("discord") and settings["dc_user"] and settings["dc_channel"])

    def send(self, text, ask=""):
        """ask: the id of a question, which gets two buttons."""
        if not self.linked:
            return False
        text = text.strip() or "Done."
        parts = []
        while text and len(parts) < 6:
            cut = text if len(text) <= 1900 else text[:max(text.rfind("\n", 900, 1900), 0) or 1900]
            parts.append(cut)
            text = text[len(cut):].strip()
        for i, p in enumerate(parts):
            body = {"content": p, "allowed_mentions": {"parse": []}}
            if ask and i == len(parts) - 1:
                body["components"] = [{"type": 1, "components": [{"type": 2, "style": 3, "label": "Allow", "custom_id": "y:" + ask}, {"type": 2, "style": 4, "label": "Don't allow", "custom_id": "n:" + ask}]}]
            self._call("POST", f"/channels/{settings['dc_channel']}/messages", json=body)
        return True

    def send_file(self, path, caption=""):
        if path.stat().st_size > SAFE_FILES:
            raise ValueError("Discord takes files up to 10 MB.")
        with open(path, "rb") as f:
            self._call("POST", f"/channels/{settings['dc_channel']}/messages", timeout=120, data={"payload_json": json.dumps({"content": caption[:1900], "allowed_mentions": {"parse": []}})}, files={"files[0]": (path.name, f)})

    # ---- being heard: a bot cannot ring a person on Discord, so it speaks ----
    def speak(self, text):
        """A real voice message, the kind that plays with one touch."""
        import base64
        import tempfile
        from pathlib import Path

        import numpy as np

        from . import director
        from .makers import _ff
        from .voice import voice
        x, rate = voice.synthesize(text)
        x = np.asarray(x, np.float32)
        x = x if x.ndim == 1 else x.mean(1)
        with tempfile.TemporaryDirectory() as d:
            wav, ogg = Path(d) / "v.wav", Path(d) / "voice-message.ogg"
            director._save(wav, np.stack([x, x], 1), rate)
            _ff(["-y", "-i", wav, "-ac", 1, "-ar", 48000, "-c:a", "libopus", "-b:a", "32k", ogg], timeout=60)
            data = ogg.read_bytes()
        n = max(1, min(256, int(len(x) / rate * 10)))
        wave = np.array([np.abs(p).max() if len(p) else 0 for p in np.array_split(x, n)])
        note = {"flags": 1 << 13, "attachments": [{"id": 0, "filename": "voice-message.ogg", "duration_secs": round(len(x) / rate, 2), "waveform": base64.b64encode((wave / max(1e-6, wave.max()) * 255).astype(np.uint8).tobytes()).decode()}]}
        path = f"/channels/{settings['dc_channel']}/messages"
        try:
            self._call("POST", path, timeout=60, data={"payload_json": json.dumps(note)}, files={"files[0]": ("voice-message.ogg", data, "audio/ogg")})
        except DiscordError as e:
            if e.status not in (400, 403):
                raise
            self._call("POST", path, timeout=60, files={"files[0]": ("voice-message.ogg", data, "audio/ogg")})       # as an ordinary sound file

    def knock(self, item, waits=(12, 60, 120)):
        """Speaks the question when nobody has answered on the computer, and reminds twice."""
        def still():
            return item["id"] in approvals.pending and self.linked
        if item.get("question"):
            waits = (3, *waits[1:])
        for i, w in enumerate(waits):
            end = time.time() + w
            while time.time() < end:
                if not still():
                    return
                time.sleep(0.2)
            try:
                if i == 0:
                    self.speak(self._say(item))
                else:
                    self.send(f"Still waiting for you: {item['title']}")
            except Exception as e:
                log(f"Voice message to Discord: {str(e)[:140]}", level="warn")

    @staticmethod
    def _say(item):
        ur = "ur" in (settings["reply_language"], settings["greeting_language"]) or "roman" in (settings["reply_language"], settings["greeting_language"])
        if item.get("question"):
            return item["title"] if ur else f"{item['who']} has a question. {item['title']}"
        what = item["title"].rstrip(".")
        return f"{item['who']} کو آپ کی اجازت چاہیے۔ {what}۔ وائس میسج میں ہاں یا نہیں کہہ دیں۔" if ur else f"{item['who']} needs your permission. {what}. Answer with a voice message, yes or no, or press a button."

    def _typing(self, stop):
        while True:
            try:
                self._call("POST", f"/channels/{settings['dc_channel']}/typing")
            except DiscordError:
                return
            if stop.wait(8):
                return

    # ---- receiving ----
    async def _loop(self):
        import aiohttp
        pause = 3
        while True:
            if not vault.get("discord"):
                await asyncio.sleep(1)
                continue
            began = time.time()
            try:
                if not self.bot:
                    me = await asyncio.to_thread(self._call, "GET", "/users/@me")
                    self.bot, self.app_id = me["username"], me["id"]
                    if not settings["dc_user"] and not self.code:
                        self._new_code()
                async with aiohttp.ClientSession(trust_env=True) as s, s.ws_connect(GATEWAY + "/?v=10&encoding=json", max_msg_size=0) as ws:
                    await self._serve(ws)
            except DiscordError as e:
                self._problem(str(e))
                pause = 60 if e.status == 401 else pause
            except Exception as e:
                self._problem(f"Discord cannot be reached ({type(e).__name__})")
            pause = 3 if time.time() - began > 60 else min(120, pause * 2)
            end = time.time() + pause
            while time.time() < end and not self.wake.is_set():
                await asyncio.sleep(0.5)
            self.wake.clear()

    def _problem(self, text):
        if text != self.error:
            log(text, level="warn")
        self.state, self.error = "error", text
        self.phone._push()

    async def _serve(self, ws):
        token, seq, beat, alive = vault.get("discord"), None, None, [True]
        try:
            async for m in ws:
                if vault.get("discord") != token:
                    return
                if m.type.name != "TEXT":
                    break
                j = json.loads(m.data)
                seq = j.get("s") or seq
                op, d = j.get("op"), j.get("d") or {}
                if op == 10:
                    every = d["heartbeat_interval"] / 1000

                    async def pulse():
                        await asyncio.sleep(every * 0.3)
                        while True:
                            if not alive[0] or vault.get("discord") != token:      # no answer to the last one: the line is dead
                                return await ws.close()
                            alive[0] = False
                            await ws.send_json({"op": 1, "d": seq})
                            await asyncio.sleep(every)
                    beat = asyncio.ensure_future(pulse())
                    await ws.send_json({"op": 2, "d": {"token": token, "intents": DIRECT, "properties": {"os": "windows", "browser": "aethron", "device": "aethron"}}})
                elif op == 11:
                    alive[0] = True
                elif op == 1:
                    await ws.send_json({"op": 1, "d": seq})
                elif op in (7, 9):
                    return
                elif op == 0:
                    if j["t"] == "READY":
                        self.state, self.error = "on", ""
                        self.phone._push()
                        threading.Thread(target=self._missed, daemon=True).start()
                    elif j["t"] == "MESSAGE_CREATE" and not d.get("guild_id"):
                        threading.Thread(target=self._message, args=(d,), daemon=True).start()
                    elif j["t"] == "INTERACTION_CREATE":
                        threading.Thread(target=self._button, args=(d,), daemon=True).start()
        finally:
            if beat:
                beat.cancel()
        if ws.close_code == 4004:
            raise DiscordError("Discord refused this token. On the Bot page press Reset Token and copy the new one.", 401)

    def _missed(self):
        """Messages written while the line was down for a moment."""
        if self.linked and settings["dc_last"]:
            try:
                for d in reversed(self._call("GET", f"/channels/{settings['dc_channel']}/messages", params={"after": settings["dc_last"], "limit": 20}) or []):
                    sent = ((int(d["id"]) >> 22) + 1420070400000) / 1000
                    if time.time() - sent < 900:
                        self._message(d)
            except DiscordError:
                pass

    def _button(self, d):
        who = str((d.get("user") or (d.get("member") or {}).get("user") or {}).get("id", ""))
        kind, _, id_ = str((d.get("data") or {}).get("custom_id", "")).partition(":")
        if not who or who != settings["dc_user"]:
            return
        ok = approvals.answer(id_, kind == "y")
        text = ("Allowed." if kind == "y" else "Not allowed.") if ok else "This question has already been settled."
        try:
            self._call("POST", f"/interactions/{d['id']}/{d['token']}/callback", json={"type": 7, "data": {"content": (d.get("message") or {}).get("content", "")[:1700] + "\n" + text, "components": []}})
        except DiscordError as e:
            log(str(e), level="warn")

    def _message(self, d):
        a = d.get("author") or {}
        who, text = str(a.get("id", "")), (d.get("content") or "").strip()
        if a.get("bot") or not who or d["id"] in self.seen:
            return
        self.seen = [*self.seen[-200:], d["id"]]
        if who != settings["dc_user"]:
            if settings["dc_user"] or not self.code:
                return                                              # strangers get no answer
            self.tries += 1
            if text and secrets.compare_digest(re.sub(r"\D", "", text)[:6].encode(), self.code.encode()):
                settings.update({"dc_user": who, "dc_name": str(a.get("global_name") or a.get("username") or "")[:60], "dc_channel": str(d["channel_id"]), "dc_last": d["id"]})
                self.code = ""
                log("Discord linked")
                self.phone._push()
                self.send("Linked. Write any command in English, Urdu or Roman Urdu, or send a voice message. /help shows more.")
            elif self.tries > 5:                                     # nobody may go on guessing
                self._new_code()
                self.phone._push()
            return
        settings.update({"dc_channel": str(d["channel_id"]), "dc_last": d["id"]})
        stop = threading.Event()
        threading.Thread(target=self._typing, args=(stop,), daemon=True).start()

        def reply(t):
            stop.set()
            try:
                self.send(t)
            except DiscordError as e:
                log(str(e), level="warn")
        try:
            for f in (d.get("attachments") or [])[:4]:
                if int(f.get("size") or 0) > 25 * 1024 * 1024 or not str(f.get("url", "")).startswith("https://cdn.discordapp.com/"):
                    continue
                data = self.http.get(f["url"], timeout=60).content
                if str(f.get("content_type", "")).startswith("audio/"):
                    from .voice import voice
                    said = voice.transcribe_file(data, "note.ogg").strip()
                    if said:
                        self.send(f"I heard: {said}")
                        text = (text + " " + said).strip()
                else:
                    folder = WORKSPACE / "From phone"
                    folder.mkdir(exist_ok=True)
                    name = re.sub(r"[^\w. -]", "_", f.get("filename") or "file")[-90:].lstrip(".") or "file"
                    (folder / name).write_bytes(data)
                    if not text:
                        reply(f"Saved in the workspace: From phone/{name}")
                    else:
                        text += f"\n(The file is saved as From phone/{name})"
            if text:
                self.phone.command(text, reply, self.send_file)
        except Exception as e:
            reply(f"That did not work: {str(e)[:200]}")
        finally:
            if not text:
                stop.set()
            threading.Timer(600, stop.set).start()
