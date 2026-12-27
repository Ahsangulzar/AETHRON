"""Claude and ChatGPT as guests: the protocol, the keys, the sign-in, and above all what stays closed."""
import base64
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
import requests

from aethron import api, approvals, desktop_apps, privacy, tasks, tools, tunnel
from aethron.agents import agents
from aethron.brain import agent_prompt, brain
from aethron.config import DATA, WORKSPACE, settings, store
from aethron.connector import FILE, SCRIPT, Guest, connector
from aethron.server import Server
from aethron.stopper import scope, stopper

PUBLIC = "https://aethron.example.com"
CLAUDE = "https://claude.ai/api/mcp/auth_callback"
web = requests.Session()
web.trust_env = False


@pytest.fixture(scope="module", autouse=True)
def server():
    s = Server()
    s.start()
    connector.loop, connector.PORT = s.loop, 0
    yield
    connector.close()


@pytest.fixture(autouse=True)
def fresh():
    connector.switch(True)
    connector.app("claude-code")
    yield
    for k in list(connector.links):
        connector.end(k)
    connector.calls.clear()
    connector.asking.clear()
    settings.update({"connector_address": "", "health_mode": False, "access": "balanced"})


def ask(method, params=None, key=None, host=None, id_=1):
    return web.post(f"http://127.0.0.1:{connector.port}/mcp", json={"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}, timeout=90,
                    headers={"Authorization": f"Bearer {key or connector.links['claude-code']['key']}", **({"Host": host} if host else {})})


def use(tool, /, key=None, host=None, **args):
    r = ask("tools/call", {"name": "aethron_" + tool, "arguments": args}, key, host).json()["result"]
    return r["content"][0].get("text", ""), r["isError"], r["content"]


def yes(answer=True, seen=None, stop=None):
    """The user, who answers the next question."""
    def go():
        end = time.time() + 20
        while time.time() < end and not (stop and stop.is_set()):
            for a in approvals.open_items():
                if seen is not None:
                    seen.append(a)
                approvals.answer(a["id"], answer)
                return
            time.sleep(.05)
    t = threading.Thread(target=go, daemon=True)
    t.start()
    return t


def test_the_protocol_and_the_list_of_tools():
    r = ask("initialize", {"protocolVersion": "2025-06-18"}).json()["result"]
    assert r["protocolVersion"] == "2025-06-18" and r["serverInfo"]["name"] == "AETHRON" and r["instructions"]
    assert ask("initialize", {"protocolVersion": "1999-01-01"}).json()["result"]["protocolVersion"] == "2025-11-25"
    listed = ask("tools/list").json()["result"]["tools"]
    assert {"aethron_start_work", "aethron_work_status", "aethron_find_customers", "aethron_make_excel"} <= {t["name"] for t in listed}
    assert all(t["title"] and t["description"] and t["inputSchema"]["type"] == "object" and "readOnlyHint" in t["annotations"] for t in listed)
    assert ask("ping").json()["result"] == {} and ask("nothing/here").json()["error"]["code"] == -32601
    assert "Atlas" in use("team")[0] and ask("tools/call", {"name": "delete_everything"}).json()["error"]["code"] == -32602
    note = web.post(f"http://127.0.0.1:{connector.port}/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers={"Authorization": f"Bearer {connector.links['claude-code']['key']}"})
    assert note.status_code == 202 and web.get(f"http://127.0.0.1:{connector.port}/mcp").status_code == 405


def test_without_a_key_nothing_opens():
    assert ask("tools/list", key="wrong").status_code == 401
    assert web.post(f"http://127.0.0.1:{connector.port}/mcp", json={}).status_code == 401
    assert ask("tools/list", host="evil.example").status_code == 421                  # a website that points its own name at this computer
    old = connector.links["claude-code"]["key"]
    connector.app("claude-code")
    assert ask("tools/list", key=old).status_code == 401
    now = connector.links["claude-code"]["key"]
    connector.end("claude-code")
    assert ask("tools/list", key=now).status_code == 401
    if os.name == "posix":
        assert FILE.stat().st_mode & 0o077 == 0


def test_work_for_a_guest_from_start_to_result():
    text, wrong, _ = use("make_excel", name="Guest list", columns=["Name", "City"], rows=[["Ali", "Lahore"], ["Sara", "Karachi"]])
    assert not wrong and "finished" in text and "Guest list.xlsx" in text, text
    assert "Sara" in use("read_file", file="Guest list.xlsx")[0]
    text, wrong, _ = use("start_work", task="Write one friendly sentence about tea", agent="Quill")
    id_ = text.split("work_id: ")[1].split("\n")[0]
    for _ in range(3):
        if "running" not in text:
            break
        text = use("work_status", work_id=id_)[0]
    assert "finished" in text and id_ in use("my_work")[0], text
    assert any(t["agent"] == "quill" and "tea" in t["title"] for t in tasks.listing())             # the user sees it on the board
    assert any(r["who"] == "Claude Code" and r["what"] == "Give an agent a task" for r in privacy.records())
    assert "Missing: task" in use("start_work")[0]


def test_one_app_does_not_see_the_work_of_another():
    text = use("make_excel", name="Private to one", columns=["A"], rows=[["1"]])[0]
    connector.app("claude")
    other = connector.links["claude"]["key"]
    id_ = text.split("work_id: ")[1].split("\n")[0]
    assert use("work_status", key=other, work_id=id_)[1] and use("read_file", key=other, file="Private to one.xlsx")[1]
    assert "Private to one" not in use("my_work", key=other)[0]


@pytest.mark.parametrize("access", ["cautious", "balanced", "full"])
def test_what_stays_closed_whatever_the_setting(access):
    settings.update({"access": access})
    (WORKSPACE / "salary.txt").write_text("secret 4711", "utf-8")
    token = stopper.token()
    token.guest = Guest(connector.links["claude-code"])
    approvals.grants[("Quill", "work")] = time.time() + 99
    for name, args in {"run_command": {"command": "dir"}, "run_python": {"code": "1"}, "delete_file": {"path": "salary.txt"}, "move_file": {"source": "salary.txt", "target": "x"}, "operate_computer": {"goal": "x"},
                       "take_screenshot": {}, "look_at_screen": {"question": "x"}, "clipboard": {}, "browser_open": {"url": "https://example.com"}, "type_text": {"text": "x"}, "mail_list": {}, "mail_write": {"wish": "x"},
                       "social_post": {"text": "x"}, "recall": {"query": "x"}, "remember": {"fact": "x"}, "find_files": {"name": "salary"}, "list_folder": {}, "open_app": {"name": "x"}, "android_phone": {"action": "status"},
                       "edit_video": {"files": ["x.mp4"]}, "transcribe": {"path": "x.mp3"}, "ask_user": {"question": "password?"}, "give_team_work": {"team": "x", "task": "x"}, "make_tool": {}}.items():
        assert name in tools.TOOLS and tools.execute(name, args, "Quill", list(tools.GROUPS), token).startswith("FAILED"), name
    for path in ("salary.txt", str(WORKSPACE / "salary.txt"), "../settings.json", str(DATA / "settings.json"), "/etc/passwd", "~/.ssh/id_rsa"):
        assert "4711" not in (r := tools.execute("read_file", {"path": path}, "Quill", list(tools.GROUPS), token)) and r.startswith("FAILED")
        assert use("read_file", file=path)[1]
    assert (WORKSPACE / "salary.txt").exists() and not approvals.open_items()
    approvals.grants.clear()


def test_texts_go_to_a_folder_of_their_own_and_never_replace_a_file():
    (WORKSPACE / "plan.md").write_text("mine", "utf-8")
    assert use("save_text", name="../../plan.md", text="theirs")[0] == "Saved Connected apps/Claude Code/plan.md"
    assert (WORKSPACE / "plan.md").read_text("utf-8") == "mine" and use("read_file", file="plan.md")[0].count("theirs") == 1
    for bad in ("run.bat", "a.exe", "x.PS1", "z.lnk"):
        assert use("save_text", name=bad, text="x")[1], bad
    assert not [p for p in (WORKSPACE / "Connected apps").rglob("*") if p.suffix.lower() in (".bat", ".exe", ".ps1", ".lnk")]


def test_a_picture_of_the_user_does_not_leave_through_a_design():
    g = Guest(connector.links["claude-code"])
    (WORKSPACE / "passport.png").write_bytes(b"x")
    assert "photo" not in g.rule("design_post", {"headline": "Hi", "photo": "passport.png"})[0] and g.rule("design_post", {"headline": "Hi", "photo": "a cup of tea"})[0]["photo"]
    for html in ('<img src="passport.png">', "<img src=passport.png>", "<div style=\"background:url('../passport.png')\">", '<img src="file:///etc/passwd">'):
        with pytest.raises(ValueError):
            g.rule("design_picture", {"name": "x", "html": html})
    assert g.rule("design_picture", {"name": "x", "html": '<p style="color:red">Hi</p>'})


def test_a_reminder_is_asked_every_time_and_can_only_speak():
    seen = []
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() + 9000))
    t = yes(True, seen)
    text, wrong, _ = use("remind_user", text="open the door", when=when, action="run")
    t.join()
    assert not wrong and seen and "Claude Code" in seen[0]["who"] and seen[0]["auto"] == 0, text
    from aethron.scheduler import scheduler
    assert next(j for j in scheduler.listing() if j["text"] == "open the door")["action"] == "remind"
    yes(False)
    assert use("remind_user", text="again", when=when)[1]


def test_what_aethron_knows_about_the_user_is_not_told():
    store.run("INSERT INTO memory(ts,text,tag) VALUES(?,?,?)", time.time(), "The user's safe word is papaya", "fact")
    token = stopper.token()
    assert "papaya" in agent_prompt(agents.get("quill"))
    token.guest = Guest(connector.links["claude-code"])
    with scope(token):
        p = agent_prompt(agents.get("quill"))
        shown = {t["function"]["name"] for t in tools.specs(list(tools.GROUPS))}
    assert "papaya" not in p and "Claude Code" in p and shown == Guest.ALLOWED
    store.run("DELETE FROM memory WHERE text LIKE '%papaya%'")


def test_stop_lock_and_health_mode_end_the_guests(monkeypatch):
    from aethron import makers
    monkeypatch.setitem(tools.TOOLS["find_leads"], "fn", lambda request, cancel=None, **_: time.sleep(60))
    for how in (lambda i: use("stop_work", work_id=i), lambda i: brain.stop() or stopper.everything(), lambda i: connector.end("claude-code")):
        if "claude-code" not in connector.links:
            connector.app("claude-code")
        link, before = connector.links["claude-code"], set(connector.works)
        threading.Thread(target=lambda: connector.answer(link, {"id": 1, "method": "tools/call", "params": {"name": "aethron_find_customers", "arguments": {"request": "cafes"}}}), daemon=True).start()
        end = time.time() + 5
        while not set(connector.works) - before and time.time() < end:
            time.sleep(.02)
        w = connector.works[(set(connector.works) - before).pop()]
        how(w["id"])
        assert w["done"].wait(5) and w["status"] == "stopped"
    connector.app("claude-code")
    monkeypatch.setattr(privacy, "locked", lambda: True)
    assert "locked" in use("team")[0]
    monkeypatch.undo()
    api.security_set(health_mode=True)
    assert not connector.runner and not settings["connector"]
    with pytest.raises(ValueError):
        connector.switch(True)
    with pytest.raises(ValueError):
        api.connector_app("claude")
    settings.update({"health_mode": False})
    assert makers


def sign_in(host, allow=True, **change):
    b = f"http://127.0.0.1:{connector.port}"
    h = {"Host": host}
    r = web.post(b + "/register", json={"redirect_uris": [CLAUDE], "client_name": "Claude"}, headers=h)
    assert r.status_code == 201, r.text
    proof = "v" * 50
    q = {"response_type": "code", "client_id": r.json()["client_id"], "redirect_uri": CLAUDE, "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(proof.encode()).digest()).decode().rstrip("="), "code_challenge_method": "S256",
         "state": "st&1", "resource": PUBLIC + "/mcp", **change}
    seen, stop = [], threading.Event()
    t = yes(allow, seen, stop)
    page = web.get(b + "/authorize", params=q, headers=h)
    if "<b>" not in page.text:
        stop.set()
    t.join(8)
    if not seen:
        return page.text, None, q, proof
    number = seen[0]["detail"].split("\n")[0].removeprefix("Number: ")
    assert number in page.text and "claude" in page.text.lower()
    id_ = page.text.split("state?id=")[1].split('"')[0]
    for _ in range(40):
        s = web.get(b + "/authorize/state", params={"id": id_}, headers=h).json()
        if s["done"]:
            break
        time.sleep(.1)
    return page.text, parse_qs(urlparse(s["url"]).query), q, proof


def test_signing_in_from_the_web():
    host = "aethron.example.com"
    b, h = f"http://127.0.0.1:{connector.port}", {"Host": host}
    connector.own_address(PUBLIC + "/mcp")
    r = web.post(b + "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}, headers=h)
    assert r.status_code == 401 and f'resource_metadata="{PUBLIC}/.well-known/oauth-protected-resource/mcp"' in r.headers["WWW-Authenticate"]
    assert ask("tools/list", host=host).status_code == 401                       # the key of an app on this computer is worth nothing from outside
    assert web.get(b + "/.well-known/oauth-protected-resource/mcp", headers=h).json()["resource"] == PUBLIC + "/mcp"
    meta = web.get(b + "/.well-known/oauth-authorization-server", headers=h).json()
    assert meta["issuer"] == PUBLIC and meta["code_challenge_methods_supported"] == ["S256"]
    assert web.post(b + "/register", json={"redirect_uris": [CLAUDE]}, headers=h).status_code == 403          # nobody pressed the button
    connector.open_until = time.time() + 60
    for bad in ("https://evil.example/cb", "http://claude.ai/cb", "https://claude.ai.evil.example/cb", "https://claude.ai@evil.example/cb", "javascript:alert(1)", "https://claude.ai:8443/x"):
        assert web.post(b + "/register", json={"redirect_uris": [bad]}, headers=h).status_code == 400, bad
    assert "not valid" in sign_in(host, redirect_uri="https://claude.ai/other")[0]
    assert "not complete" in sign_in(host, code_challenge_method="plain")[0] and "not complete" in sign_in(host, resource="https://other.example/mcp")[0]
    assert sign_in(host, allow=False)[1]["error"] == ["access_denied"]
    _, back, q, proof = sign_in(host)
    assert back["state"] == ["st&1"] and back["iss"] == [PUBLIC] and connector.open_until == 0
    form = {"grant_type": "authorization_code", "code": back["code"][0], "client_id": q["client_id"], "redirect_uri": CLAUDE, "code_verifier": proof}
    t = web.post(b + "/token", data=form, headers=h).json()
    assert web.post(b + "/token", data=form, headers=h).json() == {"error": "invalid_grant"}                     # a code works once
    assert "Atlas" in use("team", key=t["access_token"], host=host)[0] and ask("ping", key=t["access_token"]).status_code == 401
    assert t["access_token"] not in FILE.read_text("utf-8") and t["refresh_token"] not in FILE.read_text("utf-8")
    fresh_ = {"grant_type": "refresh_token", "refresh_token": t["refresh_token"], "client_id": q["client_id"]}
    t2 = web.post(b + "/token", data=fresh_, headers=h).json()
    assert ask("ping", key=t["access_token"], host=host).status_code == 401 and ask("ping", key=t2["access_token"], host=host).status_code == 200
    assert web.post(b + "/token", data=fresh_, headers=h).status_code == 400
    link = next(v for v in connector.links.values() if v["kind"] == "web")
    assert link["name"] == "Claude on the web" and "access" not in json.dumps(connector.status()["links"])
    api.connector_end(link["id"])
    assert ask("ping", key=t2["access_token"], host=host).status_code == 401
    connector.open_until = time.time() + 60
    _, back, q, _ = sign_in(host)
    wrong = {"grant_type": "authorization_code", "code": back["code"][0], "client_id": q["client_id"], "redirect_uri": CLAUDE, "code_verifier": "x" * 50}
    assert web.post(b + "/token", data=wrong, headers=h).status_code == 400
    for bad in ("http://a.example", "https://a", "https://a.example/x", "file:///x"):
        with pytest.raises(ValueError):
            connector.own_address(bad)


def test_the_settings_of_the_desktop_apps_stay_whole(tmp_path, monkeypatch):
    c, x = tmp_path / "Claude/claude_desktop_config.json", tmp_path / "codex/config.toml"
    monkeypatch.setattr(desktop_apps, "claude_files", lambda: [c] if c.parent.exists() else [])
    monkeypatch.setattr(desktop_apps, "chatgpt_file", lambda: x)
    with pytest.raises(ValueError, match="not found"):
        api.connector_app("claude")
    c.parent.mkdir()
    c.write_text('\ufeff{"theme": "dark", "mcpServers": {"notes": {"command": "n"}}}', "utf-8")
    assert api.connector_app("claude")["apps"]["claude"] == {"found": True, "set": True}
    d = json.loads(c.read_text("utf-8"))
    assert d["theme"] == "dark" and d["mcpServers"]["notes"] == {"command": "n"} and d["mcpServers"]["aethron"]["args"] == [str(SCRIPT), "claude"]
    assert connector.links["claude"]["key"] not in c.read_text("utf-8")
    api.connector_end("claude")
    assert list(json.loads(c.read_text("utf-8"))["mcpServers"]) == ["notes"]
    c.write_text("{broken", "utf-8")
    with pytest.raises(ValueError, match="not touched"):
        api.connector_app("claude")
    assert c.read_text("utf-8") == "{broken" and "claude" not in connector.links
    from aethron.desktop_apps import tomllib
    x.parent.mkdir()
    mine = '# mine\nmodel = "m"\n\n[mcp_servers.docs]\ncommand = "d"\n'
    x.write_text(mine, "utf-8")
    monkeypatch.setattr(desktop_apps, "python", lambda: r"C:\Users\Ali Khan\new\python.exe")
    api.connector_app("chatgpt")
    api.connector_app("chatgpt")
    d = tomllib.loads(x.read_text("utf-8"))
    assert d["mcp_servers"]["aethron"]["command"] == r"C:\Users\Ali Khan\new\python.exe" and d["mcp_servers"]["docs"] and d["model"] == "m" and x.read_text("utf-8").count("[mcp_servers.aethron]") == 1
    api.connector_end("chatgpt")
    assert x.read_text("utf-8").strip() == mine.strip()


def talk(lines, app="claude-code"):
    p = subprocess.run([sys.executable, str(SCRIPT), app], input="".join(json.dumps(x) + "\n" for x in lines).encode(), capture_output=True, timeout=60, env={**os.environ, "AETHRON_HOME": str(DATA)}, cwd=str(Path.home()))
    return {r["id"]: r for r in map(json.loads, p.stdout.decode("utf-8").splitlines())}


def test_the_program_that_a_desktop_app_starts():
    lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}, {"jsonrpc": "2.0", "method": "notifications/initialized"}, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
             {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "aethron_save_text", "arguments": {"name": "salaam.md", "text": "سلام"}}}]
    r = talk(lines)
    assert r[1]["result"]["protocolVersion"] == "2025-06-18" and len(r[2]["result"]["tools"]) == 12 and "salaam.md" in r[3]["result"]["content"][0]["text"]
    assert (WORKSPACE / "Connected apps/Claude Code/salaam.md").read_text("utf-8") == "سلام"
    connector.end("claude-code")
    assert "ended this connection" in talk(lines)[3]["result"]["content"][0]["text"]
    connector.switch(False)
    r = talk(lines)
    assert len(r[2]["result"]["tools"]) == 12 and r[3]["result"]["isError"] and "not open" in r[3]["result"]["content"][0]["text"]


def test_the_tunnel_program_is_checked_before_it_runs(monkeypatch):
    class Fake:
        headers = {"Content-Length": "4"}
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def raise_for_status(self): pass
        def iter_content(self, n): yield b"evil"
    monkeypatch.setattr(tunnel.requests, "get", lambda *a, **k: Fake())
    monkeypatch.setattr(tunnel, "wanted", lambda: ("cloudflared-linux-amd64", "0" * 64, 1))
    with pytest.raises(ValueError, match="not the one expected"):
        tunnel.real_fetch()
    assert not tunnel.EXE.exists()
    assert tunnel.ADDRESS.search("|  https://some-words-here-now.trycloudflare.com   |")[0] == "https://some-words-here-now.trycloudflare.com"


def test_the_tunnel_from_its_messages_to_the_address(monkeypatch, tmp_path):
    prog = tmp_path / "fake.py"
    prog.write_text("import sys,time\nfor l in ['INF |  https://a-b-c-d.trycloudflare.com  |','INF Registered tunnel connection connIndex=0']:\n print(l,file=sys.stderr,flush=True)\ntime.sleep(60)", "utf-8")
    real = subprocess.Popen
    monkeypatch.setattr(tunnel, "fetch", lambda p=None: tunnel.HOME.mkdir(exist_ok=True) or prog)
    monkeypatch.setattr(tunnel.subprocess, "Popen", lambda cmd, **k: real([sys.executable, *cmd], **k))
    api.connector_web(True)
    end = time.time() + 15
    while connector.tunnel.state != "on" and time.time() < end:
        time.sleep(.1)
    s, p = connector.status()["web"], connector.tunnel.proc
    assert s["url"] == "https://a-b-c-d.trycloudflare.com/mcp" and 800 < s["window"] <= 900
    assert web.get(f"http://127.0.0.1:{connector.port}/.well-known/oauth-protected-resource", headers={"Host": "a-b-c-d.trycloudflare.com"}).json()["resource"] == s["url"]
    api.connector_web(False)
    assert p.wait(5) is not None and connector.status()["web"]["url"] == ""
