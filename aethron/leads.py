"""Customers to talk to. Several sources are read, every business is opened and checked, what does not fit is thrown out,
and the search goes on through the parts of the city until the wanted number is there or nothing new comes."""
import html
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote_plus, unquote, urljoin, urlparse

import requests

from . import makers, stopper, tasks, web
from .bus import publish
from .config import WORKSPACE, log, redact, settings, vault
from .tongue import tongue

ASK = re.compile(r"\b(?:find|get|search|collect|give|need|want|generate|make|bring|nikal\w*|dh?oo?nd\w*|dhund\w*|chahiye|chahye|chaiye|chye|la(?:o| do| kar| kr)|banao|bana|do)\b", re.I)
WHAT = re.compile(r"\b(?:leads?|prospects?|lead generation)\b|\b(?:businesses|companies|shops|clinics|restaurants|gyms|salons|schools|dentists|hotels|agencies|stores|academies|clients|customers)\b.{0,60}\b(?:phone|number|numbers|contact|contacts|email|emails|whatsapp)\b|لیڈز", re.I)
NOT = re.compile(r"\b(?:how (?:to|do|can)|kaise|kese|kasy|what is|kya hai|kya hoti|post|reel|video|script|landing page|website banao|ad copy|campaign|message|follow.?up|crm|team lead|call the|open|delete)\b", re.I)
waiting = {"until": 0.0, "said": ""}

PLAN = """The user wants a list of businesses to contact as customers. Return only JSON:
{"kinds":["kind of business in English, singular, as one would type it into a map search"],"places":["City or area, Country"],"count":20,"site":"any|without|with","must":["phone"|"email"|"whatsapp"|"social"],"offer":"what the user sells to them, if said","extra":"any other condition, in English"}
- Use only what the user said. "kinds" or "places" stay [] when nothing says them. A country is added when it is obvious from the city.
- "site" is "without" only when the user asks for businesses with no website. "must" lists only contacts the user clearly insists on.
- No number said: 20."""

READ = """Below is the text of web pages. List every business of the wanted kind that stands in it. Return only JSON {"found":[{"name":"","phone":"","email":"","website":"","address":""}]}.
Copy names, numbers and addresses exactly from the text. Leave a field empty when the text does not say it. Never guess. No portals, no job adverts, no articles, only the businesses themselves."""

JUDGE = """You check a list of possible customers for a salesperson. Return only JSON {"list":[{"n":1,"fit":0-10,"line":"..."}]} with every number.
- fit: how well this business is what was asked for (kind, place, extra conditions). Another kind of business, another city, a directory, a government office or a closed one is 0 to 3.
- line: a first message of one or two friendly sentences from the salesperson to this business. Build it only on the facts given for it. No invented numbers, no false compliments, no claim to be a customer. Language: %s."""


def wish(text):
    said = text.split("\nAttached:")[0]
    return len(said) < 1200 and bool(WHAT.search(said)) and bool(ASK.search(said)) and not NOT.search(said)


def _say(en, ur):
    return en if tongue.language == "en" else ur


def plan(text):
    from .llm import llm, parse_json
    d = parse_json(llm.complete(text[:2000], PLAN, max_tokens=700, patience=25)) or {}
    if not isinstance(d, dict):
        d = {}

    def texts(k, n):
        v = d.get(k)
        return [str(x).strip()[:80] for x in (v if isinstance(v, list) else [v] if v else []) if str(x).strip()][:n]
    try:
        count = int(d.get("count") or 20)
    except (TypeError, ValueError):
        count = 20
    return {"kinds": texts("kinds", 4), "places": texts("places", 6), "count": max(1, min(100, count)), "site": d.get("site") if d.get("site") in ("without", "with") else "any",
            "must": [m for m in texts("must", 4) if m in ("phone", "email", "whatsapp", "social")], "offer": str(d.get("offer") or "")[:200], "extra": str(d.get("extra") or "")[:300]}


# ---- where businesses are found ------------------------------------------------------------------
def _row(name, phone="", email="", site="", address="", source="", sure=False, **more):
    return {"name": re.sub(r"\s+", " ", html.unescape(str(name or ""))).strip(" .|-*")[:90], "phone": clean_phone(phone), "email": str(email or "").strip().lower()[:80], "website": str(site or "").strip()[:200], "address": re.sub(r"\s+", " ", str(address or "")).strip()[:160],
            "source": source, "sure": bool(sure), "facebook": "", "instagram": "", "whatsapp": "", "rating": "", "reviews": "", "map": "", "facts": [], **more}


def clean_phone(p):
    m = re.search(r"\+?\(?\d[\d\s().\-/]{5,20}\d", str(p or ""))
    s = re.sub(r"[^\d+ ]", "", m[0].replace("-", " ")).strip() if m else ""
    return re.sub(r"\s+", " ", s) if 7 <= len(re.sub(r"\D", "", s)) <= 15 else ""


def key_of(phone):
    return re.sub(r"\D", "", phone or "")[-9:]


def google_places(kind, place, limit=60):
    """Google's own list, with a key of the user. Stops before the free calls of the month are used up."""
    key = vault.get("google_places")
    if not key:
        return []
    month, n = (settings["places_used"].split(":") + ["0"])[:2] if settings["places_used"] else ("", "0")
    n = int(n) if month == time.strftime("%Y-%m") else 0
    out, page = [], ""
    fields = ("displayName", "formattedAddress", "nationalPhoneNumber", "internationalPhoneNumber", "websiteUri", "rating", "userRatingCount", "googleMapsUri", "primaryTypeDisplayName", "businessStatus")
    while len(out) < limit:
        if n >= 900:
            log("Google Places: the free calls of this month are almost used up, so it rests until the next month.", level="warn")
            break
        r = requests.post("https://places.googleapis.com/v1/places:searchText", timeout=25, json={"textQuery": f"{kind} in {place}", "pageSize": 20, **({"pageToken": page} if page else {})},
                          headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": ",".join("places." + f for f in fields) + ",nextPageToken"})
        n += 1
        settings.update({"places_used": f"{time.strftime('%Y-%m')}:{n}"})
        if r.status_code != 200:
            raise ValueError("Google Places: " + redact(str((r.json().get("error") or {}).get("message", r.status_code)))[:160])
        d = r.json()
        for x in d.get("places", []):
            if x.get("businessStatus", "OPERATIONAL") == "OPERATIONAL":
                out.append(_row((x.get("displayName") or {}).get("text"), x.get("internationalPhoneNumber") or x.get("nationalPhoneNumber"), "", x.get("websiteUri"), x.get("formattedAddress"), "Google Places", True,
                                rating=x.get("rating") or "", reviews=x.get("userRatingCount") or "", map=x.get("googleMapsUri") or "", type=(x.get("primaryTypeDisplayName") or {}).get("text", "")))
        page = d.get("nextPageToken")
        if not page:
            break
    return out


MAPS = ("gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash")


def google_maps(kind, place, n=20, skip=()):
    """Google Maps through the user's own Gemini key. Numbers from an AI answer count as sure only after a second source confirms them."""
    from . import gemini
    from .llm import llm
    ask = (f"List up to {n} real, operating businesses of this kind in this area from Google Maps: {kind} in {place}." + (f" Leave out these: {', '.join(skip[:40])}." if skip else "")
           + "\nOne per line, exactly: name | phone | address | website | rating. Leave a field empty when Google Maps does not give it; never fill it from memory. No other text.")
    for slot in range(6):
        key = llm.key("gemini", slot)
        for tool in ("googleMaps", "googleSearch") if key else ():
            for model in MAPS:
                stopper.check()
                try:
                    r = requests.post(f"{gemini.BASE}/models/{model}:generateContent", headers={"x-goog-api-key": key}, timeout=60, json={"contents": [{"role": "user", "parts": [{"text": ask}]}], "tools": [{tool: {}}]})
                except requests.RequestException:
                    continue
                if r.status_code != 200:
                    continue
                c = (r.json().get("candidates") or [{}])[0]
                text = "".join(p.get("text", "") for p in (c.get("content") or {}).get("parts") or [] if not p.get("thought"))
                spots = {(g["maps"].get("title") or "").lower(): g["maps"].get("uri", "") for g in (c.get("groundingMetadata") or {}).get("groundingChunks") or [] if g.get("maps")}
                rows = []
                for line in text.splitlines():
                    f = [x.strip(" *`") for x in line.strip().strip("|").split("|")]
                    if len(f) < 3 or f[0].lower() in ("name", "") or set(f[0]) <= set("-: "):
                        continue
                    f += [""] * 5
                    name = re.sub(r"^\d+[.)]\s*", "", f[0])
                    site = f[3] if "." in f[3] and " " not in f[3] else ""
                    rows.append(_row(name, f[1], "", site, f[2], "Google Maps" if tool == "googleMaps" else "Google Search", False, rating=(re.search(r"[1-5](?:\.\d)?", f[4]) or [""])[0], map=spots.get(name.lower(), "")))
                if rows:
                    return rows
    return []


def open_map(kind, place, n=60):
    rows = makers.businesses(kind, place, False, n)
    return [_row(r["name"], r["phone"], r["email"], r["website"], r["address"], "OpenStreetMap", True, type=r["type"]) for r in rows]


PORTALS = re.compile(r"(?:^|\.)(?:google|bing|yahoo|youtube|wikipedia|tripadvisor|yelp|foursquare|linkedin|pinterest|twitter|x|tiktok|olx|daraz|indeed|rozee|glassdoor|justdial|yellowpages\w*|businesslist|cybo|hamariweb|marham|oladoc|zameen|foodpanda|booking|agoda|findglocal|yellow\w*|vymaps|top-rated|threebestrated|cylex\w*|hotfrog|kompass)\.", re.I)


def _raw(url, limit=900_000):
    """The page as it is, with the links and the foot, where shops write how to reach them."""
    if "://" not in url:
        url = "https://" + url
    for _ in range(5):
        web._public(url)
        r = requests.get(url, headers=web.UA, timeout=12, allow_redirects=False, stream=True)
        if r.is_redirect:
            url = urljoin(url, r.headers["location"])
            r.close()
            continue
        break
    r.raise_for_status()
    if "html" not in r.headers.get("content-type", "html"):
        raise ValueError("not a page")
    return url, r.raw.read(limit, decode_content=True).decode(r.encoding if "charset" in r.headers.get("content-type", "").lower() else "utf-8", "replace")


def _words(page):
    t = re.sub(r"(?is)<(script|style|svg|noscript)\b.*?</\1>", " ", page)
    t = re.sub(r'(?i)<a\b[^>]*href="(?:tel|mailto):([^"?]+)[^>]*>', r" \1 ", t)
    return re.sub(r"[ \t]*\n\s*", "\n", re.sub(r"[ \t\xa0]+", " ", html.unescape(re.sub(r"<[^>]+>", "\n", t)))).strip()


def pages(kind, place, asked):
    """Reads what the web lists for this kind of business: directories, their own sites, local pages."""
    from .llm import llm, parse_json
    hits = []
    for q in (f"{kind} in {place} phone number address", f"list of {kind} {place} contact email", f"best {kind} {place} whatsapp contact"):
        stopper.check()
        if q in asked:
            continue
        asked.add(q)
        try:
            hits += web.search(q, 8)
        except ValueError as e:
            log(str(e)[:160], who="Hunter", level="warn")
            break
    texts, seen = [], set()
    for x in hits:
        if x["snippet"] and not x["url"]:
            texts.append(("Google Search", x["snippet"]))
        elif x["url"] and x["url"] not in seen and not re.search(r"(?:google|youtube|facebook|instagram|linkedin|tiktok)\.com", x["url"]):
            seen.add(x["url"])

    def read(url):
        try:
            u, page = _raw(url)
            return urlparse(u).hostname.replace("www.", ""), _words(page)[:14000]
        except Exception:
            return None
    token = stopper.current()

    def scoped(u):
        with stopper.scope(token):
            return read(u)
    with ThreadPoolExecutor(6) as pool:
        texts += [t for t in pool.map(scoped, list(seen)[:10]) if t]
    out = []
    for host, text in texts:
        if len(re.findall(r"\+?\d[\d\s()-]{7,}\d", text)) < 1:
            continue
        stopper.check()
        try:
            d = parse_json(llm.complete(f"Wanted: {kind} in {place}\n\nText from {host}:\n{text}", READ, max_tokens=3500, patience=30)) or {}
        except stopper.Cancelled:
            raise
        except Exception as e:
            log(f"Reading {host}: {str(e)[:120]}", who="Hunter", level="warn")
            continue
        digits, low = re.sub(r"\D", "", text), text.lower()
        for x in d.get("found") or [] if isinstance(d, dict) else []:
            if not isinstance(x, dict) or not x.get("name"):
                continue
            r = _row(x["name"], x.get("phone"), x.get("email"), x.get("website"), x.get("address"), host, True)
            if r["name"].lower()[:14] not in low:                      # not on the page: the model made it up
                continue
            r["phone"] = r["phone"] if key_of(r["phone"]) and key_of(r["phone"]) in digits else ""
            r["email"] = r["email"] if r["email"] and r["email"] in low else ""
            r["website"] = r["website"] if r["website"] and (urlparse(r["website"] if "://" in r["website"] else "https://" + r["website"]).hostname or "-").replace("www.", "") in low else ""
            out.append(r)
    return out


# ---- one list out of many ----------------------------------------------------------------------------
def _name(n):
    return re.sub(r"\W+", "", re.sub(r"\b(?:the|pvt|private|ltd|limited|llc|inc|co|pakistan)\b", "", n.lower()))


def merge(have, new):
    """Adds what is new; a business that is known already only gains what was missing."""
    added = 0
    for r in new:
        if len(_name(r["name"])) < 3:
            continue
        k = key_of(r["phone"])
        old = next((h for h in have if _name(h["name"]) == _name(r["name"]) and (not k or not key_of(h["phone"]) or key_of(h["phone"]) == k) or k and key_of(h["phone"]) == k), None)
        if not old:
            have.append(r)
            added += 1
            continue
        if k and key_of(old["phone"]) == k:                             # two sources say the same
            old["sure"] = old["sure"] or r["sure"] or old["source"] != r["source"]
        elif k and not old["phone"]:
            old["phone"], old["sure"] = r["phone"], r["sure"]
        for f in ("email", "website", "address", "rating", "reviews", "map"):
            old[f] = old[f] or r[f]
        if r["source"] not in old["source"]:
            old["source"] += ", " + r["source"]
    return added


BAD_MAIL = re.compile(r"\.(?:png|jpe?g|gif|webp|svg|css|js)$|example\.|sentry|wixpress|domain\.com|yourmail|email\.com|@2x|godaddy", re.I)


def look(r, place=""):
    """Opens the website of a business and takes down how to reach it and what is wrong with the site."""
    site = r["website"]
    host = (urlparse(site if "://" in site else "https://" + site).hostname or "") if site else ""
    for name in ("facebook", "instagram"):
        if name + ".com" in host:
            r[name], r["website"], site = site, "", ""
    if not site:
        r["facts"] = ["no website found"]
        return r
    try:
        url, page = _raw(site)
        html_ = page
        inner = [urljoin(url, html.unescape(h)) for h in re.findall(r'href="([^"#]+)"', page) if re.search(r"contact|about|rabta", h, re.I)]
        inner = [u for u in dict.fromkeys(inner) if urlparse(u).hostname == urlparse(url).hostname][:2]
        for u in inner:
            stopper.check()
            try:
                html_ += _raw(u)[1]
            except stopper.Cancelled:
                raise
            except Exception:
                continue
    except stopper.Cancelled:
        raise
    except Exception:
        r["facts"] = ["the website does not open"]
        return r
    text = html.unescape(unquote(html_))
    mails = [m.lower() for m in re.findall(r"[\w.+-]{2,40}@(?:[\w-]+\.){1,4}[a-zA-Z]{2,12}", text) if not BAD_MAIL.search(m)]
    own = host.replace("www.", "")
    mails.sort(key=lambda m: not m.endswith("@" + own))
    r["email"] = r["email"] or (mails[0] if mails else "")
    for name in ("facebook", "instagram"):
        m = re.search(rf'https?://(?:www\.|web\.|m\.)?{name}\.com/(?!sharer|share|plugins|tr\b|p/|dialog|profile\.php\?id=0)[\w.\-/?=]{{3,80}}', text)
        r[name] = r[name] or (m[0].rstrip("/") if m else "")
    m = re.search(r"(?:wa\.me/|api\.whatsapp\.com/send/?\?phone=|whatsapp://send\?phone=)\+?(\d{9,15})", text)
    if m:
        r["whatsapp"] = "https://wa.me/" + m[1]
    phones = [clean_phone(x) for x in re.findall(r'tel:([^"\'>]{7,24})', text)]
    if r["phone"] and key_of(r["phone"]) in re.sub(r"\D", "", _words(html_)) + " " + " ".join(key_of(p) for p in phones):
        r["sure"] = True
    elif any(phones):
        if not r["sure"] or not r["phone"]:
            r["phone"], r["sure"] = next(p for p in phones if p), True
    facts = []
    if url.startswith("http://"):
        facts.append("the website is not secure (no https)")
    if not re.search(r'name=["\']?viewport', page, re.I):
        facts.append("the website is not made for phones")
    if not r["whatsapp"]:
        facts.append("no WhatsApp link on the website")
    if not (r["facebook"] or r["instagram"]):
        facts.append("no social pages linked")
    r["facts"] = facts or ["website in good order"]
    return r


def _find_site(r, place):
    """Is there a website or a page after all? Asked before 'no website' is written down."""
    want = _name(r["name"])
    for x in web.search(f'{r["name"]} {place.split(",")[0]}', 6):
        host = (urlparse(x["url"]).hostname or "").replace("www.", "")
        near = want[:9] in _name(x["title"]) or want[:9] in re.sub(r"\W", "", x["url"].lower())
        if not host or not near:
            continue
        for name in ("facebook", "instagram"):
            if name + ".com" in host and not r[name]:
                r[name] = x["url"].split("?")[0]
        if not re.search(r"facebook|instagram", host) and not PORTALS.search("." + host) and want[:6] in re.sub(r"\W", "", host):
            r["website"] = r["website"] or f"https://{host}"
    return r


def _whatsapp(r, place):
    """Pakistani mobile numbers are on WhatsApp as a rule; the link is built, not promised."""
    d = re.sub(r"\D", "", r["phone"])
    if not r["whatsapp"]:
        if re.fullmatch(r"(?:0092|92)3\d{9}", d):
            r["whatsapp"] = "https://wa.me/" + d.removeprefix("00")
        elif re.fullmatch(r"03\d{9}", d) and "pakistan" in place.lower():
            r["whatsapp"] = "https://wa.me/92" + d[1:]
    r["map"] = r["map"] or "https://www.google.com/maps/search/?api=1&query=" + quote_plus(f'{r["name"]} {r["address"] or place}')


def ok(r, p):
    if p["site"] == "without" and r["website"] or p["site"] == "with" and not r["website"]:
        return False
    has = {"phone": r["phone"], "email": r["email"], "whatsapp": r["whatsapp"], "social": r["facebook"] or r["instagram"]}
    return all(has[m] for m in p["must"]) and any(has.values())


def _areas(place):
    from .llm import llm, parse_json
    try:
        d = parse_json(llm.complete(place, 'Return only JSON {"areas":["..."]} with the 8 busiest commercial areas of this city, each written as "Area, City, Country". If the place is already one area of a city, give 6 areas around it. If it is unknown to you, return {"areas":[]}.', max_tokens=500, patience=20)) or {}
        return [str(a)[:80] for a in d.get("areas") or [] if str(a).strip()][:8]
    except stopper.Cancelled:
        raise
    except Exception:
        return []


def _judge(rows, p):
    from .llm import llm, parse_json
    language = {"en": "English", "ur": "Urdu", "roman": "Roman Urdu"}[tongue.language]
    for at in range(0, len(rows), 12):
        part = rows[at:at + 12]
        text = f"Asked for: {', '.join(p['kinds'])} in {'; '.join(p['places'])}. {p['extra']}\nThe salesperson offers: {p['offer'] or 'not said; ask politely who looks after their marketing and online presence'}\n\n" + "\n".join(
            f"{i}. {r['name']} | {r.get('type', '')} | {r['address']} | {'; '.join(r['facts'])} | rating {r['rating'] or '-'}" for i, r in enumerate(part, 1))
        try:
            d = parse_json(llm.complete(text, JUDGE % language, max_tokens=3000, patience=35)) or {}
        except stopper.Cancelled:
            raise
        except Exception as e:
            log(f"Checking the list: {str(e)[:120]}", who="Hunter", level="warn")
            continue
        for x in d.get("list") or [] if isinstance(d, dict) else []:
            try:
                r = part[int(x["n"]) - 1]
                r["fit"], r["line"] = float(x.get("fit", 5)), str(x.get("line") or "")[:400]
            except (KeyError, ValueError, TypeError, IndexError):
                continue


COLUMNS = ["Name", "Phone", "WhatsApp", "Email", "Website", "Facebook", "Instagram", "Address", "Rating", "What I noticed", "First message", "Number confirmed", "Source", "Map", "Status"]


def hunt(p, step=lambda t: None, cancel=None):
    """Returns (leads, notes)."""
    have, asked, notes, failed = [], set(), [], {}
    goal = p["count"]
    checked, places, more = [], [(k, c) for c in p["places"] for k in p["kinds"]], False
    began, dry, n = time.time(), 0, 0
    while places and time.time() - began < 900:
        kind, place = places.pop(0)
        n += 1
        before = len(have)
        for label, fn in (("Google Places", lambda: google_places(kind, place, min(60, goal * 2))), ("Google Maps", lambda: google_maps(kind, place, 20, [r["name"] for r in have])),
                          ("OpenStreetMap", lambda: open_map(kind, place) if n <= len(p["places"]) * len(p["kinds"]) else []), ("the web", lambda: pages(kind, place, asked) if n <= 6 else [])):
            stopper.check()
            if label == "the web" and sum(1 for r in have if not r.get("done")) + len(checked) >= goal * 2:
                continue
            step(f"Searching {label} for {kind} in {place.split(',')[0]}")
            try:
                merge(have, fn())
            except stopper.Cancelled:
                raise
            except Exception as e:
                failed[label] = str(e)[:140]
                log(f"{label}: {str(e)[:160]}", who="Hunter", level="warn")
        new = [r for r in have if not r.get("done")][:max(12, (goal - len(checked)) * 2)]
        step(f"Opening {len(new)} businesses to check them" if new else "Nothing new here")
        token = stopper.current() or cancel

        def check(r):
            with stopper.scope(token):
                try:
                    if not r["website"] and len(new) <= 60:
                        _find_site(r, place)
                except stopper.Cancelled:
                    raise
                except Exception:
                    r["unsearched"] = True
                look(r, place)
                if r.get("unsearched") and r["facts"] == ["no website found"]:
                    r["facts"] = ["no website listed"]
                _whatsapp(r, place)
            r["done"] = True
            return r
        with ThreadPoolExecutor(6) as pool:
            fresh = [r for r in pool.map(check, new) if ok(r, p)]
        if fresh:
            step(f"Sorting out what does not fit, {len(checked) + len(fresh)} so far")
            _judge(fresh, p)
            checked += [r for r in fresh if r.get("fit", 5) >= 5]
        if len(checked) >= goal:
            break
        dry = dry + 1 if len(have) == before else 0
        if dry >= 3:
            break
        if not places and not more:
            more = True
            step("Looking for more areas")
            places = [(k, a) for c in p["places"][:2] for a in _areas(c) for k in p["kinds"]][:16]
    checked.sort(key=lambda r: (-r.get("fit", 5), not r["sure"], not r["phone"], -sum(bool(r[x]) for x in ("phone", "email", "whatsapp", "facebook", "instagram"))))
    if len(checked) < goal:
        notes.append(_say(f"You asked for {goal}; {len(checked)} really fit. I did not fill up the list with others.", f"Aap ne {goal} maange the, {len(checked)} waqai aap ki request se milte hain. Baqi ghalat businesses se list nahi bhari."))
    if len(failed) and not vault.get("google_places"):
        notes.append(_say("Some sources did not answer: ", "Kuch jaghon ne jawab nahi diya: ") + ", ".join(failed))
    return checked[:goal], notes


def save(rows, p):
    name = f"Leads {p['kinds'][0] if p['kinds'] else ''} {p['places'][0].split(',')[0] if p['places'] else ''}".strip()
    f = makers.sheet(name, COLUMNS, [[r["name"], r["phone"], r["whatsapp"], r["email"], r["website"], r["facebook"], r["instagram"], r["address"], f"{r['rating']}{f' ({r_})' if (r_ := r['reviews']) else ''}", "; ".join(r["facts"]), r.get("line", ""),
                                      ("yes" if r["sure"] else "no, call to check") if r["phone"] else "", r["source"], r["map"], "New"] for r in rows])
    return f


def report(rows, p, notes, f):
    n = len(rows)
    head = f"**{n} leads: {', '.join(p['kinds'])} in {'; '.join(p['places'])}**\n\nExcel sheet: {f.relative_to(WORKSPACE).as_posix()}\n\n" + f"{sum(bool(r['phone']) for r in rows)} with phone ({sum(bool(r['phone']) and r['sure'] for r in rows)} confirmed), {sum(bool(r['whatsapp']) for r in rows)} with WhatsApp, {sum(bool(r['email']) for r in rows)} with email, {sum(bool(r['website']) for r in rows)} with a website.\n\n"
    return head + "\n".join(f"{i}. **{r['name']}**, {r['phone'] or r['email'] or r['facebook'] or r['instagram']}. {'; '.join(r['facts'])}." for i, r in enumerate(rows, 1)) + ("\n\n" + "\n".join(notes) if notes else "")


# ---- from the user's words --------------------------------------------------------------------------------
def handle(text):
    """Starts the search and returns what to tell the user, or None when the request is for someone else."""
    if waiting["said"] and time.time() < waiting["until"] and not wish(text):
        said, waiting["said"] = waiting["said"], ""
        from . import commands
        if re.match(r"\s*(?:no|nahi|nhi|cancel|leave it|rehne do|chhoro|choro)\b", text, re.I) or len(text) > 600 or commands.known(text):
            return None
        text = f"{said}\n{text}"
    elif not wish(text):
        return None
    waiting["said"] = ""
    p = plan(text)
    if not p["kinds"] or not p["places"]:
        waiting.update(said=text, until=time.time() + 300)
        if not p["kinds"] and not p["places"]:
            return _say("Which kind of business, in which city, and how many? For example: 20 dentists in Lahore without a website.", "Kis qisam ke business, kis shehar mein, aur kitne? Masalan: Lahore mein 20 dentists jin ki website nahi hai.")
        return _say("In which city or area should I look?", "Kis shehar ya ilaqe mein dhoondun?") if p["kinds"] else _say("Which kind of business are you looking for?", "Kis qisam ke business chahiye?")
    return start(p)


def start(p):
    tid = tasks.start(f"{p['count']} leads: {', '.join(p['kinds'])} in {'; '.join(x.split(',')[0] for x in p['places'])}"[:140], "hunter")
    token = stopper.stopper.token()

    def step(t):
        tasks.step(tid, t)
        tasks.update(tid, detail=t)

    def go():
        from .brain import brain
        try:
            with stopper.scope(token):
                rows, notes = hunt(p, step, token)
                if not rows:
                    raise ValueError(_say("Nothing was found that really fits. Try a larger area or fewer conditions.", "Aisa koi business nahi mila jo waqai fit ho. Bara ilaqa ya kam sharten rakh kar dekhein.") + (" " + " ".join(notes[1:]) if notes[1:] else ""))
                f = save(rows, p)
            tasks.finish(tid, "done", report(rows, p, notes, f))
            publish("ui", action="screen", screen="reports")
            brain.announce(_say(f"{len(rows)} leads are ready, {sum(bool(r['phone']) for r in rows)} with a phone number. The Excel sheet is {f.name}. ", f"{len(rows)} leads tayyar hain, {sum(bool(r['phone']) for r in rows)} ke phone number ke sath. Excel sheet: {f.name}. ") + " ".join(notes))
        except stopper.Cancelled:
            tasks.finish(tid, "stopped")
        except Exception as e:
            if token.is_set():
                return tasks.finish(tid, "stopped")
            why = redact(e)[:300] or type(e).__name__
            tasks.finish(tid, "failed", error=why)
            brain.announce(_say(f"The search for leads did not work: {why}", f"Leads nahi mil sakin. Wajah: {why}"))
    threading.Thread(target=go, daemon=True, name="leads").start()
    must = "".join(f", {m}" for m in p["must"])
    return _say(f"Hunter is looking for {p['count']} {', '.join(p['kinds'])} in {'; '.join(p['places'])}{must}. Each one is opened and checked, so it takes some minutes.",
                f"Hunter {'; '.join(p['places'])} mein {p['count']} {', '.join(p['kinds'])} dhoond raha hai{must}. Har business khol kar check hota hai, is liye chand minute lagenge.")
