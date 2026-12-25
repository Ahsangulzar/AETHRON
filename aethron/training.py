"""Teaching AETHRON: rules it always follows, skills it carries out on a phrase, corrections of finished work and practice.
What is learned is plain text on this computer that the user can read, change and delete. The AI model itself is not changed."""
import difflib
import re
import time

from .agents import agents
from .bus import publish
from .config import new_id, store

PRACTICE = {
    "code": "Practice: write and run a Python script that adds the even numbers from 1 to 100. Report the number that it printed.",
    "make": "Practice: make an Excel sheet named practice with three products, their prices and quantities. Report the file name.",
    "web": "Practice: find out with web_search what the capital of Kazakhstan is now called. Report it with the link of one page.",
    "system": "Practice: use system_status and report processor, memory and disk use in one sentence.",
    "files": "Practice: write a file Practice/note.txt with one sentence about yourself, read it again and report what it says.",
    "memory": "Practice: search your memory for the user's name and report what you know, or that nothing is saved.",
}


def _plain(t):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", t.lower())).strip()


class Training:
    def _push(self):
        publish("training", training=self.snapshot())

    # ---- rules ----
    def rules(self, agent=""):
        return store.all("SELECT id,text,tag FROM memory WHERE tag='rule' OR tag=? ORDER BY id", "rule:" + agent)

    def add_rule(self, text, agent=""):
        text = re.sub(r"\s+", " ", str(text)).strip()[:400]
        if not text:
            raise ValueError("Write the rule.")
        if agent and not agents.get(agent):
            raise ValueError("Choose an agent, or everyone.")
        tag = "rule" + (":" + agent if agent else "")
        if not store.all("SELECT id FROM memory WHERE tag=? AND text=?", tag, text):
            store.run("INSERT INTO memory(ts,text,tag) VALUES(?,?,?)", time.time(), text, tag)
        self._push()

    def forget(self, id_):
        store.run("DELETE FROM memory WHERE id=? AND (tag LIKE 'rule%' OR tag LIKE 'lesson%')", id_)
        self._push()

    def prompt(self, agent=""):
        rows = self.rules(agent)[-20:]
        skills = [f"{s['name']} (say: {s['phrases'][0]})" for s in self.skills()[:20]]
        return (("\nRules the user taught you. Follow them unless they would be unsafe:\n- " + "\n- ".join(r["text"] for r in rows)) if rows else "") + (
            "\nSkills the user taught you: " + "; ".join(skills) if skills and not agent else "")

    # ---- skills ----
    def skills(self):
        return sorted(store.docs("skill"), key=lambda s: s["name"].lower())

    def save_skill(self, data):
        name = re.sub(r"\s+", " ", str(data.get("name", ""))).strip()[:60]
        steps = str(data.get("steps", "")).strip()[:4000]
        phrases = [p for p in (re.sub(r"\s+", " ", x).strip()[:80] for x in (data.get("phrases") or [name])) if len(_plain(p)) >= 4][:6]
        if not name or not steps:
            raise ValueError("A skill needs a name and what to do.")
        from .commands import known, stop_kind
        for p in phrases:
            if stop_kind(p):
                raise ValueError(f"\"{p}\" always means stop. Choose other words.")
            if known(p):
                raise ValueError(f"\"{p}\" is already a command. Choose other words.")
        if not phrases:
            raise ValueError("Give a phrase of at least four letters to start it.")
        s = {"id": data.get("id") if data.get("id") and store.doc(data["id"]) else new_id("sk_"), "name": name, "phrases": phrases, "steps": steps, "who": str(data.get("who", ""))[:40], "used": int(data.get("used") or 0), "created": data.get("created") or time.time()}
        store.save_doc("skill", s["id"], s)
        self._push()
        return s

    def delete_skill(self, id_):
        if str(id_).startswith("sk_"):
            store.del_doc(id_)
        self._push()

    def match(self, text):
        """(skill, what was said besides its phrase)"""
        t = _plain(text)
        if not t or len(t) > 400:
            return None
        best = None
        for s in self.skills():
            for p in map(_plain, s["phrases"]):
                if t == p or t.startswith(p + " "):
                    if not best or len(p) > best[2]:
                        best = (s, text.strip()[len(p):].strip(" ,.:-") if t != p else "", len(p))
                elif not best and len(p) > 7 and difflib.SequenceMatcher(None, t, p).ratio() > 0.9:
                    best = (s, "", 0)
        return best[:2] if best else None

    def run_skill(self, s, extra=""):
        """Hands the saved steps to the chosen agent or team. Returns None when AETHRON itself should do it."""
        s["used"] += 1
        store.save_doc("skill", s["id"], s)
        self._push()
        task = s["steps"] + (f"\n\nFor this time the user added: {extra}" if extra else "")
        if s["who"].startswith("tm_"):
            from .teams import teams
            if teams.find(s["who"]):
                return teams.work(s["who"], task)
        elif s["who"] and agents.get(s["who"]):
            from .missions import missions
            return missions.start(task, kind="task", agent=s["who"])
        return None

    # ---- learning from finished work ----
    def feedback(self, report_id, good, note=""):
        r = store.doc(report_id)
        if not r or "agent" not in r:
            raise ValueError("This report no longer exists.")
        note = re.sub(r"\s+", " ", str(note)).strip()[:300]
        if good:
            ways = list(dict.fromkeys(s["title"] for s in r.get("steps", [])))[:6]
            line = f"The user liked this work: \"{r['title'][:90]}\"" + (f", done with: {', '.join(ways)}" if ways else "") + (f". {note}" if note else ".")
        else:
            if not note:
                raise ValueError("Write in one sentence what should be different next time.")
            line = f"Correction by the user for work such as \"{r['title'][:70]}\": {note}"
        store.run("INSERT INTO memory(ts,text,tag) VALUES(?,?,?)", time.time(), line, "lesson:" + r["agent"])
        r["rated"] = "good" if good else "bad"
        store.save_doc("report", r["id"], r)
        publish("report_rated", report=r)
        self._push()
        return r

    def practice(self, ids):
        """A small harmless task for each agent. Failures become lessons in the usual way."""
        from .missions import missions
        items = []
        for i in ids:
            a = agents.get(i)
            if a and a["enabled"]:
                kind = next((k for k in PRACTICE if k in a["tools"]), "files")
                items.append({"agent": a["id"], "task": PRACTICE[kind]})
        if not items:
            raise ValueError("Choose at least one active agent.")
        return missions.assign(items)

    def scores(self):
        out = {}
        for r in store.docs("report", 400):
            x = out.setdefault(r.get("agent", ""), {"done": 0, "all": 0})
            if r.get("status") in ("done", "partial", "failed"):
                x["all"] += 1
                x["done"] += r["status"] == "done" and r.get("rated") != "bad"
        return out

    def snapshot(self):
        return {"rules": store.all("SELECT id,text,tag FROM memory WHERE tag LIKE 'rule%' ORDER BY id DESC"), "lessons": store.all("SELECT id,text,tag FROM memory WHERE tag LIKE 'lesson%' ORDER BY id DESC LIMIT 200"),
                "skills": self.skills(), "scores": self.scores()}


training = Training()
