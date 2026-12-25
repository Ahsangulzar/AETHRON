"""Work that ends in a file: sheets, leads, posts and videos."""
import re
import subprocess
import threading
import time
from pathlib import Path

import requests

from . import system
from .bus import publish
from .config import WORKSPACE

UA = {"User-Agent": "AETHRON-Desktop/1.4 (personal assistant)"}


def _out(name, ending, folder=""):
    """A free file name inside the workspace; nothing is overwritten."""
    stem = re.sub(r"[^\w .-]", "", Path(str(name)).stem).strip()[:70] or time.strftime("file %Y-%m-%d %H.%M")
    where = WORKSPACE / folder if folder else WORKSPACE
    where.mkdir(parents=True, exist_ok=True)
    p, n = where / (stem + ending), 2
    while p.exists():
        p, n = where / f"{stem} {n}{ending}", n + 1
    return p


# ---- sheets ----------------------------------------------------------------------
def sheet(name, columns, rows):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    if not rows:
        raise ValueError("There are no rows to save.")
    wb = Workbook()
    ws = wb.active
    ws.title = "List"
    columns = [str(c) for c in columns]
    ws.append(columns)
    for r in rows:
        r = [r.get(c, "") for c in columns] if isinstance(r, dict) else list(r)
        ws.append([v if isinstance(v, (int, float)) else ("'" + str(v) if str(v)[:1] in "=@" else str(v)) for v in (r + [""] * len(columns))[:len(columns)]])
    for i, c in enumerate(ws[1], 1):
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="123A63")
        width = max(len(str(ws.cell(k, i).value or "")) for k in range(1, min(len(rows), 200) + 2))
        ws.column_dimensions[get_column_letter(i)].width = min(48, max(10, width + 2))
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(vertical="top", wrap_text=True)
    ws.freeze_panes, ws.auto_filter.ref = "A2", ws.dimensions
    p = _out(name, ".xlsx")
    wb.save(p)
    publish("files")
    return p


# ---- businesses --------------------------------------------------------------------
KINDS = {"restaurant": ["amenity=restaurant", "amenity=fast_food", "amenity=cafe"], "cafe": ["amenity=cafe"], "salon": ["shop=hairdresser", "shop=beauty"], "beauty": ["shop=beauty", "shop=hairdresser"], "barber": ["shop=hairdresser"],
         "dentist": ["amenity=dentist", "healthcare=dentist"], "clinic": ["amenity=clinic", "amenity=doctors"], "doctor": ["amenity=doctors", "amenity=clinic"], "pharmacy": ["amenity=pharmacy"], "gym": ["leisure=fitness_centre"],
         "repair": ["shop=car_repair", "craft=electronics_repair", "shop=mobile_phone"], "car": ["shop=car_repair", "shop=car"], "mechanic": ["shop=car_repair"], "plumber": ["craft=plumber"], "electrician": ["craft=electrician"],
         "hotel": ["tourism=hotel", "tourism=guest_house"], "school": ["amenity=school"], "academy": ["amenity=training", "office=educational_institution", "amenity=language_school"], "clothes": ["shop=clothes", "shop=boutique"], "boutique": ["shop=boutique", "shop=clothes"],
         "bakery": ["shop=bakery"], "grocery": ["shop=supermarket", "shop=convenience"], "furniture": ["shop=furniture"], "jewel": ["shop=jewelry"], "real estate": ["office=estate_agent"], "lawyer": ["office=lawyer"], "photograph": ["craft=photographer", "shop=photo"], "electronics": ["shop=electronics", "shop=mobile_phone"], "flower": ["shop=florist"], "tailor": ["shop=tailor", "craft=tailor"]}
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter"]


def businesses(kind, place, without_website=True, count=40):
    """Real businesses with phone numbers from OpenStreetMap. No key and no daily limit for this use."""
    g = requests.get("https://nominatim.openstreetmap.org/search", params={"q": place, "format": "json", "limit": 1}, headers=UA, timeout=15).json()
    if not g:
        raise ValueError(f"No place called {place} was found.")
    s, n, w, e = (float(x) for x in g[0]["boundingbox"])
    if (n - s) * (e - w) > 6:
        raise ValueError(f"{place} is too large. Name a city, for example Lahore or Houston.")
    low = kind.lower()
    tags = next((v for k, v in KINDS.items() if k in low), None)
    if not tags:
        tags = ["shop", "craft", "office=company"] if re.search(r"any|all|local|small|business", low) else [f'name~"{re.sub(r"[^a-zA-Z0-9 ]", "", kind)}",i']
    box = f"({s},{w},{n},{e})"
    q = "".join(f'nwr[{t if "~" in t else chr(34) + t.replace("=", chr(34) + "=" + chr(34)) + chr(34)}]["name"]{p}{box};' for t in tags for p in ('["phone"]', '["contact:phone"]', '["contact:mobile"]'))
    data, why = None, ""
    for url in OVERPASS:
        try:
            r = requests.post(url, data={"data": f"[out:json][timeout:40];({q});out center tags {min(400, count * 6)};"}, headers=UA, timeout=50)
            r.raise_for_status()
            data = r.json()
            break
        except (requests.RequestException, ValueError) as err:
            why = type(err).__name__
    if data is None:
        raise ValueError(f"The map service did not answer ({why}). Use web_search or the browser with Google Maps instead.")
    out, seen = [], set()
    for x in data.get("elements", []):
        t = x.get("tags", {})
        site = t.get("website") or t.get("contact:website") or t.get("url") or ""
        social = [k for k in ("facebook", "instagram") if t.get("contact:" + k) or t.get(k)]
        phone = t.get("phone") or t.get("contact:phone") or t.get("contact:mobile") or ""
        key = (t.get("name", "").lower(), phone)
        if (without_website and site) or key in seen:
            continue
        seen.add(key)
        out.append({"name": t.get("name", ""), "phone": phone.split(";")[0].strip(), "type": (t.get("shop") or t.get("amenity") or t.get("craft") or t.get("office") or "").replace("_", " "),
                    "address": ", ".join(v for v in (t.get("addr:housenumber", "") + " " + t.get("addr:street", ""), t.get("addr:suburb", ""), t.get("addr:city", "") or place) if v.strip()).strip(), "website": site, "social": ", ".join(social) or "none listed", "email": t.get("email") or t.get("contact:email") or ""})
    out.sort(key=lambda b: (b["social"] != "none listed", not b["address"]))
    return out[:count]


# ---- pictures ------------------------------------------------------------------------
def photo(query, count=1):
    """Free photos that may be used, from Openverse. Returns files and who made them."""
    r = requests.get("https://api.openverse.org/v1/images/", params={"q": query, "license_type": "commercial,modification", "page_size": 12, "size": "large"}, headers=UA, timeout=20)
    r.raise_for_status()
    out = []
    for x in r.json().get("results", []):
        if len(out) >= count:
            break
        try:
            b = requests.get(x["url"], headers=UA, timeout=25)
            if b.status_code == 200 and b.headers.get("content-type", "").startswith("image/") and len(b.content) < 15_000_000:
                p = _out(query, ".png" if "png" in b.headers["content-type"] else ".jpg", "Pictures")
                p.write_bytes(b.content)
                out.append({"file": str(p.relative_to(WORKSPACE)).replace("\\", "/"), "by": x.get("creator") or "unknown", "license": f"{x.get('license', '')} {x.get('license_version', '')}".strip()})
        except (requests.RequestException, OSError):
            continue
    if not out:
        raise ValueError("No free photo was found for this. Try simpler words, or design without a photo.")
    return out


def design(name, page, width=1080, height=1350):
    """Turns HTML and CSS into a finished picture, with the user's own Edge or Chrome in the background."""
    from playwright.sync_api import sync_playwright
    width, height = max(200, min(2400, int(width))), max(200, min(3200, int(height)))
    doc = page if re.search(r"<html|<body", page, re.I) else f"<!doctype html><meta charset=utf-8><style>*{{box-sizing:border-box}}body{{margin:0;width:{width}px;height:{height}px;overflow:hidden;font-family:'Segoe UI',sans-serif}}</style>{page}"
    tmp, out = WORKSPACE / f".design-{time.time_ns()}.html", _out(name, ".png", "Designs")
    tmp.write_text(doc, "utf-8")
    box = {}

    def go():
        try:
            with sync_playwright() as pw:
                b, why = None, ""
                for ch in ("msedge", "chrome", None):
                    try:
                        b = pw.chromium.launch(headless=True, **({"channel": ch} if ch else {}))
                        break
                    except Exception as e:
                        why = str(e).splitlines()[0]
                if not b:
                    raise ValueError("Edge or Chrome could not be started: " + why[:120])
                pg = b.new_page(viewport={"width": width, "height": height}, java_script_enabled=False)
                pg.goto(tmp.as_uri(), wait_until="load", timeout=30000)
                pg.wait_for_timeout(300)
                pg.screenshot(path=str(out))
                b.close()
        except Exception as e:
            box["error"] = str(e).splitlines()[0][:200]
    t = threading.Thread(target=go, daemon=True)            # the library needs a thread of its own
    t.start()
    t.join(70)
    tmp.unlink(missing_ok=True)
    if not out.exists():
        raise ValueError("The design could not be drawn. " + box.get("error", "It took too long."))
    keep = out.with_suffix(".html")
    keep.write_text(doc, "utf-8")
    publish("files")
    return out


# ---- video ------------------------------------------------------------------------------
def ffmpeg_exe():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        import shutil
        exe = shutil.which("ffmpeg")
        if exe:
            return exe
        raise ValueError("The video tool is not installed. Run the AETHRON installer again.") from None


def _ff(args, timeout=900, cancel=None):
    r = system._collect([ffmpeg_exe(), "-hide_banner", "-nostdin", *map(str, args)], WORKSPACE, timeout, cancel)
    if r["code"]:
        raise ValueError("The video tool stopped: " + " ".join(r["output"].splitlines()[-3:])[-300:])
    return r["output"]


def probe(path):
    out = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, **system.NOWIN).stderr
    d = re.search(r"Duration: (\d+):(\d+):([\d.]+)", out)
    v = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", out)
    if not d:
        raise ValueError("This file could not be read as a video.")
    return {"seconds": round(int(d[1]) * 3600 + int(d[2]) * 60 + float(d[3]), 2), "width": int(v[1]) if v else 0, "height": int(v[2]) if v else 0, "sound": "Audio:" in out}


SHAPES = {"vertical": (1080, 1920), "square": (1080, 1080), "portrait": (1080, 1350), "wide": (1920, 1080)}


def _filter_path(p):
    return str(p).replace("\\", "/").replace(":", "\\:").replace("'", r"\'")


def edit_video(files, name="", parts=None, shape="", captions=False, music="", music_volume=0.18, title="", speed=1.0, mute=False, cut_silence=False, cancel=None):
    """Cut, join, reshape, caption, add music and a title in one go. The originals are never changed."""
    clips = [{"file": f} for f in files] if not parts else [{"file": p.get("file") or files[0], "start": p.get("start", 0), "end": p.get("end")} for p in parts]
    work = WORKSPACE / f".video-{time.time_ns()}"
    work.mkdir()
    try:
        first = probe(clips[0]["file"])
        w, h = SHAPES.get(shape) or ((first["width"] or 1280) // 2 * 2, (first["height"] or 720) // 2 * 2)
        done = []
        for i, c in enumerate(clips):
            info, out = probe(c["file"]), work / f"{i}.mp4"
            cutting = [] if c.get("start") in (None, 0) and not c.get("end") else ["-ss", c.get("start") or 0] + (["-to", c["end"]] if c.get("end") else [])
            still = Path(c["file"]).suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
            vf = f"[0:v]split[a][b];[a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=24:4,eq=brightness=-0.12[bg];[b]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30,setpts=PTS/{speed}[v]"
            sound = info["sound"] and not mute and not still
            args = ["-y", *(["-loop", 1, "-t", 4] if still else cutting), "-i", c["file"]]
            if not sound:
                args += ["-f", "lavfi", "-t", 36000, "-i", "anullsrc=r=48000:cl=stereo"]
            af = f"[0:a]atempo={min(2.0, max(0.5, speed))},aresample=48000[au]" if sound else "[1:a]anull[au]"
            _ff([*args, "-filter_complex", vf + ";" + af, "-map", "[v]", "-map", "[au]", "-shortest", "-c:v", "libx264", "-preset", "veryfast", "-crf", 20, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ac", 2, out], cancel=cancel)
            done.append(out)
        if cut_silence:
            done = _tighten(done, work, cancel)
        (work / "list.txt").write_text("".join(f"file '{p.as_posix()}'\n" for p in done), "utf-8")
        whole = work / "whole.mp4"
        _ff(["-y", "-f", "concat", "-safe", 0, "-i", work / "list.txt", "-c", "copy", whole], cancel=cancel)
        filters = []
        if captions:
            srt = work / "c.srt"
            n = write_srt(whole, srt)
            if n:
                size = 13 if h > w else 16
                filters.append(f"subtitles=filename='{_filter_path(srt)}':force_style='Fontname=Segoe UI Semibold,Fontsize={size},PrimaryColour=&H00FFFFFF,OutlineColour=&H00101010,BorderStyle=1,Outline=2,Shadow=0,Alignment=2,MarginV={70 if h > w else 30}'")
        if title:
            t = work / "t.srt"
            t.write_text(f"1\n00:00:00,000 --> 00:00:03,500\n{title}\n", "utf-8")
            filters.append(f"subtitles=filename='{_filter_path(t)}':force_style='Fontname=Segoe UI Semibold,Fontsize={18 if h > w else 24},PrimaryColour=&H00FFFFFF,OutlineColour=&H00101010,BorderStyle=1,Outline=3,Alignment=6,MarginV=40'")
        final = _out(name or Path(files[0]).stem + " edited", ".mp4", "Videos")
        args = ["-y", "-i", whole]
        if music:
            args += ["-stream_loop", -1, "-i", music]
        vf = ",".join(filters) or "null"
        graph = f"[0:v]{vf}[v]" + (f";[1:a]volume={float(music_volume)}[m];[0:a][m]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]" if music else ";[0:a]anull[a]")
        _ff([*args, "-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", 20, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-shortest", final], cancel=cancel)
        publish("files")
        return final, probe(final)
    finally:
        import shutil
        shutil.rmtree(work, ignore_errors=True)


def _tighten(clips, work, cancel):
    """Leaves out pauses longer than 0.7 seconds."""
    out = []
    for i, c in enumerate(clips):
        text = _ff(["-i", c, "-af", "silencedetect=noise=-34dB:d=0.7", "-f", "null", "-"], cancel=cancel)
        starts, ends = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", text)], [float(x) for x in re.findall(r"silence_end: ([\d.]+)", text)]
        length, at, keep = probe(c)["seconds"], 0.0, []
        for a, b in zip(starts, ends + [length]):
            if a - at > 0.25:
                keep.append((max(0, at - 0.08), a + 0.12))
            at = b
        if length - at > 0.25:
            keep.append((max(0, at - 0.08), length))
        if not keep:
            out.append(c)
        for n, (a, b) in enumerate(keep):
            p = work / f"{i}-{n}.mp4"
            _ff(["-y", "-ss", round(a, 2), "-to", round(b, 2), "-i", c, "-c:v", "libx264", "-preset", "veryfast", "-crf", 20, "-c:a", "aac", "-b:a", "160k", p], cancel=cancel)
            out.append(p)
    return out


def write_srt(video, srt):
    from .voice import voice
    wav = Path(srt).with_suffix(".mp3")
    _ff(["-y", "-i", video, "-vn", "-ac", 1, "-ar", 16000, "-b:a", "48k", wav])
    segs = voice.segments(wav.read_bytes(), probe(video)["seconds"])

    def stamp(t):
        return f"{int(t // 3600):02}:{int(t // 60 % 60):02}:{int(t % 60):02},{int(t % 1 * 1000):03}"
    Path(srt).write_text("".join(f"{i}\n{stamp(a)} --> {stamp(b)}\n{t}\n\n" for i, (a, b, t) in enumerate(segs, 1)), "utf-8")
    return len(segs)


