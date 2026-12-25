"""What the user asked for is what gets made; the language and the voice stay steady."""
import time

import numpy as np
import pytest
from conftest import SLOW

from aethron import approvals as A
from aethron import brain as B
from aethron import creator, films, making, tasks
from aethron.agents import agents
from aethron.config import settings, store
from aethron.live import Echo
from aethron.llm import llm
from aethron.tongue import Tongue


def until(fn, secs=6):
    end = time.time() + secs * SLOW
    while time.time() < end:
        if fn():
            return True
        time.sleep(.03)
    return False


@pytest.mark.parametrize("text", [
    "mujhe ak reel bana kr do digital marketing course ke bare mein", "ek reel bana do hamari winter sale par", "Make a 30 second reel about our winter sale",
    "yar restaurant ki video bna do", "create a short video for Instagram about healthy food", "generate reel on time management", "reel bana do",
    "gym ke liye aik achi si reel tayyar kro jis main fees 3000 ho", "ایک ریل بنا دو چائے کے بارے میں", "please make me a promotional video for my bakery", "Bano Qabil ke free courses ki vedio bnao"])
def test_a_video_is_understood_as_a_video(text):
    assert making.wish(text), text


@pytest.mark.parametrize("text", [
    "Design a post about our winter sale", "write a script for a reel about tea", "reel ka caption likh do", "how to make a reel", "reel kaise banate hain", "video chalao",
    "give me ideas for a video", "make 5 reels from the lecture", "make a website with a video", "make a post and a reel about the sale", "open the video studio", "play a video about cats",
    "reel ke liye script bana do", "create a content calendar for my videos"])
def test_other_work_is_left_to_the_agents(text):
    assert not making.wish(text), text


def test_length_shape_language_and_files():
    w = making.wish("Make a 45 second youtube video in Urdu about solar panels")
    assert (w["seconds"], w["shape"], w["language"]) == (45, "wide", "Urdu") and "solar panels" in w["topic"]
    assert making.wish("is ki reel bana do\n\nAttached: Files/a.mp4, Files/b.jpg")["files"] == ["Files/a.mp4", "Files/b.jpg"]
    assert not making.wish("is ki reel bana do\n\nAttached: Files/a.pdf")


@pytest.fixture
def film(monkeypatch):
    made = []

    def create(topic="", **k):
        made.append((topic, k))
        return {"title": "T", "file": "Videos/t.mp4", "seconds": 30.0, "done": ["script"], "notes": []}
    monkeypatch.setattr(creator, "create", create)
    monkeypatch.setattr(films, "keys", lambda: ["pexels"])
    monkeypatch.setattr(llm, "order", lambda *a, **k: ["custom"])
    making.waiting["wish"] = None
    yield made
    making.waiting["wish"] = None


def test_reel_makes_it_with_the_users_own_words(film, monkeypatch):
    monkeypatch.setattr(llm, "chat", lambda *a, **k: pytest.fail("no model is needed to choose the tool"))
    B.brain.ask("mujhe reel bana kr do free IT courses ke bare mein, last date 15 January", "text")
    assert until(lambda: film) and "15 January" in film[0][0] and film[0][1]["shape"] == "vertical"
    assert until(lambda: any(t["agent"] == "reel" and t["status"] == "done" for t in tasks.listing()))


def test_without_a_subject_it_asks_and_takes_the_answer(film, monkeypatch):
    monkeypatch.setattr(making, "_from_talk", lambda w: "")
    assert "about" in making.handle("make a reel") or "bare" in making.handle("make a reel")
    assert not film and making.handle("My new bakery in Lahore, 20 percent off")
    assert until(lambda: film) and film[0][0].startswith("My new bakery")


def test_the_subject_can_stand_in_the_conversation(film, monkeypatch):
    monkeypatch.setattr(making, "_from_talk", lambda w: "Winter sale, 40 percent off")
    assert making.handle("iski reel bana do") and until(lambda: film) and "40 percent" in film[0][0]


def test_a_video_given_to_the_wrong_agent_goes_to_reel(monkeypatch):
    who = []
    monkeypatch.setattr(B, "run_agent", lambda a, task, cancel, **k: who.append(a["id"]) or "ok")
    B.brain._delegate({"tasks": [{"agent": "Pixel", "task": "Make a reel about the sale"}, {"agent": "Pixel", "task": "Design a post about the sale"}]}, None)
    assert sorted(who) == ["pixel", "reel"]


def test_the_whole_team_is_there_from_the_start():
    assert {"reel", "pixel", "echo", "hunter", "atlas", "sentinel"} <= {a["id"] for a in agents.items} and settings["crew"]


def test_the_language_changes_only_when_the_user_changes_it():
    settings.update({"greeting_language": "en", "reply_language": "auto"})
    t = Tongue()
    for said in ("acha", "theek hai", "volume 40", "open WhatsApp", "Lahore Karachi"):
        assert t.hear(said) == "en", said
    assert t.hear("mujhe aaj ka mausam batao yar") == "roman"
    for said in ("ok", "open chrome", "yes do it", "Google Chrome", "Good morning"):
        assert t.hear(said) == "roman", said
    assert t.hear("What is the weather going to be like today in Lahore?") == "en"
    assert t.hear("urdu mein baat karo") == "ur" and t.hear("speak in english") == "en"
    settings.update({"reply_language": "roman"})
    assert t.hear("What is the weather like today in Lahore?") == "roman"
    settings.update({"reply_language": "auto"})


def test_its_own_echo_is_not_someone_speaking():
    e, rng = Echo(), np.random.default_rng(1)
    e.start()
    for _ in range(200):
        e.feed(.03 * rng.uniform(.6, 1.1), .1, .003, .032)
    assert not e.someone()
    for _ in range(12):
        e.feed(.12, .1, .003, .032)
    assert e.someone()


def test_everyday_work_goes_on_and_the_user_is_told(monkeypatch):
    settings.update({"access": "cautious", "auto_approve": True, "auto_after": 0.2})
    monkeypatch.setattr(llm, "complete", lambda *a, **k: pytest.fail("everyday work needs no second opinion"))
    try:
        assert A.request("Write a file", "Notes/a.txt", "Forge", group="files", risk=1)
        assert until(lambda: any("Sentinel" in r["text"] for r in store.all("SELECT text FROM chat ORDER BY id DESC LIMIT 6")))
    finally:
        A.clear()
        settings.update({"access": "balanced", "auto_after": 5})


def test_a_key_is_checked_for_what_agents_need(monkeypatch):
    monkeypatch.setattr(llm, "model_for", lambda pid: "small")
    llm.models_cache["groq"] = [{"id": "small", "free": True}, {"id": "able", "free": True}]
    monkeypatch.setattr(llm, "_request", lambda pid, m, *a, **k: {"tool_calls": [1]} if m == "able" else {"content": "ready"})
    try:
        assert llm.can_work("groq") == (True, "able") and settings["models"]["groq"] == "able"
    finally:
        llm.models_cache.pop("groq")
        settings.update({"models": {}})


def test_nothing_is_called_limited():
    from aethron.boot import boot, greeting
    boot.results = {i: {"status": "warn", "detail": ""} for i in ("core", "net", "ai", "agents", "memory", "voice", "cloud", "sync")}
    assert "limit" not in (boot.summary() + greeting(boot.results)).lower()
