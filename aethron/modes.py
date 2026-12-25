"""Work modes: one word opens the programs and pages, sets sound, light and power, and can give an order to the agents."""
import re
import time

from . import system
from .bus import publish
from .config import log, new_id, store

READY = [
    {"id": "md_code", "name": "Coding", "words": ["coding", "code", "programming", "developer"], "apps": ["visual studio code", "terminal"], "sites": ["https://github.com"], "volume": 30, "power": "performance", "order": ""},
    {"id": "md_study", "name": "Study", "words": ["study", "parhai", "padhai", "reading", "focus"], "apps": ["notepad"], "sites": [], "volume": 15, "power": "balanced", "order": ""},
    {"id": "md_edit", "name": "Video editing", "words": ["video editing", "editing", "edit"], "apps": ["capcut", "premiere pro", "davinci resolve"], "sites": ["https://www.pexels.com/videos/"], "volume": 60, "power": "performance", "order": ""},
    {"id": "md_office", "name": "Office", "words": ["office", "work", "daftar", "kaam"], "apps": ["word", "excel"], "sites": ["https://mail.google.com", "https://calendar.google.com"], "volume": 25, "power": "balanced", "order": ""},
    {"id": "md_game", "name": "Gaming", "words": ["gaming", "game", "khel"], "apps": ["steam"], "sites": [], "volume": 80, "power": "performance", "order": ""},
    {"id": "md_chill", "name": "Relax", "words": ["chill", "relax", "aaram", "araam", "movie"], "apps": [], "sites": ["https://www.youtube.com"], "volume": 45, "power": "balanced", "order": ""},
    {"id": "md_night", "name": "Night", "words": ["night", "raat", "sleep"], "apps": [], "sites": [], "volume": 10, "brightness": 20, "power": "saver", "order": ""},
]
PLANS = {"performance": "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c", "balanced": "381b4222-f694-41f0-9685-ff5bb260df2e", "saver": "a1841308-3541-4fab-bc81-f71556f20b4a"}


def power_plan(name):
    """Windows' own power plans. Many new laptops only have the balanced one."""
    import subprocess
    if not system.WIN:
        raise ValueError("Power plans exist on Windows only.")
    r = subprocess.run(["powercfg", "/setactive", PLANS[name]], capture_output=True, text=True, **system.NOWIN)
    if r.returncode:
        raise ValueError(f"This computer has no {name} power plan.")
    return f"Power plan: {name}."


class Modes:
    def __init__(self):
        self.active, self.since = "", 0.0

    def all(self):
        own = {m["id"]: m for m in store.docs("mode")}
        return [own.pop(m["id"], m) for m in READY if not (own.get(m["id"]) or {}).get("gone")] + sorted((m for m in own.values() if not m.get("gone") and m["id"] not in {r["id"] for r in READY}), key=lambda m: m["name"])

    def snapshot(self):
        return {"list": self.all(), "active": self.active}

    def _push(self):
        publish("modes", modes=self.snapshot())

    def save(self, data):
        name = re.sub(r"\s+", " ", str(data.get("name", ""))).strip()[:40]
        if not name:
            raise ValueError("Give the mode a name.")

        def rows(key, most):
            v = data.get(key) or []
            return [x for x in (re.sub(r"\s+", " ", str(i)).strip()[:200] for i in (v.split(",") if isinstance(v, str) else v)) if x][:most]
        sites = [s if re.match(r"https?://", s, re.I) else "https://" + s for s in rows("sites", 10)]
        if any(re.match(r"https?://\S+\Z", s) is None for s in sites):
            raise ValueError("A web address must not contain spaces.")

        def level(key):
            v = data.get(key)
            return None if v in (None, "") else max(0, min(100, int(float(v))))
        old = next((m for m in self.all() if m["id"] == data.get("id")), None)
        m = {"id": old["id"] if old else new_id("md_"), "name": name, "words": [w.lower() for w in rows("words", 8)] or [name.lower()], "apps": rows("apps", 10), "sites": sites,
             "volume": level("volume"), "brightness": level("brightness"), "power": data.get("power") if data.get("power") in PLANS else "", "order": str(data.get("order") or "").strip()[:1000]}
        store.save_doc("mode", m["id"], m)
        self._push()
        return m

    def delete(self, id_):
        if any(m["id"] == id_ for m in READY):
            store.save_doc("mode", id_, {"id": id_, "name": "", "gone": True})
        elif str(id_).startswith("md_"):
            store.del_doc(id_)
        self._push()

    def find(self, text):
        t = re.sub(r"[^\w\s]", " ", str(text).lower()).strip()
        if not t:
            return None
        best = [(len(w), m) for m in self.all() for w in {m["id"], m["name"].lower(), *m["words"]} if w == t]
        return max(best, key=lambda x: x[0])[1] if best else None

    def start(self, which):
        """Does every part by itself: what is not installed is said, and the rest goes on."""
        m = self.find(which)
        if not m:
            raise ValueError(f"There is no mode called {which}. Modes: {', '.join(x['name'] for x in self.all())}.")
        done, missed = [], []

        def part(label, fn):
            try:
                fn()
                done.append(label)
            except Exception as e:
                missed.append(label)
                log(f"{m['name']} mode, {label}: {str(e)[:120]}", level="warn")
        for a in m["apps"]:
            part(a, lambda a=a: system.open_app(a))
        for s in m["sites"]:
            part(re.sub(r"^https?://(www\.)?|/.*$", "", s), lambda s=s: system.open_url(s))
        if m.get("volume") is not None:
            part(f"volume {m['volume']}", lambda: system.volume(m["volume"]))
        if m.get("brightness") is not None:
            part(f"brightness {m['brightness']}", lambda: system.brightness(m["brightness"]))
        if m.get("power"):
            part(f"{m['power']} power", lambda: power_plan(m["power"]))
        self.active, self.since = m["id"], time.time()
        self._push()
        if m.get("order"):
            from .brain import brain
            brain.ask(m["order"], "routine")
        return f"{m['name']} mode is on" + (f": {', '.join(done)}" if done else "") + "." + (f" Not available here: {', '.join(missed)}." if missed else "")

    def stop(self):
        was = next((m["name"] for m in self.all() if m["id"] == self.active), "")
        self.active = ""
        self._push()
        if not was:
            return "No mode is on."
        try:
            power_plan("balanced")
        except Exception:
            pass
        return f"{was} mode is off. The programs stay open."


modes = Modes()
