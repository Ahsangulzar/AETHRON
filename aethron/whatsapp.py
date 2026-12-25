"""WhatsApp link through WhatsApp's own agents (Settings, Agents). You create the agent in WhatsApp and paste its key here.

Only the person who created the agent can write to it, so every message comes from the owner of the phone."""
import mimetypes
import re
import threading
import time
from collections import deque

import requests

from .config import WORKSPACE, log, settings, vault

API = "https://api.whatsapp.com/agent/v1"


class WAError(Exception):
    def __init__(self, text, status=0):
        super().__init__(text)
        self.status = status


def plain(text):
    """WhatsApp shows *bold* and has no headings or tables."""
    text = re.sub(r"^#{1,6}\s*(.+)$", r"*\1*", text, flags=re.M)
    text = re.sub(r"\*\*(.+?)\*\*", r"*\1*", text)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1: \2", text)
    return re.sub(r"^\s*\|?[\s:|-]{6,}\|?\s*$\n?", "", text, flags=re.M).strip()


class WhatsApp:
    def __init__(self, phone):
        self.phone, self.http = phone, requests.Session()
        self.error, self.state = "", "off"
        self.wake, self.seen, self.sent = threading.Event(), deque(maxlen=200), deque(maxlen=12)
        self.gate = threading.Lock()

    def start(self):
        threading.Thread(target=self._loop, daemon=True, name="whatsapp").start()

    def status(self):
        return {"on": bool(vault.get("whatsapp")), "state": self.state, "linked": bool(settings["wa_user"]), "name": settings["wa_name"], "error": self.error}

    def _call(self, method, path, timeout=30, key="", raw=False, **kw):
        url = path if path.startswith("http") else API + path
        try:
            r = self.http.request(method, url, headers={"Authorization": "Bearer " + (key or vault.get("whatsapp"))}, timeout=timeout, **kw)
        except requests.RequestException as e:
            raise WAError(f"WhatsApp did not answer ({type(e).__name__})") from None
        if r.status_code == 204:
            return None
        if r.status_code >= 400:
            try:
                err = r.json()["error"]
                code, text = err.get("code"), (err.get("error_data") or {}).get("details") or err.get("message", "")
            except (ValueError, KeyError, TypeError, AttributeError):
                code, text = 0, ""
            if r.status_code == 401 or code in (190, 100):
                text = "WhatsApp refused this key. Open the agent's chat in WhatsApp, tap its name, then API key, and copy it again."
            elif r.status_code == 409:
                text = "Another program is using this agent key. One key can serve only one program."
            elif r.status_code == 429:
                text = "WhatsApp allows about 12 messages a minute"
            raise WAError(text or f"HTTP {r.status_code}", r.status_code)
        return r.content if raw else r.json()

    # ---- linking ----
    def connect(self, key):
        key = "".join(key.split())
        if len(key) < 12:
            raise ValueError("Paste the whole key from the agent's chat in WhatsApp.")
        try:
            self._call("GET", "/updates", timeout=15, key=key, params={"limit": 1, "timeout": 1})
        except WAError as e:
            if e.status != 409:
                raise ValueError(str(e)) from None
        vault.set("whatsapp", key)
        settings.update({"wa_user": "", "wa_name": "", "wa_offset": 0})
        self.error, self.state = "", "waiting"
        self.wake.set()
        self.phone._push()

    def unlink(self):
        vault.set("whatsapp", "")
        settings.update({"wa_user": "", "wa_name": "", "wa_offset": 0})
        self.error, self.state = "", "off"
        self.phone._push()

    # ---- sending ----
    def _pace(self):
        with self.gate:
            if len(self.sent) == self.sent.maxlen and time.time() - self.sent[0] < 61:
                time.sleep(max(0.0, 61 - (time.time() - self.sent[0])))
            self.sent.append(time.time())

    def _post(self, kind, payload):
        body = {"messaging_product": "whatsapp", "to": settings["wa_user"], "type": kind, kind: payload}
        for wait in (0, 3, 8):                       # only refusals are repeated, never something that may have been sent
            time.sleep(wait)
            self._pace()
            try:
                return self._call("POST", "/messages", timeout=60, json=body)
            except WAError as e:
                if e.status not in (429, 503) or wait == 8:
                    raise

    def send(self, text):
        if not vault.get("whatsapp") or not settings["wa_user"]:
            return False
        text = plain(text) or "Done."
        while text:
            part = text if len(text) <= 4000 else text[:text.rfind("\n", 2000, 4000) if text.rfind("\n", 2000, 4000) > 0 else 4000]
            self._post("text", {"body": part})
            text = text[len(part):].strip()
        return True

    def send_file(self, path, caption=""):
        kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        with open(path, "rb") as f:
            id_ = self._call("POST", "/media", timeout=90, data={"messaging_product": "whatsapp", "type": kind}, files={"file": (path.name, f, kind)})["id"]
        if kind in ("image/png", "image/jpeg"):
            self._post("image", {"id": id_, **({"caption": caption} if caption else {})})
        else:
            self._post("document", {"id": id_, "filename": path.name})

    def _typing(self, message_id, stop):
        """Shows that AETHRON is busy, for as long as it is."""
        while True:
            try:
                self._call("POST", "/statuses", timeout=15, json={"messaging_product": "whatsapp", "status": "read", "message_id": message_id, "typing_indicator": {"type": "text"}})
            except WAError:
                return
            if stop.wait(20):
                return

    # ---- receiving ----
    def _loop(self):
        while True:
            if not vault.get("whatsapp"):
                self.wake.wait(5)
                self.wake.clear()
                continue
            began = time.time()
            try:
                params = {"limit": 50, "timeout": 25}
                if settings["wa_offset"]:
                    params["offset"] = settings["wa_offset"]
                data = self._call("GET", "/updates", timeout=40, params=params)
                if self.error or self.state != "on":
                    self.error, self.state = "", "on"
                    self.phone._push()
                if data:
                    for m, names in self._messages(data):
                        try:
                            self._message(m, names)
                        except Exception as e:
                            log(f"WhatsApp message problem: {str(e)[:160]}", level="warn")
                    if data.get("next_offset") is not None:
                        settings.update({"wa_offset": int(data["next_offset"])})
                time.sleep(max(0.0, 4.2 - (time.time() - began)))        # at most 15 questions a minute
            except Exception as e:
                if str(e) != self.error:
                    self.error, self.state = str(e), "error"
                    log(f"WhatsApp: {e}", level="warn")
                    self.phone._push()
                time.sleep(60 if getattr(e, "status", 0) in (400, 401, 403, 409) else 8)

    @staticmethod
    def _messages(data):
        for entry in data.get("entry") or []:
            for change in entry.get("changes") or []:
                v = change.get("value") or {}
                names = {c.get("wa_id"): (c.get("profile") or {}).get("name", "") for c in v.get("contacts") or []}
                for m in v.get("messages") or []:
                    yield m, names

    def _message(self, m, names):
        if m["id"] in self.seen:                  # the same message can arrive twice
            return
        self.seen.append(m["id"])
        if time.time() - float(m.get("timestamp") or time.time()) > 900:
            return                                # written while AETHRON was off: too old to act on
        who = m["from"]
        if who != settings["wa_user"]:
            first = not settings["wa_user"]
            settings.update({"wa_user": who, "wa_name": next(iter(names.values()), "") or ""})
            self.phone._push()
            if first:
                log("WhatsApp linked")
                self.send("Linked. Write or say any command here, in English, Urdu or Roman Urdu. /help shows more.")
        kind = m.get("type")
        if kind == "reaction":
            return
        stop = threading.Event()
        threading.Thread(target=self._typing, args=(m["id"], stop), daemon=True).start()

        def reply(text):
            stop.set()
            try:
                self.send(text)
            except WAError as e:
                log(f"WhatsApp reply failed: {e}", level="warn")

        def work():
            try:
                text = (m.get("text") or {}).get("body", "")
                if kind == "audio":
                    from .voice import voice
                    text = voice.transcribe_file(self._media(m["audio"]["id"])[0], "note.ogg").strip()
                    if not text:
                        return reply("I could not make out any words in this voice note.")
                    self.send(f"I heard: {text}")
                elif kind in ("image", "document", "video"):
                    part = m[kind]
                    data, mime = self._media(part["id"])
                    folder = WORKSPACE / "From WhatsApp"
                    folder.mkdir(exist_ok=True)
                    name = re.sub(r"[^\w. -]", "_", part.get("filename") or f"{kind} {time.strftime('%Y-%m-%d %H.%M.%S')}{mimetypes.guess_extension(mime) or ''}")[-90:]
                    (folder / name).write_bytes(data)
                    if not part.get("caption"):
                        return reply(f"Saved in the workspace: From WhatsApp/{name}")
                    text = f"{part['caption']}\n(The file is saved as From WhatsApp/{name})"
                if text:
                    self.phone.command(text, reply, self.send_file)
                else:
                    reply("I can read text, voice notes, pictures and documents.")
            except Exception as e:
                reply(f"That did not work: {str(e)[:200]}")
        threading.Thread(target=work, daemon=True).start()

    def _media(self, id_):
        info = self._call("GET", f"/media/{id_}")
        if int(info.get("file_size") or 0) > 16 * 1024 * 1024:
            raise ValueError("the file is too large")
        return self._call("GET", info["url"], timeout=60, raw=True), info.get("mime_type", "")


