"""Several agents and several requests at the same time."""
import time

import pytest

from aethron import approvals, brain as B, missions as M, tasks
from aethron.agents import agents
from aethron.config import store
from aethron.stopper import acting


def until(ok, secs=12):
    end = time.time() + secs
    while time.time() < end:
        if ok():
            return True
        time.sleep(0.02)
    return False


def test_assigned_work_runs_side_by_side():
    ids = [a["id"] for a in agents.active()][:3]
    m = M.missions.assign([{"agent": i, "task": f"write part {n}"} for n, i in enumerate(ids)] + [{"agent": ids[0], "task": "  "}])
    assert m["title"].startswith("3 tasks") and until(lambda: len(tasks.running()) == 3, 4)
    assert {t["agent"] for t in tasks.running()} == set(ids)
    assert until(lambda: store.doc(m["id"])["status"] in ("done", "partial"), 20)
    done = store.doc(m["id"])
    assert all(agents.get(i)["name"] in done["report"] for i in ids)


def test_assign_is_checked():
    with pytest.raises(ValueError):
        M.missions.assign([])
    with pytest.raises(ValueError, match="active agent"):
        M.missions.assign([{"agent": "nobody", "task": "x"}])


def test_a_second_request_does_not_wait():
    until(lambda: not B.brain.busy)
    first, second = [], []
    B.brain.ask("ask team to say something", reply=first.append)
    time.sleep(0.3)
    B.brain.ask("how is the weekly report", reply=second.append)
    assert until(lambda: second, 6) and "weekly report" in second[0] and not first
    assert until(lambda: first, 20) and until(lambda: not B.brain.busy)


def test_every_agent_has_its_own_page():
    from aethron.browser import Browser
    b = Browser()
    with acting("Echo"):
        b.page, b.labels = "echo page", {1: "Post"}
    with acting("Bolt"):
        assert b.page is None and b.labels == {}
        b.page = "bolt page"
    with acting("Echo"):
        assert b.page == "echo page" and b.click_risk(1) == 2 and not approvals.pending
        b.where = "https://web.whatsapp.com/"
        assert b.click_risk(1) == 3
