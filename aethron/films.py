"""Moving pictures for a script: real films from free libraries, several shots for a sentence, chosen by looking at them."""
import io
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from . import stopper
from .config import WORKSPACE, log, vault
from .makers import UA, _ff, _out, probe


def keys():
    return [k for k in ("pexels", "pixabay") if vault.get(k)]


def _pexels(q, tall):
    key = vault.get("pexels")
    if not key:
        return []
    r = requests.get("https://api.pexels.com/v1/videos/search", params={"query": q[:95], "orientation": "portrait" if tall else "landscape", "size": "small", "per_page": 12}, headers={"Authorization": key}, timeout=15)
    if r.status_code != 200:
        raise ValueError(f"Pexels: {'the key was refused' if r.status_code in (401, 403) else 'the hourly limit is reached' if r.status_code == 429 else r.status_code}")
    out = []
    for x in r.json().get("videos", []):
        files = [f for f in x.get("video_files", []) if f.get("file_type") == "video/mp4" and min(f.get("width") or 0, f.get("height") or 0) >= 640]
        if files and x.get("duration", 0) >= 3:
            f = min(files, key=lambda f: abs(min(f["width"], f["height"]) - 1080))
            out.append({"id": f"px{x['id']}", "from": "Pexels", "page": x.get("url", ""), "by": (x.get("user") or {}).get("name", ""), "url": f["link"], "w": f["width"], "h": f["height"], "secs": x["duration"], "thumb": x.get("image", "")})
    return out


def _pixabay(q, tall):
    key = vault.get("pixabay")
    if not key:
        return []
    r = requests.get("https://pixabay.com/api/videos/", params={"key": key, "q": q[:95], "safesearch": "true", "per_page": 20, "order": "popular"}, headers=UA, timeout=15)
    if r.status_code != 200:
        raise ValueError(f"Pixabay: {'the key was refused' if r.status_code in (400, 401, 403) else r.status_code}")
    out = []
    for x in r.json().get("hits", []):
        kinds = [x["videos"][k] for k in ("large", "medium", "small") if x["videos"].get(k, {}).get("url")]
        v = next((k for k in kinds if k.get("size", 0) < 60_000_000 and max(k["width"], k["height"]) <= 2000), kinds[-1] if kinds else None)
        if v and x.get("duration", 0) >= 3:
            out.append({"id": f"pb{x['id']}", "from": "Pixabay", "page": x.get("pageURL", ""), "by": x.get("user", ""), "url": v["url"], "w": v["width"], "h": v["height"], "secs": x["duration"], "thumb": v.get("thumbnail", "")})
    return out


def _commons(q, tall):
    """Wikimedia Commons needs no key. Only films whose licence allows changes without conditions on the result."""
    r = requests.get("https://commons.wikimedia.org/w/api.php", headers=UA, timeout=15, params={"action": "query", "format": "json", "generator": "search", "gsrsearch": f"filetype:video {q}", "gsrnamespace": 6, "gsrlimit": 12,
                     "prop": "videoinfo", "viprop": "url|size|mime|extmetadata|derivatives", "viurlwidth": 480})
    r.raise_for_status()
    out = []
    for x in ((r.json().get("query") or {}).get("pages") or {}).values():
        v = (x.get("videoinfo") or [{}])[0]
        meta = v.get("extmetadata") or {}
        lic = (meta.get("LicenseShortName") or {}).get("value", "")
        if not re.match(r"(?:public domain|cc0|pd\b|cc by \d)", lic, re.I) or not 3 <= float(v.get("duration") or 0) <= 900 or min(v.get("width") or 0, v.get("height") or 0) < 700:
            continue
        d = [k for k in v.get("derivatives") or [] if k.get("src") and 700 <= min(k.get("width") or 0, k.get("height") or 0) <= 1100]
        f = d[0] if d else {"src": v["url"], "width": v["width"], "height": v["height"]}
        out.append({"id": f"wm{x['pageid']}", "from": "Wikimedia Commons", "page": v.get("descriptionurl", ""), "by": re.sub(r"<[^>]+>", "", (meta.get("Artist") or {}).get("value", ""))[:60] + f" ({lic})", "url": f["src"], "w": f["width"], "h": f["height"], "secs": float(v["duration"]), "thumb": v.get("thumburl", ""), "title": x.get("title", "")})
    return out


def search(queries, tall):
    """Films for several ways to say the same thing, best sources first."""
    out, seen, bad = [], set(), []
    for q in dict.fromkeys(q.strip() for q in queries if q and q.strip()):
        for fn in (_pexels, _pixabay):
            stopper.check()
            try:
                for x in fn(q, tall):
                    if x["id"] not in seen:
                        seen.add(x["id"])
                        out.append(x)
            except (requests.RequestException, ValueError, KeyError) as e:
                bad.append(str(e)[:120] if isinstance(e, ValueError) else type(e).__name__)
        if len(out) >= 9:
            break
    if not out:
        for q in list(dict.fromkeys(queries))[:2]:
            try:
                out += [x for x in _commons(q, tall) if x["id"] not in seen]
            except Exception as e:
                bad.append(type(e).__name__)
    if bad:
        log("Films: " + "; ".join(dict.fromkeys(bad)), level="warn")
    out.sort(key=lambda x: (x["h"] > x["w"]) != tall)              # stable: upright ones first when upright is wanted
    return out


def choose(scene, found, need):
    """Looks at the small pictures and takes the films that really show the sentence. Returns the best first."""
    from .llm import llm, parse_json
    found = found[:9]
    if len(found) < 2 and all(x["from"] != "Wikimedia Commons" for x in found):
        return found
    from PIL import Image, ImageDraw, ImageOps

    def get(x):
        try:
            return ImageOps.pad(Image.open(io.BytesIO(requests.get(x["thumb"], headers=UA, timeout=10).content)).convert("RGB"), (300, 300))
        except Exception:
            return None
    with ThreadPoolExecutor(5) as pool:
        pics = list(pool.map(get, found))
    sheet, shown = Image.new("RGB", (900, 900)), []
    for i, p in enumerate(pics):
        if p:
            shown.append(i)
            sheet.paste(p, (i % 3 * 300, i // 3 * 300))
            d = ImageDraw.Draw(sheet)
            d.rectangle((i % 3 * 300, i // 3 * 300, i % 3 * 300 + 44, i // 3 * 300 + 40), fill="black")
            d.text((i % 3 * 300 + 12, i // 3 * 300 + 4), str(i + 1), fill="white", font_size=28)
    by_title = [x for x in found if x["from"] != "Wikimedia Commons" or any(len(w) > 3 and w in x.get("title", "").lower() for w in scene["search"].lower().split())]
    if not shown or not llm.order():
        return by_title
    from . import system
    try:
        m = llm.chat([{"role": "user", "content": [
            {"type": "text", "text": f"These numbered pictures are films. A video says: \"{scene['say']}\" and should show: {scene['show']}\nReturn only JSON {{\"best\":[numbers]}}: up to {need + 1} films that show this, the best first. Leave out films that do not fit the sentence, look old, or carry text or a logo. None fits: {{\"best\":[]}}."},
            {"type": "image_url", "image_url": {"url": system.jpeg_url(sheet, 78)}}]}], need_vision=True, max_tokens=500)
        d = parse_json(m.get("content") or "")
        best = [int(n) - 1 for n in d["best"] if 0 < int(n) <= len(found)]
        return [found[i] for i in dict.fromkeys(best)]
    except stopper.Cancelled:
        raise
    except Exception as e:
        log(f"The films could not be looked at ({str(e)[:80] or type(e).__name__}); taking the best matches.", level="warn")
        return by_title


def load(x):
    p = _out(f"{x['from']} {x['id']}", Path(x["url"].split("?")[0]).suffix.lower() if Path(x["url"].split("?")[0]).suffix.lower() in (".mp4", ".webm", ".ogv", ".mov") else ".mp4", "Footage")
    old = next((q for q in p.parent.glob(f"{x['from']} {x['id']}.*") if q.stat().st_size > 20000), None)
    if old:
        return old
    with requests.get(x["url"], headers=UA, timeout=60, stream=True) as d:
        d.raise_for_status()
        with p.open("wb") as f:
            for chunk in d.iter_content(1 << 18):
                stopper.check()
                f.write(chunk)
    return p


def shots(clips, seconds, w, h, out, cancel=None):
    """Joins several films to one piece of exactly the length of the sentence: a cut every two seconds or so."""
    n = max(1, min(4, round(seconds / 2.1)))
    info = [probe(c) for c in clips]
    each, args, graph = seconds / n, [], []
    for i in range(n):
        k = i % len(clips)
        turn, length = i // len(clips), info[k]["seconds"]
        room = max(0, length - each - .1)
        start = min(room, room * (.12 + .38 * turn))                     # the same film again: another moment of it
        args += ["-ss", round(start, 2), "-t", round(each + .3, 2), *(["-stream_loop", -1] if length < each + .3 else []), "-i", clips[k]]
        graph.append(f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=increase:flags=bicubic,crop={w}:{h},fps=30,setsar=1,format=yuv420p,tpad=stop_mode=clone:stop_duration=2,trim=duration={each:.4f},setpts=PTS-STARTPTS[v{i}]")
    _ff(["-y", *args, "-filter_complex", ";".join(graph) + ";" + "".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[v]", "-map", "[v]", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", 16, out], cancel=cancel)
    return out


def film_for(scene, w, h, used, cancel=None):
    """A moving picture for one sentence, made of real films. None when nothing fits."""
    tall, secs = h > w, scene["length"] + .5
    need = max(1, min(4, round(secs / 2.1)))
    found = [x for x in search([scene["search"], scene.get("also", ""), " ".join(scene["search"].split()[:2])], tall) if x["id"] not in used]
    if not found:
        return None
    clips = []
    for x in choose(scene, found, need):
        if len(clips) >= min(need, 3):
            break
        if x["id"] in used:
            continue
        used[x["id"]] = x
        try:
            p = load(x)
            probe(p)
            clips.append(p)
        except stopper.Cancelled:
            raise
        except Exception as e:
            used.pop(x["id"], None)
            log(f"A film could not be loaded: {str(e)[:100]}", level="warn")
    if not clips:
        return None
    out = WORKSPACE / "Footage" / f"scene-{time.time_ns()}.mp4"
    out.parent.mkdir(exist_ok=True)
    return shots(clips, secs, w, h, out, cancel)


def credits(used):
    who = {}
    for x in used.values():
        who.setdefault(x["from"], []).append(x["by"])
    return "; ".join(f"Films from {k}: {', '.join(dict.fromkeys(b for b in v if b))}" for k, v in who.items())
