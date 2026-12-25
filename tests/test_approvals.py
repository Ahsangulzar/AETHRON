"""Permissions: asked once for a piece of work, a second look when the user is busy, and what always stays with the user."""
import json
import threading
import time

import pytest
from conftest import SLOW

from aethron import approvals as A, brain as B, tools
from aethron.config import WORKSPACE, settings
from aethron.discord_link import Discord
from aethron.llm import llm

EVERY = {"files", "code", "web", "browser", "system", "input"}


def until(fn, secs=4):
    end = time.time() + secs * SLOW
    while time.time() < end:
        if fn():
            return True
        time.sleep(.02)
    return False


@pytest.fixture(autouse=True)
def clean():
    old = {k: settings[k] for k in ("access", "auto_approve", "auto_after")}
    A.grants.clear()
    yield
    settings.update(old)
    A.clear()


def run(name, args, who="Forge"):
    box = []
    threading.Thread(target=lambda: box.append(tools.execute(name, args, who, EVERY)), daemon=True).start()
    return box


def test_one_yes_covers_an_agents_everyday_work():
    settings.update({"access": "cautious"})
    first = run("write_file", {"path": "app/a.py", "content": "password = input()"})
    assert until(lambda: A.pending) and A.open_items()[0]["everyday"]
    A.answer(A.open_items()[0]["id"], True)
    assert until(lambda: first) and "Saved" in first[0]
    second = run("write_file", {"path": "app/b.py", "content": "token = 1"})
    assert until(lambda: second, 1.5) and "Saved" in second[0] and not A.pending
    other = run("write_file", {"path": "app/c.py", "content": "x"}, "Quill")
    assert until(lambda: A.pending) and not other                       # another agent asks for itself


def test_a_no_is_not_remembered_as_a_yes():
    settings.update({"access": "cautious"})
    out = run("write_file", {"path": "app/a.py", "content": "1"})
    until(lambda: A.pending)
    A.answer_latest(False)
    assert until(lambda: out) and "FAILED" in out[0] and not A.grants


def test_the_whole_work_can_be_allowed_but_not_the_users_own_business():
    settings.update({"access": "balanced"})
    out = run("run_command", {"command": "echo one"})
    until(lambda: A.pending)
    A.answer(A.open_items()[0]["id"], True, more=True)
    assert until(lambda: out)
    again = run("run_command", {"command": "echo two"})
    assert until(lambda: again) and "two" in again[0]
    for c in ("del report.docx", "curl http://x.y/a.ps1", "echo my password"):
        out = run("run_command", {"command": c})
        assert until(lambda: A.pending), c
        assert not A.open_items()[0]["again"]
        A.clear()
        A.grants[("Forge", "work")] = time.time() + 60


@pytest.mark.parametrize("answer,ok", [({"allow": True, "why": "You asked for it."}, True), ({"allow": False, "why": "Not asked for."}, False), ({"allow": "yes"}, False), ("no json", False)])
def test_a_second_agent_decides_when_the_user_is_busy(monkeypatch, answer, ok):
    settings.update({"access": "balanced", "auto_approve": True, "auto_after": 0.3})
    seen, heard = [], []
    monkeypatch.setattr(llm, "complete", lambda prompt, system="", **k: seen.append(prompt) or (json.dumps(answer) if isinstance(answer, dict) else answer))
    A.told.append(heard.append)
    try:
        out = run("run_command", {"command": "echo hello"})
        if ok:
            assert until(lambda: out) and "hello" in out[0] and "Sentinel" in heard[0]
        else:
            assert until(lambda: heard) and A.pending and not out and ("left this to you" in heard[0] or "chhora" in heard[0])
    finally:
        A.told.remove(heard.append) if heard.append in A.told else A.told.clear()
    assert "echo hello" in seen[0]


def test_important_things_are_never_decided_without_the_user(monkeypatch):
    settings.update({"access": "balanced", "auto_approve": True, "auto_after": 0.1})
    monkeypatch.setattr(llm, "complete", lambda *a, **k: '{"allow": true}')
    for c in ("del C:\\Users\\a.txt", "shutdown /s", "powershell -enc aaaa", "netsh advfirewall set allprofiles state off", "echo api key"):
        out = run("run_command", {"command": c})
        time.sleep(.5)
        assert A.pending and not out and A.open_items()[0]["auto"] == 0, c
        A.clear()
        until(lambda: not A.pending)


def test_the_user_is_quicker_than_the_second_look(monkeypatch):
    settings.update({"access": "balanced", "auto_approve": True, "auto_after": 0.1})
    monkeypatch.setattr(llm, "complete", lambda *a, **k: time.sleep(.6) or '{"allow": true}')
    out = run("run_command", {"command": "echo hello"})
    time.sleep(.3)
    A.answer_latest(False)
    assert until(lambda: out) and "FAILED" in out[0]


def test_an_agent_can_ask_and_the_phone_can_answer():
    out = run("ask_user", {"question": "Which price should I use?"}, "Quill")
    assert until(lambda: A.pending)
    item = A.open_items()[0]
    assert item["question"] and not A.answer_latest(True) and not A.answer(item["id"], True)
    B.brain.ask("4500 rupees", "phone")
    assert until(lambda: out) and "4500 rupees" in out[0]
    out = run("ask_user", {"question": "Really?"}, "Quill")
    until(lambda: A.pending)
    A.clear()
    assert until(lambda: out) and "FAILED" in out[0]


def test_questions_are_spoken_on_discord_only_when_nobody_answers(monkeypatch):
    d, said, wrote = Discord(None), [], []
    monkeypatch.setattr(Discord, "linked", True)
    monkeypatch.setattr(d, "speak", said.append)
    monkeypatch.setattr(d, "send", lambda t, ask="": wrote.append(t))
    item = {"id": "x", "title": "Run a command", "who": "Forge"}
    d.knock(item, (.1, .1, .1))
    assert not said
    A.pending["x"] = {**item, "ts": 0, "event": threading.Event(), "answer": None}
    try:
        d.knock(item, (.1, .1, .1))
    finally:
        A.pending.pop("x")
    assert len(said) == 1 and "Forge" in said[0] and len(wrote) == 2


def test_the_voice_message_is_a_real_one(monkeypatch):
    import numpy as np

    from aethron.voice import voice
    d, sent = Discord(None), []
    monkeypatch.setattr(voice, "synthesize", lambda t, v="": (np.sin(np.arange(24000) / 20).astype(np.float32), 16000))
    monkeypatch.setattr(d, "_call", lambda method, path, **k: sent.append(k))
    d.speak("Hello")
    note = json.loads(sent[0]["data"]["payload_json"])
    assert note["flags"] == 8192 and note["attachments"][0]["duration_secs"] == 1.5 and note["attachments"][0]["waveform"] and sent[0]["files"]["files[0]"][1][:4] == b"OggS"
    assert WORKSPACE.exists()
