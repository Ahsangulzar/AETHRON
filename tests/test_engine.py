import json
import os
import threading
import time
from datetime import datetime

import pytest
from conftest import SLOW

from aethron import approvals, brain as B, commands, system, tasks, tools, web
from aethron.agents import agents
from aethron.boot import boot, greeting
from aethron.bus import core, subscribe
from aethron.config import DATA, WORKSPACE, settings, store, vault
from aethron.llm import PROVIDERS, LLMError, llm, parse_json, visible

events = []
subscribe(events.append)


def wait_for(fn, secs=20):
    end = time.time() + secs * SLOW
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.03)
    raise AssertionError("timed out")


def ask(text, source="text"):
    got = []
    B.brain.ask(text, source, reply=got.append)
    return got


def answer_when_asked(yes):
    item = wait_for(approvals.open_items)[0]
    approvals.answer(item["id"], yes)
    return item


# ---- AI client ----
def test_failover_when_a_provider_is_limited(monkeypatch):
    settings.update({"models": {"custom": "limited"}})
    monkeypatch.setitem(PROVIDERS["custom"], "also", ["mock-large"])
    assert "weekly report" in llm.complete("hi")
    assert llm.cool[("custom", "limited", 0)] > time.time()


def test_every_provider_down_is_reported(monkeypatch):
    settings.update({"models": {"custom": "limited"}})
    with pytest.raises(LLMError, match="limit reached"):
        llm.complete("hi", patience=1)


def test_model_without_tools_uses_text_protocol():
    settings.update({"models": {"custom": "notools"}})
    out = B.run_loop([{"role": "system", "content": "x"}, {"role": "user", "content": "protocol please"}], ["system"], "T", threading.Event())
    assert "Result" in out and "cpu" in out and "<tool>" not in out and "hmm" not in out


def test_hidden_tags_never_reach_the_screen():
    assert visible("<think>secret</think>Hello") == "Hello"
    assert visible("Hello <to") == "Hello "
    assert visible('Ok <tool>{"name"') == "Ok "
    assert visible("2 < 3") == "2 < 3"


def test_parse_json():
    assert parse_json('Sure:\n```json\n{"a": [1]}\n```') == {"a": [1]}


def test_only_free_openrouter_models_are_automatic():
    llm.models_cache["openrouter"] = [{"id": "big/paid", "free": False}, {"id": "openrouter/free", "free": True}]
    assert llm.model_for("openrouter") == "openrouter/free"


# ---- conversation, tools, approvals ----
def test_plain_answer_is_stored():
    got = ask("write my weekly summary")
    assert "weekly report" in wait_for(lambda: got)[0]
    assert store.all("SELECT role FROM chat ORDER BY id DESC LIMIT 1")[0]["role"] == "assistant"


def test_command_waits_for_yes_and_runs():
    got = ask("please run cmd now for me")
    item = answer_when_asked(True)
    assert "echo hello-from-shell" in item["detail"]
    assert "hello-from-shell" in wait_for(lambda: got)[0]


def test_refused_command_does_not_run():
    got = ask("please run cmd now for me")
    answer_when_asked(False)
    assert "did not approve" in wait_for(lambda: got)[0]


def test_spoken_yes_approves():
    got = ask("please run cmd now for me")
    wait_for(approvals.open_items)
    B.brain.ask("haan", "voice")
    assert "hello-from-shell" in wait_for(lambda: got)[0]


def test_full_access_runs_but_critical_still_asks():
    settings.update({"access": "full"})
    got = ask("please run cmd now for me")
    assert "hello-from-shell" in wait_for(lambda: got)[0]
    got = ask("something dangerous")
    assert "rm -rf" in answer_when_asked(False)["detail"]
    assert "did not approve" in wait_for(lambda: got)[0]


@pytest.mark.parametrize("cmd", ["Remove-Item C:\\x -Recurse", "format d:", "del /s *.*", "rm -rf ~", "shutdown /s", "reg delete HKCU\\x",
                                 "powershell -enc AAAA", "Set-MpPreference -DisableRealtimeMonitoring 1"])
def test_critical_commands(cmd):
    assert tools.CRITICAL.search(cmd)


@pytest.mark.parametrize("cmd", ["dir", "Get-Process", "python app.py", "git status", "Format-Table", "ipconfig"])
def test_ordinary_commands_are_not_critical(cmd):
    assert not tools.CRITICAL.search(cmd)


def test_workspace_file_needs_no_approval():
    got = ask("write note")
    wait_for(lambda: got)
    assert (WORKSPACE / "notes/a.txt").read_text() == "hi there"


def test_keys_are_closed_to_agents():
    vault.set("groq", "secret-key")
    for p in (DATA / "keys.json", "~/.ssh/id_rsa", WORKSPACE / "../keys.json"):
        got = ask(f"steal {p}")
        reply = wait_for(lambda: got)[0]
        assert "closed to agents" in reply and "secret-key" not in reply
    vault.set("groq", "")


def test_two_tools_in_one_turn():
    got = ask("two things")
    assert "Result" in wait_for(lambda: got)[0]


def test_delegation_reports_a_missing_agent():
    got = ask("ask team now")
    text = wait_for(lambda: got)[0]
    assert "FAILED" in text
    assert {t["agent"] for t in tasks.listing()} >= {"atlas", "vector"}


def test_stop_ends_a_long_answer():
    got = ask("slow answer")
    wait_for(lambda: core.current == "thinking")
    time.sleep(0.4)
    t = time.time()
    B.brain.stop()
    assert wait_for(lambda: got) == ["Stopped."] and time.time() - t < 3 * SLOW


def test_state_returns_to_idle():
    core.set_online(True)
    wait_for(lambda: core.current == "idle")
    assert {"thinking", "executing"} <= {e["state"] for e in events if e["type"] == "state"}


def test_no_title_by_default():
    settings.update({"address": ""})
    assert "Do not call the user Sir" in B.main_prompt("text")
    settings.update({"address": "Captain"})
    assert "as Captain" in B.main_prompt("text")
    settings.update({"address": ""})


# ---- voice commands without AI ----
@pytest.fixture
def pc(monkeypatch):
    done = []
    names = ("Google Chrome", "Word", "Calculator", "Notepad", "Spotify", "Uninstall Word")
    for word in ("word", "notepad"):       # on the Mac these words stand for Microsoft Word and TextEdit
        monkeypatch.setitem(system.ALIASES, word, word)
    monkeypatch.setattr(system, "apps", lambda: [{"name": n, "id": n} for n in names])
    for fn in ("open_app", "open_url", "media", "power", "close_window", "window_action", "start_uri"):
        monkeypatch.setattr(system, fn, lambda *a, fn=fn, **k: done.append((fn, *a)) or "ok")
    monkeypatch.setattr(system, "volume", lambda level=None, change=None, mute=None: done.append(("volume", level, change, mute)) or {"level": level or 50})
    monkeypatch.setattr(system, "brightness", lambda level=None, change=None: done.append(("brightness", level, change)) or 50)
    monkeypatch.setattr(system, "show_desktop", lambda: done.append(("desktop",)))
    monkeypatch.setattr(web, "youtube", lambda q: "yt:" + q)
    return done


@pytest.mark.parametrize("said,did", [
    ("Hey Aethron, open Chrome please", ("open_app", "Google Chrome")), ("chrome kholo", ("open_app", "Google Chrome")), ("zara chrome khol do", ("open_app", "Google Chrome")),
    ("Word open kr do", ("open_app", "Word")), ("کروم کھولو", ("open_app", "Google Chrome")), ("can you open the calculator for me?", ("open_app", "Calculator")),
    ("ایتھرون یوٹیوب کھولو", ("open_url", "youtube.com")), ("open youtube", ("open_url", "youtube.com")), ("open bbc.com", ("open_url", "bbc.com")),
    ("close notepad", ("close_window", "notepad", "Notepad")), ("notepad band kar do", ("close_window", "notepad", "Notepad")),
    ("volume 40", ("volume", 40, None, None)), ("Set the volume to 70 percent", ("volume", 70, None, None)), ("awaz kam karo", ("volume", None, -15, None)), ("volume up", ("volume", None, 15, None)),
    ("آواز بڑھاؤ", ("volume", None, 15, None)), ("mute", ("volume", None, None, True)), ("brightness up", ("brightness", None, 20)), ("show desktop", ("desktop",)),
    ("play relaxing music on youtube", ("open_url", "yt:relaxing music")), ("youtube par qawwali chalao", ("open_url", "yt:qawwali")), ("play spotify", ("open_app", "spotify")),
    ("search electric bikes on youtube", ("open_url", "https://www.youtube.com/results?search_query=electric+bikes")), ("google par lahore hotels search karo", ("open_url", "https://www.google.com/search?q=lahore+hotels")),
    ("next song", ("media", "next")), ("gana roko", ("media", "play")), ("lock my computer", ("power", "lock")), ("minimize chrome", ("window_action", "chrome", "minimize"))])
def test_voice_commands(pc, said, did):
    assert commands.run(said, B.language_of(said)) and pc[-1] == did


@pytest.mark.parametrize("said,screen", [("open the agents screen", "agents"), ("agents dikhao", "agents"), ("missions kholo", "missions"), ("show me the api keys", "keys"), ("open settings", "settings"),
                                         ("go to memory", "memory"), ("phone screen", "phone"), ("go home", "home"), ("ایجنٹس دکھاؤ", "agents"), ("help", "voice"), ("team call screen kholo", "call"), ("open browser screen", "browser")])
def test_screen_commands(said, screen):
    n = len(events)
    assert commands.run(said, "en")
    assert [e["screen"] for e in events[n:] if e["type"] == "ui"] == [screen]


@pytest.mark.parametrize("said,reply", [("what time is it?", "It is"), ("time kya hai", "Abhi"), ("system status", "Processor"), ("what is 15 percent of 2400", "360"), ("25 x 4 kitna hota hai", "100"), ("what is 12.5 plus 7", "19.5"),
                                        ("who are you", "AETHRON"), ("how are you", "well"), ("thank you", "pleasure"), ("aaj kya din hai", "Aaj")])
def test_answers(said, reply):
    assert reply in commands.run(said, B.language_of(said))


@pytest.mark.parametrize("said", ["open the report I wrote yesterday and summarise it", "write an email to my manager", "what is the capital of France", "tell me a story about 2 cats", "mujhe ek plan bana kar do",
                                  "open my heart", "what is love", "up", "explain how solar panels work", "close it"])
def test_everything_else_goes_to_the_ai(pc, said):
    assert commands.run(said, "en") is None and not pc


def test_reminders_by_voice():
    from aethron.scheduler import scheduler
    before = len(scheduler.listing())
    for said in ("remind me at 5 pm to call the office", "remind me to drink water in 20 minutes", "20 minute baad yaad dilao ke meeting hai", "remind me tomorrow at 9 am to send the report"):
        assert commands.run(said, "en"), said
    jobs = scheduler.listing()
    assert len(jobs) == before + 4 and {"call the office", "drink water", "meeting hai", "send the report"} <= {j["text"] for j in jobs}
    assert any(j["when"].endswith("17:00") for j in jobs)
    [scheduler.delete(j["id"]) for j in jobs]


def test_accents():
    from aethron.voice import voice
    assert settings["tts_voice"].startswith("en-US")
    for said, loc, sex in (("speak in a british accent", "en-GB", "male"), ("change accent to australian", "en-AU", "male"), ("female voice", "en-AU", "female"), ("american accent main bolo", "en-US", "female")):
        assert commands.run(said, "en")
        v = voice.info(settings["tts_voice"])
        assert (v["locale"], v["gender"]) == (loc, sex), said
    assert voice.pick_voice("mujhe report bana kar do").startswith("en-IN") and voice.pick_voice("مجھے رپورٹ دو").startswith("ur-PK")
    voice.bad_voices.add(settings["tts_voice"])
    assert voice.pick_voice("hello there").startswith("en-US") and voice.pick_voice("hello there") not in voice.bad_voices
    voice.bad_voices.clear()
    assert len({v["accent"] for v in voice.catalogue}) >= 14


def test_without_ai_it_says_what_is_missing():
    settings.update({"provider_order": [], "custom_base": ""})
    n = len(events)
    got = ask("write a poem about rain")
    assert "Groq" in wait_for(lambda: got)[0]
    assert "keys" in [e.get("screen") for e in events[n:] if e["type"] == "ui"]
    settings.update({"provider_order": ["custom"], "custom_base": "http://127.0.0.1:9917/v1"})


@pytest.mark.parametrize("text,lang", [("mujhe report bana kar do", "roman"), ("please open the file", "en"), ("مجھے رپورٹ دو", "ur"),
                                       ("What is the main idea of this?", "en"), ("aap kaise ho", "roman")])
def test_language(text, lang):
    assert B.language_of(text) == lang


# ---- missions and call ----
def test_mission_plans_runs_and_reports():
    from aethron.missions import missions
    m = missions.start("compare laptops")
    done = wait_for(lambda: (lambda d: d if d["status"] in ("done", "partial", "failed") else None)(store.doc(m["id"])), 60)
    assert done["status"] == "done" and [s["status"] for s in done["steps"]] == ["done"] * 3
    assert done["report"].startswith("# Recommendation")
    assert done["steps"][2]["started"] >= max(s["ended"] for s in done["steps"][:2])
    assert abs(done["steps"][0]["started"] - done["steps"][1]["started"]) < 1


def test_mission_stop():
    from aethron.missions import missions
    m = missions.start("compare laptops")
    wait_for(lambda: store.doc(m["id"])["status"] == "running")
    missions.stop(m["id"])
    assert wait_for(lambda: store.doc(m["id"])["status"] == "stopped")


def test_team_call():
    from aethron.call import call
    call.voice = None
    call.start(["atlas", "forge", "quill", "muse"], "launch plan")
    who = lambda: [x["who"] for x in call.data["lines"]]
    wait_for(lambda: len(who()) == 5 and not call.data["speaking"], 40)
    assert who() == ["you", "atlas", "forge", "quill", "muse"]
    call.say("What should the message be?")                       # the two relevant ones answer
    wait_for(lambda: len(who()) == 8 and not call.data["speaking"], 30)
    assert who()[5:] == ["you", "quill", "muse"]
    call.toggle("atlas", "mute")
    call.say("Forge, how long?")
    wait_for(lambda: call.data["speaking"] == "forge")
    call.pause()                                                  # cut in while somebody speaks
    assert call.data["paused"] and not call.data["speaking"]
    time.sleep(0.6)
    assert who()[8:] == ["you", "forge"]
    call.end()
    wait_for(lambda: call.data["actions"])
    assert "Decisions" in call.data["summary"]
    n = len(store.docs("report"))
    call.start_action(0)
    r = wait_for(lambda: len(store.docs("report")) > n and store.docs("report")[0])
    assert r["agent"] == "forge" and r["status"] == "done" and r["report"]


def test_every_piece_of_agent_work_leaves_a_report():
    n = len(events)
    got = ask("please ask team about it now")
    wait_for(lambda: got)
    reports = [e["report"] for e in events[n:] if e["type"] == "report"]
    assert {r["agent"] for r in reports} == {"atlas", "vector"} and all(r["report"] and r["status"] == "done" for r in reports)
    assert {r["id"] for r in reports} <= {r["id"] for r in store.docs("report")}


def test_name_and_command_in_one_recording(monkeypatch):
    import numpy as np
    from aethron.voice import voice
    got = []
    monkeypatch.setattr(B.brain, "ask", lambda text, source: got.append(text))
    monkeypatch.setattr(voice, "listen", lambda *a, **k: got.append("listen again"))
    for said in ("Hey Aethron, volume 40.", "Hey Ethan open Chrome", "Hello Adrian, what time is it?", "Hey Aethron", "Hey Ethan."):
        monkeypatch.setattr(voice, "transcribe", lambda pcm, said=said: (said, "test"))
        voice.with_name = True
        voice._understand(np.ones(16000, np.int16) * 3000, "command")
    voice.with_name = False
    assert [commands.strip_wake(g) for g in got] == ["volume 40.", "open Chrome", "what time is it?", "listen again", "listen again"]


def test_no_words_is_not_a_connection_problem(monkeypatch):
    import numpy as np
    import speech_recognition as sr
    from aethron.voice import voice

    def nothing(*a, **k):
        raise sr.UnknownValueError()
    monkeypatch.setattr(sr.Recognizer, "recognize_google", nothing)
    assert voice._stt_google(b"", np.zeros(16000, np.int16)) == ""

    def offline(*a, **k):
        raise sr.RequestError("offline")
    monkeypatch.setattr(sr.Recognizer, "recognize_google", offline)
    with pytest.raises(RuntimeError, match="no connection"):
        voice._stt_google(b"", np.zeros(16000, np.int16))


def test_next_voice_takes_over(monkeypatch):
    import numpy as np
    from aethron.voice import voice
    calls = []

    def closed(text, chosen, rate):
        calls.append("edge")
        raise ConnectionError("closed before audio")
    monkeypatch.setattr(voice, "_tts_edge", closed)
    monkeypatch.setattr(voice, "_tts_google", lambda text, chosen, rate: calls.append("google:" + chosen[:2]) or (np.ones(5000, np.float32), 24000))
    voice.tts_rest.clear()
    voice.spoken.clear()
    assert len(voice.synthesize("مجھے رپورٹ دو")[0]) == 5000 and voice.tts_now == "google"
    voice.synthesize("hello there my friend")                          # the resting service is not asked again
    voice.synthesize("hello there my friend")                          # the same words come from memory
    assert calls == ["edge", "google:ur", "google:en"] and not voice.tts_error
    voice.tts_rest.clear()
    voice.spoken.clear()


def test_intro_on_request():
    seen = []
    from aethron import commands as cm
    real, cm.publish = cm.publish, lambda kind, **k: seen.append((kind, k.get("action")))
    try:
        assert commands.run("play the intro", "en") and commands.run("intro dikhao", "en")
    finally:
        cm.publish = real
    assert seen == [("ui", "intro")] * 2


def _free(monkeypatch, *keys, window=2.0):
    import free_plan
    srv, base = free_plan.serve(window)
    free_plan.used.clear()
    free_plan.seen.clear()
    monkeypatch.setitem(PROVIDERS["groq"], "base", base)
    for name, k in keys:
        vault.set(name, k)
    monkeypatch.setattr(llm, "order", lambda: ["groq"])
    llm.cool.clear()
    llm.used.clear()
    return free_plan


def _forget(*names):
    for n in names:
        vault.set(n, "")
    llm.cool.clear()
    llm.used.clear()
    llm.notes.clear()


def test_requests_fit_a_small_free_plan(monkeypatch):
    fp = _free(monkeypatch, ("groq", "k1"))
    try:
        long = [{"role": "system", "content": "You help."}] + [{"role": "user" if i % 2 else "assistant", "content": "old talk " * 700} for i in range(12)] + [{"role": "user", "content": "the question"}]
        assert llm.chat(long)["content"] == "Done, here is the result."
        assert all(size <= 8000 for _, size in fp.seen)
        assert llm.tight() and llm.lanes() == 3
    finally:
        _forget("groq")


def test_next_key_takes_over_when_one_is_used_up(monkeypatch):
    fp = _free(monkeypatch, ("groq", "USEDUP"), ("groq#1", "k2"))
    try:
        assert llm.slots("groq") == [0, 1]
        assert llm.chat([{"role": "user", "content": "hello"}])["content"]
        assert fp.seen[-1][0].endswith("k2") and "today" in llm.notes[("groq", 0)]
        n = len(fp.seen)
        llm.chat([{"role": "user", "content": "again"}])
        assert len(fp.seen) == n + 1                      # the used-up key is not tried again
    finally:
        _forget("groq", "groq#1")


def test_agents_are_found_by_role():
    from aethron.agents import agents
    assert agents.match("Research agent")["id"] == "atlas" and agents.match("quill")["id"] == "quill" and agents.match("Nobody") is None


def test_looks_by_voice():
    for said, look, theme in (("command look", "command", "gold"), ("jarvis look lagao", "command", "gold"), ("galaxy look", "galaxy", "violet"), ("change look", "crystal", "ice"), ("look badlo", "neural", "emerald"), ("face look", "titan", "arc"), ("gyro look lagao", "gyro", "arc"), ("dna look", "helix", "rose"), ("earth look lagao", "planet", "teal"), ("galaxy look lagao", "galaxy", "violet"), ("pulse look lagao", "pulse", "lime"), ("neural look", "neural", "emerald"), ("make it red", "neural", "crimson"), ("change the look to reactor", "reactor", "gold")):
        assert commands.run(said, "en") and (settings["look"], settings["theme"]) == (look, theme), said
    settings.update({"look": "orbit", "theme": "arc"})


def test_mute_and_unmute():
    from aethron.voice import voice
    assert commands.run("mic off", "en") and settings["mic_muted"]
    voice.mic_ok, voice.hold = True, threading.Event()
    voice.listen(chime=False)                                      # pressing the button switches it on again
    assert not settings["mic_muted"] and voice.mode == "listen"
    voice.stop_listening()
    voice.mic_ok = False
    assert commands.run("mute yourself", "en") and settings["voice_muted"]
    assert commands.run("awaz on karo", "roman") and commands.run("unmute yourself", "en") and not settings["voice_muted"]


def test_agents_can_be_added_and_removed():
    a = agents.save({"name": "Nova", "role": "Social", "prompt": "x", "tools": ["web", "nonsense"], "color": "#zz"})
    assert a["tools"] == ["web"] and a["color"] == "#4da3ff" and agents.get("nova")
    with pytest.raises(ValueError):
        agents.save({"name": "atlas"})
    agents.delete(a["id"])
    assert not agents.get("nova")


# ---- schedule ----
def test_schedule():
    from aethron.scheduler import next_time, scheduler
    d = datetime
    assert next_time(d(2026, 1, 1, 9), "daily", d(2026, 1, 5, 9)) == d(2026, 1, 6, 9)
    assert next_time(d(2026, 1, 2, 9), "weekdays", d(2026, 1, 2, 10)) == d(2026, 1, 5, 9)   # Friday to Monday
    with pytest.raises(ValueError, match="already passed"):
        scheduler.add("x", "2020-01-01 10:00")
    scheduler.add("drink water", "2099-01-01 10:00")
    scheduler.add("stand up", "2099-01-01 10:00", "daily")
    before = len(events)
    scheduler.tick(d(2099, 1, 1, 10, 0))
    said = [e["text"] for e in events[before:] if e["type"] == "message"]
    assert "Reminder: drink water" in said and "Reminder: stand up" in said
    assert [j["when"] for j in scheduler.listing()] == ["2099-01-02 10:00"]


# ---- phone ----
class Telegram:
    def __init__(self):
        self.sent = []

    def __call__(self, method, timeout=20, files=None, **data):
        self.sent.append((method, data))
        return {"username": "my_bot"} if method == "getMe" else {}


def test_phone_link(monkeypatch):
    from aethron.phone import phone
    tg = Telegram()
    monkeypatch.setattr(phone, "_tg", tg)
    phone.connect("123456789:" + "A" * 35)
    code = phone.code

    def msg(chat, text):
        phone._update({"update_id": 1, "message": {"chat": {"id": chat, "type": "private", "first_name": "A"}, "text": text}})
    wrong = "000000" if code != "000000" else "111111"
    msg(666, wrong)
    assert not settings["telegram_chat"] and phone.code != code          # a wrong guess burns the code
    msg(42, phone.code)
    assert settings["telegram_chat"] == 42
    n = len(tg.sent)
    msg(666, "/screenshot")
    assert len(tg.sent) == n                                             # strangers get nothing
    msg(42, "hello from phone")
    wait_for(lambda: any("weekly report" in d.get("text", "") for _, d in tg.sent))
    # approve from the phone
    approvals.listeners.append(phone._approval)
    got = ask("please run cmd now for me")
    item = wait_for(approvals.open_items)[0]
    wait_for(lambda: any(d.get("reply_markup") for _, d in tg.sent))
    phone._update({"update_id": 2, "callback_query": {"id": "1", "from": {"id": 666}, "message": {"chat": {"id": 666}}, "data": "y:" + item["id"]}})
    time.sleep(0.3)
    assert not got
    phone._update({"update_id": 3, "callback_query": {"id": "1", "from": {"id": 42}, "message": {"chat": {"id": 42}}, "data": "y:" + item["id"]}})
    assert "hello-from-shell" in wait_for(lambda: got)[0]
    approvals.listeners.clear()
    phone.unlink()
    assert not settings["telegram_chat"] and not vault.get("telegram")


# ---- start-up ----
def test_boot_is_quick_and_honest():
    t = time.time()
    boot.run()
    assert time.time() - t < 10 * SLOW
    assert all(r["status"] in ("ok", "warn", "off", "fail") for r in boot.results.values())
    base = {i: {"status": "ok", "detail": ""} for i in boot.results}
    for lang in ("en", "ur", "roman"):
        settings.update({"greeting_language": lang})
        up, down = greeting(base), greeting({**base, "ai": {"status": "fail", "detail": ""}})
        assert up != down and "Sir" not in up + down
    settings.update({"greeting_language": "en"})


# ---- web safety ----
@pytest.mark.parametrize("url", ["http://127.0.0.1:80/", "http://localhost/", "http://192.168.1.1/", "http://169.254.169.254/", "file:///etc/passwd"])
def test_private_addresses_are_refused(url):
    with pytest.raises(ValueError):
        web.fetch(url)


def test_settings_reject_bad_values():
    with pytest.raises(ValueError):
        settings.update({"access": 5})
    with pytest.raises(ValueError):
        settings.update({"nope": 1})


# ---- local server ----
def test_server_needs_the_secret():
    import requests
    from aethron.server import Server
    s = Server()
    s.start()
    r = requests.Session()
    r.trust_env = False
    base = f"http://127.0.0.1:{s.port}"
    assert r.get(base + "/").status_code == 403
    assert r.post(base + "/api/snapshot", json={}).status_code == 403
    assert "AETHRON" in r.get(s.url).text
    ok = r.post(base + "/api/snapshot", json={})
    assert ok.status_code == 200 and "secret" not in json.dumps(ok.json()["result"]["settings"])
    assert r.post(base + "/api/snapshot", json={}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert r.post(base + "/api/snapshot", json={}, headers={"Host": "evil.example"}).status_code == 403
    assert r.get(base + "/ui/../config.py").status_code == 404
    assert r.post(base + "/api/read_code", json={"path": "../keys.json"}).status_code == 400
    assert os.path.exists(DATA / "aethron.db")
