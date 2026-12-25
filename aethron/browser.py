"""Browser automation in a visible Edge or Chrome window with its own profile."""
import queue
import re
import threading

from .bus import publish
from .config import DATA
from .tabs import key_of
from .stopper import Cancelled, acting, actor, check, current, scope

JS_MAP = r"""() => {
  const out = []; let n = 0;
  document.querySelectorAll('[data-aethron]').forEach(e => e.removeAttribute('data-aethron'));
  for (const e of document.querySelectorAll('a[href],button,input,textarea,select,[role=button],[role=link],[role=textbox],[role=combobox],[contenteditable=true]')) {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    if (r.width < 4 || r.height < 4 || s.visibility === 'hidden' || s.display === 'none' || e.type === 'hidden') continue;
    if (r.bottom < -200 || r.top > innerHeight * 2.5) continue;
    n++; e.setAttribute('data-aethron', n);
    const label = (e.getAttribute('aria-label') || e.innerText || e.placeholder || e.name || e.title || e.value || '').trim().replace(/\s+/g, ' ').slice(0, 80);
    out.push(n + ' ' + e.tagName.toLowerCase() + (e.type ? ':' + e.type : '') + ' "' + label + '"');
    if (n >= 120) break;
  }
  return out;
}"""
COMMIT = re.compile(r"\b(buy|pay|order|checkout|purchase|subscribe|donate|transfer|send money|place order)\b", re.I)
SUBMIT = re.compile(r"\b(send|submit|post|publish|delete|remove|confirm|share|sign up|register|reply|tweet|accept|agree)\b", re.I)


# the pointer that shows where an agent clicks inside a page
CURSOR = r"""([x, y, click]) => { let c = document.getElementById('aethron-cursor'); if (!c) { c = document.createElement('div'); c.id = 'aethron-cursor'; c.setAttribute('aria-hidden', 'true');
  c.style.cssText = 'position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;transition:transform .55s cubic-bezier(.4,0,.2,1);transform:translate(40vw,40vh)';
  c.innerHTML = '<svg width="30" height="34" viewBox="0 0 30 34" style="filter:drop-shadow(0 2px 5px rgba(0,0,0,.5))"><path d="M3 2l21 17-10 1.500 6 11-4.500 2-5.500-11L3 29z" fill="#b78bff" stroke="#fff" stroke-width="2"/></svg><b style="position:absolute;left:26px;top:22px;font:600 13px Segoe UI,sans-serif;background:#b78bff;color:#02101f;padding:2px 9px;border-radius:9px">Navigator</b><i style="position:absolute;left:-14px;top:-14px;width:34px;height:34px;border-radius:50%;border:3px solid #b78bff;opacity:0"></i>'; document.documentElement.append(c); c.getBoundingClientRect(); }
  c.style.transform = `translate(${x - 3}px,${y - 2}px)`; if (click) c.lastChild.animate([{ opacity: 1, transform: 'scale(.4)' }, { opacity: 0, transform: 'scale(1.8)' }], { duration: 500, delay: 500 }); }"""


class Browser:
    def __init__(self):
        self.jobs = queue.Queue()
        self.thread = None
        self.ctx = self.pw = None
        self.desks = {}                      # every agent works in a tab of its own

    def _desk(self):
        return self.desks.setdefault(actor(), {"page": None, "labels": {}, "where": ""})

    page = property(lambda self: self._desk()["page"], lambda self, v: self._desk().update(page=v))
    labels = property(lambda self: self._desk()["labels"], lambda self, v: self._desk().update(labels=v))
    where = property(lambda self: self._desk()["where"], lambda self, v: self._desk().update(where=v))

    def _call(self, fn, timeout=75):
        if not self.thread or not self.thread.is_alive():
            self.thread = threading.Thread(target=self._loop, daemon=True, name="browser")
            self.thread.start()
        box = queue.Queue()
        self.jobs.put((fn, box, current(), actor()))
        try:
            ok, value = box.get(timeout=timeout)
        except queue.Empty:
            raise ValueError("The browser did not answer in time.") from None
        if not ok:
            raise value if isinstance(value, (ValueError, Cancelled)) else ValueError(str(value).splitlines()[0][:300])
        return value

    def _loop(self):
        while True:
            fn, box, token, who = self.jobs.get()
            try:
                with scope(token), acting(who):
                    check()
                    box.put((True, fn()))
            except BaseException as e:
                box.put((False, e))

    def _ensure(self):
        if self.page and not self.page.is_closed():
            return self.page
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise ValueError("Browser automation is not installed. Run SETUP again.") from None
        if self.ctx:
            try:
                self.page = self.ctx.new_page()
                return self.page
            except Exception:
                self.ctx = None
        self.pw = self.pw or sync_playwright().start()
        errors = []
        for channel in ("msedge", "chrome", None):
            try:
                kw = {"channel": channel} if channel else {}
                self.ctx = self.pw.chromium.launch_persistent_context(
                    str(DATA / "browser"), headless=False, no_viewport=True, **kw)
                break
            except Exception as e:
                errors.append(str(e).splitlines()[0])
        else:
            raise ValueError("Could not start Edge or Chrome. " + errors[0][:160])
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self.ctx.on("page", self._new_page)
        return self.page

    def _new_page(self, p):
        """A link that opens a new tab belongs to the agent whose tab it came from."""
        try:
            parent = p.opener()
        except Exception:
            parent = None
        for d in self.desks.values():
            if parent is not None and d["page"] is parent:
                d["page"] = p

    def _view(self, note):
        import base64
        page = self.page
        try:
            page.wait_for_load_state("domcontentloaded", timeout=10000)
            page.wait_for_timeout(500)
        except Exception:
            pass
        items = page.evaluate(JS_MAP)
        self.where = page.url
        self.labels = {int(i.split(" ", 1)[0]): i.split(" ", 1)[1] for i in items}
        text = re.sub(r"\n\s*\n+", "\n", page.evaluate("document.body ? document.body.innerText : ''"))[:3500]
        shot = base64.b64encode(page.screenshot(type="jpeg", quality=55)).decode()
        publish("browser", url=page.url, title=page.title(), shot="data:image/jpeg;base64," + shot, note=note)
        return f"{note}\nPage: {page.title()} ({page.url})\nElements:\n" + "\n".join(items) + "\nText:\n" + text

    def _point(self, loc):
        """Shows the way to an element before it is used."""
        try:
            loc.scroll_into_view_if_needed(timeout=4000)
            b = loc.bounding_box()
            if b:
                self.page.evaluate(CURSOR, [b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, True])
                self.page.wait_for_timeout(640)
        except Exception:
            pass
        check()                         # Stop was pressed while the pointer was on its way: nothing is clicked

    def _front(self):
        from .hands import hands
        hands.step_aside()
        try:
            self.page.bring_to_front()
        except Exception:
            pass

    def open(self, url):
        if not re.match(r"https?://", url, re.I):
            url = "https://" + url

        def job():
            page = self._ensure()
            old = next((p for p in self.ctx.pages if not p.is_closed() and key_of(p.url) == key_of(url) and not any(d["page"] is p for w, d in self.desks.items() if w != actor())), None) if self.ctx else None
            if old and old is not page:                        # it is open in another tab of this browser: go there
                self.page = page = old
            self._front()
            if old:
                return self._view("This page was already open.")
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            return self._view("Opened the page.")
        return self._call(job)

    def read(self):
        return self._call(lambda: (self._ensure(), self._view("Current page."))[1])

    def click(self, number):
        def job():
            loc = self._ensure().locator(f'[data-aethron="{int(number)}"]').first
            self._point(loc)
            loc.click(timeout=10000)
            return self._view(f"Clicked {self.labels.get(int(number), number)}.")
        return self._call(job)

    def type(self, number, text, enter=False):
        def job():
            loc = self._ensure().locator(f'[data-aethron="{int(number)}"]').first
            if loc.get_attribute("type") == "password":
                raise ValueError("Password fields are left for the user to fill in.")
            self._point(loc)
            loc.click(timeout=10000)
            loc.fill("", timeout=10000)
            if len(text) < 500:
                for i in range(0, len(text), 8):
                    check()
                    loc.press_sequentially(text[i:i + 8], delay=min(35, 6000 // len(text)))
            else:
                loc.fill(text)
            check()
            if enter:
                loc.press("Enter")
            return self._view(f"Typed into {self.labels.get(int(number), number)}.")
        return self._call(job)

    def upload(self, number, path):
        def job():
            page = self._ensure()
            loc = page.locator(f'[data-aethron="{int(number)}"]').first
            self._point(loc)
            if (loc.get_attribute("type") or "") == "file":
                loc.set_input_files(str(path))
            else:
                with page.expect_file_chooser(timeout=9000) as fc:
                    loc.click(timeout=8000)
                fc.value.set_files(str(path))
            page.wait_for_timeout(1500)
            return self._view(f"Uploaded {path.name}.")
        return self._call(job)

    def scroll(self, direction="down"):
        def job():
            self._ensure().mouse.wheel(0, 700 if direction == "down" else -700)
            return self._view(f"Scrolled {direction}.")
        return self._call(job)

    def back(self):
        return self._call(lambda: (self._ensure().go_back(), self._view("Went back."))[1])

    def close(self):
        def job():
            if self.ctx:
                self.ctx.close()
            self.ctx = None
            self.desks.clear()
            return "Browser closed."
        return self._call(job) if self.thread else "The browser is not open."

    def click_risk(self, number):
        label = self.labels.get(int(number or 0), "")
        if self.page and self.where.startswith("https://web.whatsapp.com"):
            return 3                                        # every message there is the user's own decision
        return 3 if COMMIT.search(label) else 2 if SUBMIT.search(label) else 1


browser = Browser()
