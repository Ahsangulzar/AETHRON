"""Posts that look designed. The layouts, type and colours are fixed here by hand; the agent brings the words, the photo
and the choice. Every design keeps its content beside it, so that it can be changed later without starting again."""
import base64
import colorsys
import hashlib
import html
import re
import threading
import time
from pathlib import Path

import requests

from .bus import publish
from .config import WORKSPACE, log, settings, store, vault

FONTS = Path(__file__).parent / "ui" / "fonts"
SIZES = {"post": (1080, 1350), "square": (1080, 1080), "story": (1080, 1920), "wide": (1600, 900)}
#            paper, ink, strong colour, second colour
PALETTES = {
    "bold": [("#101820", "#ffffff", "#ff4b1f", "#ffd23f"), ("#1b1464", "#ffffff", "#ff3d7f", "#ffe14d"), ("#0a3d2e", "#fdfcf5", "#c6f432", "#ff8a3d")],
    "modern": [("#eef2f7", "#0c1b33", "#1f5bff", "#ff7a45"), ("#0d1b2a", "#f3f7fb", "#29d3b2", "#ffcf56"), ("#f1efff", "#1d1147", "#6b3df5", "#ff9d2e")],
    "elegant": [("#20302b", "#f5efe2", "#d6a84f", "#93b5a2"), ("#f4e9e4", "#3a1220", "#8f1d3f", "#d79a5b"), ("#13233f", "#f2ead9", "#cfa75a", "#6f8fb8")],
    "friendly": [("#fff3d6", "#2b2150", "#ff6f59", "#2ec4b6"), ("#d9f2ff", "#0b2f4a", "#ff5d8f", "#ffc53a"), ("#e3f7e1", "#143d2a", "#ff8c2b", "#2f9e64")],
    "fresh": [("#0f5c4a", "#f7fff2", "#ffd447", "#ff8559"), ("#f5fbe9", "#1c3a1a", "#3f9b2f", "#ffb325"), ("#083d56", "#eefbff", "#5fe0c5", "#ffb84a")],
}
FACES = {"bold": ("Anton", 400, .98, "uppercase", "-.002em"), "modern": ("Bricolage", 750, .98, "none", "-.035em"), "elegant": ("Fraunces", 560, 1.02, "none", "-.025em"),
         "friendly": ("Outfit", 800, .98, "none", "-.035em"), "fresh": ("ArchivoX", 850, .96, "none", "-.03em")}
LAYOUTS = {"cover": "one strong photo over the whole picture", "split": "photo above, colour below", "arch": "elegant, photo in an arch", "type": "only words, very large", "offer": "a discount or price as the hero", "steps": "a numbered list or tips",
           "quote": "a quotation or customer review", "event": "a date, time and place", "admission": "courses or services in a list, with contact", "bento": "several tiles with photo, facts and call"}
URDU = re.compile(r"[\u0600-\u06ff]")


# ---- colour ----------------------------------------------------------------
def rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def light(h):
    c = [x / 255 / 12.92 if x / 255 <= .03928 else ((x / 255 + .055) / 1.055) ** 2.4 for x in rgb(h)]
    return .2126 * c[0] + .7152 * c[1] + .0722 * c[2]


def contrast(a, b):
    x, y = sorted((light(a), light(b)), reverse=True)
    return (x + .05) / (y + .05)


def on(h):
    return "#ffffff" if contrast(h, "#ffffff") >= contrast(h, "#0d1117") * .62 else "#0d1117"


def shade(h, l=None, s=None):
    hh, ll, ss = colorsys.rgb_to_hls(*(x / 255 for x in rgb(h)))
    return "#%02x%02x%02x" % tuple(round(x * 255) for x in colorsys.hls_to_rgb(hh, ll if l is None else l, ss if s is None else min(ss, s)))


def readable(c, back, want=3.2):
    """The same colour, made lighter or darker until it can be read on this ground."""
    ll, up = colorsys.rgb_to_hls(*(x / 255 for x in rgb(c)))[1], light(back) < .35
    for _ in range(36):
        if contrast(c, back) >= want:
            break
        ll = max(0, min(1, ll + (.03 if up else -.03)))
        c = shade(c, ll)
    return c


def colours(mood, brand, seed):
    own = [c for c in (brand.get("color"), brand.get("color2")) if re.fullmatch(r"#[0-9a-fA-F]{6}", c or "")]
    if own:
        a = own[0]
        b = own[1] if len(own) > 1 else PALETTES[mood][seed % 3][3]
        if seed % 2:                                        # a light and a dark face of the same brand, in turn
            paper, ink = shade(a, .955, .55), shade(a, .12, .6)
            pop, two = readable(a, paper, 3), b
        else:
            paper = shade(a, min(.2, colorsys.rgb_to_hls(*(x / 255 for x in rgb(a)))[1]), .85)
            ink, pop, two = "#ffffff", readable(b if contrast(b, paper) > contrast(a, paper) else a, paper, 4), a if contrast(a, paper) > 1.6 else shade(a, .58, .42)
    else:
        paper, ink, pop, two = PALETTES[mood][seed % 3]
    return {"paper": paper, "ink": ink, "pop": pop, "onpop": on(pop), "two": two, "ontwo": on(two), "deep": shade(paper, max(.04, colorsys.rgb_to_hls(*(x / 255 for x in rgb(paper)))[1] * .62)) if light(paper) < .35 else shade(paper, .88)}


# ---- pieces -----------------------------------------------------------------
def e(t):
    return html.escape(re.sub(r"[*_#`]{1,3}", "", str(t or "")).strip())


def tag(name, cls, text, extra=""):
    if not str(text or "").strip():
        return ""
    return f'<{name} class="{cls}{" ur" if URDU.search(str(text)) else ""}" {extra}{" dir=rtl" if URDU.search(str(text)) else ""}>{e(text)}</{name}>'


def fit(text, big, small=26, cls="head", name="h1"):
    """Text that takes the largest size which fits its box."""
    return f'<div class="fit" data-max="{big}" data-min="{small}">{tag(name, cls, text)}</div>'


def lines_of(text, wide=False):
    """Splits a headline into lines of even weight for the picture made of words only."""
    w = str(text).split()
    n = max(1, min(len(w), 2 if wide else 5, round(len(text) / 9) or 1))
    if n == 1:
        return [" ".join(w)]
    best, goal = None, len(text) / n

    def cut(i, k):
        if k == 1:
            return [(abs(len(" ".join(w[i:])) - goal) ** 2, [" ".join(w[i:])])]
        out = []
        for j in range(i + 1, len(w) - k + 2):
            first = " ".join(w[i:j])
            tail = min(cut(j, k - 1), key=lambda x: x[0])
            out.append((abs(len(first) - goal) ** 2 + tail[0], [first, *tail[1]]))
        return out
    best = min(cut(0, n), key=lambda x: x[0]) if len(w) <= 14 else (0, [" ".join(w[i::n]) for i in range(n)])
    return best[1]


def burst(n=18, inner=.86):
    from math import cos, pi, sin
    return "polygon(" + ",".join(f"{50 + 50 * (1 if i % 2 else inner) * cos(i * pi / n):.2f}% {50 + 50 * (1 if i % 2 else inner) * sin(i * pi / n):.2f}%" for i in range(2 * n)) + ")"


TICK = '<svg viewBox="0 0 24 24" class="tick"><path d="M4 12.500l5.500 5.500L20 6.500" fill="none" stroke="currentColor" stroke-width="3.600" stroke-linecap="round" stroke-linejoin="round"/></svg>'
ARROW = '<svg viewBox="0 0 24 24" class="arrow"><path d="M4 12h15M13 5.500l6.500 6.500-6.500 6.500" fill="none" stroke="currentColor" stroke-width="2.800" stroke-linecap="round" stroke-linejoin="round"/></svg>'


def art(c, seed):
    """Where a photo is missing: a composition of large shapes, never a grey box."""
    r = [int(x, 16) for x in hashlib.md5(str(seed).encode()).hexdigest()]
    x, y = 20 + r[0] * 3, 24 + r[1] * 3
    return (f'<svg class="photo" viewBox="0 0 100 100" preserveAspectRatio="xMidYMid slice"><rect width="100" height="100" fill="{c["two"]}"/><circle cx="{x}" cy="{y}" r="{26 + r[2]}" fill="{c["pop"]}"/>'
            f'<path d="M0 {60 + r[3]}Q30 {38 + r[4]} 58 {62 + r[5] // 2}T100 {50 + r[6]}V100H0z" fill="{c["deep"]}"/><g fill="none" stroke="{c["ink"]}" stroke-width=".7" opacity=".55">' + "".join(f'<circle cx="{88 - r[7]}" cy="{82 - r[8]}" r="{q}"/>' for q in range(6, 34, 5)) + "</g></svg>")


def picture(d, c, cls=""):
    p = d.get("photo_file")
    if not p:
        return f'<div class="pic {cls}">{art(c, d["headline"])}</div>'
    return f'<div class="pic {cls}"><img class="photo" src="{Path(p).resolve().as_uri()}" style="object-position:{ {"top": "50% 12%", "bottom": "50% 88%", "left": "15% 40%", "right": "85% 40%"}.get(d.get("focus"), "50% 35%")}"></div>'


def mark(b, cls=""):
    """Logo or name."""
    f = b.get("logo")
    if f and Path(f).exists():
        return f'<div class="mark {cls}"><img src="{Path(f).resolve().as_uri()}"></div>'
    return f'<div class="mark {cls}">{tag("b", "", b.get("name"))}</div>' if b.get("name") else ""


def contact(b, cls=""):
    rows = [x for x in (b.get("phone"), b.get("web"), b.get("handle")) if x]
    return f'<div class="contact {cls}">' + "".join(tag("span", "", x) for x in rows[:3]) + "</div>" if rows else ""


def call(d, cls=""):
    return f'<div class="cta {cls}">{tag("span", "", d.get("cta"))}{"" if URDU.search(str(d.get("cta"))) else ARROW}</div>' if d.get("cta") else ""


def seal(d):
    return f'<div class="seal"><div class="fit" data-max="96" data-min="24">{tag("b", "", d["offer"])}</div></div>' if d.get("offer") else ""


def points(d, n=6, cls="", icon=TICK):
    rows = [p for p in d.get("points") or [] if str(p).strip()][:n]
    return f'<ul class="points {cls}{" rtl" if URDU.search(str(rows)) else ""}">' + "".join(f"<li>{icon}{tag('span', '', p)}</li>" for p in rows) + "</ul>" if rows else ""


def facts(d):
    rows = [x for x in (d.get("date"), d.get("time"), d.get("place")) if x]
    return '<div class="facts">' + "".join(tag("span", "", x) for x in rows) + "</div>" if rows else ""


# ---- layouts ------------------------------------------------------------------
def _cover(d, b, c, w, h):
    return f'''{picture(d, c, "full")}<i class="veil"></i><header>{mark(b)}{tag("small", "kicker", d.get("kicker"))}</header>{seal(d)}
<main>{fit(d["headline"], 210)}<div class="under">{tag("p", "sub", d.get("sub"))}{facts(d)}</div><footer>{call(d)}{contact(b)}</footer></main>''', """
.veil{position:absolute;inset:0;background:linear-gradient(to top,var(--deep) 6%,color-mix(in srgb,var(--deep) 88%,transparent) 34%,color-mix(in srgb,var(--deep) 30%,transparent) 58%,transparent 72%),linear-gradient(to bottom,color-mix(in srgb,var(--deep) 62%,transparent),transparent 20%)}
.stage{background:var(--deep);color:var(--oncover)}header{color:var(--oncover)}main{position:absolute;left:var(--m);right:var(--m);bottom:var(--m);height:56%;display:flex;flex-direction:column;gap:calc(var(--u)*2.6)}.fit{align-items:flex-end}.wide main{width:58%;height:78%}
.wide .veil{background:linear-gradient(to right,var(--deep) 18%,color-mix(in srgb,var(--deep) 78%,transparent) 48%,transparent 78%)}.seal{right:var(--m);top:calc(var(--m)*2.1)}"""


def _split(d, b, c, w, h):
    return f'''{picture(d, c)}<i class="edge"></i>{seal(d)}<header>{mark(b, "plate")}</header>
<main>{tag("small", "kicker", d.get("kicker"))}{fit(d["headline"], 190)}{tag("p", "sub", d.get("sub"))}{facts(d)}<footer>{call(d)}{contact(b)}</footer></main>''', """
.pic{position:absolute;inset:0 0 43% 0;clip-path:polygon(0 0,100% 0,100% 82%,0 100%)}.edge{position:absolute;left:0;right:0;top:0;bottom:41.2%;background:var(--pop);clip-path:polygon(0 100%,100% 81.5%,100% 84.5%,0 103%);z-index:1;clip-path:polygon(0 96.8%,100% 79.5%,100% 82%,0 100%)}
main{position:absolute;left:var(--m);right:var(--m);bottom:var(--m);top:calc(57% + var(--u)*1.2);display:flex;flex-direction:column;gap:calc(var(--u)*2)}.fit{align-items:center}.seal{right:var(--m);top:38%;z-index:3}
.wide .pic{inset:0 0 0 52%;clip-path:polygon(16% 0,100% 0,100% 100%,0 100%)}.wide .edge{inset:0 0 0 50%;clip-path:polygon(17.5% 0,19.6% 0,4% 100%,2% 100%)}.wide main{right:50%;top:calc(var(--m)*2.4)}.wide .seal{top:58%;right:44%}
.square main,.square .fit{gap:calc(var(--u)*1.4)}"""


def _arch(d, b, c, w, h):
    return f'''<svg class="lines" viewBox="0 0 100 125" preserveAspectRatio="xMidYMax slice"><g fill="none" stroke="{c["pop"]}" stroke-width=".28">{"".join(f'<circle cx="86" cy="118" r="{r}"/>' for r in range(18, 70, 4))}</g></svg>
<header>{mark(b)}{tag("small", "kicker", d.get("kicker"))}</header><div class="door"><i></i>{picture(d, c)}{seal(d)}</div>
<main>{fit(d["headline"], 150)}{tag("p", "sub", d.get("sub"))}{facts(d)}<footer>{call(d, "line")}{contact(b)}</footer></main>''', """
.lines{position:absolute;inset:0;width:100%;height:100%;opacity:.5}.door{position:absolute;right:var(--m);top:calc(var(--m)*2.5);width:56%;height:44%}.door .pic{position:absolute;inset:0;border-radius:50vw 50vw 0 0;overflow:hidden}.door i{position:absolute;inset:calc(var(--u)*-2.2) calc(var(--u)*2.6) calc(var(--u)*2.2) calc(var(--u)*-2.6);border:calc(var(--u)*.32) solid var(--pop);border-radius:50vw 50vw 0 0}
main{position:absolute;left:var(--m);right:var(--m);bottom:var(--m);top:calc(var(--m)*2.5 + 45.5%);display:flex;flex-direction:column;gap:calc(var(--u)*2)}.fit{align-items:flex-end}.seal{left:-26%;bottom:8%;right:auto;top:auto}
.wide .door{width:36%;height:auto;top:var(--m);bottom:0}.wide main{right:48%;top:calc(var(--m)*2.6)}.wide .seal{left:-20%}.square .door{height:40%;width:50%}.square main{top:calc(var(--m)*2.5 + 41%);gap:calc(var(--u)*1.4)}"""


def _type(d, b, c, w, h):
    ur = bool(URDU.search(d["headline"]))
    rows = lines_of(d["headline"], w > h)
    stack = fit(d["headline"], 260) if ur else '<div class="stack">' + "".join(f'<div class="row"><span>{e(x)}</span></div>' for x in rows) + "</div>"
    return f'''<svg class="lines" viewBox="0 0 100 100" preserveAspectRatio="none"><path d="M100 0V46L46 0z" fill="{c["two"]}"/></svg><header>{mark(b)}{tag("small", "kicker", d.get("kicker"))}</header>
<main>{stack}<div class="under">{tag("p", "sub", d.get("sub"))}{points(d, 3)}{facts(d)}</div><footer>{call(d, "dark")}{contact(b)}</footer></main>''', """
.stage{background:var(--pop);color:var(--onpop)}.fit{align-items:center}.lines{position:absolute;inset:0;width:100%;height:100%;opacity:.9}main{position:absolute;left:var(--m);right:var(--m);bottom:var(--m);top:calc(var(--m)*2.3);display:flex;flex-direction:column;gap:calc(var(--u)*3)}.stack{flex:1;min-height:0;display:flex;flex-direction:column;justify-content:center;font-family:var(--face);font-weight:var(--w);text-transform:var(--case);letter-spacing:var(--track)}.row{line-height:.92;white-space:nowrap;font-size:100px}.row span{display:inline-block}.ur .row{line-height:1.75}.sub{max-width:80%}"""


def _offer(d, b, c, w, h):
    big = d.get("offer") or d.get("price") or ""
    return f'''<i class="sun"></i><header>{mark(b)}{tag("small", "kicker", d.get("kicker"))}</header><div class="hero"><div class="ring">{picture(d, c)}</div><div class="num"><div class="fit" data-max="330" data-min="60">{tag("strong", "head", big)}</div></div></div>
<main>{fit(d["headline"], 130)}{tag("p", "sub", d.get("sub"))}{points(d, 3)}<footer class="ticket">{call(d, "plain")}<div class="side">{facts(d)}{contact(b)}</div></footer></main>''', """
.sun{position:absolute;left:50%;top:33%;width:240vmax;height:240vmax;transform:translate(-50%,-50%);background:repeating-conic-gradient(from 0deg,var(--deep) 0 7.5deg,transparent 7.5deg 15deg);opacity:.75;-webkit-mask:radial-gradient(circle,#000 10%,transparent 34%)}.hero{position:absolute;left:0;right:0;top:calc(var(--m)*1.9);height:47%}.ring{position:absolute;right:-6%;top:0;height:100%;aspect-ratio:1;border-radius:50%;overflow:hidden;border:calc(var(--u)*1.6) solid var(--pop)}.ring .pic{position:absolute;inset:0}
.num{position:absolute;left:var(--m);bottom:-3%;width:62%;height:52%;background:var(--pop);color:var(--onpop);transform:rotate(-4deg);padding:calc(var(--u)*2.4) calc(var(--u)*3.4);display:flex;box-shadow:calc(var(--u)*1.4) calc(var(--u)*1.4) 0 var(--two)}.num .fit{align-items:center;justify-content:center;text-align:center}
main{position:absolute;left:var(--m);right:var(--m);bottom:var(--m);top:calc(51% + var(--m)*1.9);display:flex;flex-direction:column;gap:calc(var(--u)*2)}.ticket{background:var(--ink);color:var(--paper);padding:calc(var(--u)*2.8) calc(var(--u)*3.6);margin:0;-webkit-mask:radial-gradient(circle calc(var(--u)*2.2) at 0 50%,transparent 98%,#000) left/51% 100% no-repeat,radial-gradient(circle calc(var(--u)*2.2) at 100% 50%,transparent 98%,#000) right/51% 100% no-repeat;padding-inline:calc(var(--u)*5)}.ticket .facts{color:inherit}.side{text-align:end}
.wide .hero{left:50%;top:0;height:100%}.wide .ring{height:92%;top:4%;right:-12%}.wide .num{left:6%;width:58%;height:32%;bottom:9%}.wide main{right:50%;top:calc(var(--m)*2.4)}.wide .sun{left:78%;top:50%}.square .hero{height:43%}.square main{top:calc(47% + var(--m)*1.9);gap:calc(var(--u)*1.3)}"""


def _steps(d, b, c, w, h):
    rows = [p for p in d.get("points") or [] if str(p).strip()][:6]
    body = "".join(f'<li><b>{i}</b><div class="fit" data-max="{58 if len(rows) < 5 else 48}" data-min="22">{tag("span", "", p)}</div></li>' for i, p in enumerate(rows, 1))
    return f'''<div class="top">{picture(d, c) if d.get("photo_file") else ""}<header>{mark(b)}{tag("small", "kicker", d.get("kicker"))}</header>{fit(d["headline"], 150)}{tag("p", "sub", d.get("sub"))}</div><ol class="{"rtl" if URDU.search(str(rows)) else ""}">{body}</ol><footer>{call(d)}{contact(b)}</footer>''', """
.stage{display:grid;grid-template-rows:38% minmax(0,1fr) auto}.square.stage{grid-template-rows:33% minmax(0,1fr) auto}.square .top .fit{align-items:center}.top{position:relative;background:var(--pop);color:var(--onpop);padding:var(--m);display:flex;flex-direction:column;gap:calc(var(--u)*1.6);overflow:hidden}.top header{position:relative;inset:auto}.top .pic{position:absolute;inset:0 0 0 58%;clip-path:polygon(24% 0,100% 0,100% 100%,0 100%)}.top:has(.pic) .fit,.top:has(.pic) .sub{width:56%}.top:has(.pic) .kicker{display:none}.top .fit{align-items:flex-end;position:relative}ol{min-height:0;list-style:none;margin:0;padding:calc(var(--u)*2) var(--m) 0;display:flex;flex-direction:column}li{flex:1;min-height:0;display:flex;align-items:center;gap:calc(var(--u)*4);border-bottom:calc(var(--u)*.22) solid color-mix(in srgb,var(--ink) 22%,transparent)}li:last-child{border:0}li b{font:var(--w) calc(var(--u)*10)/1 var(--face);color:var(--popink);width:calc(var(--u)*8);flex:none;text-align:center;font-variant-numeric:lining-nums}li .fit{height:80%;align-items:center;font-weight:560;line-height:1.18}footer{padding:calc(var(--u)*2.4) var(--m) var(--m)}
.stage.wide{grid-template-rows:minmax(0,1fr) auto;grid-template-columns:42% 1fr}.wide .top{grid-row:1/3}.wide li b{font-size:calc(var(--u)*8)}.wide .top .pic{inset:0;clip-path:none;opacity:.25}.wide .top:has(.pic) .fit{width:100%}"""


def _quote(d, b, c, w, h):
    return f'''<svg class="q" viewBox="0 0 100 80"><path fill="{c["pop"]}" d="M0 80V46C0 20 14 4 40 0l4 13C30 17 23 25 22 38h20v42zM56 80V46c0-26 14-42 40-46l4 13c-14 4-21 12-22 25h20v42z"/></svg><header>{mark(b, "right")}</header>
<main>{fit(d["headline"], 128)}<div class="who">{f'<div class="face">{picture(d, c)}</div>' if d.get("photo_file") else ""}<div>{tag("b", "", d.get("kicker"))}{tag("p", "sub", d.get("sub"))}</div></div></main><footer>{call(d)}{contact(b)}</footer>''', """
.q{position:absolute;left:var(--m);top:var(--m);width:34%}main{position:absolute;left:var(--m);right:var(--m);top:27%;bottom:calc(var(--m) + var(--u)*15);display:flex;flex-direction:column;gap:calc(var(--u)*3.6)}.fit{align-items:center}.who{display:flex;align-items:center;gap:calc(var(--u)*3)}.who b{font-size:calc(var(--u)*4.2);font-weight:650}.face{width:calc(var(--u)*17);height:calc(var(--u)*17);border-radius:50%;overflow:hidden;position:relative;flex:none;border:calc(var(--u)*.7) solid var(--pop)}.face .pic{position:absolute;inset:0}
footer{position:absolute;left:var(--m);right:var(--m);bottom:var(--m)}.square .q{width:22%}.square main{top:28%}.wide .q{width:17%}.wide main{left:27%;top:var(--m)}.wide footer{left:27%}"""


def _event(d, b, c, w, h):
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\b", str(d.get("date") or ""))
    day, rest = (m[1], re.sub(r"\s+", " ", (str(d["date"])[:m.start()] + " " + str(d["date"])[m.end():])).strip(" ,-")) if m else ("", d.get("date") or "")
    more = "".join(tag("p", "", x) for x in (d.get("time"), d.get("place")) if x)
    return f'''{picture(d, c)}<i class="tint"></i><header>{mark(b, "plate")}</header><div class="day">{tag("strong", "", day)}{tag("span", "", rest)}</div>
<main>{tag("small", "kicker", d.get("kicker"))}{fit(d["headline"], 180)}{tag("p", "sub", d.get("sub"))}<div class="when">{more}</div><footer>{call(d)}{contact(b)}</footer></main>''', """
.pic{position:absolute;inset:0 0 46% 24%}.tint{position:absolute;inset:0 0 46% 24%;background:var(--pop);mix-blend-mode:multiply;opacity:.38}.day{position:absolute;left:0;top:calc(var(--m)*3);width:42%;background:var(--pop);color:var(--onpop);padding:calc(var(--u)*3.4) calc(var(--u)*3) calc(var(--u)*3.4) var(--m);z-index:2}.day strong{display:block;font:var(--w) calc(var(--u)*27)/.86 var(--face);letter-spacing:-.04em}.day span{display:block;font-size:calc(var(--u)*4.6);font-weight:650;margin-top:calc(var(--u)*1.6);line-height:1.1}
main{position:absolute;left:var(--m);right:var(--m);bottom:var(--m);top:calc(54% + var(--u)*3.6);display:flex;flex-direction:column;gap:calc(var(--u)*1.8)}.fit{align-items:flex-start}.when{display:flex;gap:calc(var(--u)*4);font-size:calc(var(--u)*3.3);font-weight:600;flex-wrap:wrap}.when p{border-left:calc(var(--u)*.8) solid var(--pop);padding-left:calc(var(--u)*1.8);margin:0}
.wide .pic,.wide .tint{inset:0 0 0 56%}.wide main{right:48%;top:44%}.wide .day{width:34%;top:auto;bottom:62%;display:flex;gap:calc(var(--u)*3);align-items:flex-end}.wide header{right:auto}.wide .day strong{font-size:calc(var(--u)*17)}"""


def _admission(d, b, c, w, h):
    return f'''<i class="band"></i><div class="blob"><i></i>{picture(d, c)}</div>{seal(d)}<header>{mark(b, "plate")}</header>
<main><div class="say">{tag("small", "ribbon", d.get("kicker"))}{fit(d["headline"], 170)}{tag("p", "sub", d.get("sub"))}</div>{points(d, 8, "two")}{facts(d)}</main><footer class="base">{call(d, "plain")}{contact(b, "big")}</footer>''', """
.band{position:absolute;right:0;top:0;width:44%;height:50%;background:var(--pop);clip-path:polygon(30% 0,100% 0,100% 100%,0 100%)}.blob{position:absolute;right:calc(var(--m)*.7);top:calc(var(--m)*.9);width:41%;height:42%}.blob .pic{position:absolute;inset:0;border-radius:calc(var(--u)*26) calc(var(--u)*5) calc(var(--u)*26) calc(var(--u)*5);overflow:hidden}.blob i{position:absolute;inset:calc(var(--u)*2.4) calc(var(--u)*-2) calc(var(--u)*-2.4) calc(var(--u)*2);background:var(--two);border-radius:calc(var(--u)*26) calc(var(--u)*5) calc(var(--u)*26) calc(var(--u)*5)}
main{position:absolute;left:var(--m);right:var(--m);top:calc(var(--m)*2.6);bottom:calc(var(--u)*17.5);display:flex;flex-direction:column;gap:calc(var(--u)*3)}.say{height:47%;width:52%;display:flex;flex-direction:column;gap:calc(var(--u)*1.8);align-items:flex-start}.say .fit{width:100%;align-items:center}.ribbon{background:var(--two);color:var(--ontwo);font-size:calc(var(--u)*2.9);font-weight:700;padding:calc(var(--u)*1.1) calc(var(--u)*2.2);transform:rotate(-2.5deg)}.points{flex:1}.points li{font-size:calc(var(--u)*4.1)}.points.two{gap:calc(var(--u)*3) calc(var(--u)*3)}.square .points li{font-size:calc(var(--u)*3.4)}.square .points.two{gap:calc(var(--u)*1.6)}.base{position:absolute;left:0;right:0;bottom:0;height:calc(var(--u)*14.5);background:var(--pop);color:var(--onpop);padding:0 var(--m);align-items:center}.seal{right:calc(var(--m)*.4);top:38%;width:calc(var(--u)*18);height:calc(var(--u)*18)}.square .seal{top:31%}.wide .seal{top:55%}
.wide main{right:44%;top:calc(var(--m)*2.3)}.wide .say{width:100%;height:48%}.wide .blob{width:34%;height:70%}.wide .band{height:100%;width:36%}.square .say{height:43%}.square main{gap:calc(var(--u)*1.6)}"""


def _bento(d, b, c, w, h):
    p = [x for x in d.get("points") or [] if str(x).strip()][:3]
    tiles = "".join(f'<div class="t small s{i}"><div class="fit" data-max="54" data-min="22">{tag("span", "", x)}</div></div>' for i, x in enumerate(p))
    return f'''<div class="t photo-t">{picture(d, c)}{mark(b, "plate")}{seal(d)}</div><div class="t say">{tag("small", "kicker", d.get("kicker"))}{fit(d["headline"], 150)}{tag("p", "sub", d.get("sub"))}</div>{tiles}<div class="t end">{call(d, "plain")}{facts(d)}{contact(b)}</div>''', f"""
.stage{{display:grid;gap:calc(var(--u)*1.8);padding:calc(var(--u)*4);grid-template-columns:repeat(6,1fr);grid-template-rows:{'37% 1fr 15% 10%' if p else '46% 1fr 11%'}}}.t{{position:relative;overflow:hidden;padding:calc(var(--u)*3.4);display:flex;flex-direction:column;gap:calc(var(--u)*1.4)}}.photo-t{{grid-column:1/7;border-radius:calc(var(--u)*9) 0 calc(var(--u)*2) calc(var(--u)*2)}}.photo-t .pic{{position:absolute;inset:0}}.mark.plate{{position:absolute;left:auto;right:0;top:0;border-radius:0 0 0 calc(var(--u)*3)}}.say{{grid-column:1/7;background:var(--deep)}}.say .fit{{align-items:center}}.small{{grid-column:span {6 // max(1, len(p))};background:var(--two);color:var(--ontwo);font-weight:650;line-height:1.12;padding:calc(var(--u)*2.4)}}.small .fit{{align-items:flex-end}}.s1{{background:var(--ink);color:var(--paper)}}.s2{{background:var(--deep);color:var(--ink)}}.end .contact{{padding-right:calc(var(--u)*5)}}.end .contact span:nth-child(3){{display:none}}.end{{grid-column:1/7;background:var(--pop);color:var(--onpop);flex-direction:row;align-items:center;justify-content:space-between;border-radius:calc(var(--u)*2) calc(var(--u)*2) calc(var(--u)*9) 0}}.seal{{left:4%;right:auto;top:auto;bottom:5%}}
.wide.stage{{grid-template-rows:1fr {'22% 14%' if p else '16%'}}}.wide .photo-t{{grid-column:4/7;grid-row:1}}.wide .say{{grid-column:1/4;grid-row:1}}"""


MAKE = {"cover": _cover, "split": _split, "arch": _arch, "type": _type, "offer": _offer, "steps": _steps, "quote": _quote, "event": _event, "admission": _admission, "bento": _bento}

CSS = """*{box-sizing:border-box}html,body{margin:0}.stage{position:relative;width:var(--W);height:var(--H);overflow:hidden;background:var(--paper);color:var(--ink);font-family:Outfit,'Segoe UI',sans-serif;font-size:calc(var(--u)*3);line-height:1.3;--m:calc(var(--u)*6.5)}
h1,p,ul,ol{margin:0}.head{font-family:var(--face);font-weight:var(--w);line-height:var(--lh);text-transform:var(--case);letter-spacing:var(--track);font-size:inherit;text-wrap:balance;display:block}.fit{flex:1;min-height:0;min-width:0;display:flex;align-items:flex-start;width:100%}.wide.l-arch header{right:48%}.rtl li{direction:rtl}.points.rtl{direction:rtl}.fit>*{max-width:100%;overflow-wrap:break-word}.ur{font-family:Nastaliq,serif!important;line-height:1.8!important;letter-spacing:0!important;font-weight:700;text-align:right}.ur.head{width:100%}
header{position:absolute;left:var(--m);right:var(--m);top:var(--m);display:flex;justify-content:space-between;align-items:center;gap:calc(var(--u)*3);z-index:4}.mark img{display:block;max-height:calc(var(--u)*8.5);max-width:calc(var(--u)*30);object-fit:contain}.mark b{font-size:calc(var(--u)*3.7);font-weight:750;letter-spacing:-.01em}.mark.plate{background:#fff;color:#0d1117;padding:calc(var(--u)*1.6) calc(var(--u)*2.4)}.mark.right{margin-left:auto}
.kicker{font-size:calc(var(--u)*3);font-weight:600}.sub{font-size:calc(var(--u)*3.35);line-height:1.38;font-weight:430;text-wrap:pretty}.sub.ur{font-size:calc(var(--u)*3.3)}.pic{overflow:hidden}.pic.full{position:absolute;inset:0}.photo{width:100%;height:100%;object-fit:cover;display:block}
footer{display:flex;align-items:center;justify-content:space-between;gap:calc(var(--u)*3)}.cta{display:inline-flex;align-items:center;gap:calc(var(--u)*1.6);background:var(--pop);color:var(--onpop);font-size:calc(var(--u)*3.7);font-weight:680;padding:calc(var(--u)*1.9) calc(var(--u)*3.4);line-height:1.1;flex:none;max-width:62%}.cta.dark{background:var(--onpop);color:var(--pop)}.cta.plain{background:none;color:inherit;padding:0;font-size:calc(var(--u)*4.4)}.cta.line{background:none;color:inherit;padding:0 0 calc(var(--u)*.9);border-bottom:calc(var(--u)*.45) solid var(--pop)}.arrow{width:1.15em;height:1.15em;flex:none}
.contact{display:flex;flex-direction:column;font-size:calc(var(--u)*2.7);font-weight:560;line-height:1.35;text-align:end}.contact.big span:first-child{font-size:calc(var(--u)*3.9);font-weight:750;line-height:1.2}.contact.big{font-size:calc(var(--u)*2.5)}footer>.contact:only-child{text-align:start}.facts{display:flex;flex-wrap:wrap;gap:calc(var(--u)*.6) calc(var(--u)*3.4);font-size:calc(var(--u)*3.2);font-weight:650;color:var(--popink)}
.points{list-style:none;padding:0;display:grid;gap:calc(var(--u)*1.7) calc(var(--u)*3);align-content:center}.points.two{grid-template-columns:1fr 1fr}.points li{display:flex;gap:calc(var(--u)*1.6);align-items:center;font-size:calc(var(--u)*3.5);font-weight:560;line-height:1.2}.tick{width:calc(var(--u)*4.6);height:calc(var(--u)*4.6);flex:none;background:var(--pop);color:var(--onpop);border-radius:50%;padding:calc(var(--u)*.9)}
.seal{position:absolute;width:calc(var(--u)*23);height:calc(var(--u)*23);background:var(--two);color:var(--ontwo);clip-path:BURST;transform:rotate(-9deg);padding:calc(var(--u)*3.8);display:flex;z-index:4}.seal .fit{align-items:center;justify-content:center;text-align:center}.seal b{font-family:var(--face);font-weight:var(--w);line-height:.98;text-transform:var(--case)}
.count{position:absolute;right:var(--m);bottom:calc(var(--m)*.42);font-size:calc(var(--u)*2.4);font-weight:600;opacity:.7;z-index:5}"""

FIT = """async()=>{await Promise.all([...document.fonts].map(f=>f.load().catch(()=>0)));await document.fonts.ready;await Promise.all([...document.images].map(i=>i.decode().catch(()=>0)));
for(const f of document.querySelectorAll('.fit')){const t=f.firstElementChild;if(!t){f.remove();continue}let lo=+f.dataset.min,hi=+f.dataset.max*UNIT;t.style.overflowWrap='normal';const ok=s=>{t.style.fontSize=s+'px';return t.scrollWidth<=f.clientWidth+1&&t.offsetHeight<=f.clientHeight+1&&t.getBoundingClientRect().width<=0+f.clientWidth*1.15+1};
 while(hi-lo>.5){const m=(lo+hi)/2;ok(m)?lo=m:hi=m}t.style.fontSize=Math.floor(lo)+'px'}
for(const s of document.querySelectorAll('.stack')){const W=s.clientWidth,rows=[...s.children];rows.forEach(r=>{const w=r.firstChild.offsetWidth;r.style.fontSize=100*W/w+'px'});const total=rows.reduce((a,r)=>a+r.offsetHeight,0),k=Math.min(1,s.clientHeight/total);rows.forEach(r=>{const cap=s.clientHeight*.46/(parseFloat(getComputedStyle(r).lineHeight)/parseFloat(r.style.fontSize));r.style.fontSize=Math.min(parseFloat(r.style.fontSize)*k,cap)+'px'})}
const bad=[],box=document.querySelector('.stage').getBoundingClientRect();for(const x of document.querySelectorAll('h1,p,span,b,strong,small')){if(!x.textContent.trim()||x.closest('.count'))continue;const r=x.getBoundingClientRect();if(!r.width)continue;const z=x.closest('.seal,.num');if(!z&&(r.left<box.left-2||r.right>box.right+2||r.top<box.top-2||r.bottom>box.bottom+2))bad.push('outside: '+x.textContent.slice(0,40));const p=x.closest('.fit');if(p&&(x.offsetHeight>p.clientHeight*1.06||x.scrollWidth>p.clientWidth*1.06))bad.push('too long: '+x.textContent.slice(0,40))}
const T=[...document.querySelectorAll('main,footer,.top,ol,.say,.points')];for(const m of T){if(m.scrollHeight>m.clientHeight*1.07+6)bad.push('crowded '+(m.className||m.tagName)+' '+m.scrollHeight+'/'+m.clientHeight)}
const L=[...document.querySelectorAll('h1,.sub,.cta,.contact,.points li,.facts,.kicker,.when,.stack')].map(x=>[x,x.getBoundingClientRect()]);for(let i=0;i<L.length;i++)for(let j=i+1;j<L.length;j++){const [a,p]=L[i],[b,q]=L[j];if(a.contains(b)||b.contains(a))continue;const w=Math.min(p.right,q.right)-Math.max(p.left,q.left),h=Math.min(p.bottom,q.bottom)-Math.max(p.top,q.top);if(w>8&&h>Math.min(p.height,q.height)*.3)bad.push('overlap: '+b.textContent.trim().slice(0,30))}
return [...new Set(bad)]}"""


def page(d, brand, layout, mood, size, seed, count=""):
    w, h = SIZES[size]
    u, c = min(w, h) / 100, colours(mood, brand, seed)
    if layout == "cover" and light(c["deep"]) > .06:                # words on a photo always stand on a dark ground
        c["deep"] = shade(c["pop"], .1, .7)
        c["pop"] = readable(c["pop"], c["deep"], 3)
        c["onpop"] = on(c["pop"])
    face, weight, lh, case, track = FACES[mood]
    body, css = MAKE[layout](d, brand, c, w, h)
    faces = "".join(f"@font-face{{font-family:{n};src:url('{(FONTS / f).resolve().as_uri()}');font-weight:{r}}}" for n, f, r in
                    (("Anton", "anton.woff2", "400"), ("ArchivoX", "archivo.woff2", "100 900;font-stretch:62% 125%"), ("Bricolage", "bricolage.woff2", "200 800"), ("Fraunces", "fraunces.woff2", "100 900"), ("Outfit", "outfit.woff2", "100 900"), ("Nastaliq", "nastaliq.woff2", "400 700")))
    popink = readable(c["pop"], c["paper"], 3.4)
    vs = f"--W:{w}px;--H:{h}px;--u:{u}px;--paper:{c['paper']};--ink:{c['ink']};--pop:{c['pop']};--onpop:{c['onpop']};--popink:{popink};--two:{c['two']};--ontwo:{c['ontwo']};--deep:{c['deep']};--oncover:{on(c['deep'])};--face:{face};--w:{weight};--lh:{lh};--case:{case};--track:{track}"
    kind = "wide" if w > h else "square" if w == h else "tall"
    extra = f'<div class="count">{count}</div>' if count else ""
    return f'<!doctype html><meta charset="utf-8"><style>{faces}{CSS.replace("BURST", burst())}{css}</style><div class="stage {kind} l-{layout}" style="{vs}">{body}{extra}</div>'


# ---- drawing --------------------------------------------------------------------
def draw(jobs):
    """[(html, png path, size)] in one browser. Returns what does not fit, for each."""
    from playwright.sync_api import sync_playwright
    out, box = [], {}

    def go():
        try:
            with sync_playwright() as pw:
                b, why = None, ""
                for ch in ("msedge", "chrome", None):
                    try:
                        b = pw.chromium.launch(headless=True, **({"channel": ch} if ch else {}))
                        break
                    except Exception as ex:
                        why = str(ex).splitlines()[0]
                if not b:
                    raise ValueError("Edge or Chrome could not be started: " + why[:120])
                for doc, png, size in jobs:
                    w, h = SIZES[size]
                    pg = b.new_page(viewport={"width": w, "height": h})
                    pg.route("**/*", lambda r: r.continue_() if r.request.url.startswith(("file:", "data:")) else r.abort())
                    tmp = WORKSPACE / f".design-{time.time_ns()}.html"
                    tmp.write_text(doc, "utf-8")
                    try:
                        pg.goto(tmp.as_uri(), wait_until="load", timeout=30000)
                        out.append(pg.evaluate(FIT.replace("UNIT", str(min(w, h) / 1080))))
                        pg.screenshot(path=str(png))
                    finally:
                        tmp.unlink(missing_ok=True)
                        pg.close()
                b.close()
        except Exception as ex:
            box["error"] = str(ex).splitlines()[0][:200]
    t = threading.Thread(target=go, daemon=True)               # the library needs a thread of its own
    t.start()
    t.join(110)
    if len(out) < len(jobs):
        raise ValueError("The design could not be drawn. " + box.get("error", "It took too long."))
    return out


def latest(n=12):
    return [{"id": x["id"], "file": x["file"], "title": x["content"].get("headline", ""), "at": x.get("changed") or x["created"]} for x in store.docs("design", n) if (WORKSPACE / x["file"]).exists()]


def brand():
    b = store.doc("brand") or {}
    if b.get("logo") and not Path(b["logo"]).exists():
        b = {**b, "logo": ""}
    return b


def save_brand(data):
    old = store.doc("brand") or {}
    b = {k: re.sub(r"\s+", " ", str(data.get(k, old.get(k, "")) or "")).strip()[:120] for k in ("name", "tagline", "about", "phone", "web", "handle", "color", "color2", "mood")}
    for k in ("color", "color2"):
        if b[k] and not re.fullmatch(r"#[0-9a-fA-F]{6}", b[k]):
            raise ValueError("Write colours like #0a7d5c.")
    b["mood"] = b["mood"] if b["mood"] in FACES else ""
    b["logo"] = old.get("logo", "")
    raw = data.get("logo_data")
    if raw == "":
        b["logo"] = ""
    elif raw:
        b["logo"] = str(_image(raw, "logo"))
    store.save_doc("brand", "brand", b)
    publish("brand", brand=public(b))
    return public(b)


def public(b=None):
    b = b or brand()
    return {**{k: b.get(k, "") for k in ("name", "tagline", "about", "phone", "web", "handle", "color", "color2", "mood")}, "logo": bool(b.get("logo"))}


def _image(raw, name):
    """A picture from the interface, checked and written again, so that only pixels are kept."""
    import io

    from PIL import Image
    try:
        im = Image.open(io.BytesIO(base64.b64decode(raw.split(",", 1)[-1])))
        im.load()
    except Exception:
        raise ValueError("This file is not a picture. Use PNG or JPG.") from None
    im = im.convert("RGBA")
    im.thumbnail((1200, 1200))
    folder = WORKSPACE / "Brand"
    folder.mkdir(exist_ok=True)
    p = folder / f"{name}.png"
    im.save(p)
    return p


def learn_style(raw):
    """Reads look and colours from a post the user likes. The picture itself is not copied."""
    from . import system
    from .llm import llm, parse_json
    from PIL import Image
    with Image.open(_image(raw, "sample")) as im:
        url = system.jpeg_url(im.convert("RGB"))
    msg = llm.chat([{"role": "user", "content": [{"type": "text", "text": "Describe the design style of this picture for a designer. JSON only: "
                    '{"mood": "bold (heavy condensed capitals) | modern (clean, technology) | elegant (serif, luxury) | friendly (round, playful) | fresh (wide heavy letters, sport, food)", "color": "#rrggbb main brand colour", "color2": "#rrggbb second colour"}'}, {"type": "image_url", "image_url": {"url": url}}]}], need_vision=True, max_tokens=300)
    got = parse_json(msg["content"])
    ok = lambda c: c if re.fullmatch(r"#[0-9a-fA-F]{6}", str(c)) else ""
    mood = str(got.get("mood", "")).split()[0].lower() if got.get("mood") else ""
    return {"mood": mood if mood in FACES else "", "color": ok(got.get("color")), "color2": ok(got.get("color2"))}


# ---- photos ------------------------------------------------------------------------
def ai_picture(what, size):
    """A picture made by FLUX with the free daily allowance of Cloudflare Workers AI."""
    from .makers import _out
    key, account = vault.get("cloudflare"), settings["cf_account"].strip()
    if not key or not account:
        return None
    text = f"Professional advertising photograph, {what}. Natural light, sharp focus, rich colours, shallow depth of field, clean uncluttered background with empty space, no text, no letters, no logos, no watermark."
    r = requests.post(f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/@cf/black-forest-labs/flux-1-schnell", headers={"Authorization": "Bearer " + key}, json={"prompt": text[:2000], "steps": 8}, timeout=60)
    if r.status_code != 200:
        log(f"Cloudflare pictures: {r.status_code}", level="warn")
        return None
    p = _out(what, ".jpg", "Pictures")
    p.write_bytes(base64.b64decode(r.json()["result"]["image"]))
    return p


def stock(what, tall=True):
    """Pixabay with the user's free key."""
    from .makers import UA, _out
    key = vault.get("pixabay")
    if not key:
        return None
    r = requests.get("https://pixabay.com/api/", params={"key": key, "q": what[:95], "image_type": "photo", "orientation": "vertical" if tall else "horizontal", "safesearch": "true", "min_width": 1000, "per_page": 6, "order": "popular"}, headers=UA, timeout=15)
    hits = r.json().get("hits") if r.status_code == 200 else None
    if not hits:
        return None
    x = hits[int(time.time()) % len(hits)]
    b = requests.get(x["largeImageURL"], headers=UA, timeout=30)
    p = _out(what, ".jpg", "Pictures")
    p.write_bytes(b.content)
    return p


def stock_clip(what, tall=True, skip=()):
    """A short free film from Pixabay: (file, page) or None."""
    from .makers import UA, _out
    key = vault.get("pixabay")
    if not key:
        return None
    r = requests.get("https://pixabay.com/api/videos/", params={"key": key, "q": what[:95], "safesearch": "true", "per_page": 20, "order": "popular"}, headers=UA, timeout=15)
    hits = [x for x in r.json().get("hits", []) if x["id"] not in skip and x.get("duration", 0) >= 4] if r.status_code == 200 else []
    if not hits:
        return None

    def shape(x):                                             # upright films first when an upright one is wanted
        v = x["videos"]["medium"]
        return (v["height"] > v["width"]) != tall
    x = sorted(hits, key=shape)[0]
    kinds = [x["videos"][k] for k in ("large", "medium", "small") if x["videos"].get(k, {}).get("url")]
    v = next((k for k in kinds if k.get("size", 0) < 60_000_000 and max(k["width"], k["height"]) <= 2000), kinds[-1])
    p = _out(what, ".mp4", "Footage")
    with requests.get(v["url"], headers=UA, timeout=60, stream=True) as d:
        d.raise_for_status()
        with p.open("wb") as f:
            for chunk in d.iter_content(1 << 18):
                f.write(chunk)
    return p, x["id"]


def find_photo(what, size):
    from .makers import photo
    w, h = SIZES[size]
    for how in (lambda: ai_picture(what, size), lambda: stock(what, h >= w), lambda: WORKSPACE / photo(what, 1)[0]["file"]):
        try:
            p = how()
            if p and usable(p):
                return p
        except Exception as ex:
            log(f"Photo: {str(ex)[:120]}", level="warn")
    return None


def usable(p):
    from PIL import Image
    try:
        with Image.open(p) as im:
            return min(im.size) >= 600
    except Exception:
        return False


# ---- making a post --------------------------------------------------------------------
def choose(d, seen=()):
    """The layout that suits the content, and not the same as last time."""
    n = len([p for p in d.get("points") or [] if str(p).strip()])
    words = " ".join(str(d.get(k) or "") for k in ("headline", "kicker", "sub")).lower()
    order = (["admission", "bento"] if n >= 3 and re.search(r"admission|course|class|enrol|service|dakhla|داخل", words) else ["steps", "bento"] if n >= 3 else ["event", "split"] if d.get("date") and d.get("place")
             else ["offer", "split"] if d.get("offer") else []) + (["cover", "split", "arch", "bento"] if d.get("photo_file") else ["type", "bento", "split"])
    order = [x for x in dict.fromkeys(order) if not (x == "bento" and n not in (0, 2, 3))]
    return next((x for x in order if x not in seen), order[0]), order


def words_check(d):
    limit = {"headline": 90, "kicker": 40, "sub": 170, "cta": 32, "offer": 14, "date": 40, "time": 40, "place": 70}
    long = [f"{k} has {len(str(d[k]))} letters, at most {n} fit" for k, n in limit.items() if len(str(d.get(k) or "")) > n]
    long += [f"point {i} is longer than 60 letters" for i, p in enumerate(d.get("points") or [], 1) if len(str(p)) > 60]
    if not str(d.get("headline") or "").strip():
        long.append("headline is missing")
    return long


def look(png, d):
    """A model that can see judges the finished picture. '' when it is good or nobody can look."""
    from . import system
    from .llm import llm, parse_json
    from PIL import Image
    try:
        with Image.open(png) as im:
            url = system.jpeg_url(im.convert("RGB").resize((im.width * 2 // 3, im.height * 2 // 3)))
        msg = llm.chat([{"role": "user", "content": [{"type": "text", "text": f"You are a strict art director. This post must say: {d['headline']}. Look for real faults only: the photo does not suit the message, a face or the main subject is covered or cut off, words that cannot be read. "
                        'Answer with JSON only: {"good": true or false, "photo_wrong": true or false, "focus": "top|center|bottom|left|right", "photo_search": "better photo in five English words", "layout_wrong": true or false, "why": "short"}'}, {"type": "image_url", "image_url": {"url": url}}]}], need_vision=True, max_tokens=400, patience=20)
        return parse_json(msg["content"])
    except Exception as ex:
        from .stopper import Cancelled
        if isinstance(ex, Cancelled):
            raise
        return {}


def make(d, name="", size="post", layout="", mood="", photo="", options=1, check=True):
    """One post, or several different ones to choose from. Returns the files."""
    from .makers import _out
    from .stopper import check as stopped
    size = size if size in SIZES else "post"
    b = brand()
    mood = mood if mood in FACES else b.get("mood") or "modern"
    wrong = words_check(d)
    if wrong:
        raise ValueError("Shorten the text and try again: " + "; ".join(wrong) + ".")
    d = {**d, "headline": str(d["headline"]).strip()}
    if photo and not d.get("photo_file"):
        p = WORKSPACE / photo
        if re.search(r"\.(jpe?g|png|webp)$", photo, re.I) and p.resolve().is_relative_to(WORKSPACE.resolve()) and p.exists():
            d["photo_file"] = str(p)
        else:
            f = find_photo(photo, size)
            d["photo_file"] = str(f) if f else ""
            d["photo_words"] = photo
    stopped()
    seen = [x.get("layout") for x in store.docs("design", 3)]
    first, order = choose(d, seen)
    picks = [layout] if layout in MAKE else [first]
    if layout in ("cover", "arch", "event") and not d.get("photo_file"):
        picks = [first]                                 # these live from their photo
    picks += [x for x in order + ["split", "type", "bento"] if x not in picks and not (x == "bento" and len(d.get("points") or []) not in (0, 2, 3))]
    options = max(1, min(3, int(options or 1)))
    seed0 = int(hashlib.md5((name + d["headline"]).encode()).hexdigest(), 16) % 97
    made, tried = [], 0
    for i, lay in enumerate(picks):
        if len(made) >= options or tried > options + 3:
            break
        tried += 1
        seed = seed0 + i
        png = _out(name or d["headline"], ".png", "Designs")
        bad = draw([(page(d, b, lay, mood, size, seed), png, size)])[0]
        stopped()
        if bad and i < len(picks) - 1 and (tried <= options + 3):
            log(f"Design {lay}: {'; '.join(bad)[:160]}", who="Pixel")
            png.unlink(missing_ok=True)
            continue                                         # the text does not sit well here: take the next layout
        if check and d.get("photo_file"):
            v = look(png, d)
            if v and not v.get("good", True):
                change = False
                if v.get("photo_wrong") and d.get("photo_words") and v.get("photo_search"):
                    f = find_photo(str(v["photo_search"])[:80], size)
                    if f:
                        d["photo_file"], change = str(f), True
                if v.get("focus") in ("top", "bottom", "left", "right"):
                    d["focus"], change = v["focus"], True
                if change:
                    draw([(page(d, b, lay, mood, size, seed), png, size)])
        rel = png.relative_to(WORKSPACE).as_posix()
        store.save_doc("design", "ds_" + hashlib.md5(rel.encode()).hexdigest()[:12], {"id": "ds_" + hashlib.md5(rel.encode()).hexdigest()[:12], "file": rel, "content": d, "layout": lay, "mood": mood, "size": size, "seed": seed, "created": time.time()})
        made.append(rel)
    publish("files")
    publish("designs", designs=latest())
    return made


def change(file, new, layout="", mood="", photo="", colours_next=False):
    """The same post with other words, photo, layout or colours."""
    rel = str(file).replace("\\", "/").strip()
    x = next((x for x in store.docs("design", 300) if x["file"] == rel or x["file"].endswith("/" + rel) or Path(x["file"]).stem == Path(rel).stem), None)
    if not x:
        raise ValueError("This design was not made here, so it cannot be changed. Make a new one.")
    d = {**x["content"], **{k: v for k, v in new.items() if v not in (None, "")}}
    if photo:
        d.update(photo_file="", photo_words="")
    b, lay, md = brand(), layout if layout in MAKE else x["layout"], mood if mood in FACES else x["mood"]
    if words_check(d):
        raise ValueError("Shorten the text and try again: " + "; ".join(words_check(d)) + ".")
    if photo:
        p = WORKSPACE / photo
        f = p if re.search(r"\.(jpe?g|png|webp)$", photo, re.I) and p.exists() and p.resolve().is_relative_to(WORKSPACE.resolve()) else find_photo(photo, x["size"])
        d["photo_file"] = str(f or "")
    seed = x["seed"] + (1 if colours_next else 0)
    png = WORKSPACE / x["file"]
    bad = draw([(page(d, b, lay, md, x["size"], seed), png, x["size"])])[0]
    store.save_doc("design", x["id"], {**x, "content": d, "layout": lay, "mood": md, "seed": seed, "changed": time.time()})
    publish("files")
    publish("designs", designs=latest())
    return x["file"], bad


def carousel(slides, name="", size="post", mood="", photo=""):
    """Several pictures that belong together: a cover, one idea per picture, and a last one with the call."""
    from .makers import _out
    if not 2 <= len(slides) <= 10:
        raise ValueError("A carousel has 2 to 10 pictures.")
    b, mood = brand(), mood if mood in FACES else (brand().get("mood") or "modern")
    wrong = [f"picture {i}: {'; '.join(words_check(s))}" for i, s in enumerate(slides, 1) if words_check(s)]
    if wrong:
        raise ValueError("Shorten the text and try again. " + ". ".join(wrong))
    pic = find_photo(photo, size) if photo else None
    seed = int(hashlib.md5((name + slides[0]["headline"]).encode()).hexdigest(), 16) % 97
    folder = _out(name or slides[0]["headline"], ".x", "Designs").with_suffix("")
    folder.mkdir(parents=True, exist_ok=True)
    jobs = []
    for i, s in enumerate(slides, 1):
        s = {**s, "photo_file": str(pic) if pic and i == 1 else ""}
        n = len([p for p in s.get("points") or [] if str(p).strip()])
        lay = ("cover" if pic else "type") if i == 1 else "steps" if n >= 2 else "type"
        jobs.append((page(s, b, lay, mood, size, seed, f"{i} / {len(slides)}"), folder / f"{i:02}.png", size))
    bad = draw(jobs)
    publish("files")
    return [j[1].relative_to(WORKSPACE).as_posix() for j in jobs], [f"picture {i}: {b[0]}" for i, b in enumerate(bad, 1) if b]
