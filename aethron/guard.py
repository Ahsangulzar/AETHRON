"""Guard: while the user is away, a touched mouse or keyboard locks the computer and tells the phone. Only for one's own computer,
only after the user starts it. A picture from the camera is taken only when that is switched on."""
import re
import subprocess
import threading
import time
from datetime import datetime

from . import system
from .bus import publish, subscribe
from .config import WORKSPACE, log, settings

GRACE = 12
_seen = {"t": 0.0}


def last_input():
    """When the mouse or keyboard was last touched, in Windows' own milliseconds."""
    if system.MAC:
        t = time.time() - system.mac.idle()          # counted back, so it moves by a hair without a touch
        if abs(t - _seen["t"]) > 0.8:
            _seen["t"] = t
        return _seen["t"]
    import ctypes

    class Info(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_uint), ("t", ctypes.c_uint)]
    if not system.WIN and not system.MAC:
        raise ValueError("The guard works on Windows and Mac only.")
    i = Info()
    i.cb = ctypes.sizeof(i)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(i))
    return i.t


def cameras():
    from .makers import ffmpeg_exe
    r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20, **system.NOWIN)
    return re.findall(r'"([^"@]+)"\s*\(video\)', r.stderr)


def picture():
    """One picture from the first camera."""
    from .makers import ffmpeg_exe
    names = cameras() if system.WIN else []
    if not names:
        raise ValueError("No camera was found.")
    out = WORKSPACE / "Guard" / f"{datetime.now():%Y-%m-%d %H.%M.%S}.jpg"
    out.parent.mkdir(exist_ok=True)
    r = subprocess.run([ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "dshow", "-i", f"video={names[0]}", "-ss", "0.8", "-frames:v", "1", str(out)], capture_output=True, text=True, errors="replace", timeout=25, **system.NOWIN)
    if not out.exists():
        raise ValueError("The camera is in use or blocked: " + (r.stderr.strip().splitlines() or ["no answer"])[-1][:120])
    return out


class Guard:
    def __init__(self):
        self.on, self.since, self.quiet, self.events = False, 0.0, 0.0, []
        subscribe(self._own)

    def _own(self, e):
        """The mouse of AETHRON's own agents is no stranger."""
        if self.on and e["type"] == "activity":
            from .tools import TOOLS
            if (TOOLS.get(e.get("tool")) or {}).get("group") in ("input", "system", "browser"):
                self.quiet = time.time() + 25

    def snapshot(self):
        return {"on": self.on, "since": self.since, "grace": GRACE, "events": self.events[-10:], "camera": settings["guard_camera"]}

    def _push(self):
        publish("guard", guard=self.snapshot())

    def start(self):
        last_input()                                     # says at once when this computer cannot do it
        if self.on:
            return "The guard is on already."
        self.on, self.since = True, time.time()
        threading.Thread(target=self._run, args=(self.since,), daemon=True, name="guard").start()
        self._push()
        return f"The guard starts in {GRACE} seconds. If someone touches the mouse or keyboard after that, I lock the computer and tell your phone."

    def stop(self):
        was, self.on = self.on, False
        self._push()
        return "The guard is off." if was else "The guard was not on."

    def _run(self, mine, grace=GRACE):
        time.sleep(grace)
        if not self.on or self.since != mine:
            return
        seen = last_input()
        while self.on and self.since == mine:
            time.sleep(0.5)
            now = last_input()
            if now != seen and time.time() > self.quiet and self.on and self.since == mine:
                return self._alarm()
            seen = now

    def _alarm(self):
        from .brain import brain
        from .phone import phone
        self.on = False
        shot = None
        if settings["guard_camera"]:
            try:
                shot = picture()
            except Exception as e:
                log(f"Guard: {str(e)[:120]}", level="warn")
        try:
            system.power("lock")
            text = f"Someone touched your computer at {datetime.now():%H:%M}. I locked it."
        except Exception as e:
            text = f"Someone touched your computer at {datetime.now():%H:%M}. Locking failed: {str(e)[:80]}"
        self.events.append({"at": time.time(), "file": shot.relative_to(WORKSPACE).as_posix() if shot else ""})
        log(text, who="Guard", level="warn")
        brain.add_message("assistant", text, "notice")
        threading.Thread(target=self._phone, args=(phone, text, shot), daemon=True).start()
        self._push()

    @staticmethod
    def _phone(phone, text, shot):
        try:
            phone.send(text)
            if shot:
                phone.send_file(shot)
        except Exception as e:
            log(f"Guard: the phone was not reached ({type(e).__name__})", level="warn")


guard = Guard()
