"""Stop means stop: everything, at once, whoever started it, and nothing goes on behind the user's back."""
import threading
import time
from http.server import ThreadingHTTPServer

import pytest
from conftest import SLOW
from test_work import Hang

from aethron import approvals, brain as B, bus, tasks, tools
from aethron import api
from aethron.agents import agents
from aethron.call import call
from aethron.commands import stop_kind
from aethron.config import settings, store, vault
from aethron.llm import PROVIDERS, llm
from aethron.missions import missions
from aethron.stopper import Cancelled, check, stopper


def until(ok, secs=6):
    end = time.time() + secs * SLOW
    while time.time() < end:
        if ok():
            return True
        time.sleep(0.02)
    return False


def idle():
    return not tasks.running() and not missions.live and not B.brain.busy


@pytest.fixture(autouse=True)
def clean():
    until(idle, 12)
    yield
    stopper.everything()
    until(idle, 12)


@pytest.fixture
def slow_tool():
    """A tool that hangs like a dead website, and one that shows whether work went on."""
    after = []
    tools.TOOLS["hang"] = {**tools.TOOLS["system_status"], "fn": lambda cancel=None, who="", **_: (time.sleep(8), after.append(1), "done")[2], "title": "hang"}
    yield after
    del tools.TOOLS["hang"]


@pytest.mark.parametrize("text", ["stop", "Stop.", "Hey Aethron, stop!", "ok stop", "please stop", "stop everything", "stop all the agents", "ruk jao", "yar ruk jao", "bas ruko", "stop kro",
                                  "kaam rok do", "sab band karo", "agents ko rok do", "cancel", "رک جاؤ", "سب روک دو"])
def test_ways_to_say_stop(text):
    assert stop_kind(text) == "all"


@pytest.mark.parametrize("text", ["stop the music", "stop listening", "cancel the shutdown", "how do I stop smoking", "chrome band karo", "bus stop", "stop my alarm at 5", "write about a full stop", "ok", "no", ""])
def test_ordinary_sentences_are_not_stop(text):
    assert not stop_kind(text)


def test_a_mission_ends_at_once():
    m = missions.start("Compare laptops")
    assert until(lambda: tasks.running())
    t = time.time()
    n = api.stop()
    assert n >= 1 and until(idle, 2) and time.time() - t < 1.0 * SLOW
    kept = store.doc(m["id"])
    assert kept["status"] == "stopped" and not kept["report"]
    said = len(store.all("SELECT id FROM chat"))
    time.sleep(3)                       # the slow answers would have arrived by now
    assert store.doc(m["id"])["status"] == "stopped" and len(store.all("SELECT id FROM chat")) == said


def test_typed_stop_does_not_wait_in_line():
    (tools.WORKSPACE / "notes/a.txt").unlink(missing_ok=True)
    B.brain.ask("ask team to say something")
    B.brain.ask("write note")
    assert until(lambda: tasks.running())
    t = time.time()
    B.brain.ask("stop")
    assert until(idle, 2) and time.time() - t < 1.0 * SLOW
    time.sleep(0.5)
    assert B.brain.q.empty() and not (tools.WORKSPACE / "notes/a.txt").exists()     # what was waiting is dropped too


def test_a_service_that_hangs_is_left(monkeypatch):
    s = ThreadingHTTPServer(("127.0.0.1", 0), Hang)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setitem(PROVIDERS["openrouter"], "base", f"http://127.0.0.1:{s.server_port}")
    vault.set("openrouter", "k")
    monkeypatch.setattr(llm, "order", lambda: ["openrouter"])
    llm.speed.clear()
    try:
        B.brain.ask("hello there my friend")
        assert until(lambda: B.brain.busy)
        time.sleep(0.4)
        t = time.time()
        api.stop()
        assert until(idle, 2) and time.time() - t < 0.5 * SLOW
    finally:
        vault.set("openrouter", "")
        llm.speed.clear()


def test_a_tool_that_hangs_is_left(slow_tool):
    token, out = stopper.token(), []

    def work():
        try:
            out.append(tools.execute("hang", {}, "Atlas", ["system"], token))
        except Cancelled:
            out.append("cancelled")
    threading.Thread(target=work).start()
    time.sleep(0.3)
    t = time.time()
    stopper.everything()
    assert until(lambda: out, 1) and out == ["cancelled"] and time.time() - t < 0.3 * SLOW


def test_a_running_program_is_ended():
    f = tools.WORKSPACE / "alive.txt"
    f.unlink(missing_ok=True)
    out = []
    threading.Thread(target=lambda: out.append(api.run_code("import time\nfor i in range(100):\n    open('alive.txt','a').write('x'); time.sleep(.05)"))).start()
    assert until(f.exists)
    api.stop()
    assert until(lambda: out, 3) and "[Stopped]" in out[0]["output"]
    size = f.stat().st_size
    time.sleep(0.4)
    assert f.stat().st_size == size


def test_open_questions_end_and_do_nothing():
    B.brain.ask("please run cmd now for me")
    assert until(lambda: approvals.pending)
    api.stop()
    assert until(lambda: not approvals.pending and idle(), 2)
    assert not approvals.grants


def test_a_team_call_falls_silent():
    call.start([a["id"] for a in agents.active()][:3], "How do we launch?")
    assert until(lambda: call.data["thinking"] or call.data["speaking"])
    api.stop()
    assert until(lambda: not call.data["thinking"] and not call.data["speaking"], 2) and call.data["paused"]
    n = len(call.data["lines"])
    time.sleep(1.5)
    assert len(call.data["lines"]) == n
    call.data["active"] = False


def test_quiet_leaves_the_mission_alone():
    m = missions.start("Compare laptops")
    assert until(lambda: tasks.running())
    B.brain.ask("bas")
    time.sleep(0.4)
    assert m["id"] in missions.live and not missions.live[m["id"]].is_set()


def test_nothing_is_clicked_after_stop(monkeypatch):
    from aethron.hands import hands
    from aethron.stopper import scope
    did = []
    monkeypatch.setattr(hands, "_tell", lambda **k: did.append(k) if k.get("click") else None)
    monkeypatch.setattr(hands, "step_aside", lambda: None)
    token = stopper.token()
    token.set()
    with scope(token), pytest.raises(Cancelled):
        hands.begin("Sentinel", "Clicking")
    assert not did


def test_work_after_stop_runs_normally():
    api.stop()
    got = []
    B.brain.ask("how is the weekly report", reply=got.append)
    assert until(lambda: got, 10) and "weekly report" in got[0]


def test_stop_on_the_phone_and_the_answer(monkeypatch):
    from aethron.phone import phone
    missions.start("Compare laptops")
    assert until(lambda: tasks.running())
    got = []
    phone.command("/stop", got.append, None)
    assert got == ["Stopped."] and until(idle, 2)


def test_threads_do_not_pile_up():
    before = threading.active_count()
    for _ in range(15):
        missions.start("Compare laptops")
    time.sleep(0.5)
    api.stop()
    assert until(idle, 3)
    assert until(lambda: threading.active_count() <= before + 4, 12), threading.active_count()


def test_token_reaches_nested_work():
    token = stopper.token()
    from aethron.stopper import scope, until as run
    seen = []

    def inner():
        seen.append(1)
        time.sleep(0.3)
        check()
        seen.append(2)
    with scope(token):
        threading.Timer(0.1, token.set).start()
        with pytest.raises(Cancelled):
            run(inner, token)
    time.sleep(0.5)
    assert seen == [1] and bus and settings
