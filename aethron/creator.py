"""Films from an idea: writes the script, speaks it, finds or makes a picture for every line and hands it all to the editor."""
import re
import shutil
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import requests

from . import design, director, films, motion, stopper
from .config import WORKSPACE, log, vault

SCRIPT = """You write short videos that people watch to the end. Return only JSON:
{"title":"3 to 6 words shown in the first seconds","style":"punchy|clean|cinematic|warm","scenes":[{"say":"one spoken sentence","show":"what the camera sees, in English: subject, place, action, light","search":"2 to 4 plain English words to find that film","also":"2 to 4 other words for another view of it","icons":["3 emoji that stand for this sentence"],"graphic":null}]}
Rules:
- The first sentence is the hook: a question, a surprising fact or the viewer's problem. No greeting, no "in this video".
- Then one idea per sentence, 6 to 16 words each, in spoken language. The last sentence says what to do now.
- Language of "say": the language the user asks for, otherwise the language of the request. Urdu, and Urdu typed in Roman letters, is written in Urdu script so that the voice speaks it properly. English words people really use stay English.
- "show" fits the sentence literally, is different in every scene, and never asks for written words, logos or known people.
- "show" and "search" name people doing something or a thing in motion, never an abstract idea: "woman typing laptop", not "success".
- "graphic" is null for most scenes. Only when the sentence itself says a number or lists things: {"kind":"number","value":"40%","label":"up to 4 words"} or {"kind":"list","label":"up to 3 words","items":["2 to 5 short entries"]} or {"kind":"steps","items":["2 to 4 short steps"]}, in the language of the sentence. Never for the first scene, at most for a quarter of them.
- Only facts you are sure of. No invented numbers, prices, names or results; when the user gave facts, use exactly those."""

SPLIT = """You get the finished script of a video. Do not change a word. Return only JSON {"title":"3 to 6 words in the language of the script","style":"punchy|clean|cinematic|warm","scenes":[{"say":"the next part of the script, word for word, at most 18 words","show":"what the camera sees, in English","search":"2 to 4 plain English words to find that film","also":"2 to 4 other words for another view","icons":["3 emoji for this part"],"graphic":null}]}. The parts together are the whole script."""


def _scenes(data):
    out = []
    for x in data.get("scenes", []) if isinstance(data, dict) else []:
        say = re.sub(r"\s+", " ", str(x.get("say") or "")).strip() if isinstance(x, dict) else ""
        if say:
            out.append({"say": say[:400], "show": str(x.get("show") or say)[:300], "search": str(x.get("search") or x.get("show") or say)[:80], "also": str(x.get("also") or "")[:80], "icons": x.get("icons") if isinstance(x.get("icons"), list) else [], "graphic": x.get("graphic") if isinstance(x.get("graphic"), dict) else None})
    return out


def write(topic, seconds=40, script="", language="", notes=""):
    """The script with a picture idea for each line."""
    from .llm import llm, parse_json
    if script.strip():
        ask, rule = script.strip()[:9000], SPLIT
    else:
        ask = f"Video about: {topic}\nLength: {seconds:.0f} seconds, that is about {seconds * 2.35:.0f} words in all." + (f"\nLanguage: {language}" if language else "") + (f"\nAlso: {notes}" if notes else "")
        rule = SCRIPT
    why = ""
    for _ in range(2):
        try:
            d = parse_json(llm.complete(ask + why, rule))
        except stopper.Cancelled:
            raise
        except ValueError:
            d = {}
        sc = _scenes(d or {})
        if sc and (script or len(sc) >= 3):
            if script and _plain("".join(s["say"] for s in sc)) != _plain(script[:9000]):
                break                                         # words were changed: keep the user's own
            return {"title": str(d.get("title") or "")[:60], "style": d.get("style"), "scenes": sc}
        why = "\n\nYour last answer was not usable. Return the complete JSON with at least four scenes."
    if script:
        parts = [p.strip() for p in re.findall(r"[^.!?\n\u06d4\u061f]+[.!?\u06d4\u061f]*", script) if p.strip()]
        return {"title": "", "style": None, "scenes": [{"say": p, "show": f"{topic or p}", "search": (topic or p)[:80]} for p in parts]}
    raise ValueError("The script could not be written. Try again, or give the script yourself.")


def _plain(t):
    return re.sub(r"\W+", "", t).lower()


# ---- pictures that move ----------------------------------------------------------------
def ai_ready():
    return [k for k in ("bigmodel", "pollinations") if vault.get(k)]


def ai_clip(what, w, h):
    """A few seconds of film made by an AI, only with models that are free. None when no service is connected or it has nothing free."""
    tall = h > w
    text = f"{what}. Realistic, natural movement, steady camera, professional film, no text, no captions, no watermark."
    out = WORKSPACE / "Footage" / f"ai-{time.time_ns()}.mp4"
    out.parent.mkdir(exist_ok=True)
    errors = []
    for name in ai_ready():
        try:
            data = _bigmodel(text, tall) if name == "bigmodel" else _pollinations(text, "9:16" if tall else "16:9")
            if data[4:8] != b"ftyp" and data[:4] != b"\x1aE\xdf\xa3":
                raise ValueError("the answer was not a film")
            out.write_bytes(data)
            return out
        except stopper.Cancelled:
            raise
        except Exception as e:
            errors.append(f"{name}: {str(e)[:140] or type(e).__name__}")
            log(f"AI film, {errors[-1]}", level="warn")
    return None


def _bigmodel(text, tall):
    """CogVideoX-Flash of Zhipu, free on its own platform."""
    base, head = "https://open.bigmodel.cn/api/paas/v4", {"Authorization": "Bearer " + vault.get("bigmodel")}
    r = requests.post(base + "/videos/generations", headers=head, timeout=40, json={"model": "cogvideox-flash", "prompt": text[:500], "size": "1080x1920" if tall else "1920x1080", "with_audio": False})
    if r.status_code != 200:
        raise ValueError(f"{r.status_code} {_why(r)}")
    job = r.json()["id"]
    until = time.time() + 360
    while time.time() < until:
        stopper.pause(6)
        r = requests.get(f"{base}/async-result/{job}", headers=head, timeout=30)
        d = r.json()
        if d.get("task_status") == "SUCCESS":
            return requests.get(d["video_result"][0]["url"], timeout=120).content
        if d.get("task_status") == "FAIL" or r.status_code >= 400:
            raise ValueError("the film was refused")
    raise ValueError("it took longer than six minutes")


def _why(r):
    try:
        e = r.json().get("error") or r.json()
        return str(e.get("message") if isinstance(e, dict) else e)[:120]
    except ValueError:
        return ""


def _pollinations(text, ratio):
    """Pollinations, only a model its own list calls free: this never spends bought credit without being asked."""
    from urllib.parse import quote
    base, head = "https://gen.pollinations.ai", {"Authorization": "Bearer " + vault.get("pollinations")}
    r = requests.get(base + "/video/models", params={"free": "true"}, headers=head, timeout=25)
    r.raise_for_status()
    d = r.json()
    names = [(m.get("name") or m.get("id")) if isinstance(m, dict) else m for m in (d if isinstance(d, list) else d.get("data") or d.get("models") or [])]
    names = [n for n in names if n]
    if not names:
        raise ValueError("no free film model at the moment")
    r = requests.get(f"{base}/video/{quote(text[:600], safe='')}", params={"model": names[0], "duration": 5, "aspectRatio": ratio}, headers=head, timeout=300)
    if r.status_code != 200:
        raise ValueError(f"{r.status_code} {_why(r)}")
    return r.content


def picture_for(scene, w, h, visuals, used, cancel=None):
    """What is seen during one line. Films and AI films move; still pictures come only when the user chose them."""
    tall, tries = h >= w, []
    if visuals == "pictures":
        tries = [lambda: design.ai_picture(scene["show"], "story" if tall else "wide"), lambda: design.stock(scene["search"], tall), lambda: _photo(scene["search"], used)]
    else:
        film, made = (lambda: films.film_for(scene, w, h, used, cancel)), (lambda: ai_clip(scene["show"], w, h) if ai_ready() else None)
        tries = [made, film] if visuals == "ai" else [film, made]
    for t in tries:
        stopper.check()
        try:
            f = t()
            if f and (Path(f).suffix.lower() in director.FILMS or design.usable(f)):
                return Path(f)
        except stopper.Cancelled:
            raise
        except Exception as e:
            log(f"Pictures for the video: {str(e)[:120]}", level="warn")
    return None


def _photo(q, used):
    from .makers import photo
    for words in dict.fromkeys((q, " ".join(q.split()[:2]), q.split()[-1])):
        try:
            for x in photo(words, 3):
                if x["file"] not in used and design.usable(WORKSPACE / x["file"]):
                    used[x["file"]] = {"from": "Openverse", "by": x["by"]}
                    return WORKSPACE / x["file"]
        except ValueError:
            continue
    return None


def plain_ground(n, w, h):
    """When nothing was found: a quiet ground in the brand's colours, so the words still have a stage."""
    p = WORKSPACE / "Pictures" / f"ground {n + 1}.png"
    p.parent.mkdir(exist_ok=True)
    director._ground((design.brand().get("color") or "#12305c").lstrip("#"), w, h, p)
    return p


# ---- the whole film ----------------------------------------------------------------------
def _speak(scene, voice_id, path):
    from .voice import voice
    x, rate, words = voice.narrate(scene["say"], voice_id)
    x = np.asarray(x, np.float32)
    x = x if x.ndim == 1 else x.mean(1)
    loud = np.flatnonzero(np.abs(x) > .012)
    if not len(loud):
        raise ValueError("The voice service sent silence.")
    a, b = max(0, loud[0] - int(.05 * rate)), min(len(x), loud[-1] + int(.12 * rate))
    x = x[a:b] / max(.05, np.abs(x[a:b]).max()) * .85
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes((x * 32767).astype("<i2").tobytes())
    cut = a / rate
    return len(x) / rate, [(max(0, s - cut), max(.05, e - cut), w) for s, e, w in words]


def create(topic="", seconds=40, script="", language="", voice="", visuals="auto", style="auto", shape="vertical", captions="auto", music="auto", title="auto", name="", notes="", end_card=True, progress=False, cancel=None, _scenes_=None):
    """A finished film from a topic or a script. Returns the record of the edit."""
    if not (topic.strip() or script.strip() or _scenes_):
        raise ValueError("Say what the video should be about.")
    seconds = max(8, min(300, float(seconds or 40)))
    visuals = visuals if visuals in ("auto", "pictures", "ai") else "auto"
    job = director.Job(name or (topic or "My script")[:60])
    work = WORKSPACE / f".film-{time.time_ns()}"
    work.mkdir()
    try:
        w, h = director.SHAPES.get(shape) or director.SHAPES["vertical"]
        shape = shape if shape in director.SHAPES else "vertical"
        notes_ = []
        if _scenes_:
            plan = {"title": "", "style": None, "scenes": _scenes_}
        else:
            job.say("Writing the script", .02)
            plan = write(topic, seconds, script, language, notes)
        if not name and re.search(r"[A-Za-z]{3}", plan["title"] or ""):          # the file carries the title, not the request
            job.d["title"] = plan["title"]
        scenes = [dict(s) for s in plan["scenes"]][:60]
        job.say("Recording the voice", .06)
        for i, s in enumerate(scenes):                        # one after the other: free voice services do not like a crowd
            stopper.check()
            if cancel is not None and cancel.is_set():
                raise stopper.Cancelled()
            s["voice"] = str(work / f"v{i}.wav")
            s["length"], s["words"] = _speak(s, voice, s["voice"])
            s["length"] += .28 if i + 1 < len(scenes) else .6
            job.say(f"Recording the voice, line {i + 1} of {len(scenes)}", .06 + .1 * (i + 1) / len(scenes))
        want = [s for s in scenes if not s.get("file") or not (WORKSPACE / s["file"]).exists()]
        used, token, done = {}, stopper.current() or cancel, 0

        def find(s):
            with stopper.scope(token):
                return picture_for(s, w, h, visuals, used, token)
        drawn = []
        if visuals != "pictures":                              # a number or a list is drawn, not filmed
            drawn = [s for s in want if s is not scenes[0] and s.get("graphic") and motion.spec(s["graphic"], s)["kind"] != "icons"][:max(1, len(scenes) // 4)]
            want = [s for s in want if s not in drawn]
        if want:
            job.say("Finding films for every line" if visuals != "pictures" else "Finding pictures", .17)
            with ThreadPoolExecutor(2 if visuals == "ai" else 3) as pool:
                for s, f in zip(want, pool.map(find, want)):
                    done += 1
                    s["file"] = f.relative_to(WORKSPACE).as_posix() if f else ""
                    job.say(f"Films, {done} of {len(want)} lines", .17 + .17 * done / len(want))
        empty = [s for s in want if not s["file"]] if visuals != "pictures" else []
        if drawn or empty:
            job.say(f"Animating {len(drawn) + len(empty)} scenes", .3)
            todo = []
            for s in drawn + empty:
                s["file"] = motion.path().relative_to(WORKSPACE).as_posix()
                todo.append((motion.spec(s.get("graphic"), s, len(todo)), s["length"] + .4, WORKSPACE / s["file"]))
            try:
                motion.render(todo, w, h, token)
            except stopper.Cancelled:
                raise
            except Exception as e:
                log(f"Animated scenes: {str(e)[:160]}", level="warn")
                for s in drawn + empty:
                    s["file"] = ""
        if empty:
            notes_.append(f"For {len(empty)} of {len(scenes)} lines no fitting film was found; those are animated." + ("" if films.keys() else " Add the free Pexels key in the Video studio for real films."))
        bare = sum(not s.get("file") for s in scenes)
        for i, s in enumerate(scenes):
            if not s.get("file"):
                s["file"] = plain_ground(i, w, h).relative_to(WORKSPACE).as_posix()
        if bare:
            notes_.append(f"For {bare} of {len(scenes)} lines nothing to show was found. Add the free Pexels key in the Video studio for real films.")
        if visuals == "ai" and not any(Path(s["file"]).name.startswith("ai-") for s in scenes):
            notes_.append("No AI film could be made" + (" with the saved key; the Activity screen says why." if ai_ready() else ": no service for it is connected yet.") + " Real films and pictures were used.")
        o = {"brief": notes, "style": style, "shape": shape, "seconds": None, "captions": captions, "music": str(music or ""), "title": title if title not in ("auto", None) else plan["title"], "name_strip": "", "logo": True, "end_card": end_card, "progress": progress, "speed": 1.0, "parts": None, "music_volume": .13, "mute": False, "steady": False, "name": name or (job.d["title"] or "Film")[:50]}
        if o["style"] not in director.STYLES:
            o["style"] = plan["style"] if plan["style"] in director.STYLES else "punchy" if h > w else "clean"
        files = [str(WORKSPACE / s["file"]) for s in scenes]
        rec = director._direct(job, files, o, cancel, None, scenes)
        rec["notes"] += notes_
        real = len(scenes) - len(drawn) - len(empty) - bare
        if visuals != "pictures" and films.credits(used):
            notes_.append(films.credits(used))
            rec["notes"].append(notes_[-1])
        rec["done"] = ["script of " + str(sum(len(s["say"].split()) for s in scenes)) + " words", (f"{len(scenes)} scenes: {max(0, real)} with real film, {len(drawn) + len(empty)} animated" if visuals != "pictures" else f"{len(scenes)} scenes with pictures"), "spoken by a natural voice", *[d for d in rec["done"] if "cuts" not in d]]
        rec["scenes"] = [{k: s[k] for k in ("say", "show", "search", "also", "icons", "graphic", "file") if k in s} for s in scenes]
        rec["options"].update(topic=topic, voice=voice, visuals=visuals, language=language, made=True)
        from .config import store
        store.save_doc("edit", rec["id"], rec)
        director.publish("videos", videos=director.edits())
        job.end("done", f"Finished: {rec['seconds']:.0f} seconds", rec["file"])
        return rec
    except stopper.Cancelled:
        job.end("stopped", "Stopped")
        raise
    except Exception as e:
        job.end("stopped" if cancel is not None and cancel.is_set() else "failed", str(e)[:300])
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)


FIX = """You get the scenes of a video as JSON and a wish. Return only JSON {"title":"...","scenes":[...]} with the complete new list, in the same form. Change only what the wish asks for. Keep "file" for every scene whose picture still fits; leave "file" out where a new picture is needed. Keep the language and script of the lines unless the wish asks for another."""


def again(rec, new, cancel=None):
    """The same film with other choices. Lines and pictures that still fit are used again."""
    import json
    o, scenes, title = {**rec["options"], **{k: v for k, v in new.items() if v is not None}}, rec["scenes"], None
    wish = str(new.get("brief") or "").strip()
    old = str(rec["options"].get("brief") or "")
    wish = wish[len(old):].strip(" .") if old and wish.startswith(old) else wish
    secs = float(new.get("seconds") or 0)
    if secs and abs(secs - rec["seconds"]) > 3:
        wish = (wish + f". Make it about {secs:.0f} seconds long, that is about {secs * 2.35:.0f} spoken words").strip(". ")
    if wish:
        from .llm import llm, parse_json
        d = parse_json(llm.complete(f"Wish: {wish}\n\nTitle: {rec['title']}\nScenes: {json.dumps(scenes, ensure_ascii=False)}", FIX))
        got = _scenes(d or {})
        if not got:
            raise ValueError("The change could not be worked out. Say it in other words.")
        known = {s["file"] for s in scenes}
        for g, x in zip(got, [x for x in d["scenes"] if isinstance(x, dict) and str(x.get("say") or "").strip()]):
            if x.get("file") in known:
                g["file"] = x["file"]
        scenes, title = got, str(d.get("title") or "")[:60] or None
    if new.get("visuals") and new["visuals"] != rec["options"].get("visuals"):
        scenes = [{k: v for k, v in s.items() if k != "file"} for s in scenes]
    return create(topic=o.get("topic") or rec["title"], voice=o.get("voice") or "", visuals=o.get("visuals") or "auto", style=o["style"], shape=o["shape"], captions=o["captions"], music=o["music"], title=new.get("title") if new.get("title") not in (None, "auto") else title or rec["title"], name=o.get("name") or "", notes=o.get("brief") or "", end_card=o["end_card"], progress=o["progress"], language=o.get("language") or "", cancel=cancel, _scenes_=scenes)
