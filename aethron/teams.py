"""Teams: groups of agents with a purpose of their own. Work given to a team is planned, shared out and reported."""
import re

from .agents import agents
from .bus import publish
from .config import new_id, store
from .crew import EXTRA
from .missions import missions

TEMPLATES = [
    dict(name="Social Media", members=["echo", "quill", "pixel", "reel"], purpose="Runs your accounts: ideas, posts, stories, reels and a calendar.", example="Prepare one week of Instagram posts for my business, design each picture and schedule them for 7 pm"),
    dict(name="Ads", members=["bolt", "quill", "pixel", "vector"], purpose="Plans and prepares campaigns, texts and pictures, and reads the results.", example="Prepare a Facebook lead campaign with three texts and three pictures for a budget of 5 dollars a day"),
    dict(name="Account Growth", members=["scout", "echo", "quill"], purpose="Finds out what works and grows your accounts honestly.", example="Study five accounts like mine and give me a growth plan for the next 30 days"),
    dict(name="Leads and Sales", members=["hunter", "atlas", "quill"], purpose="Finds businesses that need you, with phone numbers and messages.", example="Find 30 restaurants in Lahore without a website, make a sheet and send it to my WhatsApp"),
    dict(name="Content Studio", members=["quill", "pixel", "reel", "tempo"], purpose="Writes, designs and edits everything from one idea.", example="Turn this idea into a blog post, five posts and one short video script"),
]


class Teams:
    def all(self):
        return sorted(store.docs("team"), key=lambda t: t["created"])

    def _push(self):
        publish("teams", teams=self.all())

    def find(self, key):
        key = re.sub(r"\bteam\b", "", str(key), flags=re.I).strip().lower()
        rows = self.all()
        return next((t for t in rows if t["id"] == key or t["name"].lower() == key), None) or next((t for t in rows if key and (key in t["name"].lower() or t["name"].lower() in key)), None)

    def save(self, data):
        import time
        name = re.sub(r"\s+", " ", str(data.get("name", ""))).strip()[:40]
        members = [m for m in data.get("members", []) if agents.get(m)]
        if not name or not members:
            raise ValueError("A team needs a name and at least one agent.")
        old = store.doc(data["id"]) if data.get("id") else None
        other = self.find(name)
        if other and other["name"].lower() == name.lower() and other["id"] != data.get("id"):
            raise ValueError(f"There is already a team called {name}.")
        t = {"id": (old or {}).get("id") or new_id("tm_"), "name": name, "members": members, "purpose": str(data.get("purpose", ""))[:300], "brief": str(data.get("brief", ""))[:3000], "created": (old or {}).get("created") or time.time()}
        store.save_doc("team", t["id"], t)
        self._push()
        return t

    def from_template(self, name):
        t = next(x for x in TEMPLATES if x["name"] == name)
        for id_ in t["members"]:
            if not agents.get(id_) and id_ in EXTRA:
                agents.items.append(agents._fill({"id": id_, **EXTRA[id_]}))
        agents._save()
        return self.save({"name": t["name"], "members": t["members"], "purpose": t["purpose"]})

    def delete(self, id_):
        store.del_doc(id_)
        self._push()

    def work(self, key, task):
        t = self.find(key)
        if not t:
            raise ValueError(f"There is no team called {key}." + (f" Teams: {', '.join(x['name'] for x in self.all())}." if self.all() else " Create one on the Teams screen."))
        if not str(task).strip():
            raise ValueError("Say what the team should do.")
        return missions.start(str(task), team=t)


teams = Teams()
