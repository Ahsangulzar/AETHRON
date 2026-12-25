"""Leads that fit, videos that move, and work at the computer that is finished."""
import json
from pathlib import Path

import pytest

from aethron import creator, films, leads, making, motion, operate, system, tasks, tools, web
from aethron import brain as B
from aethron.config import WORKSPACE, settings, store, vault
from aethron.hands import hands
from aethron.llm import llm
from aethron.makers import _ff, probe


# ---- leads ----
@pytest.mark.parametrize("text", ["mujhe lahore mein 20 dentists ki leads nikal do", "Find 20 gyms in Gulberg with phone numbers", "karachi ke restaurants ke whatsapp number chahiye", "leads dhoondo"])
def test_a_wish_for_leads_is_understood(text):
    assert leads.wish(text)


@pytest.mark.parametrize("text", ["leads kya hoti hain", "write a follow up message for my leads", "make a reel for lead generation", "open the leads sheet", "Find a restaurant for dinner"])
def test_other_requests_are_not_leads(text):
    assert not leads.wish(text)


def test_the_same_business_from_two_sources_is_one_and_confirmed():
    have = []
    leads.merge(have, [leads._row("Smile Dental Clinic", "042-35761234", source="Google Maps")])
    leads.merge(have, [leads._row("Smile Dental Clinic", "+92 42 35761234", "hi@smile.pk", source="smile.pk", sure=True), leads._row("Other Dental", "0300 1234567", source="x")])
    assert len(have) == 2 and have[0]["sure"] and have[0]["email"] == "hi@smile.pk" and "smile.pk" in have[0]["source"]


def test_a_website_gives_its_contacts_and_faults(monkeypatch):
    pages = {"http://smile.pk": ("http://smile.pk", '<html><a href="/contact-us">c</a><img src="a@2x.png"></html>'),
             "http://smile.pk/contact-us": ("http://smile.pk/contact-us", '<a href="mailto:info@smile.pk">m</a><a href="tel:+924235761234">t</a><a href="https://wa.me/923001234567">w</a><a href="https://www.facebook.com/smilelahore">f</a>')}
    monkeypatch.setattr(leads, "_raw", lambda u, limit=0: pages[u])
    r = leads.look(leads._row("Smile", "", "", "http://smile.pk"))
    assert (r["email"], r["whatsapp"], r["facebook"]) == ("info@smile.pk", "https://wa.me/923001234567", "https://www.facebook.com/smilelahore") and r["sure"] and "4235761234" in r["phone"]
    assert any("https" in f for f in r["facts"]) and any("phones" in f for f in r["facts"])


def test_an_invented_number_is_thrown_away(monkeypatch):
    monkeypatch.setattr(web, "search", lambda q, n=6: [{"title": "t", "url": "https://list.pk/a", "snippet": ""}])
    monkeypatch.setattr(leads, "_raw", lambda u, limit=0: (u, "<p>Alpha Gym, Gulberg, 0300 1112223</p><p>Beta Gym</p>"))
    monkeypatch.setattr(llm, "complete", lambda *a, **k: json.dumps({"found": [{"name": "Alpha Gym", "phone": "0300 1112223"}, {"name": "Beta Gym", "phone": "0300 9999999"}, {"name": "Ghost Gym", "phone": "0300 1112223"}]}))
    got = {r["name"]: r["phone"] for r in leads.pages("gym", "Lahore", set())}
    assert got == {"Alpha Gym": "0300 1112223", "Beta Gym": ""}


@pytest.fixture
def town(monkeypatch):
    """A city with 30 gyms, 5 of them really schools, spread over two areas."""
    def spot(kind, place, n=20, skip=()):
        base = 0 if place.startswith("Lahore") else 15
        return [leads._row(f"{'School' if i % 6 == 0 else 'Gym'} Number{i}x", f"0300 11122{i:02}", source="Google Maps") for i in range(base, base + 15)]
    monkeypatch.setattr(leads, "google_maps", spot)
    monkeypatch.setattr(leads, "open_map", lambda *a: (_ for _ in ()).throw(ValueError("busy")))
    monkeypatch.setattr(leads, "pages", lambda *a: [])
    monkeypatch.setattr(leads, "_find_site", lambda r, p: r)

    def complete(ask, rule="", **k):
        if rule.startswith("You check a list"):
            rows = [x for x in ask.splitlines() if x[:1].isdigit()]
            return json.dumps({"list": [{"n": i, "fit": 1 if "School" in x else 9, "line": "Salam"} for i, x in enumerate(rows, 1)]})
        if '"areas"' in rule:
            return json.dumps({"areas": ["Gulberg, Lahore, Pakistan"]})
        return json.dumps({"kinds": ["gym"], "places": ["Lahore, Pakistan"], "count": 20, "site": "any", "must": ["phone"]})
    monkeypatch.setattr(llm, "complete", complete)
    monkeypatch.setattr(llm, "order", lambda *a, **k: ["custom"])


def test_the_search_goes_on_until_the_number_is_there_and_only_what_fits(town):
    rows, notes = leads.hunt(leads.plan("20 gyms in Lahore"))
    assert len(rows) == 20 and all("Gym" in r["name"] for r in rows) and not [n for n in notes if "asked for" in n]
    assert rows[0]["whatsapp"].startswith("https://wa.me/92300")
    f = leads.save(rows, leads.plan("x"))
    from openpyxl import load_workbook
    ws = load_workbook(f).active
    assert ws.max_row == 21 and [c.value for c in ws[1]][:4] == ["Name", "Phone", "WhatsApp", "Email"]


def test_a_short_list_is_said_and_not_filled_up(town):
    p = {**leads.plan("x"), "count": 60}
    rows, notes = leads.hunt(p)
    assert len(rows) == 25 and any("60" in n for n in notes)


def test_places_stops_before_it_costs_money(monkeypatch):
    import time
    vault.set("google_places", "k")
    settings.update({"places_used": time.strftime("%Y-%m") + ":900"})
    monkeypatch.setattr(leads.requests, "post", lambda *a, **k: pytest.fail("no call may be made"))
    try:
        assert leads.google_places("gym", "Lahore") == []
    finally:
        vault.set("google_places", "")
        settings.update({"places_used": ""})


# ---- films ----
@pytest.fixture
def stock(monkeypatch, tmp_path):
    for i, c in enumerate(("red", "blue", "green")):
        _ff(["-y", "-f", "lavfi", "-i", f"testsrc2=s=540x960:r=25:d=6,drawbox=c={c}@0.4:t=fill", "-pix_fmt", "yuv420p", tmp_path / f"{i}.mp4"])
    found = [{"id": f"px{i}", "from": "Pexels", "by": "Ana", "url": str(i), "w": 540, "h": 960, "secs": 6, "thumb": ""} for i in range(3)]
    monkeypatch.setattr(films, "search", lambda q, tall: found)
    monkeypatch.setattr(films, "choose", lambda s, f, n: f)
    monkeypatch.setattr(films, "load", lambda x: tmp_path / f"{x['url']}.mp4")


def test_a_sentence_gets_several_shots_of_real_film(stock):
    used = {}
    f = films.film_for({"search": "gym training", "length": 5.6, "say": "x", "show": "y"}, 540, 960, used)
    v = probe(f)
    assert len(used) == 3 and abs(v["seconds"] - 6.1) < .15 and (v["width"], v["height"]) == (540, 960)
    assert "Ana" in films.credits(used)


def test_no_still_picture_in_a_film_unless_it_was_chosen(monkeypatch):
    monkeypatch.setattr(films, "film_for", lambda *a: None)
    for name in ("ai_picture", "stock"):
        monkeypatch.setattr(creator.design, name, lambda *a: pytest.fail("a photo is not a film"))
    monkeypatch.setattr(creator, "_photo", lambda *a: pytest.fail("a photo is not a film"))
    assert creator.picture_for({"show": "a", "search": "b", "length": 3}, 1080, 1920, "auto", {}) is None


def test_animated_scenes_really_move():
    from PIL import Image, ImageChops, ImageStat
    s = motion.spec({"kind": "number", "value": "40%", "label": "off"}, {"say": "40 percent off"})
    out = motion.path()
    motion.render([(s, 1.5, out)], 540, 960)
    pics = []
    for t in (.3, 1.2):
        p = out.with_name(f"f{t}.png")
        _ff(["-y", "-ss", t, "-i", out, "-frames:v", 1, p])
        pics.append(Image.open(p).convert("L"))
    assert abs(probe(out)["seconds"] - 1.5) < .1 and ImageStat.Stat(ImageChops.difference(*pics)).mean[0] > 3


def test_a_number_that_nobody_said_is_not_shown():
    assert motion.spec({"kind": "number", "value": "95%"}, {"say": "40 percent off", "icons": []})["kind"] == "icons"
    assert motion.spec({"kind": "list", "items": ["one"]}, {"say": "x", "icons": ["<b>", "🎓"]})["icons"] == ["🎓"]


def test_without_a_film_key_it_asks_once_and_goes_on_when_the_key_is_saved(monkeypatch):
    made = []
    monkeypatch.setattr(creator, "create", lambda topic="", **k: made.append(topic) or {"title": "T", "file": "v.mp4", "seconds": 9.0, "done": [], "notes": []})
    monkeypatch.setattr(llm, "order", lambda *a, **k: ["custom"])
    settings.update({"video_without": False})
    vault.set("pexels", "")
    vault.set("pixabay", "")
    assert "Pexels" in making.handle("make a reel about our winter sale") and not made
    monkeypatch.setattr(films, "_pexels", lambda q, tall: [1])
    from aethron import api
    api.ACTIONS["video_key"](name="pexels", key="abc") if hasattr(api, "ACTIONS") else api.video_key("pexels", "abc")
    import time
    end = time.time() + 5
    while not made and time.time() < end:
        time.sleep(.05)
    vault.set("pexels", "")
    assert made and "winter sale" in made[0]


# ---- the computer ----
@pytest.mark.parametrize("text,yes", [("notepad kholo aur us mein hello likho", 1), ("open word and write a letter and save it", 1), ("open chrome and search cats", 0), ("open notepad", 0), ("write a letter", 0)])
def test_work_inside_a_program_is_understood(text, yes):
    assert operate.wish(text) == bool(yes)


@pytest.fixture
def desk(monkeypatch):
    """A small pretend computer: Notepad with one field."""
    d = {"open": False, "text": "", "log": []}
    hands.items = []

    def look(limit=70):
        hands.items = [{"kind": "field", "name": "Text", "x": 1, "y": 1, "top": 0, "h": 20}] if d["open"] else []
        return f"Window in front: {'Notepad' if d['open'] else 'Desktop'}\nText: {d['text']}"

    def execute(name, args, who, allowed, cancel=None):
        d["log"].append(name)
        if name == "open_app":
            d["open"] = True
        elif name == "type_into_element":
            d["text"] += args["text"]
        return "ok"
    monkeypatch.setattr(hands, "look", look)
    monkeypatch.setattr(tools, "execute", execute)
    return d


def test_it_does_not_stop_after_opening_the_program(desk, monkeypatch):
    plan = iter([{"do": "open_app", "what": "Notepad"}, {"do": "done", "what": "Notepad is open"}, {"do": "type", "n": 1, "text": "hello"}, {"do": "done", "what": "hello is written"}])

    def complete(ask, rule="", **k):
        if "whole goal reached" in rule:
            return json.dumps({"reached": "Text: hello" in ask, "missing": "the text"})
        return json.dumps(next(plan))
    monkeypatch.setattr(llm, "complete", complete)
    assert operate.work("open notepad and write hello") == "hello is written" and desk["text"] == "hello"


def test_a_refusal_ends_the_work(desk, monkeypatch):
    monkeypatch.setattr(tools, "execute", lambda *a, **k: "FAILED: the user did not approve this action.")
    monkeypatch.setattr(llm, "complete", lambda *a, **k: json.dumps({"do": "keys", "what": "ctrl+s"}))
    with pytest.raises(ValueError, match="did not allow"):
        operate.work("save it")


def test_buttons_that_cannot_be_undone_always_ask():
    hands.items = [{"name": "Delete all"}, {"name": "Bold"}, {"name": "Format"}]
    assert [tools._press_risk({"number": i}) for i in (1, 2, 3, 9)] == [3, 2, 2, 2]


def test_sorting_a_folder_and_putting_it_back():
    d = WORKSPACE / "mess"
    d.mkdir(exist_ok=True)
    for n in ("a.jpg", "b.pdf", "c.mp4", "d.lnk", "e.xyz"):
        (d / n).write_text("x")
    assert "4 files" in operate.file_job("organise", "mess")
    assert (d / "Pictures" / "a.jpg").exists() and (d / "d.lnk").exists() and (d / "Other" / "e.xyz").exists()
    operate.file_job("undo", "")
    assert (d / "a.jpg").exists() and (d / "e.xyz").exists()


def test_zip_and_a_dangerous_archive():
    import zipfile
    d = WORKSPACE / "pack"
    d.mkdir(exist_ok=True)
    (d / "a.txt").write_text("hi")
    operate.file_job("zip", "pack")
    operate.file_job("unzip", "pack.zip", "out")
    assert (WORKSPACE / "out" / "pack" / "a.txt").read_text() == "hi"
    with zipfile.ZipFile(WORKSPACE / "bad.zip", "w") as z:
        z.writestr("../../evil.txt", "x")
    with pytest.raises(ValueError, match="outside"):
        operate.file_job("unzip", "bad.zip", "o2")


def test_downloads_is_the_users_own_folder():
    assert tools._path("Downloads") == (Path.home() / "Downloads").resolve() == system.known_folder("downloads").resolve()


def test_every_new_piece_is_offered_to_the_agents():
    assert {"find_leads", "operate_computer", "system_setting", "file_job", "program"} <= set(tools.TOOLS)
    assert tasks and B and store
