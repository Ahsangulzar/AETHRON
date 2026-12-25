"""Countdowns: tea in five minutes, a break, twenty-five minutes of work."""
import re
import threading
import time

from .bus import publish
from .config import new_id

UNIT = {"s": 1, "m": 60, "h": 3600}
SPAN = re.compile(r"(\d+(?:\.\d+)?)\s*(seconds?|secs?|sec|s|minutes?|mins?|min|m|minat|minute|hours?|hrs?|hr|h|ghante|ghanta|ghantay)\b", re.I)


def span(text):
    """Seconds in "1 hour 20 minutes", or 0."""
    return sum(float(n) * UNIT["h" if u[0].lower() in "hg" else u[0].lower()] for n, u in SPAN.findall(str(text)))


class Timers:
    def __init__(self):
        self.items, self.lock = {}, threading.Lock()

    def all(self):
        with self.lock:
            return sorted(({k: v for k, v in t.items() if k != "clock"} for t in self.items.values()), key=lambda t: t["end"])

    def _push(self):
        publish("timers", timers=self.all())

    def add(self, seconds, label=""):
        seconds = float(seconds)
        if not 1 <= seconds <= 86400:
            raise ValueError("A timer runs from one second to one day. For later, use a reminder.")
        with self.lock:
            if len(self.items) >= 20:
                raise ValueError("Twenty timers are running already.")
            t = {"id": new_id("ti_"), "label": str(label).strip()[:80], "end": time.time() + seconds, "secs": seconds}
            t["clock"] = threading.Timer(seconds, self._ring, args=(t["id"],))
            t["clock"].daemon = True
            self.items[t["id"]] = t
        t["clock"].start()
        self._push()
        return t["id"]

    def cancel(self, id_=""):
        with self.lock:
            gone = [self.items.pop(k) for k in list(self.items) if not id_ or k == id_]
        for t in gone:
            t["clock"].cancel()
        self._push()
        return len(gone)

    def _ring(self, id_):
        with self.lock:
            t = self.items.pop(id_, None)
        if not t:
            return
        self._push()
        from .brain import brain
        from .phone import phone
        text = f"Time is up: {t['label']}." if t["label"] else "Time is up."
        if brain.voice:
            brain.voice.sfx("notify")
        brain.announce(text)
        phone.notify("reminders", text)


timers = Timers()


def words(seconds):
    seconds = int(round(seconds))
    parts = [(seconds // 3600, "hour"), (seconds % 3600 // 60, "minute"), (seconds % 60, "second")]
    return " ".join(f"{n} {u}{'s' if n != 1 else ''}" for n, u in parts if n) or "0 seconds"
