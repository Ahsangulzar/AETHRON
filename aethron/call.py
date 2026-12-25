"""Team call: a live voice meeting with several agents.

The next speaker thinks while the present one is still talking, so there are no long gaps. The user can cut in, pause,
ask one agent by name, and hand out the agreed work afterwards."""
import difflib
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import tasks
from .agents import agents
from .brain import brain, context_lines, run_agent
from .bus import core, publish
from .config import log, new_id, settings, store
from .llm import Cancelled, llm, parse_json
from .stopper import stopper

REPORT = re.compile(r"\b(?:reports?|update|status|progress|results?|what (?:did|have) you|how far|batao|bataye?n?|btao|btay|bta|kya (?:kiya|kia|hua)|kitna|kahan tak|summary)\b|رپورٹ|بتاؤ|بتائیں", re.I)


def brain_work(text):
    from .brain import WORK
    return bool(WORK.search(text))


class TeamCall:
    def __init__(self):
        self.data = None
        self.cancel = stopper.token()
        self.turn = threading.Lock()
        self.voice = None

    def snapshot(self):
        return self.data

    def _push(self):
        publish("call", call=self.data)

    def _line(self, who, text, kind="agent"):
        self.data["lines"].append({"who": who, "text": text, "kind": kind, "ts": time.time()})
        self._push()

    def start(self, ids, topic=""):
        if self.data and self.data["active"]:
            raise ValueError("A call is already running.")
        if not llm.order():
            raise ValueError("The team needs an AI service. Add a free key on the API keys screen.")
        people = [agents.get(i) for i in ids]
        people = [a for a in people if a and a["enabled"]]
        if not people:
            raise ValueError("Choose at least one active agent.")
        self.cancel = stopper.token()
        self.data = {"id": new_id("call_"), "active": True, "topic": topic.strip()[:300], "people": [a["id"] for a in people], "muted": [], "speaking": "", "thinking": [],
                     "paused": False, "lines": [], "summary": "", "actions": [], "started": time.time(), "ended": 0}
        self._push()
        if self.voice:
            self.voice.sfx("connect")
        if self.data["topic"]:
            self.say(self.data["topic"])
        elif self.voice:
            self.voice.call_listen()
        return self.data

    def toggle(self, id_, what):
        d = self.data
        if not d or not d["active"]:
            return
        if what == "mute":
            (d["muted"].remove if id_ in d["muted"] else d["muted"].append)(id_)
            if d["speaking"] == id_ and self.voice:
                self.voice.hush()
        elif what == "invite" and id_ not in d["people"] and agents.get(id_):
            d["people"].append(id_)
        elif what == "remove" and id_ in d["people"]:
            d["people"].remove(id_)
        self._push()

    def _named(self, text, people):
        """Who is spoken to. Speech recognition often bends names a little, so close ones count too."""
        words = re.findall(r"[a-z]{3,}", text.lower())
        out = [a for a in people if re.search(r"\b" + re.escape(a["name"]) + r"\b", text, re.I)]
        if not out:
            out = [a for a in people if len(a["name"]) > 3 and any(w[0] == a["name"][0].lower() and difflib.SequenceMatcher(None, w, a["name"].lower()).ratio() >= .8 for w in words if len(w) > 3)]
        return out

    def _switch(self, text):
        """Microphones by voice. Whoever is asked for a report unmutes by itself. Returns True when nothing else was wanted."""
        d, people = self.data, [a for a in (agents.get(i) for i in self.data["people"]) if a]
        low = text.lower()
        everyone, named = bool(re.search(r"\b(?:everyone|everybody|all of you|all|sab|sabhi|sary|saare)\b", low)), self._named(text, people)
        off = re.search(r"\bun ?mute\b", low) is None and re.search(r"\b(?:mute|chup|khamosh|quiet)\b", low)
        who = named or (people if everyone else [])
        if off and who:
            d["muted"] = list(dict.fromkeys(d["muted"] + [a["id"] for a in who]))
            self._push()
            return not REPORT.search(low)
        woken = [a["id"] for a in who if a["id"] in d["muted"] and (named or re.search(r"\bun ?mute\b", low) or REPORT.search(low))]
        if woken:
            d["muted"] = [i for i in d["muted"] if i not in woken]
            self._push()
            if self.voice:
                self.voice.sfx("connect")
        rest = re.sub(r"\b(?:please|zara|apna|apne|your|yourself|the|mic|mike|microphone|ko|karo|kro|kar|do|on|ap|aap|khud)\b|un ?mute|[^a-z]+", " ", low)
        for a in who:
            rest = rest.replace(a["name"].lower(), " ")
        return bool(re.search(r"\bun ?mute\b", low)) and len(rest.split()) == 0 and not who

    @staticmethod
    def facts(a):
        """What this agent really did, so that a report in the call is not made up."""
        now = [f"Working on it now: {t['title']} (at the step: {t['detail']}, since {max(0, time.time() - t['started']) / 60:.0f} min)" for t in tasks.running() if t["agent"] == a["id"]]
        old = [r for r in sorted(store.docs("report", 60), key=lambda r: -(r.get("ended") or 0)) if r.get("agent") == a["id"]][:4]
        state = {"done": "finished", "partial": "not fully finished", "failed": "failed"}
        now += [f"{time.strftime('%a %d %b, %H:%M', time.localtime(r.get('ended') or 0))}, {state.get(r['status'], r['status'])}: {r['title']}. Result: {re.sub(r'[#*|`]+', ' ', r.get('report') or r.get('error') or 'none')[:700]}" for r in old]
        return "\n".join("- " + re.sub(r"\s+", " ", x) for x in now) or "- You have no work on record yet. Say that plainly and offer what you could do."

    def _quiet(self):
        self.cancel.set()
        if self.voice:
            self.voice.hush()
        self.data.update(speaking="", thinking=[])

    def pause(self, on=True):
        """Everyone falls silent until the user speaks or resumes."""
        d = self.data
        if not d or not d["active"]:
            return
        d["paused"] = on
        if on:
            self._quiet()
        self._push()
        if not on:
            self.say("Please continue where you stopped.", show=False)

    def ask_one(self, id_):
        a = agents.get(id_)
        if a:
            self.say(f"{a['name']}, what do you think?")

    def say(self, text, show=True):
        text = text.strip()
        d = self.data
        if not d or not d["active"] or not text:
            return
        self._quiet()                        # the user always gets the floor
        d["paused"] = False
        only = self._switch(text)
        cancel = self.cancel = stopper.token()
        if show:
            self._line("you", text, "you")
        if only:
            if self.voice:
                self.voice.call_listen()
            return
        threading.Thread(target=self._round, args=(text, cancel), daemon=True).start()

    def _team(self):
        return [a for a in (agents.get(i) for i in self.data["people"] if i not in self.data["muted"]) if a]

    def _pick(self, text, team, cancel):
        """Those named; otherwise, in a larger group, the ones with something to add."""
        named = self._named(text, team)
        if named:
            return named
        if len(team) <= 3 or re.search(r"\b(everyone|everybody|all of you|each of you|sab|sabhi|sary|saare)\b", text, re.I) or len(self.data["lines"]) <= 1:
            return team
        try:
            roster = "\n".join(f"{a['id']}: {a['role']}" for a in team)
            ids = parse_json(llm.chat([{"role": "user", "content": f"A user said this to a team: {text}\nTeam:\n{roster}\nWhich two or three should answer, most relevant first? Reply with a JSON list of ids only."}],
                                      cancel=cancel, max_tokens=600).get("content") or "")
            picked = [a for i in ids for a in team if a["id"] == i][:3]
            return picked or team[:3]
        except Cancelled:
            raise
        except Exception:
            return team[:3]

    def _words(self, a, team, cancel, before=None):
        d = self.data
        d["thinking"] = [*d["thinking"], a["id"]]
        self._push()
        try:
            lines = d["lines"][-24:] + ([before] if before and before not in d["lines"] else [])
            script = "\n".join(f"{self._name(x['who'])}: {x['text']}" for x in lines)
            names = ", ".join(f"{x['name']} ({x['role']})" for x in team if x is not a) or "nobody else"
            with core.hold("thinking", a["name"]):
                msg = llm.chat([
                    {"role": "system", "content":
                        f"You are {a['name']}, {a['role']} specialist. {a['prompt']}\nYou are in a live voice meeting with the user, {names}. "
                        "Speak naturally in one to three short sentences, without lists or symbols. When the user asks what you did, for your report, result or status: give it in up to seven sentences, first the result with its numbers and names, then what is still open and what you do next, strictly from your records below. Never invent progress. Add something new from your own field, build on or challenge "
                        "what others said, call them by name when you answer them, and never repeat them. Do not claim to have done any work during the call. "
                        "When the user gives you work now, say in one sentence that you start at once; it is started for you.\n" + context_lines()},
                    {"role": "user", "content": f"Your own work, from the records:\n{self.facts(a)}\n\nMeeting so far:\n{script}\n\nYour turn, {a['name']}. Reply with your spoken words only."}],
                    provider=a["provider"], model=a["model"], cancel=cancel, max_tokens=1500)
            words = re.sub(rf"^\s*\**{re.escape(a['name'])}\**\s*:\s*", "", msg.get("content") or "").strip()
            if not words:
                raise ValueError("no answer")
            return words
        finally:
            d["thinking"] = [i for i in d["thinking"] if i != a["id"]]
            self._push()

    def _round(self, text, cancel):
        with self.turn, ThreadPoolExecutor(1) as pool:
            d = self.data
            try:
                team = self._team()
                order = self._pick(text, team, cancel)
                ahead = pool.submit(self._words, order[0], team, cancel) if order else None
                for n, a in enumerate(order):
                    try:
                        words = ahead.result()
                    except Cancelled:
                        return
                    except Exception as e:
                        self._line(a["id"], f"{a['name']} could not answer: {e}", "error")
                        log(str(e), who=a["name"], level="error")
                        words = ""
                    if cancel.is_set() or not d["active"]:
                        return
                    if n + 1 < len(order):    # the next one prepares while this one speaks
                        ahead = pool.submit(self._words, order[n + 1], team, cancel, {"who": a["id"], "text": words} if words else None)
                    if words and a["id"] not in d["muted"]:
                        d["speaking"] = a["id"]
                        self._line(a["id"], words)
                        if self.voice and not settings["voice_muted"]:
                            self.voice.say_wait(words, a["voice"], cancel, who=a["id"])
                        else:
                            cancel.wait(min(9, len(words) * 0.035))     # time to read it
                        d["speaking"] = ""
                        self._push()
                    if n == 0 and self._named(text, order) and words:
                        self._order(a, text)
                    if cancel.is_set() or not d["active"]:
                        return
            except Cancelled:
                return
            if self.voice and d["active"] and not cancel.is_set():
                self.voice.call_listen()

    def _order(self, a, text):
        """Work given to one agent by name starts during the call; the result is there when the report is asked for."""
        if not brain_work(text) or REPORT.search(text) or text.rstrip().endswith("?") or len(text) < 24:
            return
        from .missions import missions
        others = "\n".join(f"{self._name(x['who'])}: {x['text']}" for x in self.data["lines"][-8:])
        missions.start(f"{text}\n\nThis was said to you in a team call. What was said before:\n{others[-2500:]}", kind="task", agent=a["id"])

    @staticmethod
    def _name(who):
        a = agents.get(who)
        return a["name"] if a else "User"

    def end(self):
        d = self.data
        if not d or not d["active"]:
            return d
        d["active"], d["ended"] = False, time.time()
        self._quiet()
        if self.voice:
            self.voice.sfx("disconnect")
        self._push()
        if any(x["kind"] == "agent" for x in d["lines"]):
            threading.Thread(target=self._minutes, args=(d,), daemon=True).start()
        return d

    def _minutes(self, d):
        try:
            script = "\n".join(f"{self._name(x['who'])}: {x['text']}" for x in d["lines"])[-14000:]
            with core.hold("thinking", "Meeting notes"):
                d["summary"] = llm.complete(
                    f"Meeting transcript:\n{script}\n\nWrite short meeting notes in Markdown in the language of the meeting: "
                    "decisions, action items with the responsible agent, open questions. Leave out empty sections.")
                self._push()
                try:
                    got = parse_json(llm.complete(
                        f"Meeting notes:\n{d['summary']}\n\nTranscript:\n{script}\n\nWhich pieces of work should start now? Reply with JSON only: a list of at most 6 objects "
                        f"with agent (one of: {', '.join(d['people'])}) and task (complete instructions in one or two sentences). Use [] when there are none."))
                    d["actions"] = [{"agent": agents.get(x["agent"])["id"], "task": str(x["task"])[:600], "started": False} for x in got[:6] if agents.get(x.get("agent", ""))]
                except (ValueError, KeyError, TypeError, AttributeError):
                    d["actions"] = []
            brain.add_message("assistant", "**Team call notes**\n\n" + d["summary"], "notice")
        except Exception as e:
            d["summary"] = f"The notes could not be written: {e}"
        store.save_doc("call", d["id"], d)
        self._push()

    def start_action(self, index):
        """Turns one agreed action into real work for that agent."""
        d = self.data
        item = d["actions"][int(index)]
        a = agents.get(item["agent"])
        if item["started"] or not a:
            return
        item["started"] = True
        store.save_doc("call", d["id"], d)
        self._push()

        def work():
            try:
                run_agent(a, item["task"], stopper.token(), context="Notes from the team call:\n" + d["summary"])
                brain.announce(f"{a['name']} has finished: {item['task'][:90]}. The report is ready.")
            except Cancelled:
                item["started"] = False
                self._push()
            except Exception as e:
                brain.announce(f"{a['name']} could not finish: {str(e)[:140]}")
        threading.Thread(target=work, daemon=True).start()


call = TeamCall()
stopper.on_stop(call.pause)
