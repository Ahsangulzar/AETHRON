"""Videos: cuts fall between words, captions stay with the voice, films are made from an idea, and Stop ends the work."""
import http.cookiejar
import json
import subprocess
import threading
import time
import urllib.error
import urllib.request

import numpy as np
import pytest
from conftest import SLOW
from PIL import Image

from aethron import api, creator as C, design, director as D, tools
from aethron.config import WORKSPACE, store, vault
from aethron.llm import llm
from aethron.makers import _ff, ffmpeg_exe, probe
from aethron.stopper import Cancelled, stopper
from aethron.voice import voice

LINES = ["Is it recording?", "So today I show you", "So today I show you how to get more calls.", "First, um, show the price.", "Write to me today."]


def speech(text_lines, gap=1.1, start=.8):
    words, t = [], start
    for line in text_lines:
        for w in line.split():
            d = .12 + .03 * len(w)
            words.append((round(t, 3), round(t + d, 3), w))
            t += d + .05
        t += gap
    return words, t


def sound(words, secs, rate=16000):
    x = np.random.default_rng(1).standard_normal(int(secs * rate)) * .001
    for a, b, _ in words:
        i = np.arange(int(a * rate), int(b * rate))
        x[i] += np.sin(i / rate * 2 * np.pi * 170) * .3
    return x


@pytest.fixture(scope="module")
def talk(tmp_path_factory):
    folder = tmp_path_factory.mktemp("film")
    words, secs = speech(LINES)
    D._save(folder / "s.wav", np.stack([sound(words, secs, 44100)] * 2, 1))
    out = folder / "talk.mp4"
    _ff(["-y", "-f", "lavfi", "-t", secs, "-i", "testsrc2=s=640x360:r=25", "-i", folder / "s.wav", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", out])
    return str(out), words, secs


@pytest.fixture(autouse=True)
def quiet_world(monkeypatch):
    monkeypatch.setattr(D, "_ask_where", lambda *a: None)
    monkeypatch.setattr(D, "SHAPES", {"vertical": (270, 480), "square": (320, 320), "portrait": (288, 360), "wide": (480, 270)})
    monkeypatch.setattr(llm, "complete", lambda *a, **k: (_ for _ in ()).throw(ValueError("no AI")))
    yield
    store.run("DELETE FROM docs WHERE kind IN ('edit','brand')")
    for k in ("pixabay", "pollinations", "bigmodel"):
        vault.set(k, "")
    assert not list(WORKSPACE.glob(".video-*")) and not list(WORKSPACE.glob(".film-*"))


def test_without_an_ai_the_false_start_and_the_check_are_left_out():
    words, _ = speech(LINES)
    lines = D.sentences(words)
    said = [" ".join(w[2] for w in lines[i]) for i in D.choose(lines, {}, None)]
    assert said == LINES[2:]


def test_fillers_and_pauses_are_cut_and_words_are_never_split():
    words, _ = speech(["First, um, show the price now."])
    pieces = D.tight(words, [])
    assert "um," not in [w[2] for p in pieces for w in p[2]] and len(pieces) == 2
    for a, b, ws in pieces:
        assert a <= ws[0][0] and b >= ws[-1][1]


def test_length_asked_for_is_respected():
    words, _ = speech([f"This is line number {i} of the talk." for i in range(20)])
    lines = D.sentences(words)
    keep = D.choose(lines, {}, 12)
    assert keep == sorted(keep) and keep[0] == 0 and 6 < sum(lines[i][-1][1] - lines[i][0][0] for i in keep) < 13.5


def test_a_strange_plan_from_the_ai_does_no_harm():
    words, _ = speech(LINES)
    lines = D.sentences(words)
    assert D.choose(lines, {"keep": ["x", 99, None, 2, "3"], "hook": "none"}, None) == [2, 3]
    assert D._cutaways(["a.jpg"], {"cutaways": [{"line": "?", "file": 9}, 4]}, [{"line": 0, "at": 0, "frames": 300}], [1], [], 10)


def test_groups_end_with_the_sentence():
    words, _ = speech(["Show the price. Then answer"], gap=.1)
    assert [[w[2] for w in g] for g in D.groups(words, 4)] == [["Show", "the", "price."], ["Then", "answer"]]


def test_urdu_captions_keep_their_order_and_nobody_can_smuggle_commands():
    ws = [(.1, .4, "لوگ"), (.5, .8, "قیمت"), (.9, 1.2, "پوچھتے")]
    text = D.ass({"style": "punchy", "title": "", "kind": "talk"}, ws, 1080, 1920, 4, 4)
    line = next(x for x in text.splitlines() if ",ur," in x)
    assert line.endswith("لوگ قیمت پوچھتے") and "{" not in line.split(",,", 2)[-1]
    text = D.ass({"style": "clean", "title": "a{\\b1}b", "kind": "film"}, [], 1080, 1920, 4, 4)
    assert "a(/b1)b" in text


def test_a_talking_video_becomes_a_finished_one(talk):
    file, words, secs = talk
    done = D.direct([file], shape="vertical", title="More calls", _words=lambda f, a, b: words)
    p = WORKSPACE / done["file"]
    info = probe(p)
    assert (info["width"], info["height"]) == (270, 480) and info["sound"] and info["seconds"] < secs - 3 and abs(info["seconds"] - done["seconds"]) < .1
    assert (WORKSPACE / done["cover"]).exists() and done["words"] == len(" ".join(LINES[2:]).split()) - 1
    m = D._loudness(p, None)
    assert -16.5 < float(m["input_i"]) < -12 and float(m["input_tp"]) < 0
    second = D.change(done["file"], title="Other title", music="none")
    assert second["title"] == "Other title" and second["file"] != done["file"] and p.exists() and second["style"] == done["style"]


def test_captions_follow_the_voice_after_cutting(talk, monkeypatch):
    file, words, _ = talk
    seen = {}
    real = D.ass
    monkeypatch.setattr(D, "ass", lambda plan, ws, *a: seen.update(ws=ws) or real(plan, ws, *a))
    done = D.direct([file], shape="wide", music="none", end_card=False, _words=lambda f, a, b: words)
    raw = subprocess.run([ffmpeg_exe(), "-v", "error", "-i", str(WORKSPACE / done["file"]), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True).stdout
    x = np.abs(np.frombuffer(raw, np.int16).astype(float))
    for a, b, w in seen["ws"]:                                # there is voice where the caption says there is
        assert x[int((a + .03) * 8000):int((b - .03) * 8000)].mean() > x.mean() * .8, w


def test_pictures_and_silent_shots_are_cut_to_music(tmp_path):
    files = []
    for i, c in enumerate(("red", "green", "blue")):
        Image.new("RGB", (800, 600), c).save(tmp_path / f"{i}.webp")
        files.append(str(tmp_path / f"{i}.webp"))
    done = D.direct(files, shape="square", seconds=6)
    assert 4 < done["seconds"] < 8 and done["style"] == "cinematic" and any("beat" in d for d in done["done"])


def test_the_beat_is_found(tmp_path):
    b = np.diff(D.beats(D.bed("upbeat", tmp_path / "b.wav"), tmp_path))
    assert abs(np.median(b) - 60 / 112) < .03


def test_bad_material_is_explained(tmp_path):
    (tmp_path / "x.mp4").write_bytes(b"not a film")
    with pytest.raises(ValueError, match="could not be read"):
        D.direct([str(tmp_path / "x.mp4")])
    Image.new("RGB", (50, 50)).save(tmp_path / "a.png")
    with pytest.raises(ValueError, match="two pictures"):
        D.direct([str(tmp_path / "a.png")])


def test_stop_ends_the_editing(talk):
    file, words, _ = talk
    token, out = stopper.token(), []

    def go():
        try:
            D.direct([file] * 6, cancel=token, _words=lambda f, a, b: words)
        except Exception as e:
            out.append(e)
    t = threading.Thread(target=go)
    t.start()
    time.sleep(2)
    t0 = time.time()
    stopper.everything()
    t.join(10)
    assert not t.is_alive() and time.time() - t0 < 4 * SLOW and out and not store.docs("edit")


# ---- films from an idea ----------------------------------------------------------------
SCRIPT = {"title": "Learn IT free", "style": "clean", "scenes": [{"say": s, "show": "students in a computer lab", "search": "computer class"} for s in ("Do you want a skill that pays?", "The course takes four months.", "You practise on real projects.", "Apply online today.")]}


@pytest.fixture
def studio(monkeypatch, tmp_path):
    asked = []

    def complete(prompt, system="", **k):
        asked.append((system, prompt))
        return json.dumps(SCRIPT)

    def narrate(text, voice=""):
        ws, secs = speech([text], gap=.2, start=.3)
        return sound(ws, secs).astype(np.float32), 16000, ws
    film = tmp_path / "stock.mp4"
    _ff(["-y", "-f", "lavfi", "-t", 1.2, "-i", "testsrc2=s=320x240:r=25", "-c:v", "libx264", "-preset", "ultrafast", film])
    n = []

    def clip(what, tall, skip=()):
        n.append(what)
        p = WORKSPACE / "Footage" / f"s{len(n)}.mp4"
        p.parent.mkdir(exist_ok=True)
        p.write_bytes(film.read_bytes())
        return (p, len(n)) if len(n) % 2 else None
    monkeypatch.setattr(llm, "complete", complete)
    monkeypatch.setattr(voice, "narrate", narrate)
    monkeypatch.setattr(design, "stock_clip", clip)
    for k in ("ai_picture", "stock"):
        monkeypatch.setattr(design, k, lambda *a: None)
    monkeypatch.setattr(C, "_photo", lambda *a: None)
    return asked


def test_a_film_is_made_from_an_idea(studio):
    r = C.create("Free IT courses", seconds=20)
    assert r["title"] == "Learn IT free" and len(r["scenes"]) == 4 and probe(WORKSPACE / r["file"])["seconds"] == pytest.approx(r["seconds"], abs=.1)
    assert all((WORKSPACE / s["file"]).exists() for s in r["scenes"]) and "Free IT courses" in studio[0][1]
    before = len(studio)
    again = D.change(r["file"], title="Join us", style="punchy")
    assert len(studio) == before and again["title"] == "Join us" and [s["file"] for s in again["scenes"]] == [s["file"] for s in r["scenes"]]


def test_a_given_script_is_spoken_word_for_word(studio, monkeypatch):
    mine = "Come to our shop. We open at nine. Bring a friend."
    r = C.create("shop", script=mine, music="none", captions="off", end_card=False)       # the AI answers with other words
    assert " ".join(s["say"] for s in r["scenes"]) == mine


def test_without_pictures_the_film_is_still_made_and_says_so(studio, monkeypatch):
    monkeypatch.setattr(design, "stock_clip", lambda *a, **k: None)
    r = C.create("anything", visuals="ai", music="none")
    assert any("those are animated" in n for n in r["notes"]) and any("No AI film" in n for n in r["notes"])


def test_the_tool_and_the_screen_start_the_same_work(studio):
    text = tools.TOOLS["create_video"]["fn"](topic="Free IT courses", seconds=15, music="none")
    assert "Videos/" in text and "Learn IT free" in store.docs("edit")[0]["title"]
    with pytest.raises(ValueError):
        api.video_create("  ")
    with pytest.raises(ValueError):
        api.video_make(["../../secret.mp4"])


class R:
    def __init__(self, code=200, data=None, content=b""):
        self.status_code, self.data, self.content = code, data, content

    def json(self):
        return self.data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise ValueError(self.status_code)


def test_ai_films_use_only_free_models(monkeypatch):
    vault.set("pollinations", "k")
    calls = []

    def get(url, params=None, headers=None, timeout=0):
        calls.append((url, params))
        if url.endswith("/video/models"):
            assert params == {"free": "true"}
            return R(data=free)
        return R(content=b"\0\0\0\x18ftypmp42")
    monkeypatch.setattr(C.requests, "get", get)
    free = []
    assert C.ai_clip("a boat", 9, 16) is None and len(calls) == 1
    free = [{"name": "ltx"}]
    p = C.ai_clip("a boat", 9, 16)
    assert p.exists() and calls[-1][1] == {"model": "ltx", "duration": 5, "aspectRatio": "9:16"}


def test_the_free_zhipu_model_is_asked_and_waited_for(monkeypatch):
    vault.set("bigmodel", "k")
    sent, answers = [], [{"task_status": "PROCESSING"}, {"task_status": "SUCCESS", "video_result": [{"url": "https://x/y.mp4"}]}]
    monkeypatch.setattr(C.stopper, "pause", lambda s: None)
    monkeypatch.setattr(C.requests, "post", lambda url, **k: sent.append(k["json"]) or R(data={"id": "7"}))
    monkeypatch.setattr(C.requests, "get", lambda url, **k: R(data=answers.pop(0)) if "async-result" in url else R(content=b"\0\0\0\x18ftypmp42"))
    assert C.ai_clip("a boat", 9, 16).exists() and sent[0]["model"] == "cogvideox-flash" and sent[0]["size"] == "1080x1920"


def test_footage_can_only_be_sent_from_the_window(talk):
    from aethron.server import Server
    s = Server()
    s.start()
    base = f"http://127.0.0.1:{s.port}"
    o = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def post(op, name, data=b"abc", kind="application/octet-stream"):
        try:
            return json.loads(op.open(urllib.request.Request(f"{base}/upload?name={name}", data=data, headers={"Content-Type": kind}), timeout=10).read())
        except urllib.error.HTTPError as e:
            return e.code
    assert post(urllib.request.build_opener(), "a.mp4") == 403
    o.open(s.url, timeout=10)
    a, b = post(o, "..%2F..%2Fa.mp4"), post(o, "a.mp4")
    assert a["result"].startswith("Footage/a") and b["result"] != a["result"] and (WORKSPACE / a["result"]).read_bytes() == b"abc"
    assert post(o, "notes.pdf") == 400 and post(o, "notes.pdf&to=files")["result"].startswith("Files/notes") and post(o, "run.bat&to=files") == 400
    assert post(o, "a.exe") == 400 and post(o, "a.mp4", kind="text/plain") == 403
    assert not list((WORKSPACE / "Footage").glob("*.part"))


def test_cancelled_is_not_reported_as_a_fault(studio):
    token = stopper.token()
    token.set()
    with pytest.raises(Cancelled):
        C.create("x", cancel=token)
