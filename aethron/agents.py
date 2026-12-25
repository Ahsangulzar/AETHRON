"""The agent workforce. Users can add, edit and remove agents; each has its own voice, model and tools."""
import json
import re

from .bus import publish
from .config import DATA, new_id, settings
from .crew import EXTRA
from .tools import GROUPS

DEFAULT_AGENTS = [
    dict(id="atlas", name="Atlas", role="Research", color="#4da3ff", voice="en-GB-ThomasNeural", tools=["web", "files", "memory"],
         prompt="You research topics on the web, compare several sources, and give clear findings with links. Say when sources disagree."),
    dict(id="forge", name="Forge", role="Software", color="#ff9d4d", voice="en-US-ChristopherNeural", tools=["code", "files", "web"],
         prompt="You design, write, run and fix software. Save projects in the workspace, test them, and report what really ran."),
    dict(id="sentinel", name="Sentinel", role="Computer control", color="#39e6a4", voice="en-US-EricNeural",
         tools=["system", "input", "files", "code"],
         prompt="You operate this computer in front of the user, with its mouse and keyboard. For work inside a program, or several steps in a row, call operate_computer once with the complete goal: it looks, clicks, types and checks by itself. Settings: system_setting. Many files at once: file_job. Programs: program. Use window_elements and click_element only for a single click. Do not stop after opening a program if more was asked, and report only what the screen or a tool really showed."),
    dict(id="navigator", name="Navigator", role="Browser automation", color="#b78bff", voice="en-AU-WilliamNeural",
         tools=["browser", "web", "files"],
         prompt="You complete tasks on websites step by step with the automation browser. Never enter passwords or payment details; leave those to the user."),
    dict(id="quill", name="Quill", role="Writing", color="#ffd166", voice="en-GB-SoniaNeural", tools=["files", "web", "memory"],
         prompt="You write and edit letters, emails, reports, posts and presentations in the user's language and tone."),
    dict(id="vector", name="Vector", role="Data and analysis", color="#ff6b9d", voice="en-US-AriaNeural", tools=["code", "files", "web"],
         prompt="You analyse numbers and files. Calculate with Python instead of guessing, and explain the result simply."),
    dict(id="tempo", name="Tempo", role="Planning", color="#7ce0ff", voice="en-IE-ConnorNeural", tools=["memory", "phone", "web"],
         prompt="You plan days, projects and deadlines, and set reminders and routines."),
    dict(id="muse", name="Muse", role="Ideas and design", color="#f28cff", voice="en-GB-LibbyNeural", tools=["web", "files"],
         prompt="You bring bold, practical ideas for names, campaigns, content and design, and pick a favourite."),
]
FILE = DATA / "agents.json"


class Agents:
    def __init__(self):
        try:
            self.items = json.loads(FILE.read_text("utf-8"))
            self.items = [a for a in self.items if isinstance(a, dict) and a.get("id") and a.get("name")]
            if not self.items:
                raise ValueError("no agents")
        except (OSError, ValueError, TypeError):
            self.items = [dict(a) for a in DEFAULT_AGENTS]
            settings.data["crew"] = False
        if not settings["crew"]:                      # 1.8: Reel, Pixel, Echo and the others are there from the start, not only in a team
            have = {a["id"] for a in self.items} | {a["name"].lower() for a in self.items}
            self.items += [{"id": k, **v} for k, v in EXTRA.items() if k not in have and v["name"].lower() not in have]
            settings.update({"crew": True})
            fresh = True
        else:
            fresh = False
        if not settings["crew2"]:                     # 2.1
            have = {a["id"] for a in self.items} | {a["name"].lower() for a in self.items}
            self.items += [{"id": k, **EXTRA[k]} for k in ("courier", "beacon") if k not in have and EXTRA[k]["name"].lower() not in have]
            settings.update({"crew2": True})
            fresh = True
        for a in self.items:
            self._fill(a)
        self.refresh()
        if fresh and FILE.exists():
            FILE.write_text(json.dumps(self.items, indent=2, ensure_ascii=False), "utf-8")

    @staticmethod
    def _fill(a):
        for k, v in dict(provider="", model="", enabled=True, builtin=False, color="#4da3ff", voice="en-US-GuyNeural",
                         tools=[], prompt="", role="").items():
            a.setdefault(k, v)
        return a

    def refresh(self):
        """Standard agents that were never edited get the instructions of this version."""
        for a in self.items:
            new = next((d for d in DEFAULT_AGENTS if d["id"] == a["id"]), None)
            if a["prompt"].startswith("You find customers. Start with find_businesses"):
                a["prompt"] = EXTRA["hunter"]["prompt"]
            if new and a["prompt"].startswith(("You operate this computer: apps", "You operate this computer in front of the user, with its mouse and keyboard. To work in a program: open_app")):
                a["prompt"] = new["prompt"]
            if a["prompt"].startswith("You design posts, stories, banners, posters and thumbnails with design_picture."):
                a["prompt"] = EXTRA["pixel"]["prompt"]
            if a["prompt"].startswith("You edit videos with edit_video: cut the best parts"):
                a["prompt"] = EXTRA["reel"]["prompt"]

    def _save(self):
        FILE.write_text(json.dumps(self.items, indent=2, ensure_ascii=False), "utf-8")
        publish("agents", agents=self.items)

    def get(self, key):
        key = str(key).strip().lower()
        return next((a for a in self.items if a["id"] == key or a["name"].lower() == key), None)

    def match(self, key):
        """The enabled agent meant by a name or a role, however a model spells it."""
        a = self.get(key)
        if a:
            return a if a["enabled"] else None
        words = set(re.findall(r"[a-z]{4,}", str(key).lower()))
        best = max(self.active(), key=lambda a: len(words & set(re.findall(r"[a-z]{4,}", (a["name"] + " " + a["role"]).lower()))), default=None)
        return best if best and words & set(re.findall(r"[a-z]{4,}", (best["name"] + " " + best["role"]).lower())) else None

    def active(self):
        return [a for a in self.items if a["enabled"]]

    def save(self, data):
        name = re.sub(r"\s+", " ", str(data.get("name", ""))).strip()[:24]
        if not name:
            raise ValueError("Give the agent a name.")
        other = self.get(name)
        if other and other["id"] != data.get("id") or name.lower() == "aethron":
            raise ValueError(f"An agent called {name} already exists.")
        clean = {"name": name, "role": str(data.get("role", "")).strip()[:40] or "Specialist",
                 "prompt": str(data.get("prompt", "")).strip()[:4000],
                 "color": data["color"] if re.fullmatch(r"#[0-9a-fA-F]{6}", str(data.get("color", ""))) else "#4da3ff",
                 "voice": str(data.get("voice") or "en-US-GuyNeural")[:60],
                 "provider": str(data.get("provider", ""))[:30], "model": str(data.get("model", "")).strip()[:120],
                 "tools": [t for t in data.get("tools", []) if t in GROUPS], "enabled": bool(data.get("enabled", True))}
        agent = next((a for a in self.items if a["id"] == data.get("id")), None)
        if agent:
            agent.update(clean)
        else:
            agent = self._fill({"id": new_id("ag_"), **clean})
            self.items.append(agent)
        self._save()
        return agent

    def delete(self, id_):
        self.items = [a for a in self.items if a["id"] != id_]
        self._save()

    def restore(self):
        have = {a["id"] for a in self.items}
        self.items += [self._fill(dict(a)) for a in [*DEFAULT_AGENTS, *({"id": k, **v} for k, v in EXTRA.items())] if a["id"] not in have]
        self._save()


agents = Agents()
