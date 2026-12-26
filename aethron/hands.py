"""The visible hands of AETHRON: the pointer glides to what is clicked, text is typed letter by letter, and AETHRON's own
window steps aside so that you can watch. A small panel says who is working and has a Stop button."""
import json
import math
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import approvals, system
from .bus import publish, subscribe
from .config import log, settings
from .stopper import check, pause, scope, stopper

WIN, MAC = system.WIN, system.MAC


class Hands:
    def __init__(self):
        self.proc, self.lock = None, threading.Lock()
        self.active, self.last, self.who = False, 0.0, ""
        self.items, self.last_id = [], ""
        self.aside = False
        subscribe(self._event)

    # ---- the small panel ------------------------------------------------------------
    def _tell(self, **m):
        with self.lock:
            try:
                if not self.proc or self.proc.poll() is not None:
                    self.proc = subprocess.Popen([sys.executable, "-m", "aethron.overlay"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                                 cwd=str(Path(__file__).resolve().parent.parent), text=True, encoding="utf-8", **system.NOWIN)
                    threading.Thread(target=self._listen, args=(self.proc,), daemon=True).start()
                self.proc.stdin.write(json.dumps(m) + "\n")
                self.proc.stdin.flush()
            except Exception as e:                  # the panel is a comfort, never a condition
                log(f"The working panel is not available: {type(e).__name__}", level="warn")

    def _listen(self, proc):
        for line in proc.stdout:
            word, _, rest = line.strip().partition(" ")
            if word == "stop":
                stopper.everything("the panel")
            elif word == "open":
                self.back()
            elif word in ("allow", "deny"):
                approvals.answer(rest, word == "allow")

    def _event(self, e):
        if e["type"] == "approval" and (self.aside or self.active):
            self._tell(title=f"{e['who']} asks: {e['title']}", text=e["detail"].replace("\n", " ")[:160], ask=e["id"], show=True)
        elif e["type"] == "approval_done" and (self.aside or self.active):
            self._tell(buttons=["stop", "open"], title=self.who or "AETHRON", text="Going on" if e["approved"] else "Not allowed")
        elif e["type"] == "report" and self.aside:
            r = e["report"]
            from .agents import agents
            a = agents.get(r["agent"])
            self._tell(title=f"{a['name'] if a else 'Agent'}: {'finished' if r['status'] == 'done' else 'could not finish'}", text=(r.get("error") or r.get("report") or "").replace("\n", " ")[:160], buttons=["open"], show=True)
            self.last = time.time() + 6

    # ---- stepping aside -----------------------------------------------------------------
    def step_aside(self):
        if MAC and not self.aside and len(system.monitors()) < 2:
            from . import api
            if api.window.get("minimize"):
                api.window["minimize"]()
                self.aside = True
                time.sleep(.4)
        if WIN and not self.aside:
            rows = system.monitors()
            for w in system.windows():
                if w["title"] == "AETHRON":
                    if len(rows) > 1:              # two screens: AETHRON stays in view and the work goes to the other one
                        self._share(w["hwnd"], rows)
                        return
                    system.show_window(w["hwnd"], 6)
                    self.aside = True

    @staticmethod
    def _share(own, rows):
        mine = system.monitor_of(own, rows)
        for w in system.windows():
            if w["title"] != "AETHRON" and not system.is_minimized(w["hwnd"]):
                if system.monitor_of(w["hwnd"], rows) is mine:
                    system.move_to_monitor(w["hwnd"], next(m for m in rows if m is not mine))
                return

    def back(self):
        self.aside = False
        self._tell(show=False, ring=False)
        from . import api
        if api.window.get("show"):
            try:
                api.window["show"](False)
            except TypeError:
                api.window["show"]()

    def begin(self, who, text):
        check()
        while self.who and self.active and self.last_id != who and time.time() - self.last < 6:     # one mouse: agents take turns
            pause(0.2)
        self.last_id = who
        from .agents import agents
        a = agents.get(who) or {"name": who or "AETHRON", "color": "#4fe3ff"}
        self.last, new = time.time(), not self.active or self.who != a["name"]
        self.who = a["name"]
        if not self.active:
            self.active = True
            self.step_aside()
            threading.Thread(target=self._watch, daemon=True).start()
        self._tell(**({"color": a["color"], "name": a["name"], "title": f"{a['name']} is working", "ring": True, "show": True, "buttons": ["stop", "open"]} if new else {}), text=text)
        publish("hands", on=True, who=self.who, text=text)

    def _watch(self):
        while time.time() - self.last < 14 or approvals.pending:
            time.sleep(0.4)
        self.active = False
        self._tell(ring=False, show=False)
        publish("hands", on=False, who=self.who, text="")

    def halted(self):
        if self.active or self.aside:
            self._tell(title="Stopped", text="Nothing more will be clicked or typed.", ring=False, buttons=["open"])
            self.last = time.time() - 9

    def _check(self):
        self.last = time.time()
        check()

    # ---- pointer and keys ------------------------------------------------------------------
    def glide(self, x, y):
        """Moves like a hand: quick in the middle, slow at the end, on a light curve."""
        from pynput import mouse
        m = mouse.Controller()
        x0, y0 = m.position
        x, y = int(x), int(y)
        d = math.hypot(x - x0, y - y0)
        if d < 3:
            return m
        secs = min(0.95, 0.22 + d / 2400) * (1 if settings["show_mouse"] else 0.15)
        bend = random.uniform(-0.12, 0.12) * d
        nx, ny = -(y - y0) / d, (x - x0) / d
        t0 = time.time()
        while True:
            u = min(1.0, (time.time() - t0) / secs)
            e = u * u * (3 - 2 * u)
            b = math.sin(math.pi * e) * bend
            m.position = (round(x0 + (x - x0) * e + nx * b), round(y0 + (y - y0) * e + ny * b))
            if u >= 1:
                break
            self._check()
            time.sleep(0.008)
        m.position = (x, y)
        return m

    def click(self, who, x, y, what="", double=False, right=False):
        from pynput import mouse
        self.begin(who, f"Clicking {what}" if what else "Clicking")
        m = self.glide(x, y)
        pause(0.09)
        self._check()
        self._tell(click=True)
        m.click(mouse.Button.right if right else mouse.Button.left, 2 if double else 1)
        pause(0.5)

    def type(self, who, text, where=""):
        self.begin(who, f"Typing{' into ' + where if where else ''}: {text[:80]}")
        keyboard = system._keyboard()
        k = keyboard.Controller()
        if len(text) > 700:                       # long texts are pasted, or it would take minutes
            system.clipboard(text)
            system.press_keys("ctrl+v")
            time.sleep(0.4)
            return
        gap = min(0.03, 12 / max(1, len(text))) if settings["show_mouse"] else 0.002
        for ch in text:
            self._check()
            k.tap(keyboard.Key.enter) if ch == "\n" else k.type(ch)
            pause(gap)

    def keys(self, who, combo):
        self.begin(who, f"Pressing {combo}")
        out = system.press_keys(combo)
        time.sleep(0.4)
        return out

    def scroll(self, who, direction):
        from pynput import mouse
        self.begin(who, f"Scrolling {direction}")
        m = mouse.Controller()
        for _ in range(8):
            self._check()
            m.scroll(0, -1 if direction == "down" else 1)
            time.sleep(0.05)
        time.sleep(0.3)

    # ---- seeing ---------------------------------------------------------------------------------
    KINDS = {"ButtonControl": "button", "EditControl": "field", "DocumentControl": "text area", "HyperlinkControl": "link", "ListItemControl": "item", "MenuItemControl": "menu", "TabItemControl": "tab",
             "CheckBoxControl": "checkbox", "RadioButtonControl": "option", "ComboBoxControl": "list", "TreeItemControl": "tree item", "SplitButtonControl": "button", "DataItemControl": "row", "SliderControl": "slider"}

    plain = False            # Windows does not describe its windows here

    def look(self, limit=70):
        """The buttons, fields and links of the window in front, with numbers, read from Windows itself."""
        if not WIN and not MAC:
            return self._no_window()
        self.step_aside()
        try:
            if MAC:
                title, self.items, texts = system.mac.look(limit)
            elif self.plain:
                raise RuntimeError
            else:
                title, texts = self._read_window(limit)
        except Exception as e:                       # the reading service of Windows is not there: ask the window directly
            if MAC:
                self.items = []
                return f"{e if isinstance(e, ValueError) else self._no_window()}"
            if type(e).__name__ not in ("RuntimeError", "COMError"):
                self.plain = True
            log(f"Windows did not describe the window ({type(e).__name__}). Using the simple way.", level="warn")
            title, texts = self._read_simple(limit)
        lines = [f"{i} {it['kind']} \"{it['name']}\"" + (f" contains \"{it['value']}\"" if it.get("value") else "") + (f" ({it['state']})" if it.get("state") else "") for i, it in enumerate(self.items, 1)]
        return (f"Window in front: {title}\n" + ("Elements:\n" + "\n".join(lines) if lines else "This window does not describe its buttons. Use click_on_screen with a description of what to click.")
                + ("\nText: " + " | ".join(texts) if texts else ""))

    def _read_simple(self, limit):
        import ctypes
        from ctypes import wintypes
        u, found, texts = ctypes.windll.user32, [], []
        u.GetForegroundWindow.restype = ctypes.c_void_p
        top = ctypes.c_void_p(u.GetForegroundWindow())

        def text(h):
            b = ctypes.create_unicode_buffer(200)
            u.GetWindowTextW(h, b, 200)
            return b.value

        def inside(h):
            if u.GetWindowLongW(h, -16) & 0x20:                   # a password field stays unread
                return ""
            b = ctypes.create_unicode_buffer(400)
            u.SendMessageTimeoutW(h, 0x000D, 400, b, 2, 300, None)
            return b.value.replace("\r\n", " / ")[:300]

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def each(hwnd, _):
            h, c, r = ctypes.c_void_p(hwnd), ctypes.create_unicode_buffer(80), wintypes.RECT()
            u.GetClassNameW(h, c, 80)
            if u.IsWindowVisible(h) and u.GetWindowRect(h, ctypes.byref(r)) and r.right - r.left > 4 and len(found) < limit:
                name, cls = text(h).replace("&", ""), c.value.lower()
                kind = "button" if "button" in cls else "field" if "edit" in cls else "list" if "combo" in cls or "list" in cls else ""
                if kind and (name or kind != "button"):
                    found.append({"kind": kind, "name": name[:70] if kind == "button" else "", "value": inside(h) if kind == "field" else "", "x": (r.left + r.right) // 2, "y": (r.top + r.bottom) // 2, "top": r.top, "h": r.bottom - r.top})
                elif name and "static" in cls:
                    texts.append(name[:120])
            return True
        u.EnumChildWindows(top, each, None)
        self.items = found
        return text(top) or "(no title)", texts[:25]

    def _read_window(self, limit):
        import uiautomation as auto
        self.items = []
        with auto.UIAutomationInitializerInThread():
            top = auto.GetForegroundControl()
            top = top.GetTopLevelControl() if top else None
            if not top:
                raise RuntimeError("no window in front")
            end, todo, texts = time.time() + 3.5, [(top, 0)], []
            while todo and time.time() < end and len(self.items) < limit:
                c, depth = todo.pop(0)
                try:
                    kids = c.GetChildren() if depth < 24 else []
                except Exception:
                    kids = []
                for k in kids:
                    try:
                        r = k.BoundingRectangle
                        if r.width() < 5 or r.height() < 5 or k.IsOffscreen:
                            continue
                        kind, name = k.ControlTypeName, (k.Name or "").strip().replace("\n", " ")
                        if kind in self.KINDS and (name or kind in ("EditControl", "DocumentControl", "ComboBoxControl")):
                            self.items.append({"kind": self.KINDS[kind], "name": name[:70], **self._inside(k, kind), "x": (r.left + r.right) // 2, "y": (r.top + r.bottom) // 2, "top": r.top, "h": r.height()})
                        elif kind == "TextControl" and name and len(texts) < 25:
                            texts.append(name[:120])
                        todo.append((k, depth + 1))
                    except Exception:
                        continue
            return top.Name or "(no title)", texts

    @staticmethod
    def _inside(c, kind):
        """What a field contains, and whether a box is ticked: this is how an agent sees that its step worked."""
        out = {}
        try:
            if kind in ("EditControl", "DocumentControl", "ComboBoxControl"):
                if c.IsPassword:
                    return {"state": "password, left to the user"}
                p = c.GetPattern(10002)                                # value
                text = p.Value if p else ""
                if not text and (t := c.GetPattern(10014)):                # text, as in Word
                    text = t.DocumentRange.GetText(300)
                out["value"] = (text or "").replace("\r\n", " / ").replace("\r", " / ").replace("\n", " / ")[:300]
            elif kind in ("CheckBoxControl", "ButtonControl") and (p := c.GetPattern(10015)):
                out["state"] = ("off", "on", "partly")[p.ToggleState]
            elif kind in ("TabItemControl", "RadioButtonControl", "ListItemControl") and (p := c.GetPattern(10010)) and p.IsSelected:
                out["state"] = "selected"
            if not c.IsEnabled:
                out["state"] = "greyed out"
        except Exception:
            pass
        return out

    def holds(self, x, y):
        """The contents of the field at this place now; None when it cannot be read."""
        try:
            self.look(70)
            it = min((i for i in self.items if i["kind"] in ("field", "text area")), key=lambda i: abs(i["x"] - x) + abs(i["y"] - y))
            return it.get("value")
        except (ValueError, KeyError):
            return None

    def _no_window(self):
        return "The buttons of windows can be read on Windows and Mac only. Use click_on_screen with a description of what to click."

    def item(self, number):
        if not 1 <= int(number) <= len(self.items):
            raise ValueError("There is no element with this number. Use window_elements again.")
        return self.items[int(number) - 1]

    def find(self, what):
        """Where something is on the screen, seen with the AI's eyes."""
        self.step_aside()
        time.sleep(0.3)
        rows = system.monitors()
        first = system.work_monitor(rows)
        last = None
        for m in [first] + [x for x in rows if x is not first]:       # a second monitor is searched too
            try:
                return self._find_on(m, what)
            except ValueError as e:
                last = last or e
        raise last

    def _find_on(self, m, what):
        from .llm import llm, parse_json
        img = system.screenshot(screen=m)
        w, h = img.size
        small = img.resize((1280, round(h * 1280 / w))) if w > 1280 else img
        msg = llm.chat([{"role": "user", "content": [
            {"type": "text", "text": f"Find this on the screenshot: {what}\nReply with JSON only: {{\"point\": [y, x], \"label\": \"what is there\"}} where y and x go from 0 to 1000, at the middle of the thing to click. If it is not visible: {{\"point\": null, \"label\": \"what is visible instead\"}}"},
            {"type": "image_url", "image_url": {"url": system.jpeg_url(small, 80)}}]}], need_vision=True, max_tokens=600)
        got = parse_json(msg.get("content") or "")
        got = got[0] if isinstance(got, list) and got else got
        if not isinstance(got, dict) or not got.get("point"):
            raise ValueError(f"I cannot see that. Visible: {str((got or {}).get('label', 'nothing similar') if isinstance(got, dict) else 'unclear')[:160]}")
        y, x = got["point"][:2]
        return m["left"] + int(float(x) / 1000 * m["width"]), m["top"] + int(float(y) / 1000 * m["height"]), str(got.get("label", what))[:60]

    # ---- opening things in front of the user -----------------------------------------------------
    def watch_open(self, label, before):
        """After something was opened: AETHRON steps aside, the new window comes to the front and the pointer goes there."""
        if not WIN:
            return

        token = stopper.token()

        def go():
            with scope(token):
                follow()

        def follow():
            self.begin("AETHRON", f"Opening {label}")
            end, hit = time.time() + 9, None
            want = [w for w in label.lower().replace("https://", "").replace("www.", "").split() if len(w) > 2][:2]
            while time.time() < end and not hit and not token.is_set():
                now = system.windows()
                hit = next((w for w in now if w["hwnd"] not in before and w["title"] != "AETHRON" and w["title"]), None) or (
                    next((w for w in now if w["title"] != "AETHRON" and any(x in w["title"].lower() for x in want)), None) if time.time() > end - 7 else None)
                time.sleep(0.15)
            if hit:
                system.bring_front(hit["hwnd"])
                self.step_aside()
                r = system.window_rect(hit["hwnd"])
                if r:
                    try:
                        self.glide((r[0] + r[2]) // 2, (r[1] + r[3]) // 2)
                    except Exception:
                        pass
                self._tell(text=f"{hit['title'][:80]} is open", buttons=["open"])
            self.last = time.time() - 9
        threading.Thread(target=go, daemon=True).start()


hands = Hands()
stopper.on_stop(hands.halted)
