"""Posts: every layout in every size holds its words, colours can be read, and the brand is used."""
import base64
import io
import time

import pytest
from PIL import Image

from aethron import brain as B, design as D, missions as M, tools
from aethron.agents import agents
from aethron.config import WORKSPACE, store
from aethron.teams import teams

FULL = dict(headline="Learn a skill that pays", sub="Four month courses with a certificate at the end.", kicker="Spring 2027", points=["Digital marketing", "Web development", "Graphic design"], cta="Apply now", offer="FREE", date="14 January 2027", time="3 pm", place="Expo Centre, Lahore")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(D, "find_photo", lambda what, size: None)
    monkeypatch.setattr(D, "look", lambda png, d: {})
    yield
    store.run("DELETE FROM docs WHERE kind IN ('design','brand','team')")


@pytest.fixture
def photo():
    p = WORKSPACE / "Pictures" / "shop.jpg"
    p.parent.mkdir(exist_ok=True)
    Image.new("RGB", (1200, 1500), "#b5651d").save(p)
    return "Pictures/shop.jpg"


@pytest.mark.parametrize("mood", list(D.PALETTES))
def test_colours_can_be_read(mood):
    for brand in ({}, {"color": "#0a7d5c"}, {"color": "#ffe600", "color2": "#111111"}, {"color": "#ffffff"}, {"color": "#000000", "color2": "#ff0000"}):
        for seed in range(3):
            c = D.colours(mood, brand, seed)
            assert D.contrast(c["paper"], c["ink"]) > 6 and D.contrast(c["pop"], c["onpop"]) > 2.6 and D.contrast(D.readable(c["pop"], c["paper"], 3.4), c["paper"]) > 3, (brand, seed, c)


@pytest.mark.parametrize("size", list(D.SIZES))
def test_every_layout_holds_its_words(size, photo, tmp_path):
    d = {**FULL, "photo_file": str(WORKSPACE / photo)}
    only = {"cover": "headline sub kicker cta", "split": "headline sub cta", "arch": "headline sub kicker cta", "type": "headline sub cta", "offer": "headline offer cta date", "steps": "headline points cta", "quote": "headline kicker sub", "event": "headline date time place cta",
            "admission": "headline kicker points cta", "bento": "headline points cta"}
    b = {"name": "Noor Studio", "phone": "0300 1234567", "web": "noor.pk"}
    jobs = [(D.page({k: d[k] for k in only[lay].split() + ["photo_file"]}, b, lay, list(D.FACES)[i % 5], size, i), tmp_path / f"{lay}.png", size) for i, lay in enumerate(D.MAKE)]
    for lay, bad in zip(D.MAKE, D.draw(jobs)):
        assert not bad, (lay, bad)
        with Image.open(tmp_path / f"{lay}.png") as im:
            assert im.size == D.SIZES[size] and len(im.convert("RGB").resize((60, 60)).getcolors(3600)) > 12


def test_a_post_with_three_options(photo):
    out = tools.execute("design_post", {**FULL, "name": "Course", "options": 3, "photo": photo}, "Pixel", ["make"])
    files = [f.strip(" .") for f in out.split("Saved ")[1].split(".png") if "Designs/" in f]
    rows = store.docs("design")
    assert len(files) == 3 and len({r["layout"] for r in rows}) == 3 and all((WORKSPACE / r["file"]).exists() for r in rows) and "Your brand" in out


def test_layout_follows_the_content():
    assert D.choose({"headline": "Admissions open", "points": ["a", "b", "c", "d"]})[0] == "admission"
    assert D.choose({"headline": "Five tips", "points": ["a", "b", "c", "d"]})[0] == "steps"
    assert D.choose({"headline": "Seminar", "date": "4 May", "place": "Lahore"})[0] == "event"
    assert D.choose({"headline": "Big sale", "offer": "40%"})[0] == "offer"
    assert D.choose({"headline": "Hello", "photo_file": "x"}, ["cover"])[0] == "split"


def test_too_much_text_is_refused_with_a_reason():
    out = tools.execute("design_post", {"headline": "word " * 40}, "Pixel", ["make"])
    assert out.startswith("FAILED") and "at most 90" in out
    assert tools.execute("design_post", {"headline": ""}, "Pixel", ["make"]).startswith("FAILED")


def test_changing_keeps_the_rest():
    D.make(dict(FULL), "x", layout="steps")
    r = store.docs("design")[0]
    before = (WORKSPACE / r["file"]).read_bytes()
    out = tools.execute("change_design", {"file": r["file"], "headline": "Start on Monday"}, "Pixel", ["make"])
    new = store.doc(r["id"])
    assert "Changed" in out and new["content"]["headline"] == "Start on Monday" and new["content"]["cta"] == "Apply now" and (WORKSPACE / r["file"]).read_bytes() != before
    assert tools.execute("change_design", {"file": "nothing.png"}, "Pixel", ["make"]).startswith("FAILED")


def test_carousel_belongs_together():
    out = tools.execute("design_carousel", {"name": "tips", "slides": [{"headline": "Three mistakes"}, {"headline": "No price", "points": ["Say it early", "Say it clearly"]}, {"headline": "Call us", "cta": "0300 1234567"}]}, "Pixel", ["make"])
    assert out.count(".png") == 3


def test_text_is_never_code(tmp_path):
    p = D.page({"headline": "<script>alert(1)</script>", "points": ["<img src=x onerror=1>"], "cta": "**Now**"}, {"name": "<b>x"}, "steps", "bold", "post", 1)
    assert "<script" not in p and "<img src=x" not in p and "**" not in p


def test_brand_kit():
    im = io.BytesIO()
    Image.new("RGBA", (300, 100), "#ff0000").save(im, "PNG")
    b = D.save_brand({"name": "Noor", "color": "#0a7d5c", "logo_data": "data:image/png;base64," + base64.b64encode(im.getvalue()).decode()})
    assert b["logo"] and "Brand/logo.png" in D.page({"headline": "Hi"}, D.brand(), "type", "bold", "post", 0)
    with pytest.raises(ValueError, match="not a picture"):
        D.save_brand({"logo_data": "data:image/png;base64,aGVsbG8="})
    with pytest.raises(ValueError, match="colours"):
        D.save_brand({"color": "red; background:url(x)"})


def test_a_file_outside_the_workspace_is_not_a_photo():
    D.make({"headline": "Hi there"}, photo="../../../etc/secret.png")
    assert not store.docs("design")[0]["content"].get("photo_file")


# ---- the whole team at once ----
def test_everyone_on_a_team_starts_at_once():
    from aethron import tasks
    from aethron.stopper import stopper
    t = teams.save({"name": "All", "members": ["atlas", "vector", "quill", "muse"]})
    m = teams.work(t["id"], "Prepare the launch")
    end, most = time.time() + 12, set()
    while time.time() < end and len(most) < 4:
        most = max(most, {x["agent"] for x in tasks.running()}, key=len)
        time.sleep(0.02)
    assert most == {"atlas", "vector", "quill", "muse"}, [(s["agent"], s["needs"]) for s in store.doc(m["id"])["steps"]]
    stopper.everything()
    assert M and B and agents
