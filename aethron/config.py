"""Settings, API keys and local storage. Nothing here is ever written inside the source folder."""
import copy
import json
import os
import re as _re
import secrets as _secrets
import sqlite3
import sys
import threading
import time
from pathlib import Path


def _data_dir():
    if os.environ.get("AETHRON_HOME"):
        base = Path(os.environ["AETHRON_HOME"])
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home())) / "AETHRON"
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support/AETHRON"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "aethron"
    base.mkdir(parents=True, exist_ok=True)
    return base


DATA = _data_dir()


def _workspace():
    if os.environ.get("AETHRON_HOME"):
        ws = DATA / "workspace"
    else:
        docs = Path.home() / "Documents"
        ws = (docs if docs.exists() else Path.home()) / "AETHRON Workspace"
    ws.mkdir(parents=True, exist_ok=True)
    return ws


WORKSPACE = _workspace()

DEFAULTS = {
    "setup_done": False,
    "user_name": "",
    "city": "",                    # for the briefing, such as Lahore
    "briefing": True,
    "brief": {"weather": True, "money": True, "market": True, "news": True},
    "screen": 0,                   # the monitor for AETHRON's window; 0 is the main one
    "address": "",                 # how to address the user; empty = no title
    "greeting_language": "en",     # en | ur | roman
    "reply_language": "auto",      # auto | en | ur | roman
    "intro": True,
    "voice_greeting": True,
    "boot_seconds": 9,
    "intro_every_open": True,
    "open_dashboard": True,
    "sfx": True,
    "sfx_volume": 50,
    "look": "titan",
    "theme": "arc",
    "fullscreen": False,
    "barge_in": True,              # "Hey Aethron" stops an answer
    "talk_over": False,            # any voice stops an answer; needs a quiet room
    "crew2": False,                # Courier and Beacon joined in 2.1
    "mail_accounts": [],           # without passwords; those are in the vault
    "mail_digest": {"on": False, "time": "08:00"},
    "social_pages": {},
    "social_signed": {},
    "health_mode": False,          # patient data: only an AI on this computer or one with a signed agreement
    "signed_ai": [],
    "lock_minutes": 0,
    "keep_days": 0,
    "ha_url": "",                  # Home Assistant
    "guard_camera": False,         # the guard may take a picture
    "break_minutes": 0,            # a reminder to rest after this long at the computer; 0 is off
    "best_models": True,           # agents use the best free model of every service, not the quickest
    "video_without": False,        # the user is content with animated videos while no film key is saved
    "places_used": "",             # month:calls of Google Places, so that the free part is never passed
    "crew": False,                 # the complete team was added once
    "version": 1,
    "reduced_motion": False,
    "quality": "high",             # high | balanced | low
    "minimize_to_tray": True,
    "start_with_windows": False,
    "show_on_wake": True,
    "voice_in": True,
    "mic_muted": False,
    "voice_muted": False,
    "wake_word": True,
    "wake_clap": True,
    "wake_sensitivity": 75,
    "clap_sensitivity": 50,
    "extra_wake": "",
    "follow_up": True,
    "show_mouse": True,            # glide and type at a speed that can be watched
    "voice_mode": "auto",          # auto: live conversation after waking | free: the microphone stays open | classic: step by step
    "live_voice": "",
    "eleven_voice": "",
    "headphones": False,
    "talk_pause": 12,              # seconds of silence that end a conversation
    "wake_learned": [],
    "stt_engine": "auto",          # auto | groq | gemini | local | google
    "stt_language": "auto",        # auto | en | ur
    "mic_device": "",
    "speak": "always",             # always | voice | never
    "tts_voice": "en-US-AndrewNeural",
    "tts_engine": "auto",          # auto | edge | eleven | groq | google | windows
    "tts_rate": 0,
    "tts_volume": 90,
    "hotkey": "<ctrl>+<alt>+a",
    "access": "balanced",          # cautious | balanced | full
    "auto_approve": True,          # no answer: Sentinel looks at the action, may allow it, and tells the user
    "auto_after": 5,
    "dc_voice": True,              # questions also come to Discord as a voice message, and come again
    "provider_order": [],
    "models": {},
    "custom_base": "",
    "cf_account": "",
    "ollama_base": "http://127.0.0.1:11434/v1",
    "ntfy_topic": "",
    "ntfy_on": False,
    "phone_page": False,
    "connector": False,            # Claude and ChatGPT may give work to the agents
    "connector_address": "",       # an https address of the user's own for it
    "wa_user": "",
    "wa_name": "",
    "wa_offset": 0,
    "dc_user": "",
    "dc_name": "",
    "dc_channel": "",
    "dc_last": "",
    "telegram_chat": 0,
    "telegram_name": "",
    "notify": {"missions": True, "reminders": True, "approvals": True, "errors": True, "health": True},
}


class Settings:
    def __init__(self, path):
        self.path = path
        self._lock = threading.RLock()
        self.data = copy.deepcopy(DEFAULTS)
        if not path.exists():
            self.data["version"] = 7
        else:
            try:
                saved = json.loads(path.read_text("utf-8"))
                self.data.update({k: v for k, v in saved.items() if k in DEFAULTS and (isinstance(v, type(DEFAULTS[k])) or k in ("telegram_chat", "wa_offset"))})
                for k in ("notify", "brief"):                  # switches that are new in this version
                    self.data[k] = {**DEFAULTS[k], **self.data[k]}
                if self.data["version"] < 2 and self.data["tts_voice"] == "en-GB-RyanNeural":
                    self.data["tts_voice"] = DEFAULTS["tts_voice"]      # 1.1: American voice by default
                if self.data["version"] < 3:
                    self.data["boot_seconds"] = min(self.data["boot_seconds"], 5)          # 1.3: the introduction no longer holds up the start
                if self.data["version"] < 4:                      # 1.5: a normal window, and the longer film
                    self.data["fullscreen"] = False
                    self.data["boot_seconds"] = max(self.data["boot_seconds"], 9)
                if self.data["version"] < 5:                      # 1.7: the command centre; the earlier looks stay under Looks
                    self.data["look"], self.data["theme"] = "command", "gold"
                if self.data["look"] == "face" or self.data["version"] < 7 and self.data["look"] in ("command", "gyro"):      # 2.2: Titan is the main screen; the others stay under Looks
                    self.data["look"], self.data["theme"] = "titan", "arc"
                if self.data["version"] < 6:                      # 1.8: work goes on when the user does not answer
                    self.data["auto_approve"], self.data["auto_after"] = True, 5
            except (ValueError, OSError, AttributeError, TypeError):
                path.replace(path.with_suffix(".broken.json"))
                self.data = copy.deepcopy(DEFAULTS)
            self.data["version"] = 7

    def __getitem__(self, key):
        return self.data[key]

    def update(self, changes):
        with self._lock:
            for key, value in changes.items():
                if key not in DEFAULTS:
                    raise ValueError(f"Unknown setting: {key}")
                want = type(DEFAULTS[key])
                if want is int and isinstance(value, (float, str)):
                    value = int(float(value))
                if not isinstance(value, want):
                    raise ValueError(f"Wrong value for {key}")
                self.data[key] = value
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), "utf-8")
            tmp.replace(self.path)


class Vault:
    """API keys: Windows Credential Manager (or the OS keychain). A private file is the fallback."""

    SERVICE = "AETHRON"

    def __init__(self):
        self.file = DATA / "keys.json"
        self.index_file = DATA / "keys.index.json"
        self._lock = threading.RLock()
        self._cache = {}
        self.kr = None
        if not os.environ.get("AETHRON_NO_KEYRING"):
            try:
                import keyring
                if getattr(keyring.get_keyring(), "priority", 0) >= 1:
                    self.kr = keyring
            except Exception:
                self.kr = None
        self.names = set(self._read(self.index_file, []))

    @staticmethod
    def _read(path, default):
        try:
            return json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            return default

    @property
    def backend(self):
        return "Windows Credential Manager" if self.kr and sys.platform == "win32" else (
            "system keychain" if self.kr else "private file on this computer")

    def get(self, name):
        with self._lock:
            if name in self._cache:
                return self._cache[name]
            value = ""
            if name in self.names:
                try:
                    value = (self.kr.get_password(self.SERVICE, name) if self.kr
                             else self._read(self.file, {}).get(name)) or ""
                except Exception:
                    value = ""
            self._cache[name] = value
            return value

    def set(self, name, value):
        value = (value or "").strip()
        with self._lock:
            if self.kr:
                if value:
                    self.kr.set_password(self.SERVICE, name, value)
                elif name in self.names:
                    try:
                        self.kr.delete_password(self.SERVICE, name)
                    except Exception:
                        pass
            else:
                keys = self._read(self.file, {})
                keys.pop(name, None)
                if value:
                    keys[name] = value
                self.file.write_text(json.dumps(keys), "utf-8")
                try:
                    os.chmod(self.file, 0o600)
                except OSError:
                    pass
            (self.names.add if value else self.names.discard)(name)
            self.index_file.write_text(json.dumps(sorted(self.names)), "utf-8")
            self._cache[name] = value


class Store:
    SCHEMA = """
    CREATE TABLE IF NOT EXISTS chat(id INTEGER PRIMARY KEY, ts REAL, role TEXT, text TEXT, source TEXT, meta TEXT);
    CREATE TABLE IF NOT EXISTS memory(id INTEGER PRIMARY KEY, ts REAL, text TEXT, tag TEXT);
    CREATE TABLE IF NOT EXISTS log(id INTEGER PRIMARY KEY, ts REAL, level TEXT, who TEXT, text TEXT);
    CREATE TABLE IF NOT EXISTS docs(id TEXT PRIMARY KEY, kind TEXT, ts REAL, data TEXT);
    """

    def __init__(self, path):
        self._lock = threading.RLock()
        try:
            self._open(path)
        except sqlite3.DatabaseError:              # damaged, for example after a power cut: keep it aside and start fresh
            self.db.close()
            for end in ("", "-wal", "-shm"):
                old = Path(str(path) + end)
                if old.exists():
                    old.replace(f"{path}.{int(time.time())}.broken{end}")
            self._open(path)

    def _open(self, path):
        self.db = sqlite3.connect(str(path), check_same_thread=False, timeout=15)
        self.db.row_factory = sqlite3.Row
        with self._lock:
            self.db.executescript(self.SCHEMA)
            if self.db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("damaged")
            self.db.commit()

    def run(self, sql, *args):
        with self._lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur.lastrowid

    def all(self, sql, *args):
        with self._lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def save_doc(self, kind, id_, data):
        self.run("INSERT INTO docs VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                 id_, kind, time.time(), json.dumps(data, ensure_ascii=False))

    def docs(self, kind, limit=200):
        return [json.loads(r["data"]) for r in
                self.all("SELECT data FROM docs WHERE kind=? ORDER BY ts DESC LIMIT ?", kind, limit)]

    def doc(self, id_):
        rows = self.all("SELECT data FROM docs WHERE id=?", id_)
        return json.loads(rows[0]["data"]) if rows else None

    def del_doc(self, id_):
        self.run("DELETE FROM docs WHERE id=?", id_)


settings = Settings(DATA / "settings.json")
vault = Vault()
store = Store(DATA / "aethron.db")


def new_id(prefix=""):
    return prefix + _secrets.token_hex(5)


def redact(text):
    """Keys never reach the log, a report or an error message, whatever an error text may contain."""
    text = str(text)
    for v in list(vault._cache.values()):
        if len(v) > 9 and v in text:
            text = text.replace(v, "[key]")
    text = _re.sub(r"([?&](?:key|token|api_key|access_token|k)=)[^&\s'\"]+", r"\1[key]", text)
    return _re.sub(r"\b(?:AIza[\w-]{20,}|AQ\.[\w-]{20,}|gsk_\w{20,}|sk-[\w-]{20,}|tvly-[\w-]{10,}|\d{8,11}:[\w-]{30,}|Bearer\s+[\w.-]{12,})", "[key]", text)


def log(text, who="AETHRON", level="info"):
    from .bus import publish
    text = redact(text)[:600]
    store.run("INSERT INTO log(ts,level,who,text) VALUES(?,?,?,?)", time.time(), level, who, text)
    publish("log", level=level, who=who, text=text)
