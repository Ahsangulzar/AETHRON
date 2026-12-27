"""Version 2.0: agents work towards a written goal, work can be sent back, and the toolbox.
Nothing here touches files outside a temporary folder and the test workspace."""
import json
import time
import wave

import numpy as np
import pytest

from aethron import api, brain as B, commands, guard as G, links, minutes as M, modes as D, own_tools, timers as T, tools, training as R, upkeep, watch as W
from aethron.agents import agents
from aethron.config import WORKSPACE, settings, store, vault
from aethron.llm import LLM, llm


# ---- the result the user wants ----
def test_the_goal_is_written_down_and_checked(monkeypatch):
    checks = []

    def complete(prompt, system="", **kw):
        if "hold in their hands" in system:
            return '{"result": "An Excel sheet", "must": ["20 gyms", "In Gulberg"]}'
        assert "1. 20 gyms" in prompt and "[find_leads] Saved 14 rows" in prompt
        checks.append(1)
        return json.dumps({"done": len(checks) > 1, "missing": "six more gyms"})
    monkeypatch.setattr(llm, "complete", complete)
    turns = []

    def loop(messages, *a, on_step=None, on_result=None, **k):
        turns.append([m["content"] for m in messages])
        on_step("find_leads", {"request": "gyms"})
        on_result("find_leads", "Saved 14 rows")
        return "Here is the sheet with the gyms, all finished and complete."
    monkeypatch.setattr(B, "run_loop", loop)
    monkeypatch.setattr(B, "learn", lambda *a: None)
    from aethron.stopper import stopper
    out = B.run_agent(agents.get("atlas"), "Find 20 gyms in Gulberg", stopper.token())
    assert out.startswith("Here is") and len(turns) == 2                    # the confident answer was sent back once
    assert "- 20 gyms" in turns[0][1] and "six more gyms" in turns[1][-1]
    r = store.docs("report")[0]
    assert r["must"] == ["20 gyms", "In Gulberg"] and r["steps"][0]["out"] == "Saved 14 rows" and r["task"] == "Find 20 gyms in Gulberg"


def test_work_goes_on_when_no_goal_can_be_written(monkeypatch):
    monkeypatch.setattr(llm, "complete", lambda *a, **k: "no json")
    assert B.brief("x") == {}


def test_agents_get_the_best_model(monkeypatch):
    m = LLM()
    monkeypatch.setitem(settings.data, "models", {})
    m.models_cache["gemini"] = [{"id": x, "free": f} for x, f in (("gemini-3.1-flash-lite", True), ("gemini-3.5-flash", True), ("gemini-3-flash", True), ("gemini-9-pro", False))]
    assert m.strong_for("gemini") == "gemini-3.5-flash"
    monkeypatch.setattr(m, "order", lambda: ["gemini"])
    monkeypatch.setattr(m, "slots", lambda p: [0])
    assert m.candidates(strong=True)[0][1] == "gemini-3.5-flash" and m.candidates()[0][1] != "gemini-3.5-flash"
    monkeypatch.setitem(settings.data, "models", {"gemini": "mine"})
    assert m.strong_for("gemini") == "mine"


@pytest.mark.parametrize("cooling,first", [(0, "gemini-3.5-flash"), (600, "gemini-3.1-flash-lite")])
def test_a_resting_best_model_does_not_hold_up_the_work(monkeypatch, cooling, first):
    m, asked = LLM(), []
    monkeypatch.setitem(settings.data, "models", {})
    monkeypatch.setattr(m, "order", lambda: ["gemini"])
    monkeypatch.setattr(m, "candidates", lambda *a: [("gemini", "gemini-3.5-flash", 0), ("gemini", "gemini-3.1-flash-lite", 0)])
    monkeypatch.setattr(m, "strong_for", lambda p: "gemini-3.5-flash")
    monkeypatch.setattr(m, "wait_for", lambda c, n: 0 if "lite" in c[1] else cooling)
    monkeypatch.setattr(m, "_request", lambda pid, model, *a, **k: asked.append(model) or {"role": "assistant", "content": "ok"})
    m.chat([{"role": "user", "content": "x"}], strong=True, spread=True)
    assert asked == [first]


def test_send_work_back(monkeypatch):
    store.save_doc("report", "t_r", {"id": "t_r", "agent": "quill", "title": "Captions", "task": "Write five captions about coffee", "status": "done", "steps": [], "report": "One caption", "started": 1, "ended": 2})
    got = []
    monkeypatch.setattr(api.missions, "start", lambda goal, kind="", agent="": got.append((goal, kind, agent)) or {})
    with pytest.raises(ValueError):
        api.redo("t_r", " ")
    api.redo("t_r", "I asked for five, in Urdu")
    goal, kind, who = got[0]
    assert "Write five captions" in goal and "I asked for five, in Urdu" in goal and "One caption" in goal and (kind, who) == ("task", "quill")
    assert any("five, in Urdu" in x["text"] for x in R.training.snapshot()["lessons"])
    for x in R.training.snapshot()["lessons"]:
        R.training.forget(x["id"])
    secret = "gsk_" + "z" * 30
    vault.set("groq", secret)
    store.save_doc("report", "t_r", {**store.doc("t_r"), "error": "bad key " + secret, "must": ["five"], "models": ["Groq x"]})
    text = api.work_details("t_r")
    vault.set("groq", "")
    assert "zzzz" not in text and "- five" in text and "Groq x" in text
    store.del_doc("t_r")


# ---- modes and timers ----
def test_modes(monkeypatch):
    did = []
    for f in ("open_app", "open_url", "volume", "brightness"):
        monkeypatch.setattr(D.system, f, lambda *a, f=f: did.append((f, *a)))

    def no_plan(name):
        raise ValueError("no")
    monkeypatch.setattr(D, "power_plan", no_plan)
    for said in ("coding mode", "coding mode lagao", "start coding mode"):
        did.clear()
        out = commands.run(said)
        assert ("open_app", "visual studio code") in did and "Not available here: performance power" in out, said
    assert commands.run("mode band karo") == "Coding mode is off. The programs stay open."
    assert commands.run("dragon mode") is None and "alaxy" in commands.run("galaxy mode")
    m = D.modes.save({"name": "Client work", "words": "client", "apps": "Word, Excel", "sites": "canva.com", "volume": "", "power": "x"})
    assert m["sites"] == ["https://canva.com"] and m["volume"] is None and m["power"] == ""
    assert D.modes.find("client")["id"] == m["id"]
    D.modes.delete(m["id"])
    D.modes.delete("md_game")
    assert not D.modes.find("gaming") and not D.modes.find("client")
    store.del_doc("md_game")
    with pytest.raises(ValueError):
        D.modes.save({"name": " "})


def test_timers(monkeypatch):
    told = []
    monkeypatch.setattr(B.brain, "announce", lambda t, **k: told.append(t))
    assert T.words(4800) == "1 hour 20 minutes"
    for t in T.timers.all():                    # an earlier test may have left one
        T.timers.cancel(t["id"])
    commands.run("set a timer for 10 minutes")
    assert 590 < T.timers.all()[0]["end"] - time.time() <= 600
    assert commands.run("cancel the timer") and not T.timers.all()
    T.timers.add(1, "tea")
    time.sleep(1.4)
    assert told == ["Time is up: tea."] and not T.timers.all()
    for bad in (0, -5, 1e9):
        with pytest.raises(ValueError):
            T.timers.add(bad)


# ---- clearing up ----
def test_what_may_be_cleared_asks_first(monkeypatch, tmp_path):
    (tmp_path / "new.tmp").write_text("x")
    monkeypatch.setattr(upkeep, "_places", lambda: [("Temporary files", tmp_path)])
    monkeypatch.setattr(upkeep, "_bin", lambda: (0, 0))
    assert upkeep.scan()["rows"] == []                       # a file of today is never offered
    with pytest.raises(ValueError):
        upkeep.clean([])
    risk = tools.TOOLS["clean_computer"]["risk"]
    assert risk({"action": "scan"}) == 0 and risk({"action": "clean", "names": ["a"]}) == 2 and risk({"action": "clean", "names": ["Recycle Bin"]}) == 3


def test_network_check(monkeypatch):
    monkeypatch.setattr(upkeep.system, "MAC", False)      # the firewall of a real Mac would count
    monkeypatch.setattr(upkeep, "ports", lambda: [{"port": 3389, "program": "svchost.exe", "risk": upkeep.RISKY_PORTS[3389]}])
    monkeypatch.setattr(upkeep, "_ping", lambda: 20)
    monkeypatch.setattr(upkeep, "speed", lambda: 40.0)
    r = upkeep.network()
    assert r["score"] == 88 and r["speed"] == 40.0 and "Remote Desktop" in r["notes"][0]["text"]
    for bad in ("localhost", "10.0.0.1", "a b", "http://192.168.1.1"):
        with pytest.raises(ValueError):
            upkeep.certificate(bad)


# ---- keeping watch ----
PAGES = ('<title>Phone X</title><script type="application/ld+json">{"@type":"Product","offers":{"@type":"Offer","price":"74,999.00","priceCurrency":"PKR"}}</script>',
         '<title>Phone X</title><meta property="product:price:amount" content="74999"><meta property="product:price:currency" content="PKR">')


@pytest.mark.parametrize("page", PAGES)
def test_reads_the_price(monkeypatch, page):
    monkeypatch.setattr(W, "_raw", lambda u: page)
    assert W.price_of("https://shop.example/x") == (74999.0, "PKR", "Phone X")


def test_an_invented_price_is_refused(monkeypatch):
    monkeypatch.setattr(W, "_raw", lambda u: "<title>x</title>")
    monkeypatch.setattr(W.web, "fetch", lambda *a: {"text": "A phone. Ask us for the price."})
    monkeypatch.setattr(llm, "complete", lambda *a, **k: '{"price": 500, "currency": "PKR"}')
    with pytest.raises(ValueError, match="No price"):
        W.price_of("https://shop.example/x")


def test_price_alarm_once(monkeypatch):
    now, told = [80000.0], []
    monkeypatch.setattr(W, "price_of", lambda u: (now[0], "PKR", "Phone"))
    monkeypatch.setattr(W.watch, "_tell", told.append)
    w = W.watch.add("shop.example/x", "70,000")
    for p in (75000.0, 69000.0, 68000.0, 72000.0, 66000.0):
        now[0] = p
        W.watch.check(store.doc(w["id"]))
    assert len(told) == 2 and "69,000 PKR" in told[0]
    W.watch.delete(w["id"])
    W.watch.check(w)
    assert not W.watch.all()                            # a deleted watch does not come back


def test_site_and_github(monkeypatch):
    up, told = [True], []
    monkeypatch.setattr(W, "_site", lambda u: (up[0], "x"))
    monkeypatch.setattr(W.watch, "_tell", told.append)
    monkeypatch.setattr(W.time, "sleep", lambda s: None)
    w = W.watch.add("https://my-shop.example")
    up[0] = False
    W.watch.check(w)
    W.watch.check(w)
    up[0] = True
    W.watch.check(w)
    assert ["down" in t for t in told] == [True, False]
    g = [{"stars": 1, "issues": 0, "commit": "a", "message": ""}]
    monkeypatch.setattr(W, "_github", lambda r: dict(g[0]))
    v = W.watch.add("https://github.com/a/b.git")
    assert v["repo"] == "a/b"
    g[0] = {"stars": 3, "issues": 0, "commit": "b", "message": "Fix login"}
    W.watch.check(v)
    assert "Fix login" in told[-1] and "2 new stars" in told[-1]
    for x in W.watch.all():
        W.watch.delete(x["id"])


def test_never_into_the_own_network():
    with pytest.raises(ValueError):
        W.watch.add("http://192.168.0.1")


# ---- meeting, guard ----
def _until(fn):
    for _ in range(100):
        if fn():
            return
        time.sleep(.05)


def test_minutes(monkeypatch):
    r = M.Recorder()
    monkeypatch.setattr(r, "_open", lambda: setattr(r, "rate", 48000))
    from aethron.voice import voice
    monkeypatch.setattr(voice, "transcribe_file", lambda data, name: "Ali sends the report on Monday.")
    monkeypatch.setattr(llm, "complete", lambda p, s="", **k: "## Tasks\n| who | what |\n|---|---|\n| Ali | report |" if "Ali sends" in p else "")
    said = []
    monkeypatch.setattr(B.brain, "add_message", lambda role, text, source="", **m: said.append(text))
    r.start("Budget: talk?")
    assert r.on and "already" in r.start()
    r.feed((np.sin(np.arange(48000 * 2) / 9) * 9000).astype(np.int16))
    r.stop()
    _until(lambda: said or r.error)
    out = WORKSPACE / r.last
    assert "Ali sends the report" in out.read_text("utf-8") and "## Tasks" in said[0] and not set("?:") & set(out.parent.name)
    with wave.open(str(next(out.parent.glob("*.wav")))) as w:
        assert w.getframerate() == 16000 and abs(w.getnframes() - 32000) < 5
    assert "No meeting" in r.stop()


def test_a_silent_recording_is_not_sent(monkeypatch):
    r, sent = M.Recorder(), []
    monkeypatch.setattr(r, "_open", lambda: setattr(r, "rate", 16000))
    from aethron.voice import voice
    monkeypatch.setattr(voice, "transcribe_file", lambda *a: sent.append(1) or "")
    told = []
    monkeypatch.setattr(B.brain, "announce", lambda *a, **k: told.append(a))
    r.start()
    r.feed(np.zeros(16000, np.int16))
    r.stop()
    _until(lambda: told)
    assert "Nothing was said" in r.error and not sent


def test_guard(monkeypatch):
    import threading
    G.guard.stop()
    t, did = [100], []
    monkeypatch.setattr(G, "last_input", lambda: t[0])
    monkeypatch.setattr(G.system, "power", lambda a: did.append(a))
    monkeypatch.setattr(B.brain, "add_message", lambda *a, **k: did.append(a[1]))
    monkeypatch.setattr(G.Guard, "_phone", staticmethod(lambda phone, text, shot: did.append("phone")))
    monkeypatch.setattr(G, "picture", lambda: did.append("picture"))
    g = G.Guard()
    g.on, g.since = True, 5.0
    th = threading.Thread(target=g._run, args=(5.0, 0.1), daemon=True)
    th.start()
    time.sleep(.5)
    g._own({"type": "activity", "tool": "mouse_click"})                # the own agents may work
    t[0] = 101
    time.sleep(1.2)
    assert not did and g.on
    g.quiet = 0
    t[0] = 102
    th.join(3)
    _until(lambda: "phone" in did)
    assert did[0] == "lock" and not g.on and "picture" not in did      # no picture without the switch


def test_guard_ends(monkeypatch):
    monkeypatch.setattr(G, "last_input", lambda: 1)
    G.guard.start()
    monkeypatch.setattr(G, "GRACE", 0)
    assert commands.run("i am back") == "The guard is off." and commands.run("i am back") is None


# ---- smart home, phone, git ----
STATES = [{"entity_id": "light.kitchen", "state": "off", "attributes": {"friendly_name": "Kitchen light"}}, {"entity_id": "lock.front", "state": "locked", "attributes": {"friendly_name": "Main entrance"}},
          {"entity_id": "climate.ac", "state": "cool", "attributes": {"friendly_name": "Bedroom AC"}}, {"entity_id": "sensor.t", "state": "21", "attributes": {"friendly_name": "Temperature", "unit_of_measurement": "C"}}]


def test_smart_home(monkeypatch):
    sent = []
    monkeypatch.setattr(links, "_ha", lambda m, p, **k: STATES if m == "GET" else sent.append((p, k["json"])))
    home = tools.TOOLS["smart_home"]
    assert "Kitchen light: off" in home["fn"]("list")
    home["fn"]("on", "kitchen light")
    links.home_set("bedroom ac", "level", 24)
    assert sent == [("/services/light/turn_on", {"entity_id": "light.kitchen"}), ("/services/climate/set_temperature", {"entity_id": "climate.ac", "temperature": 24.0})]
    assert home["risk"]({"action": "off", "device": "lock.front"}) == 3 and home["risk"]({"action": "on", "device": "Kitchen light"}) == 1
    for name in ("Main entrance", "main ent"):                       # a lock never opens under a harmless name
        with pytest.raises(ValueError, match="door lock"):
            home["fn"]("off", name)
    with pytest.raises(ValueError):
        links.home_connect("file:///etc", "x")


def test_android_words_stay_words(monkeypatch):
    ran = []
    monkeypatch.setattr(links, "_adb", lambda *a, **k: ran.append(a) or "package:com.whatsapp\npackage:com.android.chrome")
    assert "com.whatsapp" in links.android("open", "WhatsApp")
    with pytest.raises(ValueError):
        links.android("open", "https://x.com/'; echo hi; '")
    links.android("list", "DCIM'; echo hi; '../..")
    inner = ran[-1][-1][1:-1]
    assert not set("';") & set(inner) and ".." not in inner


def test_git(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "complete", lambda *a, **k: "Add the greeting")
    for k, v in (("GIT_AUTHOR_NAME", "a"), ("GIT_AUTHOR_EMAIL", "a@b.c"), ("GIT_COMMITTER_NAME", "a"), ("GIT_COMMITTER_EMAIL", "a@b.c")):
        monkeypatch.setenv(k, v)
    with pytest.raises(ValueError):
        links.git("status", tmp_path)
    links.git("start", tmp_path)
    (tmp_path / "a.py").write_text("print('hi')")
    (tmp_path / ".env").write_text("KEY=1")
    with pytest.raises(ValueError, match="passwords or keys"):
        links.git("commit", tmp_path)
    (tmp_path / ".gitignore").write_text(".env")
    assert "Add the greeting (2 files)" in links.git("commit", tmp_path)
    assert "Add the greeting" in links.git("status", tmp_path) and "nothing new" in links.git("commit", tmp_path)
    assert "work/one" in links.git("branch", tmp_path, "work/one")
    with pytest.raises(ValueError):
        links.git("branch", tmp_path, "--force")


# ---- tools the agents write ----
GOOD = "def run(tola):\n    return f'{float(tola) * 11.6638:.2f} grams'\n"


def test_an_agent_makes_a_tool(monkeypatch):
    asked = []
    monkeypatch.setattr(tools.approvals, "request", lambda title, detail, *a, **k: asked.append(detail) or True)
    monkeypatch.setitem(settings.data, "access", "full")
    out = tools.execute("make_tool", {"name": "tola_to_grams", "about": "Converts tola", "code": GOOD, "params": {"tola": "Weight"}, "test": {"tola": "1"}}, "Forge", {"code"})
    assert "11.66 grams" in out and len(asked) == 1 and "11.6638" in asked[0]        # even with full access the user sees it
    assert tools.execute("tola_to_grams", {"tola": "2"}, "Atlas", {"code"}) == "23.33 grams"
    assert "tola_to_grams" in [s["function"]["name"] for s in tools.specs(["code"])]
    t = own_tools.listing()[0]
    api.own_tool(t["id"], "off")
    assert "no tool" in tools.execute("tola_to_grams", {"tola": "2"}, "Atlas", {"code"})
    own_tools.load()
    assert "tola_to_grams" not in tools.TOOLS
    api.own_tool(t["id"], "on")
    api.own_tool(t["id"], "delete")
    assert "tola_to_grams" not in tools.TOOLS and not own_tools.listing()


@pytest.mark.parametrize("name,code,why", [
    ("web_search", GOOD, "built-in"), ("Bad Name", GOOD, "small letters"), ("x_tool", "print(1)", "function called run"),
    ("x_tool", "def run():\n    return 'reads keys.json'", "must not"), ("x_tool", "def run():\n    pass\n" + "#" * 5000, "5000"),
    ("x_tool", "def run():\n    raise ValueError('no')", "test failed")])
def test_bad_tools_are_refused(name, code, why):
    with pytest.raises(ValueError, match=why):
        own_tools.make(name, "x", code)
    assert not own_tools.listing()


def test_a_move_can_be_undone():
    a = WORKSPACE / "u1.txt"
    a.write_text("x")
    tools.TOOLS["move_file"]["fn"]("u1.txt", "u2.txt")
    assert (WORKSPACE / "u2.txt").exists() and not a.exists()
    tools.TOOLS["undo_move"]["fn"]()
    assert a.exists() and not (WORKSPACE / "u2.txt").exists()


def test_the_toolbox_is_complete():
    b = json.loads(json.dumps(api.toolbox()))
    assert len(b["modes"]["list"]) == 7 and not b["home"]
    api.save_settings({"ha_url": "http://evil"})
    assert settings["ha_url"] == ""


@pytest.mark.parametrize("said", ["clean my computer", "computer saaf karo", "check my network", "wifi check karo", "record the meeting", "meeting record karo",
                                  "guard my computer", "computer ki nigrani karo", "speed up my computer", "computer tez karo"])
def test_said_in_both_languages(said, monkeypatch):
    monkeypatch.setattr(upkeep, "scan", lambda: {"total": 5e9, "rows": [], "big": []})
    monkeypatch.setattr(upkeep, "network", lambda *a: {"score": 90, "notes": [], "speed": None})
    monkeypatch.setattr(upkeep, "boost", lambda: "Faster.")
    monkeypatch.setattr(M.minutes, "start", lambda *a: "x")
    monkeypatch.setattr(G.guard, "start", lambda: "x")
    assert commands.run(said, "roman")
