"""The live conversation, against a stand-in for the service. Sound goes in block by block, as from a microphone."""
import threading
import time

import fake_live
import numpy as np
import pytest
from conftest import SLOW

from aethron import live as L
from aethron.bus import subscribe
from aethron.config import settings, store, vault
from aethron.voice import voice

HOST = fake_live.serve()
events = []
subscribe(lambda e: events.append(e))


class Pump:
    """Plays the part of a sound card: takes 40 ms of the voice every 40 ms."""

    def __init__(self, sp):
        self.sp, self.run = sp, True
        threading.Thread(target=self.go, daemon=True).start()

    def go(self):
        out = bytearray(1920)
        while self.run:
            self.sp._pull(out, 960, None, None)
            time.sleep(0.04)


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(L, "HOST", HOST)
    monkeypatch.setattr(L.Speaker, "open", lambda self: True)
    vault.set("gemini", "K1")
    fake_live.log.clear()
    fake_live.plan.update(models=["gemini-4-live", "gemini-3.8-live"], quota_keys=set(), quota_models=set(), refuse_behavior=False, dead=False, say=None, secs=1.0)
    old, voice.live = voice.live, L.Live(voice)
    voice.mic_ok, voice.mode, voice.peek, voice.noise = True, "sleep", None, 0.001
    settings.update({"voice_mode": "auto", "talk_pause": 12, "sfx": False, "wake_word": False, "mic_muted": False, "voice_muted": False, "speak": "always", "barge_in": True, "talk_over": False})
    pump = Pump(voice.live.speaker)
    events.clear()
    yield voice.live
    pump.run = False
    voice.live.active = False
    voice.live = old
    vault.set("gemini", "")
    vault.set("gemini#1", "")
    settings.update({"sfx": True, "wake_word": True})


def say(secs, level=0.2, real=True):
    rng = np.random.default_rng(0)
    start = time.time()
    for i in range(int(secs / 0.032)):
        voice.feed((rng.normal(0, level if level else 0.0006, 512) * 32767).clip(-32768, 32767).astype(np.int16))
        if real:                                  # by the clock, like a microphone; a Mac sleeps longer than it is told
            time.sleep(max(0.001, start + (i + 1) * 0.031 - time.time()))


def until(fn, secs=8):
    end = time.time() + secs * SLOW
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.03)
    return False


def talk():
    say(0.7)
    say(1.0, 0)


def test_a_question_gets_a_spoken_answer(live):
    assert voice.listen()
    talk()
    assert until(lambda: live.said or live.last_said)
    assert until(lambda: live.last_said == "Hello, I heard you.")
    rows = [r["text"] for r in store.all("SELECT text FROM chat ORDER BY id DESC LIMIT 2")]
    assert rows == ["Hello, I heard you.", "how are you"]
    assert live.model == "gemini-4-live" and 0 < live.latency < 2 * SLOW
    assert any(e["type"] == "level" and e["source"] == "voice" and e["level"] > 0 for e in events)
    assert until(lambda: not live.speaking)
    talk()                                              # and the conversation simply goes on
    assert until(lambda: sum(e["type"] == "stream_start" for e in events) == 2)


def test_conversation_ends_after_a_pause(live):
    settings.update({"talk_pause": 2})
    voice.listen()
    talk()
    assert until(lambda: live.last_said and not live.speaking)
    say(3.2, 0)
    assert not live.active


def test_commands_run_through_the_live_voice(live):
    fake_live.plan["say"] = {"heard": "galaxy look", "name": "quick_command", "args": {"command": "galaxy look"}}
    voice.listen()
    talk()
    assert until(lambda: "Galaxy" in live.last_said)
    assert settings["look"] == "galaxy"
    settings.update({"look": "gyro", "theme": "arc"})


def test_agents_work_while_the_talk_goes_on(live, monkeypatch):
    from aethron.brain import brain
    monkeypatch.setattr(brain, "_delegate", lambda a, c: (time.sleep(1.5), "[Atlas]\nLahore is sunny")[1])
    fake_live.plan["say"] = {"heard": "ask atlas", "name": "delegate", "args": {"tasks": [{"agent": "Atlas", "task": "weather"}]}}
    voice.listen()
    t = time.time()
    talk()
    assert until(lambda: "Atlas started" in live.last_said)
    assert until(lambda: any("have finished" in str(j) for _, k, j in fake_live.log if k == "realtimeInput"), 12)
    assert time.time() - t > 1.5


def test_talking_over_the_answer_stops_it(live):
    settings.update({"talk_over": True})
    fake_live.plan["secs"] = 8
    voice.listen()
    talk()
    assert until(lambda: live.speaking)
    for _ in range(45):                                 # the echo of its own voice does not count
        say(0.032, 0.02)
    assert live.speaking
    say(0.8, 0.3)
    assert not live.speaking


def test_noise_and_echo_never_break_off_an_answer(live):
    fake_live.plan["secs"] = 4
    voice.listen()
    talk()
    assert until(lambda: live.speaking)
    sent = len(live.queue)
    for _ in range(3):
        say(0.4, 0.3)                                   # a loud room, no wake word
        say(0.2, 0.02)
    assert live.speaking and len(live.queue) == sent
    live.speaker.clear()                                # the next piece of the answer is late: the microphone stays shut
    live.speaker.busy_until, live.turn, live.last_chunk = 0, True, time.time()
    live.feed((np.random.default_rng(2).normal(0, 6000, 512)).astype(np.int16), 0.2, 0.003)
    assert not live.queue


def test_muting_the_voice_keeps_the_text(live):
    settings.update({"voice_muted": True})
    voice.listen()
    talk()
    assert until(lambda: live.last_said)
    assert not live.speaking
    settings.update({"voice_muted": False})


def test_second_key_and_other_model_take_over(live):
    vault.set("gemini#1", "K2")
    fake_live.plan["quota_keys"] = {"K1"}
    voice.listen()
    talk()
    assert until(lambda: live.last_said)
    assert [k for a, k, _ in fake_live.log if a == "setup"][-1] == "K2"


def test_model_with_no_allowance_left_is_skipped(live):
    fake_live.plan["quota_models"] = {"gemini-4-live"}
    voice.listen()
    talk()
    assert until(lambda: live.last_said)
    assert live.model == "gemini-3.8-live"


def test_new_key_that_must_travel_in_the_header(live):
    fake_live.plan["header_only"] = True
    voice.listen()
    talk()
    assert until(lambda: live.last_said)
    fake_live.plan["header_only"] = False


def test_older_service_without_blocking_calls(live):
    fake_live.plan["refuse_behavior"] = True
    voice.listen()
    talk()
    assert until(lambda: live.last_said)


def test_step_by_step_takes_over_when_live_is_impossible(live, monkeypatch):
    fake_live.plan["quota_keys"] = {"K1"}
    got = []
    monkeypatch.setattr(voice, "transcribe", lambda pcm: (got.append(len(pcm)), ("", "x"))[1])
    voice.listen()
    talk()
    assert until(lambda: got)
    assert not live.usable() and "limit" in live.error


def test_line_that_drops_comes_back(live):
    voice.listen()
    talk()
    assert until(lambda: live.last_said and not live.speaking)
    import asyncio
    asyncio.run_coroutine_threadsafe(live.ws.close(), live.loop).result(5)
    assert until(lambda: sum(a == "setup" for a, _, _ in fake_live.log) == 2)
    assert fake_live.log[-1][2].get("sessionResumption") == {"handle": "h1"} or any(a == "setup" and s.get("sessionResumption") == {"handle": "h1"} for a, _, s in fake_live.log)
    live.last_said = ""
    talk()
    assert until(lambda: live.last_said)


def test_free_mode_sends_no_silence(live):
    settings.update({"voice_mode": "free"})
    voice.listen()
    until(lambda: live.state == "ready")
    say(1.0, 0)
    n = sum("audio" in j.get("realtimeInput", {}) for a, _, j in fake_live.log if a == "in")
    assert n == 0
    talk()
    assert until(lambda: live.last_said)
    settings.update({"voice_mode": "auto"})


def test_saying_stop_ends_the_agents(live):
    """The words are obeyed here, whatever the model does with them."""
    from aethron import tasks
    from aethron.missions import missions
    fake_live.plan["say"] = {"heard": "ruk jao", "name": "quick_command", "args": {"command": "what time is it"}}
    try:
        m = missions.start("Compare laptops")
        assert until(lambda: tasks.running())
        voice.listen()
        talk()
        assert until(lambda: m["id"] not in missions.live and not tasks.running(), 6)
        assert until(lambda: not live.active, 3)
    finally:
        fake_live.plan["say"] = None
    voice.listen()                                   # and the next conversation works at once
    talk()
    assert until(lambda: live.last_said)


def test_the_shared_screen_is_seen_and_ends_with_stop(live, monkeypatch):
    from PIL import Image

    from aethron import commands, system
    from aethron.share import hint, share
    from aethron.stopper import stopper
    shade = [40]
    monkeypatch.setattr(system, "screenshot", lambda w=0, screen="": Image.new("RGB", (320, 180), (shade[0],) * 3))
    seen = lambda: sum(1 for x in fake_live.log if x[0] == "video")
    assert not hint()
    live.begin()
    assert until(lambda: live.ws)
    assert commands.run("share my screen", "en") and share.ai and hint()
    assert until(lambda: seen() == 1)
    time.sleep(1.5)
    assert seen() == 1                                       # nothing changed, nothing is sent
    shade[0] = 200
    assert until(lambda: seen() == 2, 3)
    stopper.everything()
    assert not share.ai and not hint()
    shade[0] = 90
    time.sleep(1.3)
    assert seen() == 2


def test_the_phone_sees_the_screen_only_while_it_is_shared(monkeypatch):
    import urllib.error
    import urllib.request

    from PIL import Image

    from aethron import api, system
    from aethron.phone import phone
    from aethron.server import Server
    from aethron.share import share
    monkeypatch.setattr(system, "screenshot", lambda w=0, screen="": Image.new("RGB", (320, 180), "red"))
    s = Server()
    s.start()
    phone.remote.loop = s.loop
    with pytest.raises(ValueError, match="phone page"):
        api.share_start(ai=False, phone=True)
    phone.remote.switch(True) if hasattr(phone.remote, "switch") else phone.remote.turn(True)
    try:
        def get(cookie):
            try:
                return urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{phone.remote.port}/m/screen", headers={"Cookie": "aethron_phone=" + cookie}), timeout=5).read()[:2]
            except urllib.error.HTTPError as e:
                return e.code
        key = phone.remote._key()
        assert get(key) == 403
        api.share_start(ai=False, phone=True)
        assert get(key) == b"\xff\xd8" and get("wrong") == 403
        api.share_stop()
        assert get(key) == 403
    finally:
        share.stop()
        phone.remote.switch(False) if hasattr(phone.remote, "switch") else phone.remote.turn(False)
