"""Everything that touches the operating system. Windows first, with working fallbacks elsewhere."""
import base64
import ctypes
import difflib
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

import psutil

from .config import DATA, WORKSPACE

WIN, MAC = sys.platform == "win32", sys.platform == "darwin"
if MAC:
    from . import mac
NOWIN = {"creationflags": 0x08000000} if WIN else {}
_net = {"t": 0, "s": 0, "r": 0, "up": 0.0, "down": 0.0}


def powershell(script, timeout=60):
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                        "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + script],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, **NOWIN)
    return (r.stdout + ("\n" + r.stderr if r.returncode and r.stderr else "")).strip()


# ---- live numbers ---------------------------------------------------------
def _os_name():
    """platform.release() can take seconds on Windows, because it asks a system service."""
    if sys.platform == "win32":
        return "Windows " + ("11" if sys.getwindowsversion().build >= 22000 else "10")
    if MAC:
        return "macOS " + platform.mac_ver()[0]
    return f"{platform.system()} {platform.release()}"


OS_NAME = _os_name()
OS_KIND = {"win32": "Windows", "darwin": "Darwin"}.get(sys.platform, "Linux")


def stats():
    now, io_ = time.time(), psutil.net_io_counters()
    if io_ and now - _net["t"] > 0.5:
        if _net["t"]:
            dt = now - _net["t"]
            _net["up"], _net["down"] = (io_.bytes_sent - _net["s"]) / dt, (io_.bytes_recv - _net["r"]) / dt
        _net.update(t=now, s=io_.bytes_sent, r=io_.bytes_recv)
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage(str(Path.home()) if MAC else Path.home().anchor or "/")       # "/" of a Mac holds only macOS itself
    try:
        bat = psutil.sensors_battery()
    except Exception:
        bat = None
    return {"cpu": psutil.cpu_percent(), "ram": vm.percent, "ram_used": vm.used, "ram_total": vm.total,
            "disk": disk.percent, "disk_free": disk.free, "up": _net["up"], "down": _net["down"],
            "battery": round(bat.percent) if bat else None, "charging": bool(bat and bat.power_plugged),
            "uptime": now - psutil.boot_time(), "host": platform.node(),
            "os": OS_NAME, "cores": psutil.cpu_count()}


def processes(limit=40):
    procs = list(psutil.process_iter(["pid", "name", "memory_info", "username"]))
    for p in procs:
        try:
            p.cpu_percent()
        except psutil.Error:
            pass
    time.sleep(0.3)
    groups = {}
    for p in procs:
        try:
            if p.pid == 0 or not p.info["name"] or not p.info["memory_info"]:
                continue
            g = groups.setdefault(p.info["name"], {"name": p.info["name"], "pids": [], "cpu": 0.0, "mem": 0})
            g["pids"].append(p.pid)
            g["cpu"] += p.cpu_percent() / (psutil.cpu_count() or 1)
            g["mem"] += p.info["memory_info"].rss
        except psutil.Error:
            pass
    rows = sorted(groups.values(), key=lambda g: (g["cpu"] > 1, g["cpu"], g["mem"]), reverse=True)
    return rows[:limit]


PROTECTED = {"system", "registry", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe",
             "smss.exe", "svchost.exe", "dwm.exe", "systemd", "init", "launchd"}


def close_app(name, everything=False):
    """Asks windows to close first, then ends what is left. Of a browser, only the own tab."""
    from .tabs import tabs
    own = tabs.close_app(name, everything)
    if own:
        return own
    target = name.lower().removesuffix(".exe").strip()
    if not target:
        raise ValueError("Say which app to close.")
    if MAC:
        return mac.quit_app(ALIASES.get(target, target))
    hits = []
    for p in psutil.process_iter(["pid", "name"]):
        pname = (p.info["name"] or "").lower()
        if pname in PROTECTED or p.pid in (os.getpid(), os.getppid()):
            continue
        if pname.removesuffix(".exe") == target:
            hits.append(p)
    if not hits:
        names = {(p.info["name"] or "").lower().removesuffix(".exe") for p in psutil.process_iter(["name"])}
        close = difflib.get_close_matches(target, names - PROTECTED, 3, 0.6)
        return f"No running app is called {name}." + (f" Similar: {', '.join(close)}." if close else "")
    if WIN:
        subprocess.run(["taskkill", "/IM", hits[0].info["name"]], capture_output=True, **NOWIN)
        psutil.wait_procs(hits, timeout=4)
    for p in hits:
        try:
            if p.is_running():
                p.terminate()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(hits, timeout=4)
    if alive:
        return f"{name} is still running ({len(alive)} process). It may be waiting for you to save something."
    return f"Closed {name}."


def close_window(name, app="", everything=False):
    """The polite close, like pressing X. The program can still ask to save. Of a browser, only one tab."""
    from .tabs import tabs
    own = tabs.close_app(app or name, everything) or tabs.close_app(name, everything)
    if own:
        return own
    if (WIN or MAC) and not everything and not app:
        own = tabs.close(name)
        if own:
            return own
    if MAC:
        n = (app or name).lower().strip()
        return mac.quit_app(ALIASES.get(n, n))
    want = [w for w in {name.lower().removesuffix(".exe").strip(), app.lower()} if len(w) > 1]
    pids = set()
    for p in psutil.process_iter(["pid", "name"]):
        n = (p.info["name"] or "").lower().removesuffix(".exe")
        if n + ".exe" in PROTECTED or n in PROTECTED or p.pid in (os.getpid(), os.getppid()):
            continue
        if any(n == w or n == w.replace(" ", "") or (len(n) > 3 and n in w.split()) or n == EXES.get(w) for w in want):
            pids.add(p.pid)
    if WIN:
        user, hit = ctypes.windll.user32, 0
        for w in windows():
            pid = ctypes.c_ulong()
            user.GetWindowThreadProcessId(ctypes.c_void_p(w["hwnd"]), ctypes.byref(pid))
            if w["title"] != "AETHRON" and (pid.value in pids or not everything and any(re.search(r"(^|- )" + re.escape(x) + r"$", w["title"].lower()) for x in want)):
                user.PostMessageW(ctypes.c_void_p(w["hwnd"]), 0x0010, 0, 0)
                hit += 1
        return f"Closed {app or name}." if hit else f"{(app or name).capitalize()} is not open."
    for pid in pids:
        try:
            psutil.Process(pid).terminate()
        except psutil.Error:
            pass
    return f"Closed {app or name}." if pids else f"{(app or name).capitalize()} is not open."


EXES = {"word": "winword", "excel": "excel", "powerpoint": "powerpnt", "outlook": "outlook", "google chrome": "chrome", "microsoft edge": "msedge", "edge": "msedge", "browser": "msedge",
        "visual studio code": "code", "vs code": "code", "calculator": "calculatorapp", "file explorer": "explorer", "vlc": "vlc", "paint": "mspaint", "task manager": "taskmgr"}


# ---- apps ------------------------------------------------------------------
_apps = {"t": 0, "list": []}
ALIASES = {"browser": "microsoft edge", "chrome": "google chrome", "edge": "microsoft edge", "vs code": "visual studio code",
           "vscode": "visual studio code", "files": "file explorer", "explorer": "file explorer", "cmd": "command prompt",
           "terminal": "terminal", "calc": "calculator", "whatsapp": "whatsapp", "ms word": "word", "ms excel": "excel"}

if MAC:
    ALIASES.update({"browser": "safari", "files": "finder", "file explorer": "finder", "explorer": "finder", "notepad": "textedit", "settings": "system settings", "control panel": "system settings", "task manager": "activity monitor",
                    "cmd": "terminal", "command prompt": "terminal", "word": "microsoft word", "excel": "microsoft excel", "powerpoint": "microsoft powerpoint", "ms word": "microsoft word", "ms excel": "microsoft excel"})


def apps():
    if _apps["list"] and time.time() - _apps["t"] < 600:
        return _apps["list"]
    found = []
    if WIN:
        try:
            data = json.loads(powershell("Get-StartApps | ConvertTo-Json -Compress", 30) or "[]")
            data = [data] if isinstance(data, dict) else data
            found = [{"name": a["Name"], "id": a["AppID"]} for a in data]
        except (ValueError, KeyError, OSError, subprocess.SubprocessError):
            found = []
    elif sys.platform == "darwin":
        found = mac.apps()
    else:
        for d in ("/usr/share/applications", str(Path.home() / ".local/share/applications")):
            for f in Path(d).glob("*.desktop"):
                m = re.search(r"^Name=(.+)$", f.read_text("utf-8", "ignore"), re.M)
                found.append({"name": m.group(1) if m else f.stem, "id": f.stem})
    _apps.update(t=time.time(), list=sorted(found, key=lambda a: a["name"].lower()))
    return _apps["list"]


def find_app(name):
    want = name.lower().strip()
    want = ALIASES.get(want, want)
    listing = apps()
    by = {a["name"].lower(): a for a in listing}
    if want in by:
        return by[want]
    starts = [a for n, a in by.items() if n.startswith(want)]
    inside = [a for n, a in by.items() if re.search(r"\b" + re.escape(want) + r"\b", n)
              and not re.search(r"uninstall|help|manual|readme", n)]
    for group in (starts, inside):
        if group:
            return min(group, key=lambda a: len(a["name"]))
    close = difflib.get_close_matches(want, by, 1, 0.75)
    return by[close[0]] if close else None


def open_app(name):
    app, before = find_app(name), _hwnds()
    if app:
        _show(app["name"], before)
        if WIN:
            subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + app["id"]], **NOWIN)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", app["id"]])
        else:
            subprocess.Popen(["gtk-launch", app["id"]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return f"Opened {app['name']}."
    exe = shutil.which(name) if re.fullmatch(r"[\w .+-]+", name) else None
    if exe:
        subprocess.Popen([exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return f"Started {name}."
    raise ValueError(f"No installed app called {name} was found.")


KNOWN = {"desktop": ("Desktop", "Desktop"), "downloads": ("{374DE290-123F-4565-9164-39C4925E467B}", "Downloads"), "documents": ("Personal", "Documents"), "pictures": ("My Pictures", "Pictures"), "videos": ("My Video", "Videos"), "music": ("My Music", "Music")}


def known_folder(name):
    """Where Windows really keeps it: with OneDrive the desktop is not where one expects it."""
    key, plain = KNOWN[name]
    if WIN:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
                return Path(os.path.expandvars(winreg.QueryValueEx(k, key)[0]))
        except OSError:
            pass
    return Path.home() / plain


def open_path(path):
    from .tabs import tabs
    p = Path(path).expanduser()
    if not p.exists():
        raise ValueError(f"{p} does not exist.")
    if WIN and not p.is_dir():
        done = tabs.reuse(p, p.stat().st_mtime)
        if done:
            return f"{p.name}: {done}"
        tabs.opening(p, p.name)
    if WIN:
        _show(p.name, _hwnds())
        os.startfile(str(p))
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(p)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return f"Opened {p.name or p}."


def open_url(url):
    if not re.match(r"https?://", url, re.I):
        if re.match(r"[a-z][a-z0-9+.-]*:", url, re.I) and not re.match(r"[\w.-]+:\d+", url):
            raise ValueError("Only web addresses can be opened.")
        url = "https://" + url
    from .tabs import tabs
    done = tabs.reuse(url) if WIN else ""
    if done:
        return f"{url}: {done}"
    if WIN:
        tabs.opening(url)
    _show(re.sub(r"^https?://(www\.)?|/.*$", "", url), _hwnds())
    webbrowser.open(url)
    return f"Opened {url}"


# ---- windows, keyboard, mouse ----------------------------------------------
def windows():
    if MAC:
        return mac.windows()
    if not WIN:
        return []
    out, user = [], ctypes.windll.user32

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def each(hwnd, _):
        n = user.GetWindowTextLengthW(ctypes.c_void_p(hwnd))
        if user.IsWindowVisible(ctypes.c_void_p(hwnd)) and n:
            buf = ctypes.create_unicode_buffer(n + 1)
            user.GetWindowTextW(ctypes.c_void_p(hwnd), buf, n + 1)
            if buf.value != "Program Manager":
                out.append({"hwnd": hwnd, "title": buf.value})
        return True
    user.EnumWindows(each, None)
    return out


opened = None          # set by hands: shows what was opened, in front of AETHRON


def _hwnds():
    return {w["hwnd"] for w in windows()} if WIN else set()


def _show(label, before):
    if opened and WIN:
        opened(label, before)


def is_minimized(hwnd):
    return bool(ctypes.windll.user32.IsIconic(ctypes.c_void_p(hwnd)))


def show_window(hwnd, how):
    ctypes.windll.user32.ShowWindow(ctypes.c_void_p(hwnd), how)


def bring_front(hwnd):
    if MAC:
        w = next((w for w in windows() if w["hwnd"] == hwnd), None)
        return mac.bring_front(w) if w else None
    user, h = ctypes.windll.user32, ctypes.c_void_p(hwnd)
    if user.IsIconic(h):
        user.ShowWindow(h, 9)
    user.keybd_event(0x12, 0, 0, 0)
    user.SetForegroundWindow(h)
    user.keybd_event(0x12, 0, 2, 0)


def window_rect(hwnd):
    if MAC:
        return next((w["rect"] for w in windows() if w["hwnd"] == hwnd), None)
    from ctypes import wintypes
    r = wintypes.RECT()
    return (r.left, r.top, r.right, r.bottom) if ctypes.windll.user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r)) else None


def window_action(title, action):
    if MAC:
        return mac.window_action(title, action)
    if not WIN:
        raise ValueError("Window control works on Windows and Mac only.")
    hit = next((w for w in windows() if title.lower() in w["title"].lower()), None)
    if not hit:
        raise ValueError(f"No open window matches {title}.")
    user, h = ctypes.windll.user32, ctypes.c_void_p(hit["hwnd"])
    if action == "focus":
        if user.IsIconic(h):                # restore only a minimized window, so a maximized one stays that way
            user.ShowWindow(h, 9)
        user.keybd_event(0x12, 0, 0, 0)   # Alt lets a background app take the foreground
        user.SetForegroundWindow(h)
        user.keybd_event(0x12, 0, 2, 0)
    elif action == "close":
        from .tabs import browser_of, page_of, tabs
        if browser_of(hit["title"]):                 # a browser window holds the user's other tabs too
            return tabs.close(title) or f"The tab {page_of(hit['title'])[:60]} could not be closed safely. Close it with ctrl+w when it is in front."
        user.PostMessageW(h, 0x0010, 0, 0)
    else:
        user.ShowWindow(h, {"minimize": 6, "maximize": 3, "restore": 9}[action])
    return f"{action.capitalize()}: {hit['title']}"


def _keyboard():
    if MAC:
        return mac.keyboard
    from pynput import keyboard
    return keyboard


def type_text(text):
    _keyboard().Controller().type(text)
    return f"Typed {len(text)} characters."


def front_window():
    if MAC:
        return mac.front_window()
    if not WIN:
        return None
    user = ctypes.windll.user32
    user.GetForegroundWindow.restype = ctypes.c_void_p
    h = user.GetForegroundWindow()
    return next((w for w in windows() if w["hwnd"] == h), None)


# ---- several monitors ---------------------------------------------------------
def monitors():
    """Every connected screen from left to right; an extended laptop has two or more."""
    import mss
    with mss.mss() as s:
        rows = [dict(left=m["left"], top=m["top"], width=m["width"], height=m["height"]) for m in (s.monitors[1:] or s.monitors[:1])]
    rows.sort(key=lambda m: (m["left"], m["top"]))
    for i, m in enumerate(rows, 1):
        m.update(n=i, main=m["left"] == 0 and m["top"] == 0)
    return rows


def monitor_at(x, y, rows=None):
    rows = rows or monitors()
    return min(rows, key=lambda m: max(m["left"] - x, 0, x - m["left"] - m["width"] + 1) + max(m["top"] - y, 0, y - m["top"] - m["height"] + 1))


def monitor_of(hwnd, rows=None):
    r = window_rect(hwnd)
    return monitor_at((r[0] + r[2]) // 2, (r[1] + r[3]) // 2, rows) if r else None


def pick_monitor(which, rows=None):
    """1, 2, "second", "other", "left", "main"..."""
    rows = rows or monitors()
    w = str(which).lower().strip()
    n = {"first": 1, "pehli": 1, "one": 1, "second": 2, "two": 2, "dusri": 2, "doosri": 2, "third": 3, "teesri": 3}.get(w) or (int(w) if w.isdigit() else 0)
    if w in ("left", "right"):
        return rows[0 if w == "left" else -1]
    main = next((m for m in rows if m["main"]), rows[0])
    if w in ("main", "laptop", "primary"):
        return main
    if w in ("other", "external", "monitor", "extended", "big"):
        return next((m for m in rows if m is not main), main)
    if n == 2 and len(rows) == 2:                       # "the second screen" is the one that was added, wherever it stands
        return next(m for m in rows if m is not main)
    if n == 1 and len(rows) == 2:
        return main
    if 1 <= n <= len(rows):
        return rows[n - 1]
    raise ValueError(f"There {'is one screen' if len(rows) == 1 else f'are {len(rows)} screens'} connected.")


def move_to_monitor(hwnd, m):
    if MAC:
        return mac.move_window(next(w for w in windows() if w["hwnd"] == hwnd), m)
    if not WIN:
        raise ValueError("Moving windows between screens works on Windows and Mac only.")
    user, h = ctypes.windll.user32, ctypes.c_void_p(hwnd)
    full = bool(user.IsZoomed(h))
    if full or user.IsIconic(h):
        user.ShowWindow(h, 9)
    r = window_rect(hwnd) or (0, 0, 1000, 700)
    w, t = min(r[2] - r[0], m["width"] - 40), min(r[3] - r[1], m["height"] - 80)
    user.SetWindowPos(h, None, m["left"] + (m["width"] - w) // 2, m["top"] + (m["height"] - t) // 3, w, t, 0x0014)
    if full:
        user.ShowWindow(h, 3)


def move_window(title, which="other"):
    rows = monitors()
    if len(rows) < 2:
        raise ValueError("Only one screen is connected." + (" In Windows press Win+P and choose Extend." if WIN else ""))
    own = title.lower().strip() in ("aethron", "yourself")
    hit = front_window() if not title.strip() else next((w for w in windows() if (w["title"] == "AETHRON" if own else title.lower() in w["title"].lower() and w["title"] != "AETHRON")), None)
    if not hit:
        raise ValueError(f"No open window matches {title}.")
    now = monitor_of(hit["hwnd"], rows)
    m = next((x for x in rows if x is not now), now) if which in ("other", "") else pick_monitor(which, rows)
    move_to_monitor(hit["hwnd"], m)
    bring_front(hit["hwnd"])
    return f"Moved to {'the main screen' if m['main'] else 'screen ' + str(m['n'])}: {hit['title'][:80]}"


def press_keys(combo):
    if WIN and re.sub(r"\s", "", combo.lower()) in ("alt+f4", "ctrl+shift+w"):
        from .tabs import browser_of
        f = front_window()
        if f and browser_of(f["title"]):
            raise ValueError("This would close the whole browser with the user's tabs. Press ctrl+w for the tab in front.")
    if MAC:
        combo = mac.combo(combo)
    kb = _keyboard()
    names = {"control": "ctrl", "win": "cmd", "windows": "cmd", "super": "cmd", "escape": "esc", "return": "enter",
             "del": "delete", "pageup": "page_up", "pagedown": "page_down"}
    keys = []
    for part in re.split(r"\s*\+\s*", combo.strip().lower()):
        part = names.get(part, part)
        if len(part) == 1:
            keys.append(part)
        elif hasattr(kb.Key, part):
            keys.append(getattr(kb.Key, part))
        else:
            raise ValueError(f"Unknown key: {part}")
    ctl = kb.Controller()
    for k in keys:
        ctl.press(k)
    for k in reversed(keys):
        ctl.release(k)
    return f"Pressed {combo}."


def click(x, y, button="left", double=False):
    from pynput import mouse
    m = mouse.Controller()
    m.position = (int(x), int(y))
    time.sleep(0.08)
    m.click(getattr(mouse.Button, button), 2 if double else 1)
    return f"Clicked at {x}, {y}."


def clipboard(text=None):
    if WIN:
        if text is None:
            return powershell("Get-Clipboard -Raw")
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        "[Console]::InputEncoding=[Text.Encoding]::UTF8; Set-Clipboard -Value ([Console]::In.ReadToEnd())"],
                       input=text, text=True, encoding="utf-8", timeout=15, **NOWIN)
        return "Copied to the clipboard."
    tool = ["pbpaste"] if sys.platform == "darwin" else ["xclip", "-selection", "clipboard", "-o"]
    if text is None:
        return subprocess.run(tool, capture_output=True, text=True, timeout=5).stdout
    subprocess.run(["pbcopy"] if sys.platform == "darwin" else tool[:-1], input=text, text=True, timeout=5)
    return "Copied to the clipboard."


# ---- sound, power, screen ---------------------------------------------------
def _endpoint():
    import comtypes
    comtypes.CoInitialize()
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    dev = AudioUtilities.GetSpeakers()
    if hasattr(dev, "EndpointVolume"):
        return dev.EndpointVolume
    from ctypes import POINTER, cast
    from comtypes import CLSCTX_ALL
    return cast(dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None), POINTER(IAudioEndpointVolume))


def volume(level=None, change=None, mute=None):
    if MAC:
        return mac.volume(level, change, mute)
    if WIN:
        ep = _endpoint()
        if mute is not None:
            ep.SetMute(1 if mute else 0, None)
        if change is not None:
            level = ep.GetMasterVolumeLevelScalar() * 100 + change
        if level is not None:
            ep.SetMasterVolumeLevelScalar(max(0, min(100, level)) / 100, None)
        return {"level": round(ep.GetMasterVolumeLevelScalar() * 100), "muted": bool(ep.GetMute())}
    if not shutil.which("amixer"):
        raise ValueError("Volume control is not available on this computer.")
    if level is not None or change is not None:
        arg = f"{int(level)}%" if level is not None else f"{abs(int(change))}%{'+' if change > 0 else '-'}"
        subprocess.run(["amixer", "sset", "Master", arg], capture_output=True)
    if mute is not None:
        subprocess.run(["amixer", "sset", "Master", "mute" if mute else "unmute"], capture_output=True)
    m = re.search(r"\[(\d+)%\]", subprocess.run(["amixer", "sget", "Master"], capture_output=True, text=True).stdout)
    return {"level": int(m.group(1)) if m else 0, "muted": False}


def brightness(level=None, change=None):
    if not WIN:
        raise ValueError("Brightness control works on Windows laptops only.")
    out = powershell("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction Stop | select -First 1).CurrentBrightness", 15)
    if not out.isdigit():
        raise ValueError("This screen does not let programs change its brightness.")
    level = max(5, min(100, int(out) + change if level is None else level))
    powershell(f"Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | Invoke-CimMethod -MethodName WmiSetBrightness -Arguments @{{Timeout=1;Brightness={level}}} | Out-Null", 15)
    return level


def show_desktop():
    if MAC:
        return mac.show_desktop()
    if not WIN:
        raise ValueError("This works on Windows only.")
    powershell("(New-Object -ComObject Shell.Application).MinimizeAll()", 15)


def start_uri(uri):
    if MAC and uri.startswith("ms-settings:"):
        mac.page(uri[12:].replace("privacy-", ""))
    if WIN:
        os.startfile(uri)


def media(action):
    key = {"play": "media_play_pause", "pause": "media_play_pause", "next": "media_next", "previous": "media_previous"}[action]
    kb = _keyboard()
    kb.Controller().tap(getattr(kb.Key, key))
    return f"Media: {action}."


def power(action):
    if MAC:
        return mac.power(action)
    if action == "lock":
        if WIN:
            ctypes.windll.user32.LockWorkStation()
        else:
            subprocess.Popen(["loginctl", "lock-session"])
        return "Computer locked."
    if WIN:
        cmd = {"shutdown": ["shutdown", "/s", "/t", "30"], "restart": ["shutdown", "/r", "/t", "30"],
               "cancel": ["shutdown", "/a"],
               "sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"]}[action]
    else:
        cmd = {"shutdown": ["shutdown", "-h", "+1"], "restart": ["shutdown", "-r", "+1"],
               "cancel": ["shutdown", "-c"], "sleep": ["systemctl", "suspend"]}[action]
    r = subprocess.run(cmd, capture_output=True, text=True, **NOWIN)
    if r.returncode:
        raise ValueError(r.stderr.strip() or f"{action} was refused by the system.")
    return {"shutdown": "Shutting down in 30 seconds. Say cancel shutdown to stop it.",
            "restart": "Restarting in 30 seconds. Say cancel shutdown to stop it.",
            "cancel": "Shutdown cancelled.", "sleep": "Going to sleep."}[action]


def work_monitor(rows=None):
    """The screen where the work is: that of the window in front, not counting AETHRON itself."""
    rows = rows or monitors()
    if len(rows) > 1 and (WIN or MAC):
        w = next((w for w in windows() if w["title"] != "AETHRON" and not (is_minimized(w["hwnd"]) if WIN else w["pid"] == os.getpid())), None)
        if w:
            return monitor_of(w["hwnd"], rows) or rows[0]
    return next((m for m in rows if m["main"]), rows[0])


def screenshot(max_width=0, screen=""):
    """screen: empty for the one with the work, "all" for everything, or a number."""
    import mss
    from PIL import Image
    with mss.mss() as s:
        mon = s.monitors[0]
        if screen != "all" and len(s.monitors) > 1:
            m = screen if isinstance(screen, dict) else pick_monitor(screen) if screen else work_monitor()
            mon = {k: m[k] for k in ("left", "top", "width", "height")}
        shot = s.grab(mon)
    img = Image.frombytes("RGB", shot.size, shot.rgb)
    if max_width and img.width > max_width:
        img = img.resize((max_width, round(img.height * max_width / img.width)))
    return img


def save_screenshot():
    folder = WORKSPACE / "Screenshots"
    folder.mkdir(exist_ok=True)
    path = folder / time.strftime("screen-%Y%m%d-%H%M%S.png")
    screenshot(screen="all").save(path)
    return path


def jpeg_url(img, quality=72):
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


# ---- running things ----------------------------------------------------------
def _collect(cmd, cwd, timeout, cancel=None, env=None):
    from .stopper import current
    cancel = cancel or current()
    p = subprocess.Popen(cmd, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         text=True, encoding="utf-8", errors="replace", env=env, **NOWIN)
    chunks = []
    reader = threading.Thread(target=lambda: [chunks.append(line) for line in p.stdout], daemon=True)
    reader.start()
    end, why = time.time() + timeout, ""
    while p.poll() is None:
        if time.time() > end:
            why = f"\n[Stopped after {timeout} seconds]"
        elif cancel is not None and cancel.is_set():
            why = "\n[Stopped]"
        if why:
            try:
                for child in psutil.Process(p.pid).children(recursive=True):
                    child.kill()
                p.kill()
            except psutil.Error:
                pass
            break
        time.sleep(0.05)
    p.wait(5)
    reader.join(2)
    return {"output": ("".join(chunks) + why).strip()[-20000:], "code": p.returncode if not why else -1}


def run_command(command, cwd=None, timeout=120, cancel=None):
    cmd = (["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + command] if WIN else ["/bin/bash", "-c", command])
    return _collect(cmd, cwd or WORKSPACE, timeout, cancel)


def python_exe():
    if not getattr(sys, "frozen", False):
        exe = Path(sys.executable)
        return str(exe.with_name("python.exe")) if exe.name.lower() == "pythonw.exe" else str(exe)
    return shutil.which("python") or shutil.which("py") or ""


def run_python(code, timeout=60, cancel=None):
    exe = python_exe()
    if not exe:
        raise ValueError("Python is not installed on this computer, so code cannot be run here.")
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8", dir=DATA) as f:
        f.write(code)
    try:
        return _collect([exe, "-X", "utf8", "-u", f.name], WORKSPACE, timeout, cancel)
    finally:
        os.unlink(f.name)


# ---- start with Windows -------------------------------------------------------
def launch_command(background=False):
    bundle = Path.home() / "Applications/AETHRON.app"
    if MAC and bundle.exists():
        return ["/usr/bin/open", "-a", str(bundle)] + (["--args", "--background"] if background else [])
    if getattr(sys, "frozen", False):
        cmd = [sys.executable]
    else:
        exe = Path(sys.executable)
        pyw = exe.with_name("pythonw.exe")
        cmd = [str(pyw if pyw.exists() else exe), str(Path(__file__).resolve().parent.parent / "AETHRON.pyw")]
    return cmd + (["--background"] if background else [])


def autostart(on):
    if MAC:
        return mac.autostart(on, launch_command(True))
    if not WIN:
        raise ValueError("Starting with the computer works on Windows and Mac only.")
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                        winreg.KEY_SET_VALUE) as key:
        if on:
            winreg.SetValueEx(key, "AETHRON", 0, winreg.REG_SZ, subprocess.list2cmdline(launch_command(True)))
        else:
            try:
                winreg.DeleteValue(key, "AETHRON")
            except FileNotFoundError:
                pass
