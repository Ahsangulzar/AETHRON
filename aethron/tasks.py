"""Live list of what every agent is doing."""
import threading
import time

from .bus import publish
from .config import new_id, store

_tasks = {}
_lock = threading.Lock()


def start(title, agent, parent=""):
    t = {"id": new_id("t_"), "title": title[:140], "task": title[:6000], "must": [], "want": "", "models": [], "agent": agent, "parent": parent, "status": "running",
         "detail": "Starting", "started": time.time(), "ended": 0, "steps": [], "report": "", "error": ""}
    with _lock:
        _tasks[t["id"]] = t
        for old in sorted((x for x in _tasks.values() if x["ended"]), key=lambda x: x["ended"])[:-30]:
            _tasks.pop(old["id"])
    publish("task", task=dict(t))
    return t["id"]


def step(id_, title, detail=""):
    """One visible action of an agent, for the live board and the report."""
    with _lock:
        t = _tasks.get(id_)
        if not t:
            return
        if t["steps"] and not t["steps"][-1].get("secs"):
            t["steps"][-1]["secs"] = round(time.time() - t["steps"][-1]["ts"], 1)
        t["steps"] = t["steps"][-39:] + [{"title": title, "detail": str(detail).replace("\n", " ")[:160], "ts": time.time()}]
    update(id_, detail=title)


def outcome(id_, text):
    """What the last step gave back, for the check at the end and for the details of the work."""
    with _lock:
        t = _tasks.get(id_)
        if t and t["steps"]:
            t["steps"][-1]["out"] = str(text)[:400]


def brief(id_, spec):
    with _lock:
        t = _tasks.get(id_)
        if t and spec:
            t["must"], t["want"] = spec["must"], spec["result"]


def model(id_, name):
    with _lock:
        t = _tasks.get(id_)
        if t and name not in t["models"]:
            t["models"].append(name)


def details(r):
    """The whole story of one piece of work as text, to find out why a result was not right. No keys, no passwords."""
    from . import __version__
    from .config import redact
    out = [f"AETHRON {__version__}", f"Agent: {r['agent']}", f"Status: {r['status']}", f"Took: {max(0, (r.get('ended') or time.time()) - r['started']):.0f} s", f"AI models: {', '.join(r.get('models') or []) or 'not recorded'}", "",
           "TASK", r.get("task") or r["title"], "", "WANTED", r.get("want") or "-", *(f"- {m}" for m in r.get("must") or []), "", "STEPS"]
    out += [f"{i}. {s['title']}: {s.get('detail', '')}\n   -> {str(s.get('out', '')).replace(chr(10), ' ')[:300]}" for i, s in enumerate(r.get("steps") or [], 1)]
    return redact("\n".join(out + ["", "RESULT", (r.get("report") or "-")[:4000], "", "ERROR", r.get("error") or "-"]))


def finish(id_, status, report="", error=""):
    """Ends a task and keeps what came out of it, successful or not."""
    with _lock:
        t = _tasks.get(id_)
        if not t:
            return
        if t["steps"] and not t["steps"][-1].get("secs"):
            t["steps"][-1]["secs"] = round(time.time() - t["steps"][-1]["ts"], 1)
        t["report"], t["error"] = report, str(error)[:500]
    update(id_, status, {"done": "Finished", "stopped": "Stopped", "partial": "Not finished"}.get(status, str(error)[:200]))
    with _lock:
        snap = dict(_tasks[id_])
    if status != "stopped":
        store.save_doc("report", id_, snap)
        publish("report", report=snap)


def update(id_, status=None, detail=None):
    with _lock:
        t = _tasks.get(id_)
        if not t:
            return
        if status:
            t["status"] = status
            if status != "running":
                t["ended"] = time.time()
        if detail is not None:
            t["detail"] = str(detail)[:200]
        snap = dict(t)
    publish("task", task=snap)


def listing():
    with _lock:
        return sorted((dict(t) for t in _tasks.values()), key=lambda t: -t["started"])


def running():
    return [t for t in listing() if t["status"] == "running"]
