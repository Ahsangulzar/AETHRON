"""Tools that the agents write for themselves. The user sees the code and allows it before it is kept, and can switch it off or delete it.
Each runs as a separate program in the workspace, without the keys."""
import ast
import json
import re
import time

from . import system
from .bus import publish
from .config import new_id, store

NAME = re.compile(r"[a-z][a-z0-9_]{2,39}\Z")


def _tail(args):
    return "\n\nif __name__ == '__main__':\n    import json as _j\n    _r = run(**_j.loads(" + repr(json.dumps(args)) + "))\n    print(_r if isinstance(_r, str) else _j.dumps(_r, ensure_ascii=False, default=str))\n"


def check(name, params, code):
    from .tools import CRITICAL, TOOLS
    if not NAME.match(str(name)):
        raise ValueError("The name needs small letters, digits and _, at least three characters.")
    if name in TOOLS and not TOOLS[name].get("own"):
        raise ValueError(f"{name} exists already as a built-in tool.")
    if len(code) > 5000:
        raise ValueError("Keep the code under 5000 characters, so that the user can read all of it.")
    tree = ast.parse(code)
    fn = next((x for x in tree.body if isinstance(x, ast.FunctionDef) and x.name == "run"), None)
    if not fn:
        raise ValueError("The code needs a function called run that returns the result.")
    names = {a.arg for a in fn.args.args + fn.args.kwonlyargs}
    if not fn.args.kwarg and set(params) - names:
        raise ValueError(f"run does not take: {', '.join(sorted(set(params) - names))}")
    if CRITICAL.search(code) or re.search(r"rmtree|keyring|keys\.json|os\.remove|unlink\(", code):
        raise ValueError("A tool of your own must not delete files, change the system or touch keys. Use the built-in tools for that; they ask the user.")


def register(t):
    from .tools import TOOLS
    if not t.get("on", True):
        TOOLS.pop(t["name"], None)
        return

    def call(cancel=None, who="", **args):
        r = system.run_python(t["code"] + _tail(args), 120, cancel)
        if r["code"]:
            raise ValueError(f"The tool failed: {r['output'][-300:]}")
        return r["output"] or "(nothing came back)"
    TOOLS[t["name"]] = {"fn": call, "group": "code", "risk": 1, "title": t["title"], "own": True, "spec": {"type": "function", "function": {
        "name": t["name"], "description": t["about"], "parameters": {"type": "object", "properties": {k: {"type": "string", "description": v} for k, v in t["params"].items()}, "required": []}}}}


def make(name, about, code, params=None, test=None, cancel=None):
    params = {str(k): str(v)[:200] for k, v in (params or {}).items()}
    check(name, params, code)
    r = system.run_python(code + _tail(test or {}), 90, cancel)
    if r["code"]:
        raise ValueError(f"The test failed, so nothing was saved: {r['output'][-500:]}")
    old = next((t for t in store.docs("owntool") if t["name"] == name), None)
    t = {"id": old["id"] if old else new_id("ot_"), "name": name, "title": name.replace("_", " ").capitalize(), "about": str(about)[:400], "params": params, "code": code, "on": True, "at": time.time()}
    store.save_doc("owntool", t["id"], t)
    register(t)
    publish("own_tools", own_tools=listing())
    return f"The tool {name} is ready and stays for next time. Test result: {r['output'][:600]}"


def listing():
    return sorted(store.docs("owntool"), key=lambda t: t["name"])


def switch(id_, on):
    t = store.doc(id_)
    if t and t.get("code"):
        t["on"] = bool(on)
        store.save_doc("owntool", id_, t)
        register(t)
    publish("own_tools", own_tools=listing())


def delete(id_):
    from .tools import TOOLS
    t = store.doc(id_)
    if t and t.get("code") and str(id_).startswith("ot_"):
        TOOLS.pop(t["name"], None)
        store.del_doc(id_)
    publish("own_tools", own_tools=listing())


def load():
    for t in listing():
        register(t)
