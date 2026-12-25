"""The video editor: watches and listens first, plans like an editor, then cuts, frames, grades, captions and mixes.

A finished edit is kept as a plan, so a later wish ("other title", "faster", "no music") changes the plan and renders again
from the originals. The originals are never changed."""
import json
import re
import shutil
import threading
import time
import wave
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from . import stopper
from .bus import publish
from .config import WORKSPACE, new_id, store
from .makers import SHAPES, _ff, _filter_path, _out, probe

FPS = 30
FONTS = Path(__file__).parent / "ui" / "fonts" / "video"
STILLS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
FILMS = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mpg", ".mpeg", ".3gp", ".wmv")
FILLERS = {"um", "umm", "uh", "uhh", "uhm", "erm", "er", "hmm", "mmm", "ah", "ahh", "eh"}

# grade: contrast, saturation, warmth, extra filters. caption: font, size against the width, capitals, words at a time, box
STYLES = {
    "punchy": dict(name="Punchy", about="Fast cuts, zooms and big captions for reels", grade=(1.08, 1.18, .02, "unsharp=5:5:0.5"), font="AeAnton", size=.135, caps=True, group=3, box=False, zoom=(1.0, 1.13), trans="zoomin", trans_len=.3, music="upbeat", sweep=True),
    "clean": dict(name="Clean", about="Calm and clear, for business and teaching", grade=(1.03, 1.06, .0, "unsharp=5:5:0.35"), font="AeOutfit", size=.078, caps=False, group=5, box=True, zoom=(1.0, 1.07), trans="fade", trans_len=.35, music="calm", sweep=False),
    "cinematic": dict(name="Cinematic", about="Film colours and soft transitions, for places and products", grade=(1.1, .94, .0, "colorbalance=rs=-.05:bs=.07:rh=.06:bh=-.05,curves=all='0/0.02 0.25/0.22 0.75/0.79 1/0.98'"), font="AeOutfit", size=.07, caps=False, group=6, box=False, zoom=(1.0, 1.06), trans="fade", trans_len=.6, music="cinematic", sweep=False),
    "warm": dict(name="Warm", about="Soft and friendly, for food, family and lifestyle", grade=(1.02, 1.1, .05, "unsharp=5:5:0.3"), font="AeFraunces", size=.084, caps=False, group=4, box=False, zoom=(1.0, 1.08), trans="smoothleft", trans_len=.4, music="calm", sweep=False),
}
URDU = re.compile(r"[\u0600-\u06ff]")


# ---- watching and listening ----------------------------------------------------------
def facts(path):
    """What the file is, with phone rotation and HDR taken into account."""
    if Path(path).suffix.lower() in STILLS:
        from PIL import Image
        with Image.open(path) as im:
            return {"seconds": 0.04, "width": im.width, "height": im.height, "sound": False, "hdr": False, "still": True}
    info = probe(path)
    out = _raw_info(path)
    turn = re.search(r"rotation of (-?[\d.]+)", out)
    if turn and round(abs(float(turn[1]))) % 180 == 90:
        info["width"], info["height"] = info["height"], info["width"]
    info["hdr"] = bool(re.search(r"arib-std-b67|smpte2084", out))
    info["still"] = False
    return info


def _raw_info(path):
    import subprocess

    from . import system
    from .makers import ffmpeg_exe
    return subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, **system.NOWIN).stderr


def frames(path, info, work, start=0, end=None, cancel=None):
    """Small colour frames over the whole length, for judging the picture: (frames, how many a second)."""
    span = (end or info["seconds"]) - start
    rate = 5 if span < 240 else 2 if span < 1200 else .5
    w = 96
    h = max(2, round(w * info["height"] / max(1, info["width"]) / 2) * 2)
    raw = work / f"look-{time.time_ns()}.raw"
    cut = ["-ss", start, "-t", span] if not info["still"] else []
    _ff(["-y", *cut, "-i", path, "-an", "-vf", f"fps={rate if not info['still'] else 1},scale={w}:{h}:flags=area", *(["-frames:v", 1] if info["still"] else []), "-pix_fmt", "rgb24", "-f", "rawvideo", raw], cancel=cancel)
    data = np.fromfile(raw, np.uint8)
    raw.unlink()
    n = data.size // (w * h * 3)
    return data[:n * w * h * 3].reshape(n, h, w, 3), rate


def subject(pics):
    """Where the person or thing of interest is: (x, y, how sure), from skin tones, detail and movement."""
    if not len(pics):
        return .5, .45, 0
    f = pics[:: max(1, len(pics) // 24)].astype(np.float32)
    r, g, b = f[..., 0], f[..., 1], f[..., 2]
    skin = ((r > 70) & (r > g * 1.08) & (g > b * .95) & (r - b > 18) & (r - b < 130) & (r < 250)).astype(np.float32)
    grey = f.mean(-1)
    detail = np.abs(np.diff(grey, axis=2, prepend=grey[:, :, :1])) + np.abs(np.diff(grey, axis=1, prepend=grey[:, :1]))
    move = np.abs(np.diff(grey, axis=0)).mean(0) if len(f) > 1 else np.zeros(grey.shape[1:])
    weight = (skin * (detail + 4)).mean(0) * 1.6 + detail.mean(0) * .35 + move * 1.2
    weight = np.clip(weight - np.percentile(weight, 70), 0, None)
    if weight.sum() <= 0:
        return .5, .45, 0
    h, w = weight.shape
    cols, rows = weight.sum(0), weight.sum(1)
    x, y = float((cols * np.arange(w)).sum() / cols.sum() / (w - 1)), float((rows * np.arange(h)).sum() / rows.sum() / (h - 1))
    spread = float(np.sqrt((cols * (np.arange(w) / (w - 1) - x) ** 2).sum() / cols.sum()))
    return x, y, max(0, min(1, 1.5 - spread * 6.5))


def correction(pics):
    """Small, safe repairs to light and white balance: ffmpeg filter text."""
    f = pics[:: max(1, len(pics) // 20)].astype(np.float32).reshape(-1, 3) / 255
    if not len(f):
        return ""
    mid = f[(f.mean(1) > .1) & (f.mean(1) < .92)]
    luma = float(np.median(f @ np.array([.299, .587, .114], np.float32)))
    gamma = float(np.clip(1 + (.44 - luma) * .7, .9, 1.28))
    gains = np.ones(3)
    if len(mid) > 200:
        flat = mid[(mid.max(1) - mid.min(1)) < .22]          # near-grey parts tell the light, bright colours do not
        if len(flat) > 200:
            m = flat.mean(0)
            gains = np.clip(1 + (m.mean() / np.maximum(m, .02) - 1) * .5, .94, 1.06)
    out = [] if abs(gamma - 1) < .02 else [f"eq=gamma={gamma:.3f}"]
    if np.abs(gains - 1).max() > .012:
        out.append("colorchannelmixer=rr={:.3f}:gg={:.3f}:bb={:.3f}".format(*gains))
    return ",".join(out)


def shots_of(pics, rate, start=0.0):
    """The camera shots in a film with a score each: sharp, well lit and gently moving is good, black or shaky is not."""
    if len(pics) < 2:
        return []
    grey = pics.astype(np.float32).mean(-1)
    diff = np.abs(np.diff(grey, axis=0)).mean((1, 2))
    limit = max(18, float(np.median(diff)) * 5)
    cuts = [0, *[i + 1 for i, d in enumerate(diff) if d > limit], len(grey)]
    out = []
    for a, b in zip(cuts, cuts[1:]):
        if b - a < max(2, rate * .5):
            continue
        g = grey[a:b]
        sharp = float((np.abs(np.diff(g, axis=2)).mean((1, 2))).mean())
        move = float(diff[a:b - 1].mean()) if b - a > 1 else 0
        light = float(g.mean())
        score = min(sharp, 14) / 14 + (.35 if .4 < move < 7 else -.2 if move > 12 else 0) - (1 if light < 16 or light > 242 else 0)
        out.append({"start": start + a / rate, "end": start + b / rate, "score": round(score, 3)})
    return out


def quiet_parts(path, start, end, work, cancel=None):
    """Pauses in the sound, measured against how loud this recording really is."""
    pcm = work / "s.raw"
    _ff(["-y", "-ss", start, "-t", end - start, "-i", path, "-vn", "-ac", 1, "-ar", 8000, "-af", "highpass=f=90", "-f", "s16le", pcm], cancel=cancel)
    x = np.fromfile(pcm, np.int16).astype(np.float32) / 32768
    pcm.unlink()
    step = 160
    n = len(x) // step
    if n < 10:
        return []
    level = 20 * np.log10(np.sqrt((x[:n * step].reshape(n, step) ** 2).mean(1)) + 1e-6)
    loud, floor = np.percentile(level, 92), np.percentile(level, 8)
    if loud < -52 or loud - floor < 10:
        return []                                             # silence throughout, or music and noise without pauses
    still, out, at = level < max(floor + 4, loud - 27), [], None
    for i, s in enumerate([*still, False]):
        if s and at is None:
            at = i
        elif not s and at is not None:
            if (i - at) * step / 8000 >= .3:
                out.append((start + at * step / 8000, start + i * step / 8000))
            at = None
    return out


def listen(path, info, work, start, end, cancel=None):
    """Words with times. Empty when there is no speech service or no speech."""
    if not info["sound"]:
        return []
    from .voice import voice
    out, at = [], start
    while at < end - .2:                                      # services take about 25 MB; ten minutes a piece stays far below
        stopper.check()
        till = min(end, at + 600)
        mp3 = work / "s.mp3"
        _ff(["-y", "-ss", at, "-t", till - at, "-i", path, "-vn", "-ac", 1, "-ar", 16000, "-b:a", "48k", mp3], cancel=cancel)
        out += [(a + at, min(b + at, till), w) for a, b, w in voice.words(mp3.read_bytes()) if b > a]
        at = till
    return out


def beats(path, work, cancel=None):
    """The beat of a piece of music: times in seconds."""
    raw = work / "m.raw"
    _ff(["-y", "-t", 180, "-i", path, "-vn", "-ac", 1, "-ar", 11025, "-f", "s16le", raw], cancel=cancel)
    x = np.fromfile(raw, np.int16).astype(np.float32) / 32768
    raw.unlink()
    hop, win = 256, 512
    n = (len(x) - win) // hop
    if n < 200:
        return []
    spec = np.abs(np.fft.rfft(np.lib.stride_tricks.sliding_window_view(x, win)[::hop][:n] * np.hanning(win), axis=1))[:, :90]
    flux = np.clip(np.diff(np.log1p(spec * 20), axis=0), 0, None).sum(1)
    flux = flux - np.convolve(flux, np.ones(43) / 43, "same")
    rate = 11025 / hop
    lags = np.arange(int(rate * 60 / 170), int(rate * 60 / 70))
    power = np.array([(flux[:-k] * flux[k:]).mean() * np.exp(-.5 * (np.log2(60 * rate / k / 115) / .8) ** 2) for k in lags])
    k = int(lags[power.argmax()])
    phase = int(np.argmax([flux[p::k].sum() for p in range(k)]))
    out, at = [], phase
    while at < len(flux):                                     # follow the player: each beat may move a little
        a = max(0, at - k // 8)
        at = a + int(flux[a:at + k // 8 + 1].argmax())
        out.append(at / rate)
        at += k
    return out


# ---- planning ------------------------------------------------------------------------
def sentences(words):
    """Spoken words in lines that make sense on their own."""
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        gap = words[i + 1][0] - w[1] if i + 1 < len(words) else 9
        if gap > .75 or w[2][-1:] in ".?!\u06d4\u061f" and len(cur) > 2 or len(cur) >= 24 or len(cur) >= 14 and (gap > .25 or w[2][-1:] in ",\u060c"):
            out.append(cur)
            cur = []
    return out


PLAN = """You are a senior video editor. You get the numbered lines spoken in a recording. Decide the edit.
Return only JSON: {"keep":[line numbers in order], "hook": line number of the strongest opening or null, "title": "3 to 6 words for the first seconds", "emphasis": ["up to 12 single words from the lines that deserve colour"], "strong": [line numbers that deserve a closer picture], "cutaways": [{"line": n, "file": index of an extra picture that fits this line}], "style": "punchy|clean|cinematic|warm", "why": "one short sentence about your choices"}
Rules: leave out false starts, repeated takes (keep the last good one), off-topic talk and "is it recording". Never keep a line that only makes sense with one you removed. Keep the speaker's meaning. The title uses the language and script of the lines and promises only what the video says."""


def think(lines, brief, seconds, extras):
    """The edit chosen by an AI, or {} when none is connected."""
    from .llm import llm, parse_json
    text = "\n".join(f"{i}. ({x[-1][1] - x[0][0]:.1f}s) " + " ".join(w[2] for w in x) for i, x in enumerate(lines))[:24000]
    want = f"The finished video should be about {seconds:.0f} seconds; choose lines whose lengths add up to that." if seconds else "Keep everything that is good."
    ask = f"What the user wants: {brief or 'a professional edit'}\n{want}\nExtra pictures and clips: " + (", ".join(f"{i}: {Path(p).stem}" for i, p in enumerate(extras)) or "none") + "\n\nLines:\n" + text
    try:
        p = parse_json(llm.complete(ask, PLAN))
        return p if isinstance(p, dict) and isinstance(p.get("keep"), list) else {}
    except stopper.Cancelled:
        raise
    except Exception:
        return {}


def _int(v, top):
    try:
        v = int(v)
        return v if 0 <= v < top else None
    except (TypeError, ValueError):
        return None


CHECKS = re.compile(r"record|ready|^\W*(ok|okay|acha|chalo|hello|one two|testing)\W*$|shuru kar|start kar|mic (on|check)", re.I)


def choose(lines, plan, seconds):
    """Line numbers to use, in order. Works without an AI too: removes repeated takes and picks the densest lines."""
    keep = sorted({i for i in (_int(x, len(lines)) for x in plan.get("keep", [])) if i is not None})
    length = [x[-1][1] - x[0][0] for x in lines]
    if not keep:
        flat = [set(re.findall(r"\w+", " ".join(w[2] for w in x).lower())) for x in lines]
        keep = [i for i in range(len(lines)) if not (i + 1 < len(lines) and len(flat[i]) > 2 and len(flat[i] & flat[i + 1]) / len(flat[i]) > .8 and not any(re.search(r"\d", x) for x in flat[i] - flat[i + 1]))]
        while len(keep) > 2 and CHECKS.search(" ".join(w[2] for w in lines[keep[0]])) and len(lines[keep[0]]) < 8:
            keep.pop(0)
    if seconds and sum(length[i] for i in keep) > seconds * 1.18:
        def worth(i):
            t = " ".join(w[2] for w in lines[i])
            return len(lines[i]) / max(.6, length[i]) + (1.2 if re.search(r"[?\d]", t) else 0) + (3 if i == keep[0] or i == _int(plan.get("hook"), len(lines)) else 0) + (1 if i == keep[-1] else 0)
        total, chosen = 0, []
        for i in sorted(keep, key=worth, reverse=True):
            if total + length[i] <= seconds * 1.08 or not chosen:
                chosen.append(i)
                total += length[i]
        keep = sorted(chosen)
    return keep


def tight(line, quiet, pause=.38):
    """One spoken line as pieces without its pauses and fillers: [(start, end, words)]."""
    ws = [w for w in line if re.sub(r"\W", "", w[2]).lower() not in FILLERS] or line
    clean = [ws[0]]
    for w in ws[1:]:                                          # "the the shop" said by accident
        if re.sub(r"\W", "", w[2]).lower() == re.sub(r"\W", "", clean[-1][2]).lower() and w[0] - clean[-1][1] < .5 and len(w[2]) < 5:
            clean[-1] = w
        else:
            clean.append(w)
    out = [[clean[0]]]
    for a, b in zip(clean, clean[1:]):
        silent = any(min(b[0], q[1]) - max(a[1], q[0]) > pause * .6 for q in quiet)
        skipped = any(a[1] <= w[0] and w[1] <= b[0] + .02 for w in line if w not in clean)
        if b[0] - a[1] > pause and (silent or not quiet) or skipped:
            out.append([b])
        else:
            out[-1].append(b)
    return [(g[0][0], g[-1][1], g) for g in out]


def speech_cut(clip, lines, order, quiet, hook=None):
    """The list of pieces for a talking video, with a breath at both ends of each."""
    out = []
    for i in ([hook] if hook is not None else []) + order:
        for a, b, ws in tight(lines[i], quiet):
            if out and out[-1]["line"] is not None and 0 <= a - out[-1]["words"][-1][1] < .3 and out[-1]["src"] == clip["file"]:
                out[-1]["end"], out[-1]["words"] = b + .16, out[-1]["words"] + ws         # still one breath: no cut here
                continue
            out.append({"src": clip["file"], "start": max(clip["start"], a - .07), "end": min(clip["end"], b + .16), "words": list(ws), "line": i})
    for a, b in zip(out, out[1:]):
        if a["src"] == b["src"] and a["start"] < b["start"] < a["end"]:
            a["end"] = b["start"]
    return [p for p in out if p["end"] - p["start"] > .2]


def sound_cut(clip, quiet):
    """Without a transcript: everything except the long pauses."""
    out, at = [], clip["start"]
    for a, b in [*[q for q in quiet if q[1] - q[0] > .55], (clip["end"], clip["end"])]:
        if a - at > .25:
            out.append({"src": clip["file"], "start": max(clip["start"], at - .06), "end": min(clip["end"], a + .12), "words": [], "line": None})
        at = b
    return out


def montage(shots, seconds, grid):
    """The best moments in their order, each as long as the music asks."""
    if not shots:
        return []
    total = seconds or min(45, sum(min(3.2, s["end"] - s["start"]) for s in shots))
    pool = []
    for s in shots:                                           # a long shot can be used more than once, from different moments
        n = max(1, min(4, int((s["end"] - s["start"]) // 5)))
        for i in range(n):
            a = s["start"] + (s["end"] - s["start"]) * i / n
            pool.append({**s, "start": a, "end": s["start"] + (s["end"] - s["start"]) * (i + 1) / n, "score": s["score"] - i * .25})
    need = max(1, round(total / 2.3))
    best = sorted(sorted(pool, key=lambda s: -s["score"])[:need], key=lambda s: (s["order"], s["start"]))
    out, at = [], 0.0
    each = total / len(best)
    for s in best:
        d = min(each, s["end"] - s["start"] - .05) if not s.get("still") else min(each, 3.5)
        if grid:
            near = [g for g in grid if at + .7 < g <= at + (s["end"] - s["start"] if not s.get("still") else 4)]
            if near:
                d = min(near, key=lambda g: abs(g - at - d)) - at
        if d < .5:
            continue
        spare = max(0, s["end"] - s["start"] - d) if not s.get("still") else 0
        a = s["start"] + min(spare / 2, .4 + spare / 4)
        out.append({"src": s["src"], "start": a, "end": a + d, "words": [], "line": None, "still": s.get("still", False)})
        at += d
    return out


# ---- sound made here, free of anybody's rights ----------------------------------------
def _save(path, x, rate=44100):
    x = (np.clip(x, -1, 1) * 32000).astype("<i2")
    with wave.open(str(path), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(x.tobytes())
    return path


def bed(mood, path):
    """A background track of eight bars that loops without a seam."""
    sr = 44100
    bpm, chords = {"upbeat": (112, [(57, 60, 64, 67), (53, 57, 60, 64), (60, 64, 67, 71), (55, 59, 62, 66)]), "calm": (84, [(60, 64, 67, 71), (57, 60, 64, 67), (53, 57, 60, 64), (55, 59, 62, 64)]),
                   "cinematic": (70, [(57, 60, 64, 69), (53, 57, 60, 65), (48, 55, 60, 64), (55, 59, 62, 67)])}[mood]
    beat = 60 / bpm
    n = int(beat * 32 * sr)
    out = np.zeros((n, 2), np.float32)
    rng = np.random.default_rng(7)
    hz = lambda m: 440 * 2 ** ((m - 69) / 12)

    def put(x, at, gain, pan=0.0):
        i = np.arange(int(at * sr), int(at * sr) + len(x)) % n          # tails run round to the beginning
        np.add.at(out, i, np.stack([x * gain * (1 - max(0, pan)), x * gain * (1 + min(0, pan))], 1).astype(np.float32))
    for bar in range(8):
        ch, t0 = chords[(bar // 2) % 4 if mood == "cinematic" else bar % 4], bar * 4 * beat
        t = np.arange(int(sr * beat * 5)) / sr
        env = np.minimum(1, t / (.5 if mood != "upbeat" else .15)) * np.clip((beat * 5 - t) / beat, 0, 1)
        for j, m in enumerate(ch):
            wave_ = sum(np.sin(2 * np.pi * hz(m) * (1 + d) * t + j) * a for d, a in ((-.0016, .5), (.0017, .5))) + .18 * np.sin(4 * np.pi * hz(m) * t)
            put(wave_ * env, t0, .055 if mood != "cinematic" else .075, (-.5, .3, -.2, .5)[j])
        tb = np.arange(int(sr * beat * 1.8)) / sr
        for q in ((0, 2) if mood != "upbeat" else (0, 1.5, 2.5)):
            put(np.sin(2 * np.pi * hz(ch[0] - 24 if ch[0] > 50 else ch[0] - 12) * tb) * np.exp(-tb * 2.4) * np.minimum(1, tb * 200), t0 + q * beat, .2)
        steps = {"upbeat": 8, "calm": 8, "cinematic": 4}[mood]
        for k in range(steps):
            m = (ch[(k * 3) % 4] + (12 if k % 3 else 24))
            tp = np.arange(int(sr * 1.2)) / sr
            pluck = (np.sin(2 * np.pi * hz(m) * tp) + .35 * np.sin(4 * np.pi * hz(m) * tp) * np.exp(-tp * 9)) * np.exp(-tp * (6 if mood != "cinematic" else 3)) * np.minimum(1, tp * 400)
            for echo, g in ((0, 1), (.75, .32), (1.5, .12)):
                put(pluck, t0 + (k * 4 / steps + echo) * beat, .06 * g * (.75 + .25 * rng.random()), -.4 if k % 2 else .4)
        if mood == "upbeat":
            for q in range(4):
                tk = np.arange(int(sr * .28)) / sr
                put(np.sin(2 * np.pi * (48 * tk + 7 * (1 - np.exp(-tk * 32)))) * np.exp(-tk * 13), t0 + q * beat, .42)
                th = np.arange(int(sr * .06)) / sr
                put(np.diff(rng.standard_normal(len(th) + 1)) * np.exp(-th * 90), t0 + (q + .5) * beat, .05)
                if q % 2:
                    tc = np.arange(int(sr * .16)) / sr
                    put(np.diff(rng.standard_normal(len(tc) + 1)) * np.exp(-tc * 30), t0 + q * beat, .07)
    return _save(path, out / max(1e-6, np.abs(out).max()) * .8)


def sweep(path):
    """A soft rush of air under a transition."""
    sr, d = 44100, .55
    t = np.arange(int(sr * d)) / sr
    x = np.random.default_rng(3).standard_normal(len(t))
    spec = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / sr)
    low, high = (np.fft.irfft(spec * np.exp(-((np.log2(np.maximum(f, 20) / c)) / .7) ** 2), len(x)) for c in (600, 2600))
    y = (low * (1 - t / d) + high * (t / d)) * np.sin(np.pi * np.minimum(1, t / d)) ** 2
    y /= np.abs(y).max()
    return _save(path, np.stack([y * (1 - t / d * .6), y * (.4 + t / d * .6)], 1) * .7)


def find_music(mood):
    """The user's own music first: a file in the Music folder of the workspace, one that names the mood if there is one."""
    own = [p for p in (WORKSPACE / "Music").glob("*") if p.suffix.lower() in (".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac")] if (WORKSPACE / "Music").is_dir() else []
    return next((p for p in own if mood in p.stem.lower()), own[0] if own else None)


# ---- captions and titles ---------------------------------------------------------------
def _t(x):
    x = max(0, x)
    c = round(x * 100)
    return f"{c // 360000}:{c // 6000 % 60:02}:{c // 100 % 60:02}.{c % 100:02}"


def _bgr(colour):
    c = str(colour or "").lstrip("#")
    c = c if re.fullmatch(r"[0-9a-fA-F]{6}", c) else "ffd23f"
    return f"&H{c[4:6]}{c[2:4]}{c[:2]}&".upper()


def _bright(colour):
    """An accent people can read on any picture: dark brand colours are lifted."""
    c = str(colour or "").lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", c):
        return "#ffd23f"
    v = np.array([int(c[i:i + 2], 16) for i in (0, 2, 4)], float)
    while v @ (.299, .587, .114) < 150:
        v = v + (255 - v) * .12
    return "#" + "".join(f"{int(x):02x}" for x in v)


def _safe(text):
    return str(text).replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ").strip()


def groups(words, size):
    """Words that appear together: a few at a time, never across a pause or the end of a sentence."""
    out, cur = [], []
    for w in words:
        if cur and (len(cur) >= size or w[0] - cur[-1][1] > .45 or cur[-1][2][-1:] in ".?!\u06d4\u061f" or cur[-1][2][-1:] in ",\u060c" and len(cur) > 1 or sum(len(x[2]) + 1 for x in cur) + len(w[2]) > 26):
            out.append(cur)
            cur = []
        cur.append(w)
    return out + [cur] if cur else out


def wrap(text, width):
    """Two balanced lines at most when a title is long."""
    ws = text.split()
    if len(text) <= width or len(ws) < 2:
        return text
    k = min(range(1, len(ws)), key=lambda i: abs(len(" ".join(ws[:i])) - len(" ".join(ws[i:]))))
    a, b = " ".join(ws[:k]), " ".join(ws[k:])
    return a + r"\N" + (wrap(b, width) if len(b) > width * 1.35 and len(b.split()) > 1 else b)


def ass(plan, words, w, h, length, body):
    """All text of the film as one ASS file."""
    st, accent = STYLES[plan["style"]], _bright(plan.get("accent"))
    tall, base = h > w, min(w, h * .75)
    urdu = lambda t: bool(URDU.search(t))
    talk = plan.get("kind") != "film"
    size, mv = round(base * st["size"]), round(h * (.235 if tall else .085))
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: cap,{st['font']},{size},&H00FFFFFF,&H00FFFFFF,&H00101010,&H{'38' if st['box'] else '80'}120C08,0,0,0,0,100,100,{0.5 if st['caps'] else 0},0,{4 if st['box'] else 1},{size * (.24 if st['box'] else .075):.1f},{0 if st['box'] else round(size * .05, 1)},2,{round(w * .08)},{round(w * .08)},{mv},1
Style: ur,AeNastaliq,{round(base * .155)},&H00FFFFFF,&H00FFFFFF,&H00101010,&H80000000,0,0,0,0,100,100,0,0,1,{base * .005:.1f},{base * .003:.1f},2,{round(w * .07)},{round(w * .07)},{mv},1
Style: title,{st['font']},{round(base * (.185 if st['caps'] else .13))},&H00FFFFFF,&H00FFFFFF,&H00101010,&H90000000,0,0,0,0,100,100,0,0,1,{base * .005:.1f},{base * .004:.1f},{8 if talk and tall else 5 if tall or not talk else 8},{round(w * .07)},{round(w * .07)},{round(h * (.54 if tall else .08)) if talk else 0},1
Style: small,AeOutfit,{round(base * .04)},&H00FFFFFF,&H00FFFFFF,&H00101010,&H80000000,0,0,0,0,100,100,0,0,1,{base * .002:.1f},0,7,0,0,0,1

[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    out = []

    def add(a, b, style, text, layer=1):
        if b > a:
            out.append(f"Dialogue: {layer},{_t(a)},{_t(b)},{style},,0,0,0,,{text}")
    strong = {re.sub(r"\W", "", str(x)).lower() for x in plan.get("emphasis") or []}
    title = _safe(plan.get("title") or "")
    title_end = min(3.0, length * .4) if title else 0
    if title:
        fa = urdu(title)
        text = wrap(title.upper() if st["caps"] and not fa else title, 15 if tall else 28)
        colour = f"\\1c{_bgr(accent)}" if st["caps"] else ""
        add(0, title_end, "title", (f"{{\\fnAeNastaliq\\fs{round(base * .21)}}}" if fa else "") + f"{{\\fad(0,220){colour}\\fscx82\\fscy82\\t(0,160,\\fscx104\\fscy104)\\t(160,260,\\fscx100\\fscy100)}}{text}", 3)
    if plan.get("captions") != "off":
        for g in groups(words, 6 if words and urdu(words[0][2]) else st["group"]):
            fa = urdu(" ".join(x[2] for x in g))
            shown = [_safe(x[2]) for x in g]
            if st["caps"] and not fa:
                shown = [re.sub(r"[.,]$", "", t).upper() for t in shown]
            end = g[-1][1] + .12
            if g[0][0] < title_end - .3 and talk and tall:   # one thing to read at a time
                continue
            if fa:                                            # one colour: a change inside a line would put Urdu words out of order
                add(g[0][0], end, "ur", " ".join(shown), 2)
                continue
            for k, x in enumerate(g):
                a, b = x[0] if k else g[0][0], g[k + 1][0] if k + 1 < len(g) else end
                line = []
                for j, t in enumerate(shown):
                    key = re.sub(r"\W", "", g[j][2]).lower()
                    lit = j == k or key in strong
                    pop = "\\fscx112\\fscy112\\t(0,110,\\fscx100\\fscy100)" if j == k and st["caps"] else ""
                    line.append(f"{{\\1c{_bgr(accent) if lit else '&HFFFFFF&'}{pop}}}{t}{{\\r}}")
                add(a, b, "cap", " ".join(line), 2)
    who = _safe(plan.get("name") or "")
    if who and body > title_end + 1.5:                       # a name strip once the title has gone
        a, y, x, fs = title_end + .4, round(h * (.62 if tall else .72)), round(w * .07), round(base * .044)
        parts = [p.strip() for p in who.split("|")][:2]
        high = round(base * (.15 if len(parts) > 1 else .1))
        wide = round(max(len(parts[0]) * fs * .47, len(parts[-1]) * fs * .38) + base * .07)
        move = f"\\an7\\fad(180,200)\\move({x - 40},{y},{x},{y},0,220)"
        add(a, a + 3.6, "small", f"{{{move}\\bord0\\1c&H1A100A&\\1a&H28&\\p1}}m 0 0 l {wide} 0 {wide} {high} 0 {high}{{\\p0}}", 2)
        add(a, a + 3.6, "small", f"{{{move}\\bord0\\1c{_bgr(accent)}\\p1}}m 0 0 l 7 0 7 {high} 0 {high}{{\\p0}}", 3)
        pad = f"\\an7\\fad(180,200)\\bord0\\move({x - 40 + round(base * .035)},{y + round(base * .016)},{x + round(base * .035)},{y + round(base * .016)},0,220)"
        add(a, a + 3.6, "small", f"{{{pad}\\fs{fs}}}{parts[0]}" + (f"\\N{{\\fs{round(fs * .78)}\\1c&HD8D8D8&}}{parts[1]}" if len(parts) > 1 else ""), 4)
    if plan.get("progress"):
        bar = max(6, round(h * .005))
        add(0, body, "small", f"{{\\an7\\pos(0,{h - bar})\\bord0\\1c{_bgr(accent)}\\fscx0\\t(0,{round(body * 1000)},\\fscx100)\\p1}}m 0 0 l {w} 0 {w} {bar} 0 {bar}{{\\p0}}", 4)
    if plan.get("end_card") and length > body:
        lines, b = [], plan["end_card"]
        for i, (k, s) in enumerate((("name", .17), ("call", .08), ("contact", .07))):
            if b.get(k):
                fa = urdu(b[k])
                lines.append(f"{{\\fn{'AeNastaliq' if fa else st['font'] if i == 0 else 'AeOutfit'}\\fs{round(base * s)}\\1c{'&HFFFFFF&' if i != 1 else _bgr(accent)}}}{wrap(_safe(b[k]), 20 if i == 0 else 34)}")
        y = round(h * (.56 if plan.get("logo") else .5))
        add(body, length, "small", f"{{\\an{8 if plan.get('logo') else 5}\\pos({w // 2},{y})\\fad(220,0)\\bord0}}" + r"\N{\fs18} \N".join(lines), 5)
    return head + "\n".join(out) + "\n"


def roman(words):
    """Urdu or Hindi speech in Roman letters, word for word, so the times stay right."""
    from .llm import llm, parse_json
    if not any(re.search(r"[\u0600-\u06ff\u0900-\u097f]", w[2]) for w in words):
        return words
    out = []
    for i in range(0, len(words), 120):
        part = [w[2] for w in words[i:i + 120]]
        try:
            new = parse_json(llm.complete(json.dumps(part, ensure_ascii=False), 'Write each word in Roman Urdu as people in Pakistan type it on the phone. English words stay English. Keep punctuation. Return only JSON {"words":[...]} with exactly one entry for each entry given.'))
            new = new.get("words") if isinstance(new, dict) else new
        except stopper.Cancelled:
            raise
        except Exception:
            new = None
        if not isinstance(new, list) or len(new) != len(part):
            return words
        out += new
    return [(a, b, str(n)) for (a, b, _), n in zip(words, out)]


# ---- rendering -------------------------------------------------------------------------
def view(info, w, h, zoom, where, grade, repair, blur):
    """The picture part for one piece: framed on the subject, graded, at the size of the film."""
    chain = []
    if info.get("hdr"):
        chain.append("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")
    c, s, warm, more = grade
    look = ",".join(x for x in (repair, f"eq=contrast={c}:saturation={s}", f"colorbalance=rm={warm}:bm={-warm}" if warm else "", more) if x)
    fit = f"fps={FPS}"
    if blur:
        z = 1 + (zoom - 1) * .5
        return ",".join(chain + [fit]) + f",split[x][y];[x]scale={w // 8 * 2}:{h // 8 * 2}:force_original_aspect_ratio=increase,crop={w // 8 * 2}:{h // 8 * 2},boxblur=12:3,scale={w}:{h},eq=brightness=-0.1:saturation=1.1[bg];[y]scale={round(w * z)}:{round(h * z)}:force_original_aspect_ratio=decrease:force_divisible_by=2,{look}[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p"
    sw, sh = info["width"] or w, info["height"] or h
    k = max(w / sw, h / sh) * zoom
    tw, th = max(w, round(sw * k / 2) * 2), max(h, round(sh * k / 2) * 2)
    x = round(min(max(0, where[0] * tw - w / 2), tw - w))
    y = round(min(max(0, where[1] * th - h * .42), th - h))
    return ",".join(chain + [fit, f"scale={tw}:{th}:flags=bicubic", f"crop={w}:{h}:{x}:{y}", look, "setsar=1", "format=yuv420p"])


ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", 15, "-g", 30, "-pix_fmt", "yuv420p", "-video_track_timescale", 30000, "-c:a", "pcm_s16le", "-ar", 48000, "-ac", 2]


def _source(p, info, n, start=None):
    """Input arguments for n frames of a piece."""
    if p.get("voice") and not info["still"] and info["seconds"] < p["end"] + .2:
        return ["-stream_loop", -1, "-t", n / FPS + .4, "-i", p["src"]]       # a short clip starts again
    if info["still"]:
        return ["-loop", 1, "-framerate", FPS, "-t", n / FPS + .2, "-i", p["src"]]
    return ["-ss", round(p["start"] if start is None else start, 3), "-t", round(n / FPS * p.get("speed", 1) + .4, 3), "-i", p["src"]]


def _picture(p, info, w, h, plan, n):
    st = STYLES[plan["style"]]
    if info["still"]:                                         # a photo moves slowly instead of standing still
        k, inward = 1.12, p.get("turn", 0) % 2 == 0
        z = f"1+{k - 1:.3f}*on/{n}" if inward else f"{k}-{k - 1:.3f}*on/{n}"
        x, y = p["where"][:2]
        return f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,crop={w * 2}:{h * 2},zoompan=z='{z}':x='(iw-iw/zoom)*{x:.2f}':y='(ih-ih/zoom)*{y:.2f}':d=1:s={w}x{h}:fps={FPS},eq=contrast={st['grade'][0]}:saturation={st['grade'][1]},setsar=1,format=yuv420p"
    v = view(info, w, h, p["zoom"], p["where"], st["grade"], p["repair"], p["blur"])
    if plan.get("steady"):
        v = "deshake=rx=32:ry=32:edge=mirror," + v
    return (f"setpts=PTS/{p['speed']}," if p.get("speed", 1) != 1 else "") + v


VOICE = "highpass=f=75,afftdn=nr=9:nf=-34,equalizer=f=220:t=q:w=1:g=-2,equalizer=f=3600:t=q:w=1.1:g=2.5,acompressor=threshold=-20dB:ratio=3:attack=8:release=160:makeup=2"


def piece(p, info, n, out, w, h, plan, cancel, start=None):
    """One piece of the film as its own exact file: n frames, sound of the same length."""
    dur = n / FPS
    said = p.get("voice")
    talk = said or info["sound"] and not info["still"] and not plan.get("mute")
    args = ["-y", *_source(p, info, n, start)] + (["-i", said] if said else [] if talk else ["-f", "lavfi", "-t", dur + .1, "-i", "anullsrc=r=48000:cl=stereo"])
    tempo = f"atempo={p['speed']}," if p.get("speed", 1) != 1 else ""
    af = (f"[{1 if said else 0}:a]{tempo}aresample=48000:async=1:first_pts=0,aformat=channel_layouts=stereo,{VOICE + ',' if plan['kind'] == 'talk' and not said else ''}afade=t=in:d=0.012,apad,atrim=0:{dur:.5f},afade=t=out:st={max(0, dur - .012):.5f}:d=0.012[a]" if talk else f"[1:a]atrim=0:{dur:.5f}[a]")
    _ff([*args, "-filter_complex", f"[0:v]{_picture(p, info, w, h, plan, n)},tpad=stop_mode=clone:stop_duration=1[v];{af}", "-map", "[v]", "-map", "[a]", "-frames:v", n, *ENC, out], cancel=cancel)


def bridge(a, b, ia, ib, n, out, w, h, plan, cancel):
    """The moment where one shot turns into the next."""
    dur, kind = n / FPS, STYLES[plan["style"]]["trans"]
    va, vb = _picture(a, ia, w, h, plan, n), _picture(b, ib, w, h, plan, n)
    _ff(["-y", *_source(a, ia, n, a["end"] - dur * a.get("speed", 1)), *_source(b, ib, n), "-f", "lavfi", "-t", dur, "-i", "anullsrc=r=48000:cl=stereo", "-filter_complex",
         f"[0:v]{_scoped(va, 'a')},trim=end_frame={n},setpts=PTS-STARTPTS[x];[1:v]{_scoped(vb, 'b')},trim=end_frame={n},setpts=PTS-STARTPTS[y];[x][y]xfade=transition={kind}:duration={dur:.4f}:offset=0,tpad=stop_mode=clone:stop_duration=1[v]", "-map", "[v]", "-map", "2:a", "-frames:v", n, *ENC, out], cancel=cancel)


def _scoped(chain, tag):
    return re.sub(r"\[(x|y|bg|fg)\]", lambda m: f"[{m[1]}{tag}]", chain)


def _where(info, pics, w, h, path):
    """Framing for a clip: (x, y), and whether it is better shown whole on a blurred ground."""
    x, _, sure = subject(pics)
    lost = 1 - min(1, (w / h) / max(.01, info["width"] / max(1, info["height"])))     # share of the width a crop would cut away
    if lost < .12:
        return (.5 if lost < .02 else x, .42), False
    if not info["still"] and (told := _ask_where(path, info)):
        return told, False
    return (x, .42), sure < .25 and lost > .4


def _ask_where(path, info):
    """A model that can see says where the main person is. None when nobody can look or nothing stands out."""
    import base64
    import subprocess

    from . import system
    from .llm import llm, parse_json
    from .makers import ffmpeg_exe
    try:
        jpg = subprocess.run([ffmpeg_exe(), "-v", "error", "-ss", str(info["seconds"] / 2), "-i", str(path), "-frames:v", "1", "-vf", "scale=640:-2", "-f", "mjpeg", "-"], capture_output=True, timeout=60, **system.NOWIN).stdout
        r = llm.chat([{"role": "user", "content": [{"type": "text", "text": 'Where is the main person or thing in this picture? Return only JSON {"x": centre from 0 at the left to 1 at the right, "y": centre from 0 at the top to 1, "clear": true if one subject clearly matters more than the rest}'},
                                                   {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(jpg).decode()}}]}], need_vision=True, max_tokens=200, patience=20)
        d = parse_json(r["content"])
        return (min(1, max(0, float(d["x"]))), min(1, max(0, float(d["y"])))) if d.get("clear") else None
    except stopper.Cancelled:
        raise
    except Exception:
        return None


# ---- the whole job ---------------------------------------------------------------------
_here = threading.local()


@contextmanager
def job_task(id_):
    """While this runs, the steps of the film are also the steps of an agent's task."""
    _here.task = id_
    try:
        yield
    finally:
        _here.task = None


class Job:
    """Progress people can follow, in words and as a share of the whole."""
    def __init__(self, title):
        self.d = {"id": new_id(), "title": title, "text": "Starting", "part": 0, "status": "running", "started": time.time()}

    def say(self, text, part):
        stopper.check()
        self.d.update(text=text, part=round(part, 3))
        publish("video_job", job=dict(self.d))
        tid = getattr(_here, "task", None)
        if tid:
            from . import tasks
            stage = text.split(",")[0]
            if stage != getattr(self, "stage", ""):
                self.stage = stage
                tasks.step(tid, stage)
            tasks.update(tid, detail=text)

    def end(self, status, text, file=""):
        self.d.update(status=status, text=text, part=1 if status == "done" else self.d["part"], file=file)
        publish("video_job", job=dict(self.d))


def edits():
    return [x for x in store.docs("edit") if (WORKSPACE / x["file"]).exists()][:40]


def direct(files, brief="", style="auto", shape="", seconds=None, captions="auto", music="auto", title="auto", name_strip="", logo=True, end_card=True, progress=False, speed=1.0, parts=None, music_volume=.16, mute=False, steady=False, name="", cancel=None, _words=None):
    """A finished edit from raw files. Returns the record of the edit."""
    job = Job(name or Path(files[0]).stem)
    try:
        rec = _direct(job, [str(f) for f in files], dict(brief=brief, style=style, shape=shape, seconds=seconds, captions=captions, music=str(music or ""), title=title, name_strip=name_strip, logo=logo, end_card=end_card, progress=progress, speed=speed, parts=parts, music_volume=music_volume, mute=mute, steady=steady, name=name), cancel, _words)
        job.end("done", f"Finished: {rec['seconds']:.0f} seconds", rec["file"])
        return rec
    except stopper.Cancelled:
        job.end("stopped", "Stopped")
        raise
    except Exception as e:
        job.end("stopped" if cancel is not None and cancel.is_set() else "failed", str(e)[:300])
        raise


def _upright(f, work):
    """Phone photos are often stored on their side, and some kinds the video tool cannot read: makes a plain copy when needed."""
    if Path(f).suffix.lower() not in STILLS:
        return f
    from PIL import Image, ImageOps
    with Image.open(f) as im:
        if Path(f).suffix.lower() in (".jpg", ".jpeg", ".png") and im.getexif().get(274, 1) == 1 and im.mode in ("RGB", "L") and max(im.size) <= 6000:
            return f
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((4000, 4000))
        out = work / f"{Path(f).stem}-{abs(hash(f)) % 9999}.jpg"
        im.save(out, quality=93)
    return str(out)


def _direct(job, files, o, cancel, given, scenes=None):
    work = WORKSPACE / f".video-{time.time_ns()}"
    work.mkdir()
    notes = []
    try:
        job.say("Watching the material", .02)
        original, files = files, [_upright(f, work) for f in files]
        if scenes:
            scenes = [{**s, "src": files[i]} for i, s in enumerate(scenes)]
        info = {f: facts(f) for f in dict.fromkeys([*files, *[p["file"] for p in o["parts"] or []]])}
        clips = [{"file": p["file"], "start": float(p.get("start") or 0), "end": min(float(p.get("end") or 1e9), info[p["file"]]["seconds"] or 4)} for p in o["parts"]] if o["parts"] else [{"file": f, "start": 0.0, "end": info[f]["seconds"]} for f in files]
        if any(c["end"] - c["start"] < .3 and not info[c["file"]]["still"] for c in clips):
            raise ValueError("One of the chosen parts is empty. Check its start and end.")
        films = [c for c in clips if not info[c["file"]]["still"]]
        if not films and len(clips) < 2 and not scenes:
            raise ValueError("Give a video, or at least two pictures for a slideshow.")
        if o["shape"] in ("", "keep", None):
            f = info[(films or clips)[0]["file"]]
            k = min(1, 1920 / max(f["width"], f["height"], 1))
            w, h = (max(2, round(x * k / 2) * 2) for x in (f["width"] or 1280, f["height"] or 720))
            if not films:
                w, h = SHAPES["vertical"]
        else:
            w, h = SHAPES[o["shape"]]
        pics = {c["file"]: frames(c["file"], info[c["file"]], work, cancel=cancel) for c in clips if c["file"]}

        # what is said
        lines, quiet, heard = {}, {}, 0
        for n, c in enumerate([] if scenes else films):
            if o["mute"] or not info[c["file"]]["sound"]:
                continue
            job.say("Listening to every word", .1 + .12 * n / len(films))
            key = (c["file"], c["start"])
            quiet[key] = quiet_parts(c["file"], c["start"], c["end"], work, cancel)
            try:
                ws = given(c["file"], c["start"], c["end"]) if given else listen(c["file"], info[c["file"]], work, c["start"], c["end"], cancel)
            except stopper.Cancelled:
                raise
            except Exception as e:
                if cancel is not None and cancel.is_set():
                    raise
                ws = []
                notes.append(f"Without captions and word-exact cuts: {str(e)[:160]}")
            if len(ws) >= 4 and len(ws) / max(1, c["end"] - c["start"]) > .35:
                lines[key] = sentences(ws)
                heard += len(ws)
        talk = bool(scenes) or bool(lines) or (len(films) == 1 and bool(quiet) and any(sum(b - a for a, b in q) > 1 for q in quiet.values()))
        spoken = [f for f in films if (f["file"], f["start"]) in lines] or films
        extras = [c["file"] for c in clips if c not in spoken] if talk and not scenes else []

        # the plan
        job.say("Planning the edit", .25)
        flat = [(k, x) for k, v in lines.items() for x in v]
        mind = think([x for _, x in flat], o["brief"], o["seconds"], extras) if flat else {}
        style = o["style"] if o["style"] in STYLES else mind.get("style") if mind.get("style") in STYLES else ("punchy" if h > w else "clean") if talk else "cinematic"
        st = STYLES[style]
        from .design import brand
        b = brand()
        plan = {"style": style, "kind": "talk" if talk else "film", "accent": b.get("color2") or b.get("color") or "#ffd23f", "emphasis": mind.get("emphasis") if isinstance(mind.get("emphasis"), list) else [], "captions": "off" if o["captions"] in ("off", False) else "roman" if o["captions"] == "roman" else "on",
                "title": (str(mind.get("title") or "") if o["title"] == "auto" else str(o["title"] or ""))[:80], "name": o["name_strip"], "progress": o["progress"], "mute": o["mute"], "steady": o["steady"], "logo": b.get("logo") if o["logo"] else ""}

        music = find_music(st["music"]) if o["music"] == "auto" else Path(o["music"]) if o["music"] not in ("", "none", "off") + tuple(MOODS) else None
        mood = o["music"] if o["music"] in MOODS else st["music"]
        made = music is None and (o["music"] == "auto" or o["music"] in MOODS)
        if made:
            job.say("Making background music", .3)
            music = bed(mood, work / "bed.wav")
        if music and not Path(music).exists():
            raise ValueError("The music file was not found.")

        if scenes:                                            # a film made from a script: every piece carries its own voice
            cut = [{"src": s["src"], "start": 0.0 if info[s["src"]]["still"] else max(0, min(info[s["src"]]["seconds"] - s["length"], info[s["src"]]["seconds"] * .15)), "words": s["words"], "line": i, "voice": s["voice"], "zoom": 1.0} for i, s in enumerate(scenes)]
            for p, s in zip(cut, scenes):
                p["end"] = p["start"] + s["length"]
                p["words"] = [(a + p["start"], b_ + p["start"], t) for a, b_, t in p["words"]]
        elif talk and lines:
            at, order, count = {}, choose([x for _, x in flat], mind, o["seconds"]), 0
            for i, (k, _) in enumerate(flat):
                at.setdefault(k, []).append(i)
            hook = _int(mind.get("hook"), len(flat))
            hook = hook if hook in order and hook != order[0] and flat[hook][1][-1][1] - flat[hook][1][0][0] < 5 and sum(flat[i][1][-1][1] - flat[i][1][0][0] for i in order) > 18 else None
            cut = []
            for k, ids in at.items():
                clip = next(c for c in films if (c["file"], c["start"]) == k)
                got = [i for i in order if i in ids]
                if got:
                    cut += [{**p, "line": ids[p["line"]]} for p in speech_cut(clip, lines[k], [i - ids[0] for i in got], quiet[k])]
            if hook is not None:
                k = flat[hook][0]
                clip = next(c for c in films if (c["file"], c["start"]) == k)
                cut = [{**p, "line": hook} for p in speech_cut(clip, lines[k], [hook - at[k][0]], quiet[k])] + cut
            strong = {i for i in (_int(x, len(flat)) for x in (mind.get("strong") if isinstance(mind.get("strong"), list) else [])) if i is not None}
            for p in cut:
                p["zoom"] = st["zoom"][count % 2] * (1.07 if p["line"] in strong else 1)
                count += 1
        elif talk:
            cut = [{**p, "zoom": st["zoom"][i % 2]} for i, p in enumerate(p for c in films for p in sound_cut(c, quiet.get((c["file"], c["start"]), [])))]
        else:
            shots = []
            for i, c in enumerate(clips):
                if info[c["file"]]["still"]:
                    shots.append({"src": c["file"], "start": 0, "end": 4, "score": 1, "order": i, "still": True})
                    continue
                p, rate = pics[c["file"]]
                a, e = int(c["start"] * rate), int(c["end"] * rate) + 1
                found = shots_of(p[a:e], rate, c["start"]) or [{"start": c["start"], "end": c["end"], "score": .5}]
                shots += [{**s, "end": min(s["end"], c["end"]), "src": c["file"], "order": i} for s in found]
            if o["parts"]:                                    # the user said exactly what to use
                cut = [{"src": c["file"], "start": c["start"], "end": c["end"], "words": [], "line": None} for c in clips]
            else:
                cut = montage(shots, o["seconds"], beats(music, work, cancel) if music else [])
            cut = [{**p, "zoom": 1.0} for p in cut]
        if not cut:
            raise ValueError("Nothing usable was found in this material.")
        for i, p in enumerate(cut):
            p["speed"], p["turn"] = min(2.0, max(.5, float(o["speed"] or 1))), i

        # framing and light, once for each file
        job.say("Framing and colours", .34)
        for f in {p["src"] for p in cut}:
            where, blur = _where(info[f], pics[f][0], w, h, f)
            blur = blur and not scenes
            repair = correction(pics[f][0])
            for p in cut:
                if p["src"] == f:
                    p.update(where=where, blur=blur, repair=repair)

        # render the pieces; exact frame counts keep picture, sound and captions together
        files_, words, at, joins = [], [], 0, []
        T = round(st["trans_len"] * FPS) if not talk else 0
        length = [max(4, round((p["end"] - p["start"]) / p["speed"] * FPS)) if not info[p["src"]]["still"] else round((p["end"] - p["start"]) * FPS) for p in cut]
        soft = [bool(T) and i + 1 < len(cut) and min(length[i], length[i + 1]) > T * 2 + 8 and (style in ("cinematic", "warm") or i % 2 == 1) for i in range(len(cut))]
        for i, p in enumerate(cut):
            job.say(f"Cutting piece {i + 1} of {len(cut)}", .36 + .34 * i / len(cut))
            head, tail = T if i and soft[i - 1] else 0, T if soft[i] else 0
            n = length[i] - head - tail
            f = work / f"p{i:04}.mov"
            piece(p, info[p["src"]], n, f, w, h, plan, cancel, None if not head else p["start"] + head / FPS * p["speed"])
            files_.append(f)
            for a, b_, t in p["words"]:
                a, b_ = (a - p["start"]) / p["speed"], (b_ - p["start"]) / p["speed"]
                words.append((at / FPS + max(0, a), at / FPS + min(n / FPS, b_), t))
            p["at"], p["frames"] = at, n
            at += n
            if tail:
                f = work / f"p{i:04}t.mov"
                bridge(p, cut[i + 1], info[p["src"]], info[cut[i + 1]["src"]], T, f, w, h, plan, cancel)
                files_.append(f)
                joins.append(at / FPS)
                at += T
        words = [(a, max(b_, a + .06), t) for a, b_, t in words]
        body = at / FPS

        # end card on the brand's own ground
        contact = "   ".join(x for x in (b.get("phone"), b.get("web") or b.get("handle")) if x)
        total = body
        if o["end_card"] and (b.get("name") or b.get("logo")) and body > 6:
            plan["end_card"] = {"name": b.get("name", ""), "call": "", "contact": contact}
            total = body + 2.4
            ground = re.sub(r"[^0-9a-fA-F]", "", b.get("color") or "")[:6] or "0b1220"
            f = work / "end.mov"
            _ground(ground, w, h, work / "end.png")
            _ff(["-y", "-loop", 1, "-framerate", FPS, "-t", 2.6, "-i", work / "end.png", "-f", "lavfi", "-t", 2.4, "-i", "anullsrc=r=48000:cl=stereo", "-vf", "setsar=1,format=yuv420p", "-frames:v", round(2.4 * FPS), *ENC, f], cancel=cancel)
            files_.append(f)

        job.say("Writing captions and titles", .72)
        if plan["captions"] == "roman":
            words = roman(words)
        sub = work / "text.ass"
        sub.write_text(ass(plan, words, w, h, total, body), "utf-8")
        (work / "list.txt").write_text("".join(f"file '{p.name}'\n" for p in files_), "utf-8")

        # picture: cutaways, logo, text
        args, graph, n_in, last = ["-y", "-f", "concat", "-safe", 0, "-i", work / "list.txt"], [], 1, "[0:v]"
        spots = _cutaways(extras, mind, cut, flat, words, body)
        for f, a, d in spots:
            c = work / f"c{n_in}.mov"
            if info[f]["still"]:
                q = {"src": f, "start": 0, "end": d, "where": (.5, .5), "turn": n_in, "zoom": 1, "repair": "", "blur": False}
            else:
                x, blur = _where(info[f], pics[f][0], w, h, f)
                q = {"src": f, "start": max(0, info[f]["seconds"] / 2 - d / 2), "end": 0, "where": x, "blur": blur, "zoom": 1, "repair": correction(pics[f][0])}
            piece(q, {**info[f], "sound": False}, round(d * FPS), c, w, h, plan, cancel)
            args += ["-itsoffset", round(a, 3), "-i", c]
            graph.append(f"{last}[{n_in}:v]overlay=enable='between(t,{a:.3f},{a + d - .02:.3f})':eof_action=pass[o{n_in}]")
            last = f"[o{n_in}]"
            n_in += 1
        if plan["logo"] and Path(plan["logo"]).exists():
            args += ["-loop", 1, "-t", total, "-i", plan["logo"]]
            side = round(min(w, h) * .12)
            graph.append(f"[{n_in}:v]format=rgba,split[l1][l2];[l1]scale={side}:{side}:force_original_aspect_ratio=decrease,colorchannelmixer=aa=.9[la];[l2]scale={round(min(w, h) * .34)}:{round(h * .2)}:force_original_aspect_ratio=decrease[lb]")
            graph.append(f"{last}[la]overlay=W-w-{round(w * .045)}:{round(h * (.055 if h > w else .045))}:enable='lt(t,{body:.3f})'[g1]")
            last = "[g1]"
            if total > body:
                graph.append(f"{last}[lb]overlay=(W-w)/2:H*.53-h:enable='gte(t,{body:.3f})'[g2]")
                last = "[g2]"
            else:
                graph.append("[lb]nullsink")
            n_in += 1
        film = ",drawbox=0:0:iw:ih*.06:black:fill,drawbox=0:ih*.94:iw:ih*.06:black:fill" if style == "cinematic" and w > h else ""
        graph.append(f"{last}null{film},ass=filename='{_filter_path(sub)}':fontsdir='{_filter_path(FONTS)}':shaping=complex,fade=t=in:d=0.15,format=yuv420p[v]")

        # sound: measured first, then set to the level the platforms play at
        job.say("Mixing the sound", .76)
        mix = work / "mix.wav"
        a_args, a_graph = ["-y", "-f", "concat", "-safe", 0, "-i", work / "list.txt"], []
        layers = ["[0:a]"]
        k = 1
        if music:
            a_args += ["-stream_loop", -1, "-i", music]
            talky = talk and not o["mute"]
            vol = float(o["music_volume"]) if talky else .8
            fade = f"afade=t=in:d=0.6,afade=t=out:st={max(0, total - 1.8):.2f}:d=1.8"
            if talky:
                a_graph.append(f"[0:a]asplit[s0][s1];[{k}:a]aresample=48000,aformat=channel_layouts=stereo,loudnorm=I=-16:TP=-2,aresample=48000,volume={vol * 2.2:.3f},{fade}[m0];[m0][s1]sidechaincompress=threshold=.02:ratio=6:attack=25:release=420[m1]")
                layers = ["[s0]", "[m1]"]
            else:
                a_graph.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,volume={vol},{fade}[m1]")
                layers.append("[m1]")
            k += 1
        if scenes:
            joins = [p["at"] / FPS for p in cut[1:]]
        if st["sweep"] and (joins or spots):
            sweep(work / "sweep.wav")
            for t in (joins or [s[1] for s in spots])[:12]:
                a_args += ["-i", work / "sweep.wav"]
                a_graph.append(f"[{k}:a]aresample=48000,volume=.22,adelay={max(0, round((t - .15) * 1000))}:all=1[w{k}]")
                layers.append(f"[w{k}]")
                k += 1
        a_graph.append("".join(layers) + f"amix=inputs={len(layers)}:duration=first:normalize=0[a]")
        _ff([*a_args, "-filter_complex", ";".join(a_graph), "-map", "[a]", "-vn", "-ar", 48000, "-t", total, mix], cancel=cancel)
        m = _loudness(mix, cancel)
        level = f"loudnorm=I=-14:TP=-1.5:LRA=11:linear=true:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']},aresample=48000," if m else ""

        job.say("Making the finished film", .8)
        final = _out(o["name"] or Path(files[0]).stem + " edit", ".mp4", "Videos")
        _ff([*args, "-i", mix, "-filter_complex", ";".join(graph) + f";[{n_in}:a]{level}apad[a]", "-map", "[v]", "-map", "[a]", "-t", round(total, 3), "-c:v", "libx264", "-preset", "veryfast", "-crf", 19, "-profile:v", "high", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", final], timeout=5400, cancel=cancel)

        job.say("Checking the result", .97)
        got = probe(final)
        if abs(got["seconds"] - total) > .7:
            notes.append("The length differs from the plan. Watch it once before you publish.")
        cover = final.with_suffix(".jpg")
        # with the title on it, once it has settled
        _ff(["-y", "-ss", min(1.2, got["seconds"] / 3), "-i", final, "-frames:v", 1, "-q:v", 3, cover], cancel=cancel)
        before = sum(c["end"] - c["start"] for c in films)
        done = [f"{len(cut)} cuts"] + ([f"{before - body:.0f} seconds of pauses and mistakes removed"] if talk and not scenes and before - body > 1 else []) + (["word by word captions"] if words and plan["captions"] != "off" else []) + ([f"{len(spots)} cutaways"] if spots else []) + [f"{st['name'].lower()} colours"] + (["music that steps back for the voice" if talk else "cut to the beat"] if music else []) + ["sound at -14 LUFS"]
        rec = {"id": new_id(), "file": final.relative_to(WORKSPACE).as_posix(), "cover": cover.relative_to(WORKSPACE).as_posix(), "title": plan["title"] or final.stem, "seconds": got["seconds"], "width": got["width"], "height": got["height"], "style": style, "done": done, "notes": notes, "why": str(mind.get("why") or "")[:240], "options": {**o, "title": plan["title"], "style": style}, "files": original, "words": sum(len(p["words"]) for p in cut), "at": time.time()}
        store.save_doc("edit", rec["id"], rec)
        publish("videos", videos=edits())
        publish("files")
        return rec
    finally:
        shutil.rmtree(work, ignore_errors=True)


MOODS = ("upbeat", "calm", "cinematic")


def _ground(colour, w, h, path):
    """A quiet ground in one colour, lighter at the top left."""
    from PIL import Image
    a = np.array([int(colour[i:i + 2], 16) for i in (0, 2, 4)], float)
    x, y = np.meshgrid(np.linspace(0, 1, w // 2), np.linspace(0, 1, h // 2))
    k = np.clip(1.02 - (x * .3 + y * .7) * .62, .3, 1)[..., None]
    grain = np.random.default_rng(1).uniform(-.8, .8, (h // 2, w // 2, 1))       # keeps the slow change free of stripes
    Image.fromarray((a * k + grain).clip(0, 255).astype(np.uint8)).resize((w, h), Image.BICUBIC).save(path)
    return path


def _loudness(path, cancel):
    try:
        text = _ff(["-i", path, "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"], cancel=cancel)
        d = json.loads(text[text.rindex("{"):text.rindex("}") + 1])
        return d if all(np.isfinite(float(d[k])) for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")) else None
    except (ValueError, KeyError):
        return None


def _cutaways(extras, mind, cut, flat, words, body):
    """Extra pictures over the voice: (file, when, how long). On the lines the plan chose, otherwise spread out."""
    if not extras or not cut:
        return []
    out, used = [], set()
    for c in mind.get("cutaways") if isinstance(mind.get("cutaways"), list) else []:
        line, f = (_int(c.get("line"), len(flat)), _int(c.get("file"), len(extras))) if isinstance(c, dict) else (None, None)
        p = next((p for p in reversed(cut) if p["line"] == line), None)
        if p and f is not None and f not in used:
            used.add(f)
            out.append((extras[f], p["at"] / FPS + .15, min(3.2, max(1.6, p["frames"] / FPS - .2))))
    left = [f for i, f in enumerate(extras) if i not in used]
    if not out:
        for i, f in enumerate(left):
            out.append((f, max(3.2, body * (i + 1) / (len(left) + 1)), 2.6))
    clean = []
    for f, a, d in sorted(out, key=lambda x: x[1]):
        d = min(d, body - a - .3)
        if d > 1 and (not clean or a > sum(clean[-1][1:]) + .4):
            clean.append((f, a, d))
    return clean


def change(file, cancel=None, **new):
    """The same edit with other choices, rendered again from the originals."""
    rel = str(file).replace("\\", "/")
    rec = next((x for x in edits() if rel and (x["file"] == rel or Path(x["file"]).name == Path(rel).name)), None) if rel else (edits() or [None])[0]
    if not rec:
        raise ValueError("This edit is not in the list. Use a video AETHRON has edited.")
    if rec.get("scenes"):
        from .creator import again
        return again(rec, new, cancel)
    if any(not Path(f).exists() for f in rec["files"]):
        raise ValueError("The original video has been moved or deleted.")
    o = {**rec["options"], **{k: v for k, v in new.items() if v is not None}}
    o["name"] = o.get("name") or Path(rec["file"]).stem
    return direct(rec["files"], cancel=cancel, **o)


PICK = """You choose short clips from a long recording for reels. You get numbered lines with their times. Return only JSON:
{"clips":[{"from": line number, "to": line number, "title": "3 to 6 words"}]}
Each clip makes complete sense alone, starts with a line that makes people stay, ends on a finished thought, and does not overlap another."""


def shorts(file, count=3, seconds=40, cancel=None, _words=None, **o):
    """Several finished reels out of one long video."""
    info = facts(file)
    work = WORKSPACE / f".video-{time.time_ns()}"
    work.mkdir()
    try:
        ws = _words(file, 0, info["seconds"]) if _words else listen(file, info, work, 0, info["seconds"], cancel)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    lines = sentences(ws)
    if not lines:
        raise ValueError("No speech was found, so there are no clips to choose from.")
    from .llm import llm, parse_json
    text = "\n".join(f"{i}. [{x[0][0]:.0f}s to {x[-1][1]:.0f}s] " + " ".join(w[2] for w in x) for i, x in enumerate(lines))[:40000]
    picks = []
    try:
        for c in parse_json(llm.complete(f"Choose {count} clips of about {seconds} seconds each.\n\n{text}", PICK))["clips"]:
            a, b = _int(c.get("from"), len(lines)), _int(c.get("to"), len(lines))
            if a is not None and b is not None and a <= b and 6 < lines[b][-1][1] - lines[a][0][0] < seconds * 2.2 and all(b < x or a > y for x, y, _ in picks):
                picks.append((a, b, str(c.get("title") or "")))
    except stopper.Cancelled:
        raise
    except Exception:
        picks = []
    if not picks:                                             # no AI: even windows that begin and end with a sentence
        span = lines[-1][-1][1] / count
        for i in range(count):
            ids = [k for k, x in enumerate(lines) if i * span <= x[0][0] < i * span + seconds]
            if ids:
                picks.append((ids[0], ids[-1], ""))
    out = []
    for i, (a, b, title) in enumerate(picks[:count], 1):
        stopper.check()
        part = [{"file": str(file), "start": max(0, lines[a][0][0] - .15), "end": min(info["seconds"], lines[b][-1][1] + .3)}]
        give = (lambda f, s, e: [w for w in ws if s <= w[0] and w[1] <= e + .3])
        out.append(direct([str(file)], cancel=cancel, _words=give, **{"shape": "vertical", "title": title or "auto", "name": f"{Path(file).stem} clip {i}", **o, "parts": part}))
    return out
