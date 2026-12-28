"""macOS: windows, keys, volume, settings and start at login. Used only on a Mac; system.py, hands.py and operate.py ask here.

Reading windows and pressing keys needs the user's yes under System Settings, Privacy & Security, Accessibility.
Titles of windows and screenshots need Screen Recording."""
import os
import plistlib
import re
import subprocess
import threading
import time
import types
from pathlib import Path

import psutil

ALLOW = "macOS has not allowed this yet. Open System Settings, Privacy & Security, Accessibility, switch on AETHRON (or Python or Terminal), and start AETHRON again."
LAUNCH = Path.home() / "Library/LaunchAgents/io.github.aethron.plist"
BUNDLE = Path.home() / "Applications/AETHRON.app"
MIC = "The Mac gives AETHRON no sound. Open System Settings, Privacy & Security, Microphone, and switch on AETHRON (or Terminal, if you started it there)."


def mic_allowed():
    """True, False, or None while the Mac has not asked yet or does not say."""
    try:
        import objc
        objc.loadBundle("AVFoundation", {}, "/System/Library/Frameworks/AVFoundation.framework")
        return {3: True, 2: False, 1: False}.get(objc.lookUpClass("AVCaptureDevice").authorizationStatusForMediaType_("soun"))
    except Exception:
        return None


_busy = None


def awake():
    """macOS slows down programs whose window is hidden (App Nap, late timers). Listening and agents must go on.
    The screen and the Mac may still go to sleep."""
    global _busy
    if _busy is None:
        from Foundation import NSProcessInfo
        _busy = NSProcessInfo.processInfo().beginActivityWithOptions_reason_(0xFF00000000 | (0x00FFFFFF & ~(1 << 20)), "Listening and agents at work")


def osa(script, *args, timeout=20):
    """Runs AppleScript. Words of the user travel as arguments, never inside the script."""
    r = subprocess.run(["osascript", "-e", script, *map(str, args)], capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        why = r.stderr.strip()
        if re.search(r"-1743|-1719|-25211|assistive|not allowed|not authori[sz]ed", why, re.I):
            raise ValueError(ALLOW)
        raise ValueError(re.sub(r"^\d+:\d+: (?:execution error: )?", "", why)[:200] or "macOS refused this.")
    return r.stdout.strip()


def on_run(body, *names):
    return "on run argv\n" + "".join(f"set {n} to item {i} of argv\n" for i, n in enumerate(names, 1)) + body + "\nend run"


# ---- apps -------------------------------------------------------------------------------------
def apps():
    out = {}
    for folder in ("/Applications", "/System/Applications", "/System/Applications/Utilities", str(Path.home() / "Applications")):
        for p in [*Path(folder).glob("*.app"), *Path(folder).glob("*/*.app")]:
            out.setdefault(p.stem, {"name": p.stem, "id": str(p)})
    out.setdefault("Finder", {"name": "Finder", "id": "/System/Library/CoreServices/Finder.app"})
    return list(out.values())


def running():
    """macOS renews its own list only while a window of ours is open, so the processes are asked as well."""
    from AppKit import NSRunningApplication, NSWorkspace
    found = {a.processIdentifier(): a for a in NSWorkspace.sharedWorkspace().runningApplications()}
    for p in psutil.process_iter(["exe"]):
        if p.pid not in found and ".app/Contents/MacOS/" in (p.info["exe"] or ""):
            found[p.pid] = NSRunningApplication.runningApplicationWithProcessIdentifier_(p.pid)
    return [a for pid, a in found.items() if a and a.activationPolicy() == 0 and psutil.pid_exists(pid)]


def _app(name):
    """The running program that is meant."""
    want, rows = name.lower().strip(), running()
    for test in (lambda n: n == want, lambda n: n.startswith(want), lambda n: re.search(r"\b" + re.escape(want) + r"\b", n)):
        hit = next((a for a in rows if test((a.localizedName() or "").lower())), None)
        if hit:
            return hit
    return None


def quit_app(name):
    """Asks politely: a program with unsaved work can still ask."""
    a = _app(name)
    if not a or a.processIdentifier() in (os.getpid(), os.getppid()):
        return f"{name.capitalize()} is not open."
    label = a.localizedName()
    a.terminate()
    for _ in range(20):
        if a.isTerminated() or not psutil.pid_exists(a.processIdentifier()):
            return f"Closed {label}."
        time.sleep(.2)
    return f"{label} is still running. It may be waiting for you to save something."


# ---- windows ------------------------------------------------------------------------------------
def windows():
    """Windows from front to back. Without Screen Recording macOS gives the program's name only."""
    import Quartz
    rows = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID) or []
    out = []
    for w in rows:
        b = w.get("kCGWindowBounds") or {}
        if w.get("kCGWindowLayer", 1) == 0 and b.get("Width", 0) > 60 and b.get("Height", 0) > 40:
            app, title = str(w.get("kCGWindowOwnerName") or ""), str(w.get("kCGWindowName") or "")
            out.append({"hwnd": int(w["kCGWindowNumber"]), "title": f"{title} - {app}" if title and title != app else app, "app": app, "name": title, "pid": int(w["kCGWindowOwnerPID"]),
                        "rect": (int(b["X"]), int(b["Y"]), int(b["X"] + b["Width"]), int(b["Y"] + b["Height"]))})
    return out


def front_window():
    from AppKit import NSWorkspace
    a = NSWorkspace.sharedWorkspace().frontmostApplication()
    pid = a.processIdentifier() if a else 0
    return next((w for w in windows() if w["pid"] == pid), None)


def bring_front(w):
    from AppKit import NSRunningApplication
    a = NSRunningApplication.runningApplicationWithProcessIdentifier_(w["pid"])
    if a:
        a.activateWithOptions_(3)
    try:
        el = _window_of(w)
        _ax().AXUIElementPerformAction(el, "AXRaise")
    except (ValueError, TypeError):
        pass


def _ax():
    import ApplicationServices as A
    return A


def trusted():
    try:
        return bool(_ax().AXIsProcessTrusted())
    except ImportError:
        return False


def _get(el, name):
    err, v = _ax().AXUIElementCopyAttributeValue(el, name, None)
    return v if err == 0 else None


def _window_of(w):
    if not trusted():
        raise ValueError(ALLOW)
    rows = list(_get(_ax().AXUIElementCreateApplication(w["pid"]), "AXWindows") or [])
    hit = next((x for x in rows if w["name"] and _get(x, "AXTitle") == w["name"]), None) or (rows[0] if rows else None)
    if hit is None:
        raise ValueError("This window cannot be controlled.")
    return hit


def window_action(title, action):
    want = title.lower()
    w = next((x for x in windows() if want in x["title"].lower() and x["pid"] != os.getpid()), None)
    if not w and action in ("focus", "restore"):
        a = _app(title)
        if a:
            a.unhide()
            a.activateWithOptions_(3)
            return f"{action.capitalize()}: {a.localizedName()}"
    if not w:
        raise ValueError(f"No open window matches {title}.")
    if action == "focus":
        bring_front(w)
    else:
        A, el = _ax(), _window_of(w)
        if action == "close":
            b = _get(el, "AXCloseButton")
            if b is None:
                raise ValueError("This window has no close button.")
            A.AXUIElementPerformAction(b, "AXPress")
        elif action == "minimize":
            A.AXUIElementSetAttributeValue(el, "AXMinimized", True)
        elif action == "restore":
            A.AXUIElementSetAttributeValue(el, "AXMinimized", False)
        else:
            from .system import monitor_at
            m = monitor_at(w["rect"][0] + 5, w["rect"][1] + 5)
            _place(el, m["left"], m["top"] + 25, m["width"], m["height"] - 25)
    return f"{action.capitalize()}: {w['title']}"


def _place(el, x, y, w=0, h=0):
    import Quartz
    A = _ax()
    A.AXUIElementSetAttributeValue(el, "AXPosition", A.AXValueCreate(A.kAXValueCGPointType, Quartz.CGPointMake(x, y)))
    if w:
        A.AXUIElementSetAttributeValue(el, "AXSize", A.AXValueCreate(A.kAXValueCGSizeType, Quartz.CGSizeMake(w, h)))


def move_window(w, m):
    _place(_window_of(w), m["left"] + 40, m["top"] + 60)


KINDS = {"AXButton": "button", "AXTextField": "field", "AXSearchField": "field", "AXSecureTextField": "field", "AXTextArea": "text area", "AXLink": "link", "AXCheckBox": "checkbox", "AXRadioButton": "option", "AXPopUpButton": "list", "AXComboBox": "list",
         "AXMenuButton": "menu", "AXMenuItem": "menu", "AXTab": "tab", "AXRow": "row", "AXSlider": "slider", "AXDisclosureTriangle": "button", "AXCell": "item"}


def look(limit=70):
    """(title, elements, texts) of the window in front, read through the accessibility service of macOS."""
    A = _ax()
    if not trusted():
        raise ValueError(ALLOW)
    from AppKit import NSWorkspace
    front = NSWorkspace.sharedWorkspace().frontmostApplication()
    app = A.AXUIElementCreateApplication(front.processIdentifier())
    A.AXUIElementSetMessagingTimeout(app, 1.5)
    top = _get(app, "AXFocusedWindow") or _get(app, "AXMainWindow")
    title = f"{_get(top, 'AXTitle') or ''} - {front.localizedName()}" if top is not None else str(front.localizedName())
    items, texts, todo, end = [], [], [(top if top is not None else app, 0)], time.time() + 3.5
    while todo and time.time() < end and len(items) < limit:
        el, depth = todo.pop(0)
        for k in (_get(el, "AXVisibleChildren") or _get(el, "AXChildren") or []) if depth < 24 else []:
            role = str(_get(k, "AXRole") or "")
            box = _rect(k)
            if box is None or box[2] < 5 or box[3] < 5:
                if role not in ("AXGroup", "AXScrollArea", "AXSplitGroup", "AXWebArea"):
                    continue
            else:
                value = _get(k, "AXValue")
                name = str(_get(k, "AXTitle") or _get(k, "AXDescription") or _get(k, "AXPlaceholderValue") or "").strip().replace("\n", " ")
                if role in KINDS and (name or KINDS[role] in ("field", "text area", "list")):
                    it = {"kind": KINDS[role], "name": name[:70], "x": int(box[0] + box[2] / 2), "y": int(box[1] + box[3] / 2), "top": int(box[1]), "h": int(box[3])}
                    if role == "AXSecureTextField" or _get(k, "AXSubrole") == "AXSecureTextField":
                        it["state"] = "password, left to the user"
                    elif role in ("AXCheckBox", "AXRadioButton"):
                        it["state"] = "on" if value else "off"
                    elif isinstance(value, str):
                        it["value"] = value.replace("\n", " / ")[:300]
                    if _get(k, "AXEnabled") is False:
                        it["state"] = "greyed out"
                    items.append(it)
                elif role == "AXStaticText" and len(texts) < 25 and (value or name):
                    texts.append(str(value or name)[:120])
            todo.append((k, depth + 1))
    return title, items, texts


def _rect(el):
    A = _ax()
    p, s = _get(el, "AXPosition"), _get(el, "AXSize")
    if p is None or s is None:
        return None
    ok1, p = A.AXValueGetValue(p, A.kAXValueCGPointType, None)
    ok2, s = A.AXValueGetValue(s, A.kAXValueCGSizeType, None)
    return (p.x, p.y, s.width, s.height) if ok1 and ok2 else None


# ---- keyboard: straight through Quartz. pynput asks the input sources of macOS from the wrong thread, which ends the program ----
CODES = {**{c: i for i, c in enumerate("asdfhgzxcv")}, "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35,
         "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "`": 50}
NAMED = {"enter": 36, "tab": 48, "space": 49, "backspace": 51, "esc": 53, "cmd": 55, "shift": 56, "alt": 58, "ctrl": 59, "delete": 117, "home": 115, "end": 119, "page_up": 116, "page_down": 121, "left": 123, "right": 124, "down": 125, "up": 126,
         "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111}
FLAGS = {"cmd": 0x100000, "shift": 0x20000, "alt": 0x80000, "ctrl": 0x40000}
MEDIA = {"media_play_pause": 16, "media_next": 17, "media_previous": 18}


class Controller:
    def __init__(self):
        self.held = 0

    def _send(self, code, down, text=None):
        import Quartz
        e = Quartz.CGEventCreateKeyboardEvent(None, code, down)
        if text is not None:
            Quartz.CGEventKeyboardSetUnicodeString(e, len(text.encode("utf-16-le")) // 2, text)
        Quartz.CGEventSetFlags(e, self.held)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, e)

    def press(self, k):
        if k in FLAGS:
            self.held |= FLAGS[k]
        if k in MEDIA:
            return _media(MEDIA[k])
        code = NAMED.get(k, CODES.get(k.lower()))
        if code is None:
            return self.type(k)
        self._send(code, True)

    def release(self, k):
        if k in FLAGS:
            self.held &= ~FLAGS[k]
        code = NAMED.get(k, CODES.get(k.lower()))
        if code is not None and k not in MEDIA:
            self._send(code, False)

    def tap(self, k):
        self.press(k)
        self.release(k)

    def type(self, text):
        for ch in text:
            if ch == "\n":
                self.tap("enter")
                continue
            self._send(0, True, ch)
            self._send(0, False, ch)
            time.sleep(.002)

    def pressed(self, *keys):
        me = self

        class Held:
            def __enter__(self):
                for k in keys:
                    me.press(k)

            def __exit__(self, *_):
                for k in reversed(keys):
                    me.release(k)
        return Held()


def _media(key):
    from AppKit import NSEvent
    import Quartz
    for down in (True, False):
        e = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(14, (0, 0), 0xa00 if down else 0xb00, 0, 0, None, 8, (key << 16) | ((0xa if down else 0xb) << 8), -1)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, e.CGEvent())


Key = types.SimpleNamespace(**{k: k for k in [*NAMED, *MEDIA]})
keyboard = types.SimpleNamespace(Controller=Controller, Key=Key)


def combo(text):
    """Ctrl+S from a model or a habit means Command+S here."""
    parts = re.split(r"\s*\+\s*", text.strip().lower())
    if parts[0] in ("ctrl", "control") and len(parts) > 1 and parts[-1] in "acfnopqrstvwxz":
        parts[0] = "cmd"
    return "+".join({"command": "cmd", "option": "alt", "opt": "alt"}.get(p, p) for p in parts)


_monitors = []


def hotkeys(table):
    """{key letter: function} for Control+Option+letter, in every program. Must be called on the main thread."""
    from AppKit import NSEvent
    for m in _monitors:
        NSEvent.removeMonitor_(m)
    _monitors.clear()
    codes = {CODES[k]: fn for k, fn in table.items()}

    def seen(e):
        fn = codes.get(e.keyCode())
        if fn and e.modifierFlags() & 0x1e0000 == 0xc0000:
            threading.Thread(target=fn, daemon=True).start()
            return None
        return e
    _monitors.append(NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(1 << 10, lambda e: seen(e) and None))
    _monitors.append(NSEvent.addLocalMonitorForEventsMatchingMask_handler_(1 << 10, seen))


# ---- sound, screen, power ------------------------------------------------------------------------------
def volume(level=None, change=None, mute=None):
    def now():
        m = re.search(r"output volume:(\d+|missing value).*output muted:(\w+)", osa("get volume settings"))
        return {"level": int(m[1]) if m and m[1].isdigit() else 0, "muted": bool(m) and m[2] == "true"}
    if mute is not None:
        osa(f"set volume output muted {'true' if mute else 'false'}")
    if change is not None:
        level = now()["level"] + change
    if level is not None:
        osa(f"set volume output volume {max(0, min(100, int(level)))}")
    return now()


def show_desktop():
    from AppKit import NSWorkspace
    for a in NSWorkspace.sharedWorkspace().runningApplications():
        if a.activationPolicy() == 0:
            a.hide()


_off = {"timer": None}


def power(action):
    if action == "cancel":
        t, _off["timer"] = _off["timer"], None
        if not t:
            raise ValueError("No shutdown is waiting.")
        t.cancel()
        return "Shutdown cancelled."
    if action == "lock":
        if trusted():
            c = Controller()
            with c.pressed("ctrl", "cmd"):
                c.tap("q")
            return "Computer locked."
        subprocess.run(["pmset", "displaysleepnow"], capture_output=True)
        return "The display sleeps. It asks for your password if macOS is set that way."
    if action == "sleep":
        subprocess.run(["pmset", "sleepnow"], capture_output=True)
        return "Going to sleep."
    word = {"shutdown": "shut down", "restart": "restart"}[action]
    _off["timer"] = threading.Timer(30, lambda: osa(f'tell application "System Events" to {word}'))
    _off["timer"].daemon = True
    _off["timer"].start()
    return f"{'Shutting down' if action == 'shutdown' else 'Restarting'} in 30 seconds. Say cancel shutdown to stop it."


def idle():
    """Seconds since mouse or keyboard were touched."""
    import Quartz
    return Quartz.CGEventSourceSecondsSinceLastEventType(1, 0xFFFFFFFF)


def disk_encrypted():
    out = subprocess.run(["fdesetup", "status"], capture_output=True, text=True, timeout=10).stdout
    return True if "FileVault is On" in out else False if "FileVault is Off" in out else None


def firewall():
    out = subprocess.run(["/usr/libexec/ApplicationFirewall/socketfilterfw", "--getglobalstate"], capture_output=True, text=True, timeout=10).stdout
    return "enabled" in out if out else None


# ---- settings ----------------------------------------------------------------------------------------------
PAGES = {"display": "Displays-Settings.extension", "sound": "Sound-Settings.extension", "wifi": "wifi-settings-extension", "bluetooth": "BluetoothSettings", "update": "Software-Update-Settings.extension", "battery": "Battery-Settings.extension", "storage": "settings.Storage",
         "startup": "LoginItems-Settings.extension", "background": "Wallpaper-Settings.extension", "notification": "Notifications-Settings.extension", "printer": "Print-Scan-Settings.extension", "mouse": "Mouse-Settings.extension", "keyboard": "Keyboard-Settings.extension",
         "language": "Localization-Settings.extension", "time": "Date-Time-Settings.extension", "privacy": "settings.PrivacySecurity.extension", "microphone": "settings.PrivacySecurity.extension?Privacy_Microphone", "camera": "settings.PrivacySecurity.extension?Privacy_Camera",
         "accessibility": "settings.PrivacySecurity.extension?Privacy_Accessibility", "screen recording": "settings.PrivacySecurity.extension?Privacy_ScreenCapture", "vpn": "NetworkExtensionSettingsUI.NESettingsUIExtension", "about": "SystemProfiler.AboutExtension"}


def page(name=""):
    key = next((v for k, v in PAGES.items() if k in name.lower()), "")
    subprocess.run(["open", "x-apple.systempreferences:" + ("com.apple." + key if key else "")], capture_output=True)
    return f"The settings page {name or 'of the Mac'} is open."


def _wifi_port():
    out = subprocess.run(["networksetup", "-listallhardwareports"], capture_output=True, text=True).stdout
    m = re.search(r"Hardware Port: (?:Wi-Fi|AirPort)\s+Device: (\w+)", out)
    return m[1] if m else ""


def setting(name, value, on):
    if name == "wifi":
        port = _wifi_port()
        if not port:
            raise ValueError("Wi-Fi is not available on this computer")
        r = subprocess.run(["networksetup", "-setairportpower", port, "on" if on else "off"], capture_output=True, text=True)
        if r.returncode or "Error" in r.stdout:
            page("wifi")
            raise ValueError("macOS did not let me switch Wi-Fi. The settings page is open.")
        return f"Wi-Fi is {'on' if on else 'off'}."
    if name == "bluetooth":
        page("bluetooth")
        return "macOS lets only you switch Bluetooth. The settings page is open."
    if name == "dark":
        osa(f'tell application "System Events" to tell appearance preferences to set dark mode to {"true" if on else "false"}')
        return f"The Mac is {'dark' if on else 'light'} now."
    if name == "wallpaper":
        osa(on_run('tell application "System Events" to tell every desktop to set picture to p', "p"), value)
        return f"The wallpaper is {Path(value).name} now."
    raise ValueError("Unknown setting.")


# ---- pages of the browser ------------------------------------------------------------------------------------
BROWSERS = ("Google Chrome", "Safari", "Microsoft Edge", "Brave Browser")


def close_tab(name):
    """Closes the first tab whose title or address holds these words. '' when there is none."""
    alive = {a.localizedName() for a in running()}
    for b in BROWSERS:
        if b not in alive:
            continue
        label = "name" if b == "Safari" else "title"
        got = osa(on_run(f'''tell application "{b}"
repeat with w in windows
repeat with t in tabs of w
if ({label} of t) contains q or (URL of t) contains q then
set n to {label} of t
close t
return n
end if
end repeat
end repeat
end tell
return ""''', "q"), name)
        if got:
            return f"Closed the tab {got[:60]}. The other tabs stay open."
    return ""


# ---- start at login, speech ------------------------------------------------------------------------------------
def autostart(on, command):
    if not on:
        LAUNCH.unlink(missing_ok=True)
        return
    LAUNCH.parent.mkdir(parents=True, exist_ok=True)
    if BUNDLE.exists():                      # started as AETHRON.app, it keeps the microphone the user allowed
        command = ["/usr/bin/open", "-g", "-a", str(BUNDLE), "--args", *[c for c in command if c.startswith("--")]]
    LAUNCH.write_bytes(plistlib.dumps({"Label": "io.github.aethron", "ProgramArguments": command, "RunAtLoad": True, "ProcessType": "Interactive"}))


def say(text, path, rate=0):
    """Speech without internet, into a sound file."""
    subprocess.run(["say", "-r", str(max(90, 178 + rate * 2)), "-o", path, "--file-format=WAVE", "--data-format=LEI16@22050", "-f", "-"], input=text, text=True, timeout=60, check=True, capture_output=True)
