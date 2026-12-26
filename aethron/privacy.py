"""Protection of confidential data: a record of every access that shows later changes, a PIN lock, a limit on how long talk is kept,
and Health data protection, which keeps patient data away from every service that has not signed for it.

This gives the technical part. HIPAA also asks for contracts, a risk analysis, rules and training; no program can do those."""
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from urllib.parse import urlparse

from .bus import publish
from .config import DATA, log, settings, store, vault

FILE = DATA / "access.log"
_lock = threading.Lock()
_state = {"locked": False, "wrong": 0, "until": 0.0, "seen": time.time()}


# ---- who saw what, when ---------------------------------------------------------
def _key():
    k = vault.get("audit")
    if not k:
        k = secrets.token_hex(32)
        vault.set("audit", k)
    return k.encode()


def _last():
    try:
        with FILE.open("rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 4096))
            lines = f.read().splitlines()
        return json.loads(lines[-1])["seal"] if lines else ""
    except (OSError, ValueError, KeyError):
        return ""


def record(who, what, about=""):
    """One line for each access. It names the action, never the content."""
    try:
        with _lock:
            row = {"at": round(time.time(), 1), "who": str(who or "User")[:40], "what": str(what)[:80], "about": str(about)[:120], "before": _last()}
            row["seal"] = hmac.new(_key(), json.dumps(row, sort_keys=True).encode(), hashlib.sha256).hexdigest()
            with FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError as e:
        log(f"The access record could not be written: {type(e).__name__}", level="error")


def records(limit=200):
    try:
        rows = [json.loads(x) for x in FILE.read_text("utf-8").splitlines()[-limit:]]
    except (OSError, ValueError):
        return []
    return [{k: r[k] for k in ("at", "who", "what", "about")} for r in rows[::-1]]


def intact():
    """(True, count) when no line was changed, added or taken out."""
    before, n = "", 0
    try:
        for x in FILE.read_text("utf-8").splitlines():
            r = json.loads(x)
            seal = r.pop("seal")
            if r["before"] != before or not hmac.compare_digest(seal, hmac.new(_key(), json.dumps(r, sort_keys=True).encode(), hashlib.sha256).hexdigest()):
                return False, n
            before, n = seal, n + 1
    except FileNotFoundError:
        return True, 0
    except (OSError, ValueError, KeyError):
        return False, n
    return True, n


# ---- which AI may see the data ------------------------------------------------------
def health():
    return bool(settings["health_mode"])


def at_home(url):
    return urlparse(url or "").hostname in ("127.0.0.1", "localhost", "::1")


def allowed(pid):
    """With Health data protection on, only an AI on this computer, or one the user has a signed agreement with."""
    if not health():
        return True
    if pid == "ollama":
        return at_home(settings["ollama_base"])
    return pid in settings["signed_ai"] or pid == "custom" and at_home(settings["custom_base"])


def refuse(what):
    if health():
        raise ValueError(f"{what} is off while Health data protection is on, because the data would go to a service without a signed agreement.")


# ---- the lock --------------------------------------------------------------------------
def _hash(pin, salt):
    return hashlib.scrypt(pin.encode(), salt=salt, n=2 ** 14, r=8, p=1).hex()


def set_pin(pin, old=""):
    if vault.get("pin") and not _right(old):
        raise ValueError("The present PIN is wrong.")
    pin = str(pin or "")
    if pin and not re.fullmatch(r"\S{6,64}", pin):
        raise ValueError("Use at least six digits or letters, without spaces.")
    if not pin:
        vault.set("pin", "")
        settings.update({"lock_minutes": 0})
    else:
        salt = secrets.token_bytes(16)
        vault.set("pin", salt.hex() + ":" + _hash(pin, salt))
        if not settings["lock_minutes"]:
            settings.update({"lock_minutes": 10})
    record("User", "PIN changed" if pin else "PIN removed")


def _right(pin):
    saved = vault.get("pin")
    if not saved:
        return True
    salt, h = saved.split(":")
    return hmac.compare_digest(h, _hash(str(pin or ""), bytes.fromhex(salt)))


def lock():
    if vault.get("pin") and not _state["locked"]:
        _state["locked"] = True
        record("AETHRON", "Locked")
        publish("locked")


def locked():
    return _state["locked"] and bool(vault.get("pin"))


def unlock(pin):
    if time.time() < _state["until"]:
        raise ValueError(f"Too many wrong tries. Wait {_state['until'] - time.time():.0f} seconds.")
    if not _right(pin):
        _state["wrong"] += 1
        record("User", "Wrong PIN")
        if _state["wrong"] >= 5:
            _state["until"] = time.time() + min(900, 30 * 2 ** (_state["wrong"] - 5))
        raise ValueError("Wrong PIN.")
    _state.update(locked=False, wrong=0, until=0.0, seen=time.time())
    record("User", "Unlocked")
    return True


def touch():
    _state["seen"] = time.time()


# ---- housekeeping ---------------------------------------------------------------------------
def tick():
    """Called once a minute: locks after a pause, and removes old talk once a day."""
    if vault.get("pin") and settings["lock_minutes"] and not _state["locked"] and time.time() - _state["seen"] > settings["lock_minutes"] * 60:
        lock()
    keep = settings["keep_days"]
    if keep and time.time() - _state.get("swept", 0) > 86400:
        _state["swept"] = time.time()
        sweep(keep)


def sweep(days):
    old = time.time() - days * 86400
    store.run("DELETE FROM chat WHERE ts<?", old)
    store.run("DELETE FROM log WHERE ts<?", old)
    store.run("DELETE FROM docs WHERE kind IN ('report','mission','call','maildraft') AND ts<?", old)
    record("AETHRON", "Old talk and reports removed", f"older than {days} days")


def disk_encrypted():
    """True, False, or None when Windows does not say."""
    from . import system
    if not system.WIN and not system.MAC:
        return None
    try:
        if system.MAC:
            return system.mac.disk_encrypted()
        v = system.powershell("(New-Object -ComObject Shell.Application).NameSpace($env:SystemDrive).Self.ExtendedProperty('System.Volume.BitLockerProtection')", 15).strip()
        return {"1": True, "3": True, "5": True, "2": False, "0": False}.get(v)
    except Exception:
        return None


def check():
    """What AETHRON does itself, and what only people can do."""
    ok, n = intact()
    enc = disk_encrypted()
    on, pin = health(), bool(vault.get("pin"))
    names = [p for p in ("ollama", *settings["signed_ai"]) if p == "ollama" and p in settings["provider_order"] or p in settings["signed_ai"]]
    rows = [("Data goes only to an approved AI", on, "On: " + (", ".join(names) or "no approved AI is connected yet, so nothing is sent") if on else "Switch on Health data protection before you work with patient data."),
            ("AETHRON locks itself", pin and settings["lock_minutes"] > 0, f"After {settings['lock_minutes']} minutes" if pin and settings["lock_minutes"] else "Set a PIN."),
            ("Every access is recorded", ok, f"{n} entries, unchanged" if ok else "The record was changed by someone. Look into it."),
            ("Passwords and tokens are kept safely", "Windows" in vault.backend or "keychain" in vault.backend, vault.backend),
            ("The disk is encrypted", enc, "BitLocker is on" if enc else "BitLocker is off. Turn on device encryption in Windows Settings." if enc is False else "Windows did not say. Check device encryption in Windows Settings."),
            ("Old talk is removed", settings["keep_days"] > 0, f"After {settings['keep_days']} days" if settings["keep_days"] else "Choose how long talk and reports stay."),
            ("Mail travels encrypted", True, "Accounts connect only with TLS. The receiver's side is outside our reach.")]
    return {"on": on, "rows": [{"name": a, "ok": b, "text": c} for a, b, c in rows], "yours": [
        "A signed business associate agreement with every service that sees patient data: AI, email, cloud storage.", "A written risk analysis, renewed when something changes.", "Written rules, a responsible person, and training for everybody with access.",
        "One Windows account per person, with rights only for what the work needs.", "A plan for a breach, with the times for telling patients and the authority."],
        "pin": pin, "minutes": settings["lock_minutes"], "keep": settings["keep_days"], "signed": settings["signed_ai"], "records": records(60)}
