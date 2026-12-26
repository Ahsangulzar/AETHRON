"""What is open in the user's own browser and programs: a page or file is opened once and found again, and closing
closes that one tab. The rest of the browser belongs to the user and stays."""
import re
import sys
import threading
import time

from . import system
from .stopper import pause

BROWSERS = {"chrome": "google chrome", "google chrome": "google chrome", "edge": "microsoft edge", "microsoft edge": "microsoft edge", "msedge": "microsoft edge", "firefox": "mozilla firefox",
            "mozilla firefox": "mozilla firefox", "brave": "brave", "opera": "opera", "browser": "", "internet": "", "web browser": ""}
_END = re.compile(r"\s+[-\u2013\u2014]\s+(?:profile \d+\s+[-\u2013\u2014]\s+|[^-\u2013\u2014]{1,40}\s+[-\u2013\u2014]\s+)?(google chrome|microsoft edge|mozilla firefox|brave|opera|chromium)$", re.I)
KEEP = 6 * 3600


def clean(title):
    return re.sub(r"[\u200b-\u200f\u202a-\u202e]", "", title or "")


def browser_of(title):
    m = re.search(r"(google chrome|microsoft edge|mozilla firefox|brave|opera|chromium)$", clean(title).strip(), re.I)
    return m[1].lower() if m else ""


def page_of(title):
    """The name of the page without the name of the browser."""
    t = clean(title).strip()
    t = re.sub(r"\s+[-\u2013\u2014]\s+(google chrome|microsoft edge|mozilla firefox|brave|opera|chromium)$", "", t, flags=re.I)
    t = re.sub(r"\s+[-\u2013\u2014]\s+(personal|profile \d+|work|person \d+)$", "", t, flags=re.I)
    return re.sub(r"\s+and \d+ more pages?$", "", re.sub(r"^\(\d+\)\s*", "", t), flags=re.I).strip()


def key_of(what):
    k = str(what).strip()
    if re.match(r"https?://", k, re.I):
        k = re.sub(r"^https?://(www\.)?", "", k, flags=re.I)
        k = re.sub(r"[#].*$", "", k).rstrip("/")
        host, _, rest = k.partition("/")
        return host.lower() + ("/" + rest if rest else "")
    return k.lower().replace("\\", "/")


class Tabs:
    def __init__(self):
        self.items, self.lock = {}, threading.Lock()

    # ---- the windows, as Windows describes them -------------------------------------------
    @staticmethod
    def browser_windows():
        return [w for w in system.windows() if browser_of(w["title"])]

    @staticmethod
    def front():
        return system.front_window()

    @staticmethod
    def _uia_tabs(hwnd):
        """(name, select) for every tab of a browser window."""
        import uiautomation as auto
        out = []
        with auto.UIAutomationInitializerInThread():
            top = auto.ControlFromHandle(hwnd)
            todo, end = [(top, 0)], time.time() + 2.5
            while todo and time.time() < end:
                c, depth = todo.pop(0)
                for k in c.GetChildren() if depth < 14 else []:
                    kind = k.ControlTypeName
                    if kind == "TabItemControl":
                        out.append((clean(k.Name), k))
                    elif kind != "DocumentControl":                 # the page itself is not searched
                        todo.append((k, depth + 1))
        return out

    def _select(self, hwnd, name):
        import uiautomation as auto
        try:
            with auto.UIAutomationInitializerInThread():
                for title, k in self._uia_tabs(hwnd):
                    if name in title.lower():
                        try:
                            k.GetSelectionItemPattern().Select()
                        except Exception:
                            k.Click(simulateMove=False)
                        return True
        except Exception:
            pass
        return False

    # ---- opening once -----------------------------------------------------------------------
    def reuse(self, what, changed=0.0):
        """Brings something that is already open to the front. '' when it has to be opened."""
        k = key_of(what)
        with self.lock:
            it = self.items.get(k)
        if not it or time.time() - it["at"] > KEEP:
            return ""
        if time.time() - it["at"] < 4 and not it["title"]:
            return "It is opening already."                     # asked twice in one breath
        if it["title"] and self.focus(it["title"], it.get("hwnd")):
            if changed > it["at"]:                              # the file was rewritten since: show the new version in the same tab
                it["at"] = time.time()
                if browser_of(self.front()["title"]):
                    system.press_keys("f5")
            return "It was already open. I brought the same one to the front."
        with self.lock:
            self.items.pop(k, None)
        return ""

    def opening(self, what, label=""):
        """Call right before opening; the title is learned when the window or tab has appeared."""
        k, before = key_of(what), {w["hwnd"]: w["title"] for w in system.windows()}
        it = {"what": str(what), "label": label, "at": time.time(), "title": "", "hwnd": None}
        with self.lock:
            self.items[k] = it
        if sys.platform == "win32":
            threading.Thread(target=self._learn, args=(it, before), daemon=True).start()
        return it

    def _learn(self, it, before):
        end, last = time.time() + 12, None
        while time.time() < end:
            time.sleep(0.4)
            fresh = [w for w in system.windows() if w["title"] not in ("AETHRON", before.get(w["hwnd"])) and page_of(w["title"]).lower() not in ("", "new tab", "untitled", "loading")]
            if fresh:
                w = fresh[0]
                name = page_of(w["title"]) if browser_of(w["title"]) else clean(w["title"])
                if name == last:                                   # the title has settled
                    it.update(title=name, hwnd=w["hwnd"])
                    return
                last = name
                it.update(title=name, hwnd=w["hwnd"])

    # ---- finding and closing --------------------------------------------------------------------
    def focus(self, name, hwnd=None):
        want = clean(name).lower().strip()
        if not want:
            return False
        rows = system.windows()
        rows.sort(key=lambda w: w["hwnd"] != hwnd)
        for w in rows:
            if w["title"] != "AETHRON" and want in clean(w["title"]).lower():
                system.bring_front(w["hwnd"])
                return True
        for w in rows:
            if browser_of(w["title"]) and self._select(w["hwnd"], want):
                system.bring_front(w["hwnd"])
                time.sleep(0.25)
                return True
        return False

    def close(self, name):
        """Closes one tab. Returns '' when no tab has this name. Never closes a tab it has not seen in front."""
        if system.MAC:
            return system.mac.close_tab(name) if len(name.strip()) > 1 else ""
        want = clean(name).lower().strip()
        want = next((it["title"] for it in self.items.values() if it["title"] and key_of(it["what"]) == key_of(name)), want).lower()
        if not want or not self.focus(want):
            return ""
        for _ in range(12):
            f = self.front()
            if f and want in clean(f["title"]).lower():
                break
            pause(0.1)
        else:
            return ""
        if not browser_of(f["title"]):
            return ""
        page = page_of(f["title"])
        system.press_keys("ctrl+w")
        self.forget(page)
        return f"Closed the tab {page[:60]}. The other tabs stay open."

    def close_mine(self, browser=""):
        """Closes the tab AETHRON opened last in this browser."""
        with self.lock:
            rows = sorted((it for it in self.items.values() if it["title"]), key=lambda it: -it["at"])
        for it in rows:
            w = next((w for w in system.windows() if w["hwnd"] == it["hwnd"]), None)
            if w and browser_of(w["title"]) and (not browser or browser_of(w["title"]) == browser):
                out = self.close(it["title"])
                if out:
                    return out
                self.forget(it["title"])
        return ""

    def forget(self, title):
        with self.lock:
            for k in [k for k, it in self.items.items() if it["title"] == title or it["title"] and it["title"] in title]:
                self.items.pop(k)

    def close_app(self, name, everything=False):
        """For browsers: only the own tab. '' means that the name is no browser."""
        n = re.sub(r"\.exe$", "", str(name).lower().strip())
        if n not in BROWSERS or everything:
            return ""
        out = self.close_mine(BROWSERS[n])
        return out or f"I have no tab of my own open there, and I leave yours alone. To close the whole browser, say: close all of {BROWSERS[n].split()[-1] or 'the browser'}."


tabs = Tabs()
