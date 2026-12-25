"""Greeting by the clock, the briefing, and training."""
import datetime as real
import time

import pytest
from conftest import SLOW

from aethron import api, boot, briefing as Br, brain as B, commands
from aethron.agents import agents
from aethron.config import settings, store
from aethron.training import training

PSX = "<div><b>KSE100</b><span>176,042.98</span><i>-1580.90</i> <i>(-0.89%)</i></div><div>KSE100PR 53,667.10 -481.94 (-0.89%)</div>"
RSS = b"""<?xml version="1.0"?><rss><channel><item><title>Lahore gets a new park &amp; library - Dawn</title><link>https://news.example/a</link></item>
<item><title>Old thing - X</title><link>https://news.example/b</link><pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item><item><title>Bad link - X</title><link>javascript:alert(1)</link></item></channel></rss>"""


class R:
    def __init__(self, j=None, text="", content=b""):
        self.j, self.text, self.content = j, text, content

    def json(self):
        return self.j


@pytest.fixture
def net(monkeypatch):
    down = set()

    def get(url, **k):
        for d in down:
            if d in url:
                raise Br.requests.ConnectionError("down")
        if "geocoding" in url:
            return R({"results": [{"name": "Lahore", "country": "Pakistan", "country_code": "PK", "latitude": 31.5, "longitude": 74.3}]})
        if "open-meteo" in url:
            return R({"current": {"temperature_2m": 14.2, "weather_code": 0}, "daily": {"temperature_2m_max": [19.6], "temperature_2m_min": [7.1], "precipitation_probability_max": [None]}})
        if "er-api" in url:
            return R({"rates": {"PKR": 281.27, "EUR": 0.85, "GBP": 0.74, "SAR": 3.75, "AED": 3.67}})
        if "psx" in url:
            return R(text=PSX)
        return R(content=RSS)
    monkeypatch.setattr(Br.requests, "get", get)
    Br._cache.clear()
    store.del_doc("place")
    settings.update({"city": "Lahore"})
    yield down
    settings.update({"city": ""})
    Br._cache.clear()


def test_briefing_for_a_city(net):
    items = Br.gather(5)
    assert [i["id"] for i in items] == ["weather", "money", "market", "news"]
    said = Br.words(items)
    for part in ("Lahore it is 14 degrees and clear", "281.3 rupees", "KSE 100 stands at 176,043, down 0.9 percent", "new park & library"):
        assert part in said, said
    assert "rupay" in Br.words(items, "roman") and "روپے" in Br.words(items, "ur")
    assert [r["title"] for r in items[3]["rows"]] == ["Lahore gets a new park & library"]       # nothing old, no strange links


def test_a_source_that_is_down_is_left_out(net):
    net.add("psx")
    net.add("er-api")
    assert [i["id"] for i in Br.gather(5)] == ["weather", "news"]
    assert "14 degrees" in commands.run("briefing")


def test_a_feed_with_entities_is_refused():
    with pytest.raises(ValueError):
        Br.read_feed(b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>')


def test_wrong_city_is_not_kept(net, monkeypatch):
    monkeypatch.setattr(Br.requests, "get", lambda *a, **k: R({"results": []}))
    with pytest.raises(ValueError, match="No place"):
        api.set_city("Qqqq")
    assert settings["city"] == "Lahore"


@pytest.mark.parametrize("h,en,roman", [(6, "Good morning", "Subah"), (11, "Good morning", "Subah"), (12, "Good afternoon", "Dopahar"), (16, "Good afternoon", "Dopahar"), (17, "Good evening", "Shaam"), (23, "Good evening", "Shaam"), (2, "Good evening", "Shaam")])
def test_greeting_follows_the_clock(monkeypatch, h, en, roman):
    class Now(real.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 24, h, 5)
    monkeypatch.setattr(boot, "datetime", Now)
    assert boot.greeting({}).startswith(en) and f"{h % 12 or 12}:05" in boot.greeting({})
    settings.update({"greeting_language": "roman"})
    assert boot.greeting({}).startswith(roman)
    settings.update({"greeting_language": "en"})


# ---- training ----
def until(ok, secs=8):
    end = time.time() + secs * SLOW
    while time.time() < end and not ok():
        time.sleep(0.02)
    return ok()


def test_rules_reach_everyone_or_one():
    training.add_rule("Always answer with prices in rupees")
    training.add_rule("Add three hashtags", "quill")
    a, q = agents.get("atlas"), agents.get("quill")
    assert "prices in rupees" in B.agent_prompt(a) and "hashtags" not in B.agent_prompt(a) and "hashtags" in B.agent_prompt(q) and "prices in rupees" in B.main_prompt("text")
    for r in training.snapshot()["rules"]:
        training.forget(r["id"])
    assert "prices in rupees" not in B.main_prompt("text") and not [m for m in api.memory_list() if m["tag"].startswith("rule")]


def test_a_skill_runs_on_its_phrase():
    s = training.save_skill({"name": "Morning report", "phrases": ["subah ki report"], "steps": "write note"})
    assert training.match("Subah ki report!")[0]["id"] == s["id"] and training.match("subah ki report for Lahore only")[1] == "for Lahore only"
    assert training.match("what is a report") is None
    B.brain.ask("subah ki report")
    f = B.system.WORKSPACE / "notes/a.txt"
    assert until(f.exists) and until(lambda: not B.brain.busy)
    training.delete_skill(s["id"])
    assert training.match("subah ki report") is None


def test_teaching_by_voice():
    assert "Learned" in commands.run("when I say office mode, open Word and Excel")
    s = training.match("office mode")[0]
    assert "word and excel" in s["steps"].lower()
    training.delete_skill(s["id"])


@pytest.mark.parametrize("bad", ["stop", "ruk jao", "take a screenshot", "abc"])
def test_a_skill_cannot_take_over_a_command(bad):
    with pytest.raises(ValueError):
        training.save_skill({"name": "x", "phrases": [bad], "steps": "y"})


def test_corrections_become_lessons():
    store.save_doc("report", "t_x", {"id": "t_x", "agent": "atlas", "title": "Find cafes", "status": "done", "steps": [{"title": "Search the web"}], "ended": time.time()})
    with pytest.raises(ValueError):
        training.feedback("t_x", False)
    training.feedback("t_x", False, "Only cafes that are open on Sunday")
    assert "open on Sunday" in B.agent_prompt(agents.get("atlas")) and store.doc("t_x")["rated"] == "bad"
    for x in training.snapshot()["lessons"]:
        training.forget(x["id"])
    store.del_doc("t_x")


def test_practice_gives_everyone_something():
    from aethron.stopper import stopper
    m = training.practice([a["id"] for a in agents.active()][:3])
    assert len(m["steps"]) == 3 and all("Practice" in s["task"] for s in m["steps"])
    stopper.everything()
