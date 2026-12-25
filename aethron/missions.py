"""Missions: a goal becomes a plan, agents work through it (in parallel where possible), and AETHRON reports."""
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from .agents import agents
from .brain import brain, context_lines, run_agent, run_loop
from .bus import core, publish
from .config import log, new_id, store
from .llm import Cancelled, llm, parse_json
from .stopper import stopper


class Missions:
    def __init__(self):
        self.live = {}
        for m in store.docs("mission"):
            if m["status"] in ("planning", "running", "reporting"):   # the app was closed in the middle
                m["status"] = "stopped"
                for s in m["steps"]:
                    if s["status"] in ("running", "waiting"):
                        s["status"] = "stopped"
                store.save_doc("mission", m["id"], m)

    def _save(self, m):
        store.save_doc("mission", m["id"], m)
        publish("mission", mission=m)

    def resume(self, id_=""):
        """Goes on with work that was interrupted; finished steps are kept."""
        rows = [m for m in store.docs("mission", 40) if (m["id"] == id_ if id_ else m["status"] in ("stopped", "partial", "failed"))]
        if not rows:
            raise ValueError("There is no unfinished work.")
        m = rows[0]
        for s in m["steps"]:
            if s["status"] != "done":
                s["status"], s["result"] = "waiting", ""
        m["status"], m["error"], m["resumed"] = "running" if m["steps"] else "planning", "", True
        cancel = stopper.token()
        self.live[m["id"]] = cancel
        self._save(m)
        threading.Thread(target=self._run, args=(m, cancel, ""), daemon=True).start()
        return m

    def assign(self, items):
        """Different work for several agents at the same time, exactly as the user shared it out."""
        steps = []
        for i, x in enumerate(items or [], 1):
            a, task = agents.get(x.get("agent", "")), str(x.get("task", "")).strip()
            if not task:
                continue
            if not a or not a["enabled"]:
                raise ValueError("Choose an active agent for every task.")
            steps.append({"id": str(i), "agent": a["id"], "title": task[:110], "task": task[:4000], "needs": [], "status": "waiting", "result": ""})
        if not steps:
            raise ValueError("Write at least one task.")
        if len(steps) > 12:
            raise ValueError("Twelve tasks at once is the most.")
        title = steps[0]["title"] if len(steps) == 1 else f"{len(steps)} tasks: " + ", ".join(dict.fromkeys(agents.get(s["agent"])["name"] for s in steps))
        return self.start(title, steps=steps)

    def start(self, goal, kind="mission", agent="", team=None, steps=None):
        goal = goal.strip()
        if not goal:
            raise ValueError("Describe the goal first.")
        m = {"id": new_id("m_"), "kind": kind, "title": goal[:110], "goal": goal, "status": "planning", "steps": steps or [], "given": bool(steps),
             "report": "", "error": "", "created": time.time(), "ended": 0}
        if team:
            m.update(team=team["id"], team_name=team["name"], people=team["members"], brief=team.get("brief", ""))
        cancel = stopper.token()
        self.live[m["id"]] = cancel
        self._save(m)
        threading.Thread(target=self._run, args=(m, cancel, agent), daemon=True).start()
        return m

    def stop(self, id_):
        if id_ in self.live:
            self.live[id_].set()

    def _plan(self, m, cancel):
        team = [a for a in agents.active() if a["id"] in m.get("people", [])] or agents.active()
        if not team:
            raise ValueError("Every agent is switched off. Switch at least one on.")
        roster = "\n".join(f"- {a['id']}: {a['name']}, {a['role']}. Tools: {', '.join(a['tools'])}" for a in team)
        with core.hold("thinking", "Planning"):
            msg = llm.chat([{"role": "system", "content":
                "You plan work for a team of AI agents. Return only JSON: "
                '{"title": "short title", "steps": [{"id": 1, "agent": "agent id", "title": "short title", '
                '"task": "complete instructions", "needs": [ids of steps whose results are required]}]}. '
                + ("Everyone on the team starts at the same moment: give EVERY agent below a first step without needs. Put what all must agree on (topics, exact headlines, offer, dates, tone, language) into \"shared\", a text next to \"steps\" that everyone receives, so that nobody has to wait. "
                   "Work that really needs the files or texts of others is a second step with needs. At most 10 steps.\nAgents:\n" if m.get("team") and len(team) > 1 else
                   "Use 2 to 6 steps, only as many as needed. Steps without needs run at the same time: cut the work so that several agents can start at once.\nAgents:\n") + roster},
                {"role": "user", "content": (f"This is the team {m['team_name']}. Standing instructions: {m['brief'] or 'none'}\n{self._before(m)}\n\nWork to plan now:\n" if m.get("team") else "") + m["goal"]}], cancel=cancel, strong=True, spread=True, patience=120)
        plan = parse_json(msg.get("content") or "")
        steps, ids = [], set()
        for i, s in enumerate(plan["steps"][:10], 1):
            a = agents.get(s.get("agent", "")) or team[0]
            sid = str(s.get("id", i))
            steps.append({"id": sid, "agent": a["id"], "title": str(s.get("title") or s.get("task"))[:110], "task": str(s["task"]),
                          "needs": [str(x) for x in s.get("needs", []) if str(x) in ids], "status": "waiting", "result": ""})
            ids.add(sid)
        if not steps:
            raise ValueError("The plan came back empty.")
        m["shared"] = str(plan.get("shared") or "")[:3000]
        if m.get("team") and len(team) > 1:                    # nobody sits and waits, whatever the plan says
            for a in team:
                mine = [s for s in steps if s["agent"] == a["id"]]
                if any(not s["needs"] for s in mine):
                    continue
                part = f"prepare your part so that you can finish it quickly later: {mine[0]['task']}" if mine else f"do what your role adds to this work: {m['goal']}"
                sid = f"p{a['id']}"
                steps.insert(0, {"id": sid, "agent": a["id"], "title": f"Prepare: {mine[0]['title']}"[:110] if mine else f"{a['role']} part", "task": f"Do not wait for others. As {a['role']}, {part}", "needs": [], "status": "waiting", "result": ""})
                if mine:
                    mine[0]["needs"].append(sid)
        m["title"], m["steps"] = str(plan.get("title") or m["title"])[:110], steps

    def _run(self, m, cancel, agent):
        try:
            if agent:
                a = agents.get(agent)
                if not a:
                    raise ValueError("This agent no longer exists.")
                m["steps"] = [{"id": "1", "agent": a["id"], "title": m["title"], "task": m["goal"], "needs": [],
                               "status": "waiting", "result": ""}]
            elif not m["steps"]:
                self._plan(m, cancel)
            m["status"] = "running"
            self._save(m)
            self._steps(m, cancel)
            done = [s for s in m["steps"] if s["status"] == "done"]
            if cancel.is_set():
                raise Cancelled()
            useful = [s for s in m["steps"] if s["status"] in ("done", "partial")]
            if not useful:
                raise ValueError("No step could be completed. " + next((s["result"] for s in m["steps"] if s["result"]), ""))
            if len(m["steps"]) == 1:
                m["report"] = useful[0]["result"]
            elif m.get("given"):                 # separate tasks: every result as the agent wrote it
                m["report"] = "\n\n".join(f"## {agents.get(s['agent'])['name'] if agents.get(s['agent']) else s['agent']}: {s['title']}\n\n{s['result']}" for s in m["steps"])
            else:
                m["status"] = "reporting"
                self._save(m)
                results = "\n\n".join(f"## {s['title']} ({s['status']})\n{s['result'][:7000]}" for s in m["steps"])
                with core.hold("thinking", "Writing the report"):
                    m["report"] = llm.complete(
                        f"Goal: {m['goal']}\n\nResults from the team:\n{results}\n\nWrite the final result for the user in Markdown. "
                        "Start with the answer. Keep links. State clearly what failed or is uncertain.",
                        "You are AETHRON. " + context_lines(), cancel=cancel, strong=True, spread=True, patience=120)
            failed = len(m["steps"]) - len(done)
            m["status"] = "partial" if failed else "done"
            note = f"{m['title']} is {'finished' if done else 'not finished'}" + (f", but {failed} of {len(m['steps'])} steps not finished." if failed and done else ".")
        except Cancelled:
            m["status"], note = "stopped", ""
        except Exception as e:
            m["status"], m["error"], note = "failed", str(e)[:500], f"{m['title']} could not be completed: {str(e)[:160]}"
            log(note, level="error")
        for s in m["steps"]:
            if s["status"] in ("waiting", "running"):
                s["status"] = "stopped"
        m["ended"] = time.time()
        self.live.pop(m["id"], None)
        self._save(m)
        if note:
            from .phone import phone
            brain.announce(note)
            phone.notify("missions", note + ("\n\n" + m["report"][:3000] if m["report"] else ""))

    @staticmethod
    def _before(m):
        rows = [x for x in store.docs("mission", 60) if x.get("team") == m["team"] and x["id"] != m["id"] and x["status"] in ("done", "partial")][:3]
        return "What this team did before:\n" + "\n".join(f"- {x['title']}: {x['report'][:300]}" for x in rows) if rows else ""

    def _steps(self, m, cancel):
        by = {s["id"]: s for s in m["steps"]}

        def work(s):
            s["status"], s["started"] = "running", time.time()
            self._save(m)
            try:
                ctx = (f"Standing instructions of the team: {m['brief']}\n\n" if m.get("brief") else "") + (f"Agreed for everyone, others work on their parts right now: {m['shared']}\n\n" if m.get("shared") else "") + "\n\n".join(f"[{by[n]['title']}]\n{by[n]['result'][:6000]}" for n in s["needs"])
                s["result"] = run_agent(agents.match(s["agent"]) or agents.active()[0], s["task"], cancel, m["id"], ctx)
                s["status"] = "partial" if s["result"].startswith("NOT FINISHED") else "done"
            except Cancelled:
                s["status"] = "stopped"
            except Exception as e:
                s["status"], s["result"] = "failed", str(e)[:500]
            s["ended"] = time.time()
            self._save(m)

        with ThreadPoolExecutor(max(llm.lanes(), min(6, len(m.get("people") or [])))) as pool:
            running = {}
            while True:
                for s in m["steps"]:
                    if s["status"] != "waiting" or s["id"] in running.values():
                        continue
                    states = [by[n]["status"] for n in s["needs"]]
                    if any(x in ("failed", "stopped", "skipped") for x in states):
                        s["status"], s["result"] = "skipped", "An earlier step it depends on failed."
                        self._save(m)
                    elif all(x in ("done", "partial") for x in states) and not cancel.is_set():
                        running[pool.submit(work, s)] = s["id"]
                if not running:
                    if not any(s["status"] == "waiting" for s in m["steps"]) or cancel.is_set():
                        return
                    continue
                finished, _ = wait(running, return_when=FIRST_COMPLETED)
                for f in finished:
                    running.pop(f)


missions = Missions()
__all__ = ["missions", "run_loop"]
