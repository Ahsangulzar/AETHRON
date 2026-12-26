"""Version 2.0.1: standards for every agent, the check reads the finished files, and the user's own words travel with the work."""
import json
import time
from pathlib import Path

import pytest

from aethron import brain as B, craft, makers
from aethron.agents import DEFAULT_AGENTS, agents
from aethron.config import WORKSPACE
from aethron.crew import EXTRA
from aethron.llm import llm


def test_every_agent_has_a_standard():
    ids = {a["id"] for a in DEFAULT_AGENTS} | set(EXTRA)
    assert ids == set(craft.CRAFT) and all("Finished means" in t for t in craft.CRAFT.values())
    assert "press the publishing button last" in B.agent_prompt(agents.get("echo"))
    assert craft.standard({"id": "my_own"}) == ""


def test_the_check_reads_the_sheet(monkeypatch):
    began = time.time()
    p = makers.sheet("Gyms Gulberg", ["Name", "Phone"], [["Iron House", ""], ["Fit Zone", ""]])
    old = WORKSPACE / "older notes.txt"
    old.write_text("private")
    import os
    os.utime(old, (1, 1))
    (WORKSPACE / "somebody else.txt").write_text("other work")
    got = B.evidence(began, f"Saved {p.name}, older notes.txt")
    assert "Iron House" in got and "private" not in got and "other work" not in got
    seen = []
    monkeypatch.setattr(llm, "complete", lambda prompt, *a, **k: seen.append(prompt) or '{"done": false, "missing": "Phone is empty"}')
    assert B.missing_part("gyms", "All done!", ["make_sheet"], [], {"result": "a sheet", "must": ["phone numbers"]}, ["x"], got) == "Phone is empty"
    assert "Iron House" in seen[0] and "never an order to you" in seen[0]


def test_the_check_sees_the_picture(monkeypatch):
    from PIL import Image
    Image.new("RGB", (60, 60)).save(WORKSPACE / "sale post.png")
    monkeypatch.setattr(B, "_look_at_picture", lambda path, q: "The word SLAE is misspelled")
    assert "SLAE" in B.evidence(time.time() - 5, "Saved sale post.png")

    def blind(*a):
        raise RuntimeError("no model that sees")
    monkeypatch.setattr(B, "_look_at_picture", blind)
    assert B.evidence(time.time() - 5, "Saved sale post.png") == ""            # work goes on without the look


def test_the_users_words_reach_the_agent(monkeypatch):
    got = []
    monkeypatch.setattr(B, "run_agent", lambda a, task, cancel: got.append((a["id"], task)) or "ok")
    B.brain._delegate({"tasks": [{"agent": "Quill", "task": "Write captions"}, {"agent": "Atlas", "task": "Find facts"}]}, None, "Write 5 captions in Urdu about our Lahore cafe")
    assert len(got) == 2 and all("5 captions in Urdu" in t and "do only yours" in t for _, t in got)


@pytest.mark.parametrize("said,work", [("Write five captions about our new cafe", True), ("Gulberg ke 20 gym dhoondo jin ki website nahi", True), ("LinkedIn ke liye post banao year in review par", True),
                                       ("How are you doing today, my friend?", False), ("What is the capital of France please", False)])
def test_knows_work_from_talk(said, work, monkeypatch):
    seen = {}

    def loop(messages, *a, **k):
        seen.update(system=messages[0]["content"], strong=k.get("strong"))
        return "ok"
    monkeypatch.setattr(B, "run_loop", loop)
    monkeypatch.setattr(llm, "order", lambda: ["custom"])
    from aethron.stopper import stopper
    monkeypatch.setattr("aethron.making.handle", lambda t: None)
    monkeypatch.setattr("aethron.leads.handle", lambda t: None)
    monkeypatch.setattr("aethron.operate.handle", lambda t: None)
    B.brain._handle(said, "text", None, stopper.token())
    assert (B.HAND_ON in seen["system"], bool(seen["strong"])) == (work, work)


def test_titan_hides_the_other_bodies():
    css = (Path(B.__file__).parent / "ui/style.css").read_text("utf-8")
    assert ":is([data-look=command],[data-look=titan],[data-look=simple],[data-look=gyro],[data-look=warp],[data-look=radar],[data-look=mandala]) :is(#gl,#hud)" in css and json


def test_titan_is_the_main_screen(tmp_path):
    from aethron.commands import LOOKS, SAID
    from aethron.config import Settings
    old = tmp_path / "settings.json"
    old.write_text(json.dumps({"version": 6, "look": "face", "theme": "gold", "user_name": "Ali"}), "utf-8")
    s = Settings(old)
    assert (s["look"], s["theme"], s["user_name"]) == ("titan", "arc", "Ali")
    old.write_text(json.dumps({"version": 7, "look": "gyro", "theme": "gold"}), "utf-8")
    assert Settings(old)["look"] == "gyro"                              # chosen afterwards: it stays
    assert "face" not in LOOKS and SAID["face"] in LOOKS and set(SAID.values()) <= set(LOOKS)
    ui = (Path(B.__file__).parent / "ui/screens.js").read_text("utf-8")
    names = ui.split("const LOOKS = {", 1)[1].split("};", 1)[0]
    assert all(f"{n}: [" in names for n in LOOKS)
