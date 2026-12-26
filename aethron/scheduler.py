"""Reminders, routines and a quiet health watch."""
import threading
import time
from datetime import datetime, timedelta

from . import system
from .brain import brain
from .bus import publish
from .config import new_id, settings, store

REPEATS = ("once", "daily", "weekdays", "weekly", "hourly")


def next_time(when, repeat, now):
    """The first run after now. Works in local clock time, so daily stays at the same hour."""
    step = {"daily": timedelta(days=1), "weekdays": timedelta(days=1), "weekly": timedelta(days=7), "hourly": timedelta(hours=1)}[repeat]
    if when <= now:
        when += step * ((now - when) // step + 1)
    while repeat == "weekdays" and when.weekday() >= 5:
        when += step
    return when


class Scheduler:
    def __init__(self):
        self.warned = {}
        self.touched = self.active = self.since = 0

    def start(self):
        threading.Thread(target=self._loop, daemon=True, name="scheduler").start()

    def listing(self):
        return sorted(store.docs("job"), key=lambda j: j["when"])

    def add(self, text, when, repeat="once", action="remind"):
        try:
            t = datetime.fromisoformat(str(when).strip().replace("T", " ")[:16])
        except ValueError:
            raise ValueError("Give the time as YYYY-MM-DD HH:MM.") from None
        if repeat not in REPEATS or action not in ("remind", "run"):
            raise ValueError("Unknown repeat or action.")
        if not str(text).strip():
            raise ValueError("Say what the reminder is for.")
        now = datetime.now()
        if t <= now or repeat == "weekdays":
            if repeat == "once":
                raise ValueError(f"{t:%Y-%m-%d %H:%M} has already passed.")
            t = next_time(t, repeat, now)
        job = {"id": new_id("j_"), "text": str(text).strip()[:500], "when": f"{t:%Y-%m-%d %H:%M}", "repeat": repeat,
               "action": action, "last": ""}
        store.save_doc("job", job["id"], job)
        publish("jobs", jobs=self.listing())
        return job

    def delete(self, id_):
        store.del_doc(id_)
        publish("jobs", jobs=self.listing())

    def tick(self, now=None):
        now = now or datetime.now()
        for job in self.listing():
            when = datetime.strptime(job["when"], "%Y-%m-%d %H:%M")
            if when > now:
                continue
            late = now - when > timedelta(minutes=10)
            if job["repeat"] == "once":
                store.del_doc(job["id"])
            else:
                job["when"] = f"{next_time(when, job['repeat'], now):%Y-%m-%d %H:%M}"
                job["last"] = f"{now:%Y-%m-%d %H:%M}"
                store.save_doc("job", job["id"], job)
            publish("jobs", jobs=self.listing())
            self._fire(job, when, late)

    @staticmethod
    def _fire(job, when, late):
        from .phone import phone
        if job["action"] == "run" and not late:
            brain.ask(job["text"], "routine")
            return
        if job["action"] == "run":
            text = f"I missed the routine at {when:%H:%M} because AETHRON was closed: {job['text']}"
        else:
            text = f"Reminder{f' from {when:%d %b, %H:%M}' if late else ''}: {job['text']}"
        if brain.voice:
            brain.voice.sfx("notify")
        brain.announce(text)
        phone.notify("reminders", text)

    def _health(self):
        from .phone import phone
        s = system.stats()
        for key, bad, text in (
                ("battery", s["battery"] is not None and s["battery"] <= 15 and not s["charging"], f"Battery is at {s['battery']} percent."),
                ("disk", s["disk"] >= 95, f"The disk is {s['disk']:.0f} percent full."),
                ("ram", s["ram"] >= 95, f"Memory is {s['ram']:.0f} percent full.")):
            if bad and time.time() - self.warned.get(key, 0) > 3 * 3600:
                self.warned[key] = time.time()
                brain.announce(text)
                phone.notify("health", text)

    def _rest(self):
        """After a long time at the computer without a pause."""
        want = settings["break_minutes"]
        if not want or not (system.WIN or system.MAC):
            return
        from .guard import last_input
        now, t = time.time(), last_input()
        if t != self.touched:
            self.touched, self.active = t, now
            self.since = self.since or now
        elif now - self.active > 300:                           # five minutes away was a pause
            self.since = 0
        if self.since and now - self.since > want * 60:
            self.since = now
            brain.announce(f"You have worked for {want} minutes without a pause. Stand up for five minutes and look into the distance.")

    @staticmethod
    def _minute():
        from . import mail, privacy, social
        for part in (privacy, mail, social):
            try:
                part.tick()
            except Exception as e:
                publish("notice", text=f"{part.__name__.split('.')[-1].capitalize()}: {str(e)[:160]}")

    def _loop(self):
        n = 0
        while True:
            time.sleep(5)
            n += 1
            try:
                self.tick()
                if n % 12 == 0:
                    self._health()
                    self._rest()
                    self._minute()
            except Exception as e:
                publish("notice", text=f"Scheduler problem: {e}")


scheduler = Scheduler()
