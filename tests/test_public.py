"""What strangers will do with it: wrong input, damaged files, attempts to get in, everything at once."""
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from aethron import api, system, tools
from aethron.config import WORKSPACE, redact, settings, store, vault
from aethron.server import Server

ROOT = Path(__file__).resolve().parent.parent
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
# actions that would really change this computer, or that need minutes and the internet
LEAVE = {"connector_web", "connector_app", "guard_set", "computer_do", "app_window", "install_local_voice", "app_list", "browser_do", "doctor_run", "phone_page", "run_code", "write_code", "start_boot"}
ODD = [None, "", " ", "x" * 5000, -1, 10 ** 12, 1.5, True, [], {}, [None], {"a": 1}, "../../etc/passwd", "<img src=x onerror=alert(1)>", "\u202e\u0000 اردو 🙂", "'; DROP TABLE chat;--", "nan"]


@pytest.fixture(scope="module")
def server():
    s = Server()
    s.start()
    return s


def call(s, name, body=b"{}", cookie=True, host="", origin="", kind="application/json"):
    h = {"Content-Type": kind}
    if cookie:
        h["Cookie"] = "aethron=" + (s.token if cookie is True else cookie)
    if host:
        h["Host"] = host
    if origin:
        h["Origin"] = origin
    try:
        with opener.open(urllib.request.Request(f"http://127.0.0.1:{s.port}/api/{name}", data=body, headers=h), timeout=20) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_nobody_else_gets_in(server):
    ok = b'{}'
    assert call(server, "stats", ok)[0] == 200
    assert call(server, "stats", ok, cookie=False)[0] == 403
    assert call(server, "stats", ok, cookie="wrong")[0] == 403
    assert call(server, "stats", ok, host="evil.example")[0] == 403                 # a web page that points its name to this computer
    assert call(server, "stats", ok, origin="https://evil.example")[0] == 403
    assert call(server, "stats", ok, kind="text/plain")[0] == 403
    for path in ("/ui/../config.py", "/ui/%2e%2e/config.py", "/ui/..%2f..%2fREADME.md"):
        with pytest.raises(urllib.error.HTTPError):
            opener.open(f"http://127.0.0.1:{server.port}{path}", timeout=5)


def test_wrong_input_never_breaks_the_engine(server, monkeypatch):
    import inspect
    monkeypatch.setattr(system, "open_url", lambda *a, **k: "")
    monkeypatch.setattr(system, "open_path", lambda *a, **k: "")
    monkeypatch.setattr(api, "briefing_now", lambda: "", raising=False)
    keep = dict(settings.data)
    rnd = random.Random(5)
    seen = {}
    for name, fn in sorted(api.ACTIONS.items()):
        if name in LEAVE:
            continue
        names = list(inspect.signature(fn).parameters)
        for n in range(6 if names else 1):
            args = {p: rnd.choice(ODD) for p in names} if n else {"nonsense": 1}
            code, body = call(server, name, json.dumps(args).encode())
            assert code in (200, 400), (name, args, code)
            if code == 400:
                seen.setdefault(name, json.loads(body)["error"])
    api.stop()
    settings.update(keep)
    for v in ("discord", "telegram", "whatsapp", "elevenlabs", "deepgram", "tavily"):
        vault.set(v, "")
    assert call(server, "snapshot")[0] == 200 and call(server, "stats", b"[1,2]")[0] == 400 and call(server, "stats", b"{broken")[0] == 400
    store.run("DELETE FROM memory")
    store.run("DELETE FROM docs")


@pytest.mark.parametrize("name", list(tools.TOOLS))
def test_tools_survive_wrong_arguments(name, monkeypatch):
    if name in ("power", "lock", "set_volume", "wait_for_user") or tools.TOOLS[name]["group"] in ("input", "browser", "code"):
        return
    monkeypatch.setattr(system, "open_url", lambda *a, **k: "")
    monkeypatch.setattr(system, "open_app", lambda *a, **k: "")
    monkeypatch.setattr(system, "open_path", lambda *a, **k: "")
    monkeypatch.setattr(tools.approvals, "request", lambda *a, **k: False)
    from aethron import makers, web
    for mod in (web, makers):
        monkeypatch.setattr(mod.requests, "get", lambda *a, **k: (_ for _ in ()).throw(mod.requests.ConnectionError("off")))
        monkeypatch.setattr(mod.requests, "post", lambda *a, **k: (_ for _ in ()).throw(mod.requests.ConnectionError("off")))
    for args in ({}, {"path": "../../../etc/shadow"}, {k: None for k in ("path", "name", "query", "text")}, {"unknown": [1]}):
        assert isinstance(tools.execute(name, args, "Atlas", list(tools.GROUPS)), str)


def test_agents_cannot_read_the_keys():
    from aethron.config import DATA
    (DATA / "keys.json").write_text('{"groq":"secret-value"}') if not (DATA / "keys.json").exists() else None
    for p in (DATA / "keys.json", "~/.ssh/id_rsa", DATA / "settings.json"):
        assert tools.execute("read_file", {"path": str(p)}, "Atlas", ["files"]).startswith("FAILED")


def test_a_wild_run_of_everything_ends_with_stop(server):
    ts = [threading.Thread(target=call, args=(server, n, json.dumps(a).encode())) for n, a in
          [("ask", {"text": "ask team to work"}), ("start_mission", {"goal": "Compare laptops"}), ("agent_task", {"id": "atlas", "task": "x"}), ("ask", {"text": "slow answer"}), ("snapshot", {}), ("stats", {})] * 5]
    [t.start() for t in ts]
    [t.join(20) for t in ts]
    time.sleep(1)
    call(server, "stop")
    from aethron import brain as B, missions as M, tasks
    end = time.time() + 4
    while time.time() < end and (tasks.running() or M.missions.live or B.brain.busy):
        time.sleep(0.05)
    assert not tasks.running() and not M.missions.live and not B.brain.busy
    assert call(server, "ask", b'{"text": "system status"}')[0] == 200


def start(home, code):
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, "AETHRON_HOME": str(home), "AETHRON_NO_KEYRING": "1"}, capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize("name,data", [("settings.json", b"{broken"), ("settings.json", b"[]"), ("settings.json", b'{"version": "x", "look": 5}'), ("agents.json", b"{}"), ("agents.json", b"[1,null]"), ("agents.json", b"\x00\x00"),
                                       ("aethron.db", b"this is not a database" * 400), ("keys.json", b"xx"), ("keys.index.json", b"{")])
def test_damaged_files_do_not_stop_the_start(tmp_path, name, data):
    (tmp_path / name).write_bytes(data)
    r = start(tmp_path, "from aethron import api; s=api.ACTIONS['snapshot'](); assert len(s['agents'])>=8; print('fine')")
    assert "fine" in r.stdout, r.stderr[-600:]


def test_update_from_the_last_version(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"version": 3, "user_name": "Ali", "fullscreen": True, "boot_seconds": 5, "look": "galaxy", "theme": "violet"}))
    r = start(tmp_path, "from aethron.config import settings as s; print(s['user_name'], s['fullscreen'], s['boot_seconds'], s['look'], s['version'])")
    assert r.stdout.split() == ["Ali", "False", "9", "titan", "7"]


def test_a_look_chosen_after_the_update_is_kept(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"version": 5, "look": "galaxy", "theme": "violet"}))
    r = start(tmp_path, "from aethron.config import settings as s; print(s['look'], s['theme'], s['version'])")
    assert r.stdout.split() == ["galaxy", "violet", "7"]


def test_secrets_are_hidden():
    for t in ("https://x/?key=AIzaSyA1234567890123456789012345&b=1", "Bearer abcdefghijklmnopq", "gsk_abcdefghijklmnopqrstuvwxyz", "AQ.Ab8RN6abcdefghijklmnopqrstuv"):
        assert "[key]" in redact("failed: " + t) and "abcdefghijklm" not in redact(t) and "1234567890" not in redact(t)


def test_no_secret_or_personal_data_in_the_source():
    import re
    bad = re.compile(rb"AIza[\w-]{30}|gsk_[A-Za-z0-9]{40}|sk-or-v1-\w{40}|/home/claude|/root/")
    for p in ROOT.rglob("*"):
        if p.relative_to(ROOT).parts[0] in ("runtime", "rt", ".venv", "venv", "dist", ".git"):
            continue                                 # other people's code
        if p.is_file() and p.suffix in (".py", ".js", ".md", ".txt", ".html", ".css", ".nsi", ".yml", ".bat", ".pyw") and p.name != "test_public.py":
            assert not bad.search(p.read_bytes()), p
    assert WORKSPACE.exists()


def test_the_packed_wake_model_opens(tmp_path, monkeypatch):
    from aethron import config, wake
    monkeypatch.setattr(config, "DATA", tmp_path)
    p = Path(wake.encoder())
    assert p.stat().st_size > 4_000_000 and wake.encoder() == str(p) and not list(p.parent.glob("*.tmp"))


def test_links_and_pictures_of_the_guide_exist():
    root = Path(__file__).resolve().parent.parent
    from urllib.parse import unquote
    for name in ("README.md", "docs/GUIDE.md", "CONTRIBUTING.md"):
        f = root / name
        text = f.read_text("utf-8")
        for link in re.findall(r"\]\(([^)]+)\)", text):
            if link.startswith("#"):
                heads = {re.sub(r"[^\w\- ]", "", h.lower()).strip().replace(" ", "-") for h in re.findall(r"^#+ (.+)$", text, re.M)}
                assert link[1:] in heads, f"{name}: {link}"
            elif not link.startswith("http"):
                assert (f.parent / unquote(link.split("#")[0])).exists(), f"{name}: {link}"


def test_a_missing_entry_is_answered_at_once():
    from aethron.server import _answer
    with pytest.raises(ValueError, match="no longer exists"):
        _answer(lambda: next(iter(())), {})


def test_phone_app_is_complete():
    app = ROOT / "docs" / "app"
    page = (app / "index.html").read_text("utf-8")
    named = re.findall(r'(?:src|href)="([\w.-]+\.\w+)"', page) + re.findall(r'"(icon-[\w.-]+)"', (app / "manifest.webmanifest").read_text("utf-8"))
    assert len(named) > 6 and all((app / n).is_file() for n in named)
    assert "default-src 'self'" in page and "unsafe-eval" not in page
    code = "".join(f.read_text("utf-8") for f in app.glob("*.js"))
    assert not re.search(r"\binnerHTML\b|\binsertAdjacentHTML\b|\beval\(|document\.write", code)
    for name in re.findall(r'"([\w.-]+\.(?:js|css|html|woff2|png|webmanifest))"', (app / "sw.js").read_text("utf-8")):
        assert (app / name).is_file(), name
