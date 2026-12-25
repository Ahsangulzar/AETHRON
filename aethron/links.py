"""Links to other devices and to Git: smart home (Home Assistant), an Android phone by cable, projects under version control."""
import difflib
import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import requests

from . import system
from .config import DATA, WORKSPACE, settings, vault

# ---- smart home -------------------------------------------------------------------
KINDS = {"light": "Light", "switch": "Switch", "fan": "Fan", "climate": "Climate", "cover": "Blind or door", "media_player": "Player", "scene": "Scene", "script": "Script", "vacuum": "Vacuum", "lock": "Lock", "sensor": "Sensor", "binary_sensor": "Sensor", "input_boolean": "Switch", "humidifier": "Humidifier"}


def _ha(method, path, **kw):
    if not settings["ha_url"] or not vault.get("homeassistant"):
        raise ValueError("Connect Home Assistant first: Toolbox, Smart home.")
    try:
        r = requests.request(method, settings["ha_url"] + "/api" + path, headers={"Authorization": "Bearer " + vault.get("homeassistant")}, timeout=12, **kw)
    except requests.RequestException:
        raise ValueError("Home Assistant does not answer. Is it running, and is this computer in the same network?") from None
    if r.status_code == 401:
        raise ValueError("Home Assistant refused the token.")
    r.raise_for_status()
    return r.json()


def home_connect(url, token):
    url, token = str(url).strip().rstrip("/"), str(token).strip()
    if not url and not token:
        vault.set("homeassistant", "")
        settings.update({"ha_url": ""})
        return []
    if not re.fullmatch(r"https?://[\w.\-\[\]:]+", url):
        raise ValueError("Give the address as in the browser, such as http://homeassistant.local:8123")
    old = settings["ha_url"], vault.get("homeassistant")
    settings.update({"ha_url": url})
    if token:
        vault.set("homeassistant", token)
    try:
        return home_devices()
    except Exception:
        settings.update({"ha_url": old[0]})
        vault.set("homeassistant", old[1])
        raise


def home_devices():
    out = []
    for s in _ha("GET", "/states"):
        kind = s["entity_id"].split(".")[0]
        if kind in KINDS:
            out.append({"id": s["entity_id"], "kind": kind, "name": s.get("attributes", {}).get("friendly_name") or s["entity_id"], "state": s["state"], "unit": s.get("attributes", {}).get("unit_of_measurement", "")})
    return sorted(out, key=lambda d: (list(KINDS).index(d["kind"]), d["name"]))


def home_find(name):
    can = [d for d in home_devices() if d["kind"] not in ("sensor", "binary_sensor")]
    want = str(name).lower().strip()
    hit = next((d for d in can if want in (d["id"], d["name"].lower())), None) or next((d for d in can if want and want in d["name"].lower()), None)
    if not hit:
        close = difflib.get_close_matches(want, [d["name"].lower() for d in can], 3, 0.5)
        raise ValueError(f"No device is called {name}." + (f" Similar: {', '.join(close)}." if close else ""))
    return hit


def home_set(name, action, value=None):
    """Switches one device, found by its name."""
    hit = home_find(name)
    kind, data = hit["kind"], {"entity_id": hit["id"]}
    service = {"on": "turn_on", "off": "turn_off", "toggle": "toggle"}.get(action)
    if kind == "cover":
        service = {"on": "open_cover", "off": "close_cover", "toggle": "toggle"}.get(action, service)
    if kind == "lock":
        service = {"on": "lock", "off": "unlock"}.get(action)
    if action == "level":
        v = float(value)
        if kind == "climate":
            service, data["temperature"] = "set_temperature", v
        elif kind == "light":
            service, data["brightness_pct"] = "turn_on", max(1, min(100, int(v)))
        elif kind == "fan":
            service, data["percentage"] = "set_percentage", max(0, min(100, int(v)))
        elif kind == "cover":
            service, data["position"] = "set_cover_position", max(0, min(100, int(v)))
        elif kind == "media_player":
            service, data["volume_level"] = "volume_set", max(0, min(1, v / 100))
    if not service:
        raise ValueError(f"{hit['name']} cannot do that.")
    _ha("POST", f"/services/{kind}/{service}", json=data)
    return f"{hit['name']}: {service.replace('_', ' ')}" + (f" {value}" if action == "level" else "") + "."


# ---- Android by cable ------------------------------------------------------------------
def adb_exe():
    for p in (shutil.which("adb"), DATA / "platform-tools/adb.exe", Path(os.environ.get("LOCALAPPDATA", "")) / "Android/Sdk/platform-tools/adb.exe", *Path(os.environ.get("LOCALAPPDATA", "") or "/nowhere").glob("Microsoft/WinGet/Packages/Google.PlatformTools*/platform-tools/adb.exe")):
        if p and Path(p).is_file():
            return str(p)
    raise ValueError("Android's free tool adb is missing. Say: install Google PlatformTools. On the phone, switch on USB debugging in the developer options.")


def _adb(*args, timeout=40, binary=False):
    r = subprocess.run([adb_exe(), *args], capture_output=True, timeout=timeout, **system.NOWIN)
    out = r.stdout if binary else r.stdout.decode("utf-8", "replace").strip()
    if r.returncode:
        err = (r.stderr.decode("utf-8", "replace") + (out if not binary else "")).strip()
        raise ValueError("No phone is connected. Plug in the cable and switch on USB debugging." if "no devices" in err else "Allow USB debugging on the phone's screen, then try again." if "unauthorized" in err else err[:200] or "adb failed")
    return out


def android(action, value="", to=""):
    if action == "info":
        prop = lambda k: _adb("shell", "getprop", k)          # noqa: E731
        bat = re.search(r"level: (\d+)", _adb("shell", "dumpsys", "battery"))
        disk = _adb("shell", "df", "-h", "/data").splitlines()[-1].split()
        return f"{prop('ro.product.manufacturer').title()} {prop('ro.product.model')}, Android {prop('ro.build.version.release')}, battery {bat[1] if bat else '?'}%, storage {disk[2]} of {disk[1]} used."
    if action == "screenshot":
        p = WORKSPACE / "Phone" / f"{datetime.now():%Y-%m-%d %H.%M.%S}.png"
        p.parent.mkdir(exist_ok=True)
        p.write_bytes(_adb("exec-out", "screencap", "-p", binary=True))
        return f"Saved {p.relative_to(WORKSPACE).as_posix()}"
    if action == "open":
        if re.match(r"https?://[^\s'\"]+\Z", value):
            _adb("shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", "'" + value + "'")
            return f"Opened {value} on the phone."
        apps = [x.split(":")[-1] for x in _adb("shell", "pm", "list", "packages").splitlines()]
        want = re.sub(r"[^a-z0-9.]", "", value.lower())
        hit = next((a for a in apps if want and (a == want or a.split(".")[-1] == want)), None) or next((a for a in apps if want and want in a), None)
        if not hit:
            raise ValueError(f"No app on the phone matches {value}.")
        _adb("shell", "monkey", "-p", hit, "-c", "android.intent.category.LAUNCHER", "1")
        return f"Opened {hit} on the phone."
    if action == "list":
        folder = "/sdcard/" + re.sub(r"[^\w /.-]|\.\.", "", value or "").strip("/ ")
        return _adb("shell", "ls", "-1p", "'" + folder + "'")[:6000]
    if action == "get":
        from .tools import _path
        target = _path(to or "Phone")
        target.mkdir(parents=True, exist_ok=True)
        _adb("pull", "/sdcard/" + value.replace("..", "").lstrip("/").removeprefix("sdcard/"), str(target), timeout=600)
        return f"Copied to {target}."
    if action == "send":
        from .tools import _path
        p = _path(value)
        _adb("push", str(p), "/sdcard/Download/", timeout=600)
        return f"{p.name} is in the Download folder of the phone."
    if action == "install":
        from .tools import _path
        p = _path(value)
        if p.suffix.lower() != ".apk":
            raise ValueError("Only .apk files can be installed.")
        _adb("install", "-r", str(p), timeout=300)
        return f"Installed {p.name}."
    if action == "mirror":
        exe = shutil.which("scrcpy")
        if not exe:
            raise ValueError("The free program scrcpy shows the phone on this screen. Say: install scrcpy.")
        _adb("get-state")
        subprocess.Popen([exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **system.NOWIN)
        return "The phone's screen opens on this computer."
    raise ValueError("Actions: info, screenshot, open, list, get, send, install, mirror.")


# ---- Git -----------------------------------------------------------------------------------
SECRET = re.compile(r"(^|/)(\.env(\..+)?|id_rsa|id_ed25519|.*\.pem|.*\.p12|.*\.pfx|credentials\.json|keys\.json)$", re.I)


def _git(folder, *args, timeout=60, ok=(0,)):
    exe = shutil.which("git")
    if not exe:
        raise ValueError("Git is not installed. Say: install Git.")
    r = subprocess.run([exe, "-C", str(folder), *args], capture_output=True, timeout=timeout, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, **system.NOWIN)
    if r.returncode not in ok:
        raise ValueError((r.stderr or r.stdout).decode("utf-8", "replace").strip()[:300] or "Git refused this.")
    return r.stdout.decode("utf-8", "replace").rstrip()


def git(action, folder, text=""):
    if not Path(folder).is_dir():
        raise ValueError(f"{folder} is not a folder.")
    if action == "start":
        return _git(folder, "init", "-b", "main") or "Ready."
    _git(folder, "rev-parse", "--is-inside-work-tree")
    if action == "status":
        return _git(folder, "status", "--short", "--branch")[:5000] + "\n\nLast changes:\n" + (_git(folder, "log", "-8", "--pretty=%h %ad %s", "--date=short", ok=(0, 128)) or "none yet")
    if action == "changes":
        return _git(folder, "diff", "HEAD", "--", *([text] if text else []), ok=(0, 128))[:12000] or "No changes."
    if action == "branch":
        if not text:
            return _git(folder, "branch", "--all")
        if not re.fullmatch(r"[\w][\w./-]{0,80}", text):
            raise ValueError("This is not a name for a branch.")
        known = _git(folder, "branch", "--format=%(refname:short)").split()
        _git(folder, "switch", *([] if text in known else ["-c"]), text)
        return f"Now on branch {text}."
    if action == "commit":
        _git(folder, "add", "-A")
        files = [f for f in _git(folder, "-c", "core.quotepath=off", "diff", "--cached", "--name-only").splitlines() if f]
        if not files:
            return "There is nothing new to save."
        bad = [f for f in files if SECRET.search(f)]
        if bad:
            _git(folder, "reset", "-q", ok=(0, 1, 128))
            raise ValueError(f"These files may hold passwords or keys and must not be saved in Git: {', '.join(bad[:5])}. Add them to .gitignore first.")
        if not text:
            from .llm import llm
            try:
                text = llm.complete(_git(folder, "diff", "--cached", "--stat")[:2000] + "\n\n" + _git(folder, "diff", "--cached")[:7000], "Write one line that says what these changes do, at most 70 characters, starting with a verb such as Add or Fix. Only the line.", max_tokens=60).strip().splitlines()[0][:100]
            except Exception:
                text = f"Update {len(files)} file{'s' if len(files) > 1 else ''}"
        _git(folder, "commit", "-m", text)
        return f"Saved: {text} ({len(files)} file{'s' if len(files) > 1 else ''})."
    if action in ("push", "pull"):
        return _git(folder, action, *([] if action == "push" else ["--ff-only"]), timeout=180) or ("Uploaded." if action == "push" else "Up to date.")
    raise ValueError("Actions: status, changes, branch, commit, push, pull, start.")
