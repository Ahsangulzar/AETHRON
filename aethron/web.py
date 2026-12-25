"""Web search and page reading. Private network addresses are refused."""
import html
import ipaddress
import re
import socket
import time
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote_plus, unquote, urljoin, urlparse

import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36",
      "Accept-Language": "en;q=0.9,ur;q=0.6"}


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "form", "iframe", "template"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "section", "article", "td", "blockquote", "pre"}

    def __init__(self):
        super().__init__()
        self.out, self.skip, self.title, self.in_title = [], 0, "", False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "title":
            self.in_title = True
        elif tag in self.BLOCK:
            self.out.append("\n## " if tag in ("h1", "h2", "h3") else "\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif not self.skip and data.strip():
            self.out.append(data)


def _public(url):
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("Only web addresses can be read.")
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or 443)
    except socket.gaierror:
        if requests.utils.getproxies().get("https"):
            return
        raise ValueError(f"{u.hostname} was not found.") from None
    for info in infos:
        if not ipaddress.ip_address(info[4][0].split("%")[0]).is_global:
            raise ValueError("Private network addresses are not allowed.")


def fetch(url, limit=12000):
    if "://" not in url:
        url = "https://" + url
    for _ in range(6):
        _public(url)
        r = requests.get(url, headers=UA, timeout=20, allow_redirects=False, stream=True)
        if r.is_redirect:
            url = urljoin(url, r.headers["location"])
            r.close()
            continue
        break
    r.raise_for_status()
    raw = r.raw.read(3_000_000, decode_content=True)
    kind = r.headers.get("content-type", "")
    if "html" not in kind and "text" not in kind and "json" not in kind and "xml" not in kind:
        raise ValueError(f"This address is a file ({kind or 'unknown type'}), not a readable page.")
    enc = r.encoding if "charset" in kind.lower() else "utf-8"
    text = raw.decode(enc or "utf-8", "replace")
    title = ""
    if "html" in kind:
        p = _Text()
        p.feed(text)
        title, text = p.title.strip(), "".join(p.out)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    return {"url": url, "title": title, "text": text[:limit], "cut": len(text) > limit}


def _ddgs(query, count, backend):
    from ddgs import DDGS
    try:
        rows = DDGS(timeout=9).text(query, max_results=count, backend=backend)
    except Exception as e:
        if "No results" in str(e):
            return []
        raise
    return [{"title": r["title"], "url": r["href"], "snippet": r["body"]} for r in rows]


def _google(query, count):
    """Google Search through the user's own Gemini key."""
    from . import gemini
    from .llm import llm
    why = "no Gemini key"
    for slot in range(6):
        key = llm.key("gemini", slot)
        for model in ("gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-2.5-flash") if key else ():
            r = requests.post(f"{gemini.BASE}/models/{model}:generateContent", headers={"x-goog-api-key": key}, timeout=30, json={
                "contents": [{"role": "user", "parts": [{"text": f"Search the web for: {query}\nList the {count} most useful findings as facts, with names, phone numbers, prices and dates where they appear."}]}],
                "tools": [{"googleSearch": {}}]})
            if r.status_code != 200:
                why = gemini.error(r.status_code, r.text)[0][:90]
                continue
            c = (r.json().get("candidates") or [{}])[0]
            text = "".join(p.get("text", "") for p in (c.get("content") or {}).get("parts") or [] if not p.get("thought"))
            src = [w["web"] for w in (c.get("groundingMetadata") or {}).get("groundingChunks") or [] if w.get("web")]
            if text:
                return [{"title": "Findings from Google Search", "url": "", "snippet": text[:5000]}] + [{"title": w.get("title", ""), "url": w.get("uri", ""), "snippet": ""} for w in src[:count]]
    raise ValueError(why)


def _tavily(query, count):
    from .config import vault
    r = requests.post("https://api.tavily.com/search", headers={"Authorization": "Bearer " + vault.get("tavily")}, json={"query": query, "max_results": count}, timeout=20)
    r.raise_for_status()
    return [{"title": x["title"], "url": x["url"], "snippet": x["content"][:500]} for x in r.json().get("results", [])]


_rest = {}


def search(query, count=6):
    """Several search services, one after the other. One that refuses rests for ten minutes, and the next is asked."""
    from .config import vault
    routes = ([("Tavily", lambda: _tavily(query, count))] if vault.get("tavily") else []) + [
        ("Brave", lambda: _ddgs(query, count, "brave")), ("DuckDuckGo", lambda: _ddgs(query, count, "duckduckgo")), ("Google Search", lambda: _google(query, count)),
        ("Startpage", lambda: _ddgs(query, count, "startpage")), ("Yahoo", lambda: _ddgs(query, count, "yahoo")), ("Mojeek", lambda: _ddgs(query, count, "mojeek")), ("DuckDuckGo page", lambda: _duck(query, count))]
    now, why, empty = time.time(), [], False
    for name, fn in sorted(routes, key=lambda r: _rest.get(r[0], 0) > now):
        try:
            got = fn()
            _rest.pop(name, None)
            if got:
                return got
            empty = True
        except Exception as e:
            _rest[name] = time.time() + 600
            why.append(f"{name}: {str(e)[:60] or type(e).__name__}")
    if empty:
        return []
    raise ValueError("No search service answers right now (" + "; ".join(why)[:300] + "). Use browser_open with https://www.google.com/search?q=... or https://www.bing.com/search?q=... instead.")


def _duck(query, count):
    r = requests.post("https://html.duckduckgo.com/html/", data={"q": query}, headers=UA, timeout=15)
    r.raise_for_status()
    out = []
    for m in re.finditer(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>(.*?)(?=class="result__a"|\Z)', r.text, re.S):
        href = html.unescape(m.group(1))
        if "uddg=" in href:
            href = unquote(parse_qs(urlparse(href).query).get("uddg", [href])[0])
        snip = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', m.group(3), re.S)

        def clean(s):
            return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()
        out.append({"title": clean(m.group(2)), "url": href, "snippet": clean(snip.group(1)) if snip else ""})
        if len(out) >= count:
            break
    if not out:
        raise ValueError("The search service gave no results or is limiting requests. Try again in a minute.")
    return out


def youtube(query):
    """Address of the first video for a search, or of the results when that cannot be read."""
    results = "https://www.youtube.com/results?search_query=" + quote_plus(query)
    try:
        m = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})"', requests.get(results, headers=UA, timeout=6, cookies={"CONSENT": "YES+"}).text)
        return f"https://www.youtube.com/watch?v={m[1]}" if m else results
    except requests.RequestException:
        return results


def weather(city):
    g = requests.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": city, "count": 1}, timeout=10).json()
    if not g.get("results"):
        raise ValueError(f"No place called {city} was found.")
    p = g["results"][0]
    w = requests.get("https://api.open-meteo.com/v1/forecast", timeout=10, params={
        "latitude": p["latitude"], "longitude": p["longitude"], "timezone": "auto", "forecast_days": 3,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,wind_speed_10m,weather_code",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"}).json()
    return {"place": f"{p['name']}, {p.get('country', '')}", "current": w["current"], "units": w["current_units"], "daily": w["daily"]}
