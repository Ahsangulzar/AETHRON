"""AETHRON installer for Windows, macOS and Linux. Double-click this file, or run:  python AETHRON_INSTALL.py   (on a Mac: python3)

It needs nothing except Python (any version from 3.9). It copies AETHRON to your user folder, installs its
components in an environment of its own, puts an icon on the desktop and starts it. Run it again to update."""
import base64
import io
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import zipfile
from pathlib import Path

VERSION = "@@VERSION@@"
WIN, MAC = sys.platform == "win32", sys.platform == "darwin"
HOME = Path(os.environ.get("AETHRON_INSTALL_DIR") or (Path(os.environ["LOCALAPPDATA"]) / "Programs" / "AETHRON" if WIN and "LOCALAPPDATA" in os.environ
            else Path.home() / "Library" / "AETHRON-app" if MAC else Path.home() / ".local" / "share" / "AETHRON-app"))
APP, ENV, TOOLS = HOME / "app", HOME / "env", HOME / "tools"
QUIET = {"creationflags": 0x08000000} if WIN else {}
BIN = ENV / ("Scripts" if WIN else "bin")
PY = BIN / ("python.exe" if WIN else "python")
LOG = HOME / "install.log"
BUNDLE = Path(os.environ.get("AETHRON_BUNDLE_DIR") or Path.home() / "Applications") / "AETHRON.app"


def run(cmd, say, env=None):
    """Runs a step, shows its last line, keeps everything in the log."""
    with open(LOG, "a", encoding="utf-8") as log:
        log.write("\n> " + " ".join(map(str, cmd)) + "\n")
        p = subprocess.Popen([str(c) for c in cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                             errors="replace", env={**os.environ, **(env or {})}, **QUIET)
        last = ""
        for line in p.stdout:
            log.write(line)
            line = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", line).strip()
            if line:
                last = line
                say(None, line[:90])
        if p.wait():
            raise RuntimeError(last or f"step ended with code {p.returncode}")


def base_python():
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():
        exe = exe.with_name("python.exe")
    return exe


def make_env(say):
    if PY.exists():
        try:
            run([PY, "-c", "import sys; assert (3,11) <= sys.version_info[:2] <= (3,13)"], say)
            return
        except RuntimeError:
            pass
    shutil.rmtree(ENV, ignore_errors=True)
    if (3, 11) <= sys.version_info[:2] <= (3, 13):
        try:
            run([base_python(), "-m", "venv", ENV], say)
            return
        except RuntimeError:
            shutil.rmtree(ENV, ignore_errors=True)
    # another Python version: uv brings a matching one, only for AETHRON
    say(None, "Fetching Python 3.12 for AETHRON only")
    run([base_python(), "-m", "pip", "install", "--upgrade", "--target", TOOLS, "uv"], say)
    uv = next(p for p in (TOOLS / "bin" / "uv.exe", TOOLS / "Scripts" / "uv.exe", TOOLS / "bin" / "uv") if p.exists())
    run([uv, "venv", "--seed", "--python", "3.12", ENV], say, {"UV_PYTHON_INSTALL_DIR": str(HOME / "python")})


def components(say):
    cmd = [PY, "-m", "pip", "install", "--disable-pip-version-check", "--prefer-binary", "--retries", "8", "--timeout", "60", "--progress-bar", "off", "-r", APP / "requirements.txt"]
    try:
        run(cmd, say)
    except RuntimeError:                       # a dropped connection: what is already downloaded is kept
        say(None, "Trying once more")
        time.sleep(3)
        run(cmd, say)
    try:                                       # the better wake word; AETHRON also works without it
        run(cmd[:-1] + [APP / "requirements-extra.txt"], say)
    except RuntimeError:
        say(None, "The new wake word could not be installed. The simple one is used.")


def unpack(say):
    if (APP / "AETHRON.pyw").exists() and PY.exists():        # close a running copy first
        subprocess.run([str(PY), str(APP / "AETHRON.pyw"), "--quit"], timeout=20, **QUIET)
        time.sleep(1.5)
    shutil.rmtree(APP, ignore_errors=True)
    APP.mkdir(parents=True, exist_ok=True)
    zipfile.ZipFile(io.BytesIO(base64.b64decode(DATA))).extractall(APP)


def bundle(say):
    """A program for the Applications folder of the Mac. It is made here, so macOS does not ask where it came from."""
    import plistlib
    shutil.rmtree(BUNDLE, ignore_errors=True)
    for d in ("MacOS", "Resources"):
        (BUNDLE / "Contents" / d).mkdir(parents=True)
    why = "AETHRON listens when you call it and talk to it."
    (BUNDLE / "Contents" / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleName": "AETHRON", "CFBundleDisplayName": "AETHRON", "CFBundleIdentifier": "io.github.aethron", "CFBundleExecutable": "AETHRON", "CFBundleIconFile": "AETHRON", "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": VERSION, "CFBundleVersion": VERSION, "LSUIElement": True, "LSMinimumSystemVersion": "12.0", "LSArchitecturePriority": ["arm64", "x86_64"], "LSRequiresNativeExecution": True, "NSHighResolutionCapable": True,
        "NSMicrophoneUsageDescription": why, "NSSpeechRecognitionUsageDescription": why, "NSAppleEventsUsageDescription": "AETHRON opens and closes programs and changes settings when you ask for it.",
        "NSCameraUsageDescription": "Used only when you switch on the camera of the guard."}))
    exe = BUNDLE / "Contents" / "MacOS" / "AETHRON"
    q = lambda p: "'" + str(p).replace("'", "'\\''") + "'"
    if (APP / "aethron" / "mac_launcher").exists():        # a real program: macOS gives no microphone to a script
        shutil.copyfile(APP / "aethron" / "mac_launcher", exe)
        (BUNDLE / "Contents" / "Resources" / "launch").write_text(f"{APP}\n{PY}\n{APP / 'AETHRON.pyw'}\n", "utf-8")
    else:
        exe.write_text(f"#!/bin/bash\ncd {q(APP)}\n{q(PY)} {q(APP / 'AETHRON.pyw')} \"$@\"\n", "utf-8")
    exe.chmod(0o755)
    try:
        icons = HOME / "AETHRON.iconset"
        shutil.rmtree(icons, ignore_errors=True)
        icons.mkdir()
        for n in (16, 32, 128, 256):
            for k in (1, 2):
                subprocess.run(["sips", "-z", str(n * k), str(n * k), str(APP / "aethron" / "ui" / "icon.png"), "--out", str(icons / f"icon_{n}x{n}{'@2x' if k == 2 else ''}.png")], check=True, capture_output=True)
        subprocess.run(["iconutil", "-c", "icns", str(icons), "-o", str(BUNDLE / "Contents" / "Resources" / "AETHRON.icns")], check=True, capture_output=True)
        shutil.rmtree(icons, ignore_errors=True)
    except (OSError, subprocess.SubprocessError):
        say(None, "The icon could not be made. Everything else works.")
    subprocess.run(["codesign", "--force", "-s", "-", str(BUNDLE)], capture_output=True)
    for what in ("Microphone", "Accessibility", "ScreenCapture", "AppleEvents"):       # an answer given to the last version does not count for this one: ask again
        subprocess.run(["tccutil", "reset", what, "io.github.aethron"], capture_output=True)


def shortcuts(say):
    if MAC:
        return bundle(say)
    if not WIN:
        return
    q = lambda p: "'" + str(p).replace("'", "''") + "'"
    ps = "$w=New-Object -ComObject WScript.Shell; foreach($d in 'Desktop','Programs'){ $s=$w.CreateShortcut((Join-Path ([Environment]::GetFolderPath($d)) 'AETHRON.lnk'));" \
         f"$s.TargetPath={q(BIN / 'pythonw.exe')}; $s.Arguments='\"'+{q(APP / 'AETHRON.pyw')}+'\"'; $s.WorkingDirectory={q(APP)}; $s.IconLocation={q(APP / 'aethron' / 'ui' / 'icon.ico')}; $s.Save() }}"
    run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps], say)


def check(say):
    run([PY, "-c", "import aiohttp, numpy, sounddevice, miniaudio, edge_tts, webview, speech_recognition, psutil, PIL"], say)


def launch():
    if MAC and BUNDLE.exists():
        subprocess.Popen(["open", "-a", str(BUNDLE)])
        return
    exe = BIN / ("pythonw.exe" if WIN else "python")
    subprocess.Popen([str(exe), str(APP / "AETHRON.pyw")], cwd=str(APP), close_fds=True, **({"creationflags": 0x00000008} if WIN else {"start_new_session": True}))


STEPS = [("Copying AETHRON", unpack, 6), ("Preparing its own Python", make_env, 14), ("Installing components, 2 to 6 minutes", components, 70), ("Checking everything", check, 6), ("Creating the icon", shortcuts, 4)]


def install(report):
    HOME.mkdir(parents=True, exist_ok=True)
    LOG.write_text(f"AETHRON {VERSION}, Python {sys.version}\n", "utf-8")
    done = 0
    for title, fn, weight in STEPS:
        report(title, "", done)
        fn(lambda t, line, title=title, done=done: report(t or title, line, done))
        done += weight
    report("AETHRON is ready", "Starting", 100)


def window():
    import tkinter as tk
    root = tk.Tk()
    root.title("AETHRON installer")
    root.configure(bg="#030a17")
    w, h = 620, 330
    root.geometry(f"{w}x{h}+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 2}")
    root.resizable(False, False)
    c = tk.Canvas(root, width=w, height=h, bg="#030a17", highlightthickness=0)
    c.pack()
    c.create_text(w / 2, 74, text="A E T H R O N", fill="#e4f3ff", font=("Segoe UI Light", 32))
    title = c.create_text(w / 2, 150, text="Starting", fill="#4fe3ff", font=("Segoe UI", 14))
    detail = c.create_text(w / 2, 234, text="", fill="#7291b0", font=("Segoe UI", 9), width=w - 70)
    c.create_rectangle(60, 184, w - 60, 190, fill="#0c2140", outline="")
    bar = c.create_rectangle(60, 184, 60, 190, fill="#4fe3ff", outline="")
    q, state = queue.Queue(), {"shown": 0.0, "goal": 0.0, "end": None}

    def work():
        try:
            install(lambda t, d, p: q.put(("step", t, d, p)))
            q.put(("ok",))
        except Exception as e:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(traceback.format_exc())
            q.put(("bad", str(e)[:260]))

    def retry(*_):
        for item in state.pop("buttons", []):
            c.delete(item)
        state.update(goal=0, shown=0)
        c.itemconfig(title, fill="#4fe3ff")
        threading.Thread(target=work, daemon=True).start()

    def tick():
        while not q.empty():
            m = q.get()
            if m[0] == "step":
                c.itemconfig(title, text=m[1])
                c.itemconfig(detail, text=m[2])
                state["goal"] = max(state["goal"], m[3])
            elif m[0] == "ok":
                state["goal"] = 100
                launch()
                root.after(2200, root.destroy)
            else:
                net = re.search(r"connect|resolve|network|getaddrinfo|timed out|ssl|proxy", m[1], re.I)
                c.itemconfig(title, text="Installation stopped", fill="#ffb547")
                c.itemconfig(detail, text=("Check the internet connection and try again.\n" if net else "") + m[1] + f"\nDetails: {LOG}")
                b = tk.Button(root, text="Try again", command=retry, bg="#4fe3ff", fg="#001a28", relief="flat", padx=18, pady=4, font=("Segoe UI", 11))
                state["buttons"] = [c.create_window(w / 2, 296, window=b)]
        if state["shown"] < state["goal"]:
            state["shown"] += (state["goal"] - state["shown"]) * .12
        elif state["shown"] < min(96, state["goal"] + 60):          # slow steps keep moving a little
            state["shown"] += .012
        c.coords(bar, 60, 184, 60 + (w - 120) * min(100, state["shown"]) / 100, 190)
        root.after(40, tick)
    threading.Thread(target=work, daemon=True).start()
    tick()
    root.mainloop()


def console():
    seen = [""]

    def report(t, d, p):
        if t != seen[0]:
            seen[0] = t
            print(f"[{p:3.0f}%] {t}", flush=True)
    install(report)
    if "--no-start" not in sys.argv:
        launch()


DATA = """@@DATA@@"""

if __name__ == "__main__":
    if sys.version_info < (3, 9):
        sys.exit("Python 3.9 or newer is needed.")
    try:
        if "--console" in sys.argv:
            raise ImportError
        import tkinter
        tkinter.Tk().destroy()
    except Exception:
        console()
    else:
        window()
