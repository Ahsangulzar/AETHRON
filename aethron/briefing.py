"""A short briefing for the user's own city: weather, currency, stock exchange and the headlines. No key is needed.
Every part is left out when its source does not answer; nothing is guessed."""
import html
import re
import threading
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import requests

from .bus import publish
from .config import log, settings, store

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/140.0 Safari/537.36"}
#        currency, index, its name as spoken, how it is read, language and place for the news
LANDS = {"PK": ("PKR", "KSE100", "KSE 100", "psx", "en-PK"), "IN": ("INR", "^NSEI", "Nifty 50", "", "en-IN"), "US": ("USD", "^GSPC", "S&P 500", "", "en-US"), "GB": ("GBP", "^FTSE", "FTSE 100", "", "en-GB"),
         "SA": ("SAR", "^TASI.SR", "Tadawul", "", "en-SA"), "AE": ("AED", "DFMGI.AE", "Dubai index", "", "en-AE"), "CA": ("CAD", "^GSPTSE", "TSX", "", "en-CA"), "AU": ("AUD", "^AXJO", "ASX 200", "", "en-AU"),
         "BD": ("BDT", "", "", "", "en-BD"), "TR": ("TRY", "XU100.IS", "BIST 100", "", "en-US"), "MY": ("MYR", "^KLSE", "KLCI", "", "en-MY"), "SG": ("SGD", "^STI", "STI", "", "en-SG"), "DE": ("EUR", "^GDAXI", "DAX", "", "en-US")}
MONEY = {"PKR": "rupees", "INR": "rupees", "USD": "dollars", "GBP": "pounds", "SAR": "riyals", "AED": "dirhams", "EUR": "euros", "BDT": "taka"}
KEEP = {"weather": 900, "money": 6 * 3600, "market": 600, "news": 900}
_cache = {}


def place():
    """The user's city with its country, looked up once."""
    city = settings["city"].strip()
    if not city:
        return None
    known = store.doc("place")
    if known and known["asked"].lower() == city.lower():
        return known
    g = requests.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": city.split(",")[0], "count": 5}, timeout=6).json().get("results") or []
    if not g:
        raise ValueError(f"No place called {city} was found.")
    tail = city.split(",")[1].strip().lower() if "," in city else ""
    p = next((x for x in g if tail and tail in (x.get("country", "") + " " + x.get("admin1", "") + " " + x.get("country_code", "")).lower()), g[0])
    known = {"asked": city, "name": p["name"], "country": p.get("country", ""), "code": p.get("country_code", ""), "lat": p["latitude"], "lon": p["longitude"]}
    store.save_doc("place", "place", known)
    return known


def weather(p):
    from .commands import WMO
    j = requests.get("https://api.open-meteo.com/v1/forecast", timeout=6, params={"latitude": p["lat"], "longitude": p["lon"], "timezone": "auto", "forecast_days": 1, "current": "temperature_2m,weather_code",
                                                                                  "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max"}).json()
    now, d = j["current"], j["daily"]
    sky, rain = WMO.get(now["weather_code"], "changing"), d["precipitation_probability_max"][0] or 0
    t, hi, lo = round(now["temperature_2m"]), round(d["temperature_2m_max"][0]), round(d["temperature_2m_min"][0])
    return {"title": f"{t}° {sky}", "text": f"High {hi}°, low {lo}°" + (f", rain {rain}%" if rain >= 20 else ""), "source": "Open-Meteo",
            "say": {"en": f"In {p['name']} it is {t} degrees and {sky}" + (f", with a {rain} percent chance of rain." if rain >= 40 else "."),
                    "roman": f"{p['name']} mein {t} degree hai" + (f", aur baarish ka {rain} percent imkan hai." if rain >= 40 else "."), "ur": f"{p['name']} میں {t} ڈگری ہے" + (f" اور بارش کا {rain} فیصد امکان ہے۔" if rain >= 40 else "۔")}}


def money(p):
    cur = LANDS.get(p["code"], ("EUR",))[0]
    j = requests.get("https://open.er-api.com/v6/latest/USD", timeout=6).json()
    base = "USD"
    rate = j["rates"][cur]
    if cur == "USD":
        base, rate = "EUR", 1 / j["rates"]["EUR"]
    shown = f"{rate:,.2f}"
    more = [f"{c} {j['rates'][cur] / j['rates'][c]:,.2f}" for c in ("EUR", "GBP", "SAR", "AED") if c != cur and cur != "USD"]
    name = {"USD": "One US dollar", "EUR": "One euro"}[base]
    return {"title": f"{base} {shown} {cur}", "text": ", ".join(more[:3]), "source": "Rates By Exchange Rate API", "link": "https://www.exchangerate-api.com",
            "say": {"en": f"{name} is {rate:,.1f} {MONEY.get(cur, cur)}.", "roman": f"Dollar {rate:,.1f} {'rupay' if cur in ('PKR', 'INR') else cur} ka hai.", "ur": f"ڈالر {rate:,.1f} {'روپے' if cur in ('PKR', 'INR') else cur} کا ہے۔"}}


def read_psx(page):
    """KSE100 from the portal of the Pakistan Stock Exchange: value, change, percent."""
    t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<(script|style).*?</\1>", " ", page))))
    m = re.search(r"\bKSE100\s+([\d,]+\.\d+)\s+(-?[\d,]+\.\d+)\s*\(\s*(-?[\d.]+)%\s*\)", t)
    if not m:
        raise ValueError("the page looks different")
    return float(m[1].replace(",", "")), float(m[3])


def market(p):
    land = LANDS.get(p["code"], ("", "^GSPC", "S&P 500", "", ""))
    if not land[1]:
        return None
    if land[3] == "psx":
        value, pct = read_psx(requests.get("https://dps.psx.com.pk/indices", headers=UA, timeout=7).text)
        source, link = "Pakistan Stock Exchange", "https://dps.psx.com.pk"
    else:
        m = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/" + quote(land[1]), params={"range": "1d", "interval": "1d"}, headers=UA, timeout=7).json()["chart"]["result"][0]["meta"]
        value, before = m["regularMarketPrice"], m.get("chartPreviousClose") or m["regularMarketPrice"]
        pct, source, link = (value / before - 1) * 100, "Yahoo Finance", "https://finance.yahoo.com"
    way = "up" if pct > 0.005 else "down" if pct < -0.005 else "unchanged"
    return {"title": f"{land[2]} {value:,.0f}", "text": f"{pct:+.2f}%, last value", "trend": way, "source": source, "link": link,
            "say": {"en": f"The {land[2]} stands at {value:,.0f}, " + (f"{way} {abs(pct):.1f} percent." if way != "unchanged" else "unchanged."),
                    "roman": f"{land[2]} {value:,.0f} par hai, " + (f"{abs(pct):.1f} percent {'upar' if way == 'up' else 'neeche'}." if way != "unchanged" else "koi farq nahi."),
                    "ur": f"{land[2]} {value:,.0f} پر ہے، " + (f"{abs(pct):.1f} فیصد {'اوپر' if way == 'up' else 'نیچے'}۔" if way != "unchanged" else "کوئی فرق نہیں۔")}}


def read_feed(data, n=4):
    if len(data) > 1_500_000 or b"<!DOCTYPE" in data[:400] or b"<!ENTITY" in data:
        raise ValueError("not a news feed")
    out = []
    for it in ET.fromstring(data).iter("item"):
        title, link = re.sub(r"\s+", " ", html.unescape(it.findtext("title") or "")).strip(), it.findtext("link") or ""
        try:
            age = time.time() - parsedate_to_datetime(it.findtext("pubDate")).timestamp()
        except (TypeError, ValueError):
            age = 0
        if not title or age > 2 * 86400 or not link.startswith("https://"):
            continue
        name, _, source = title.rpartition(" - ")
        name = name or title
        if name.lower()[:40] not in [o["title"].lower()[:40] for o in out]:
            out.append({"title": name[:180], "source": source[:40] or it.findtext("source") or "", "link": link})
        if len(out) >= n:
            break
    return out


def news(p):
    lang = LANDS.get(p["code"], ("", "", "", "", "en-US"))[4]
    where = {"hl": lang, "gl": lang[-2:], "ceid": f"{lang[-2:]}:en"}
    rows = []
    for url, args in (("https://news.google.com/rss/search", {"q": f"{p['name']} when:1d", **where}), ("https://news.google.com/rss", where), ("https://www.bing.com/news/search", {"q": f"{p['name']} {p['country']}", "format": "rss"})):
        try:
            r = requests.get(url, params=args, headers=UA, timeout=6)
            rows += [x for x in read_feed(r.content, 3) if x["title"] not in [y["title"] for y in rows]]
        except (requests.RequestException, ET.ParseError, ValueError):
            continue
        if len(rows) >= 3:
            break
    if not rows:
        return None
    top = rows[:3]
    return {"title": top[0]["title"], "text": top[0]["source"], "link": top[0]["link"], "source": "News", "rows": top,
            "say": {"en": f"In the news: {top[0]['title']}." + (f" Also: {top[1]['title']}." if len(top) > 1 else ""), "roman": f"Khabar yeh hai: {top[0]['title']}." + (f" Aur: {top[1]['title']}." if len(top) > 1 else ""), "ur": f"خبر یہ ہے: {top[0]['title']}۔"}}


PARTS = {"weather": weather, "money": money, "market": market, "news": news}


def gather(wait=7.0, fresh=False):
    """Every part at the same time; what is not there in time is left out."""
    try:
        p = place()
    except Exception as e:
        log(f"Briefing: {str(e)[:120]}", level="warn")
        return []
    if not p:
        return []
    want = [k for k in PARTS if settings["brief"].get(k, True)]

    def one(k):
        old = _cache.get((k, p["name"]))
        if old and not fresh and time.time() - old[0] < KEEP[k]:
            return
        try:
            got = PARTS[k](p)
            if got:
                _cache[(k, p["name"])] = (time.time(), {"id": k, **got})
        except Exception as e:
            log(f"Briefing, {k}: no answer ({type(e).__name__})", level="warn")
    ts = [threading.Thread(target=one, args=(k,), daemon=True) for k in want]
    [t.start() for t in ts]
    end = time.time() + wait
    [t.join(max(0, end - time.time())) for t in ts]
    out = [_cache[(k, p["name"])][1] for k in want if (k, p["name"]) in _cache and time.time() - _cache[(k, p["name"])][0] < max(KEEP[k], 3600)]
    publish("briefing", items=out, place=p["name"], at=time.time())
    return out


def words(items, lang="en"):
    return " ".join(i["say"].get(lang, i["say"]["en"]) for i in items)


def current():
    try:
        p = store.doc("place")
        items = [_cache[(k, p["name"])][1] for k in PARTS if (k, p["name"]) in _cache] if p else []
        return {"items": items, "place": p["name"] if p else ""}
    except Exception:
        return {"items": [], "place": ""}
