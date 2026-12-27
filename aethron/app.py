"""Desktop shell: window, tray icon, shortcut, single copy."""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from .bus import publish
from .config import DATA, log, settings

ICON = Path(__file__).resolve().parent / "ui" / "icon.png"
RUNTIME = DATA / "runtime.json"


def already_running(what="show"):
    """A second start only brings the first window forward."""
    try:
        r = json.loads(RUNTIME.read_text("utf-8"))
        req = urllib.request.Request(f"http://127.0.0.1:{r['port']}/api/app_window", data=json.dumps({"what": what}).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Cookie": "aethron=" + r["token"]})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(req, timeout=3).status == 200
    except Exception:
        return False


def has_webview2():
    """Without Microsoft's WebView2 the built-in window would fall back to Internet Explorer, which cannot show the interface."""
    if sys.platform != "win32":
        return True
    import winreg
    key = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for root, path in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\"), (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\"),
                       (winreg.HKEY_CURRENT_USER, "Software\\")):
        try:
            with winreg.OpenKey(root, path + key) as k:
                if winreg.QueryValueEx(k, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            pass
    return False


def tray(show, quit_):
    if sys.platform == "darwin":            # the menu bar and the window both want the main thread of macOS: the Dock icon does this job
        return None
    try:
        import pystray
        from PIL import Image
        from .voice import voice
        icon = pystray.Icon("AETHRON", Image.open(ICON), "AETHRON", pystray.Menu(
            pystray.MenuItem("Open AETHRON", lambda: show(), default=True),
            pystray.MenuItem("Talk now", lambda: (show(False), voice.listen())),
            pystray.MenuItem("Quit", lambda: quit_())))
        threading.Thread(target=icon.run, daemon=True).start()
        return icon
    except Exception as e:
        log(f"Tray icon not available: {type(e).__name__}", level="warn")
        return None


class Hotkey:
    def __init__(self, fn, stop=lambda: None):
        self.fn, self.stop, self.listener = fn, stop, None

    def set(self):
        if self.listener:
            self.listener.stop()
            self.listener = None
        if not settings["hotkey"]:
            return
        try:
            if sys.platform == "darwin":
                from PyObjCTools import AppHelper
                from . import mac
                AppHelper.callAfter(mac.hotkeys, {"a": self.fn, "x": self.stop})
                return
            from pynput import keyboard
            self.listener = keyboard.GlobalHotKeys({settings["hotkey"]: self.fn, "<ctrl>+<alt>+x": lambda: threading.Thread(target=self.stop, daemon=True).start()})
            self.listener.start()
        except Exception as e:
            log(f"The keyboard shortcut is not available: {str(e)[:120]}", level="warn")


def browser_window(url):
    """Used when the built-in window cannot start: Edge or Chrome in app mode."""
    import shutil
    places = [shutil.which(n) for n in ("msedge", "chrome", "google-chrome", "chromium")]
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            places += [str(Path(base) / "Microsoft/Edge/Application/msedge.exe"), str(Path(base) / "Google/Chrome/Application/chrome.exe")]
    for name in ("Google Chrome", "Microsoft Edge", "Brave Browser"):
        places.append(f"/Applications/{name}.app/Contents/MacOS/{name}")
    exe = next((p for p in places if p and Path(p).exists()), None)
    if not exe:
        import webbrowser
        webbrowser.open(url)
        return None
    return subprocess.Popen([exe, f"--app={url}", f"--user-data-dir={DATA / 'window'}", "--start-fullscreen" if settings["fullscreen"] else "--start-maximized", "--no-first-run"])


def main():
    background = "--background" in sys.argv
    if "--reset-pin" in sys.argv:     # for the owner of this Windows account who forgot it
        from .config import vault
        vault.set("pin", "")
        print("The PIN is removed.")
        return
    if "--quit" in sys.argv:           # used by the installer before an update
        already_running("quit")
        return
    if already_running():
        return
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AETHRON.Desktop")
        except (OSError, AttributeError):
            pass
    if sys.platform == "darwin":          # name and picture in the Dock, instead of those of Python
        try:
            from . import mac
            mac.awake()
            from AppKit import NSApplication, NSImage
            from Foundation import NSBundle
            NSBundle.mainBundle().infoDictionary()["CFBundleName"] = "AETHRON"
            NSApplication.sharedApplication().setApplicationIconImage_(NSImage.alloc().initWithContentsOfFile_(str(ICON)))
        except Exception as e:
            log(f"The Dock icon stays as it is: {type(e).__name__}", level="warn")
    from . import api
    from .boot import boot, monitor
    from .call import call
    from .phone import phone
    from .scheduler import scheduler
    from .server import Server
    from .voice import voice

    server = Server()
    server.start()
    RUNTIME.write_text(json.dumps({"port": server.port, "token": server.token}), "utf-8")
    try:
        os.chmod(RUNTIME, 0o600)
    except OSError:
        pass
    voice.call, call.voice = call, voice
    from . import system
    from .hands import hands
    system.opened = hands.watch_open
    threading.Thread(target=voice.start, daemon=True).start()
    phone.remote.loop = server.loop
    if settings["phone_page"]:
        threading.Thread(target=phone.remote.switch, args=(True,), daemon=True).start()
    phone.start()
    from .connector import connector
    connector.loop = server.loop
    if settings["connector"]:
        threading.Thread(target=connector.resume, daemon=True).start()
    from . import privacy
    privacy.lock()                       # with a PIN, AETHRON starts locked
    scheduler.start()
    from .watch import watch
    watch.start()
    threading.Thread(target=monitor, daemon=True).start()
    if background:
        threading.Thread(target=boot.run, daemon=True).start()

    state = {"quit": False, "win": None, "closed": background}

    def film():
        """The window comes back after it was closed, or opens for the first time after a quiet start with Windows."""
        if state["closed"]:
            state["closed"] = False
            if settings["intro_every_open"]:
                boot.play = True
                publish("ui", action="intro")

    def quit_():
        state["quit"] = True
        connector.close()
        RUNTIME.unlink(missing_ok=True)
        if state["win"]:
            try:
                state["win"].destroy()
            except Exception:
                pass
        time.sleep(0.4)
        os._exit(0)

    if "--no-window" in sys.argv:      # for tests
        print(server.url, flush=True)
        api.window.update(show=lambda: None, quit=quit_)
        threading.Event().wait()

    try:
        if not has_webview2():
            raise RuntimeError("Microsoft WebView2 is not installed, so Edge or Chrome is used")
        import webview
        place = {}
        if settings["screen"]:                     # AETHRON on the second monitor, the work on the first
            try:
                m = system.pick_monitor(settings["screen"])
                place = {"screen": next(x for x in webview.screens if (x.x, x.y) == (m["left"], m["top"]))}
            except (ValueError, StopIteration, AttributeError):
                pass
        win = webview.create_window("AETHRON", server.url, width=1440, height=900, min_size=(1024, 680), maximized=not background,
                                    fullscreen=settings["fullscreen"],
                                    hidden=background, background_color="#01040a", text_select=True, **place)
        state["win"] = win
    except Exception as e:
        log(f"Built-in window not available: {e}", level="warn")
        webview = None

    if webview:
        def show(play=True):
            hands.aside = False
            win.show()
            if play:
                film()
            state["closed"] = False
            if sys.platform != "win32":
                win.restore()
            else:
                from . import system
                try:
                    system.window_action("AETHRON", "focus")
                except Exception:
                    pass

        def closing():
            if state["quit"] or not settings["minimize_to_tray"] or not icon:
                RUNTIME.unlink(missing_ok=True)
                threading.Timer(1.0, lambda: os._exit(0)).start()
                return True
            state["closed"] = True
            win.hide()
            return False
    else:
        def show(play=True):
            proc = state.get("proc")
            if not proc or proc.poll() is not None:
                state["closed"] = state["closed"] or bool(proc)
                if play:
                    film()
                state["closed"] = False
                state["proc"] = browser_window(server.url)
    icon = tray(show, quit_)

    def call_up():
        if settings["show_on_wake"]:
            show(play=False)      # called by voice: straight to work
    voice.on_wake = lambda: threading.Thread(target=call_up, daemon=True).start()
    hot = Hotkey(lambda: (call_up(), voice.listen()), api.stop)
    hot.set()
    api.window.update(show=show, quit=quit_, hotkey=hot.set)
    if webview:
        api.window.update(hide=win.hide, fullscreen=win.toggle_fullscreen, minimize=win.minimize)
        win.events.closing += closing
        try:
            webview.start(private_mode=False, storage_path=str(DATA / "window"), icon=str(ICON.with_suffix(".ico")))
        except TypeError:
            webview.start()
        except Exception as e:
            log(f"Built-in window failed: {e}. Using the browser window.", level="error")
            state["win"] = None
            state["proc"] = browser_window(server.url)
            api.window.update(show=lambda: browser_window(server.url))
            threading.Event().wait()
        os._exit(0)
    if not background:
        show()
    threading.Event().wait()
