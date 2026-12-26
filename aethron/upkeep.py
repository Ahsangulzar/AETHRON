"""Looking after this computer: clearing leftovers, a check of the own network, and room for heavy work."""
import os
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import psutil

from . import system
from .stopper import check

FRESH = 24 * 3600          # files touched within a day may still be in use


def _places():
    """Only folders that programs fill again by themselves. Never documents, downloads, passwords, history or cookies."""
    local, win = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache"), Path(os.environ.get("SystemRoot", "C:/Windows"))
    out = [("Temporary files", Path(tempfile.gettempdir()))]
    if system.WIN:
        out += [("Windows leftovers", win / "Temp"), ("Crash reports", local / "CrashDumps"), ("Shader cache", local / "D3DSCache"), ("Internet cache of Windows", local / "Microsoft/Windows/INetCache")]
        for name, base in (("Chrome cache", "Google/Chrome/User Data"), ("Edge cache", "Microsoft/Edge/User Data"), ("Brave cache", "BraveSoftware/Brave-Browser/User Data")):
            for prof in (local / base).glob("*/Cache"):
                out.append((name, prof))
            for prof in (local / base).glob("*/Code Cache"):
                out.append((name, prof))
    if system.MAC:
        lib = Path.home() / "Library"
        out += [("Chrome cache", lib / "Caches/Google/Chrome"), ("Edge cache", lib / "Caches/Microsoft Edge"), ("Brave cache", lib / "Caches/BraveSoftware"), ("Crash reports", lib / "Logs/DiagnosticReports")]
    return [(n, p) for n, p in out if p.is_dir() and not p.is_symlink()]


def _link(p):
    """A link or junction leads out of the folder, so it is never followed."""
    try:
        return os.path.islink(p) or bool(getattr(os.lstat(p), "st_file_attributes", 0) & 0x400)
    except OSError:
        return True


def _old_files(folder):
    limit = time.time() - FRESH
    for root, dirs, files in os.walk(folder, followlinks=False):
        check()
        dirs[:] = [d for d in dirs if not d.lower().startswith("aethron") and not _link(os.path.join(root, d))]
        for f in files:
            p = os.path.join(root, f)
            try:
                st = os.lstat(p)
                if max(st.st_mtime, st.st_ctime if system.WIN else 0) < limit and not os.path.islink(p):
                    yield p, st.st_size
            except OSError:
                pass


def _bin():
    """(bytes, files) in the Recycle Bin."""
    if not system.WIN:
        return 0, 0
    import ctypes

    class Info(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("size", ctypes.c_longlong), ("n", ctypes.c_longlong)]
    i = Info()
    i.cb = ctypes.sizeof(i)
    return (i.size, i.n) if ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(i)) == 0 else (0, 0)


def human(b):
    for u in ("B", "KB", "MB"):
        if b < 1024:
            return f"{b:.0f} {u}"
        b /= 1024
    return f"{b:.1f} GB"


def scan():
    rows = {}
    for name, folder in _places():
        r = rows.setdefault(name, {"name": name, "size": 0, "files": 0})
        for _, size in _old_files(folder):
            r["size"] += size
            r["files"] += 1
    size, n = _bin()
    out = sorted((r for r in rows.values() if r["files"]), key=lambda r: -r["size"])
    if n:
        out.append({"name": "Recycle Bin", "size": size, "files": n})
    big = []
    down = system.known_folder("downloads")
    if down.is_dir():
        for p in down.iterdir():
            try:
                if p.is_file() and p.stat().st_size > 200e6:
                    big.append({"name": p.name, "size": p.stat().st_size, "days": int((time.time() - p.stat().st_mtime) / 86400)})
            except OSError:
                pass
    return {"rows": out, "total": sum(r["size"] for r in out), "big": sorted(big, key=lambda b: -b["size"])[:8]}


def clean(names):
    """Removes only what was chosen. Files that a program still holds are left alone."""
    names, freed, kept = set(names or []), 0, 0
    for name, folder in _places():
        if name not in names:
            continue
        for p, size in list(_old_files(folder)):
            try:
                os.unlink(p)
                freed += size
            except OSError:
                kept += 1
        for root, dirs, files in os.walk(folder, topdown=False, followlinks=False):
            if root != str(folder) and not dirs and not files:
                try:
                    if time.time() - os.path.getmtime(root) > FRESH:
                        os.rmdir(root)
                except OSError:
                    pass
    if "Recycle Bin" in names and system.WIN:
        import ctypes
        size, n = _bin()
        if n and ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 7) == 0:
            freed += size
    if not names:
        raise ValueError("Choose what to clear.")
    return f"{human(freed)} cleared." + (f" {kept} files are in use and were left alone." if kept else "")


# ---- the own network ----------------------------------------------------------
RISKY_PORTS = {21: "file transfer without encryption (FTP)", 23: "remote control without encryption (Telnet)", 445: "Windows file sharing", 3389: "Remote Desktop", 5900: "screen sharing (VNC)", 5555: "Android debugging",
               3306: "MySQL database", 5432: "PostgreSQL database", 27017: "MongoDB database", 6379: "Redis database", 9200: "Elasticsearch", 1433: "SQL Server database"}


def ports():
    """Programs of this computer that others in the network could reach."""
    out = {}
    for c in psutil.net_connections("inet"):
        if c.status != psutil.CONN_LISTEN or not c.laddr or c.laddr.ip in ("127.0.0.1", "::1"):
            continue
        try:
            name = psutil.Process(c.pid).name() if c.pid else "Windows"
        except psutil.Error:
            name = "Windows"
        out[(name, c.laddr.port)] = {"port": c.laddr.port, "program": name, "risk": RISKY_PORTS.get(c.laddr.port, "")}
    return sorted(out.values(), key=lambda r: (not r["risk"], r["port"]))


def _ping(host="1.1.1.1", port=443):
    t = time.time()
    try:
        with socket.create_connection((host, port), 4):
            return round((time.time() - t) * 1000)
    except OSError:
        return None


def speed():
    """Download speed over a few megabytes."""
    import requests
    got, t = 0, time.time()
    try:
        with requests.get("https://speed.cloudflare.com/__down?bytes=12000000", stream=True, timeout=12) as r:
            r.raise_for_status()
            for c in r.iter_content(65536):
                got += len(c)
                if time.time() - t > 7:
                    break
    except requests.RequestException:
        return None
    return round(got * 8 / max(0.05, time.time() - t) / 1e6, 1) if got > 200000 else None


def certificate(host):
    """Is the padlock of a site in order, and how long still?"""
    host = re.sub(r"^\w+://|/.*$|:\d+$", "", str(host).strip())
    if not re.fullmatch(r"[\w.-]+\.[a-z]{2,}", host, re.I):
        raise ValueError("Give the address of a site, such as example.com.")
    from .web import _public
    _public("https://" + host)
    try:
        with socket.create_connection((host, 443), 10) as s, ssl.create_default_context().wrap_socket(s, server_hostname=host) as t:
            c, v = t.getpeercert(), t.version()
    except ssl.SSLError as e:
        return f"{host}: the certificate is not valid ({getattr(e, 'verify_message', '') or e.reason}). Do not enter passwords there."
    end = datetime.fromtimestamp(ssl.cert_time_to_seconds(c["notAfter"]), timezone.utc)
    return f"{host}: valid until {end:%d %B %Y} ({(end - datetime.now(timezone.utc)).days} days), {v}, issued by {dict(x[0] for x in c['issuer']).get('organizationName', 'unknown')}."


def network(with_speed=True):
    """A check of the own computer only: what is open, how the Wi-Fi is protected, firewall, delay and speed."""
    notes, score = [], 100
    try:
        open_ports = ports()
    except psutil.AccessDenied:
        open_ports = []
    for p in open_ports:
        if p["risk"]:
            score -= 6 if p["port"] == 445 else 12
            notes.append({"bad": True, "text": f"{p['program']} can be reached from the network: {p['risk']}, port {p['port']}. Close it if you do not need it."})
    if system.WIN:
        fw = system.powershell("(Get-NetFirewallProfile | Where-Object {-not $_.Enabled} | ForEach-Object Name) -join ', '", 25)
        if fw:
            score -= 25
            notes.append({"bad": True, "text": f"The Windows firewall is off for: {fw[:80]}. Turn it on in Windows Security."})
        else:
            notes.append({"bad": False, "text": "The Windows firewall is on."})
        r = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True, errors="replace", **system.NOWIN)
        auth = re.search(r"^\s*Authentication\s*:\s*(.+)$", r.stdout, re.M)
        if auth:
            weak = re.search(r"open|wep", auth[1], re.I)
            score -= 25 if weak else 0
            notes.append({"bad": bool(weak), "text": f"Wi-Fi protection: {auth[1].strip()}." + (" Others can read along. Avoid passwords and banking here." if weak else "")})
    if system.MAC:
        fw = system.mac.firewall()
        if fw is not None:
            score -= 0 if fw else 15
            notes.append({"bad": not fw, "text": "The firewall of the Mac is on." if fw else "The firewall of the Mac is off. Turn it on in System Settings, Network, Firewall."})
    delay = _ping()
    if delay is None:
        notes.append({"bad": True, "text": "The internet does not answer."})
        score -= 10
    rate = speed() if with_speed and delay is not None else None
    if not any(n["bad"] for n in notes):
        notes.append({"bad": False, "text": "Nothing risky is open to the network."})
    return {"score": max(0, score), "notes": notes, "ports": open_ports[:40], "delay": delay, "speed": rate, "at": time.time()}


# ---- room for heavy work ---------------------------------------------------------
def boost():
    """The fastest power plan and a list of what takes the most. Nothing is closed without the user."""
    from .modes import power_plan
    out = []
    try:
        out.append(power_plan("performance"))
    except Exception as e:
        out.append(str(e))
    me = Path(sys.executable).name.lower()
    try:
        rows = system.processes(12)
    except (OSError, psutil.Error):
        return out[0] + " The list of programs could not be read."
    heavy = [p for p in rows if p["name"].lower() not in system.PROTECTED and p["name"].lower() != me and (p["mem"] > 6e8 or p["cpu"] > 12)][:4]
    out.append("These take the most: " + ", ".join(f"{p['name']} ({human(p['mem'])})" for p in heavy) + ". Say close and the name to end one." if heavy else "No program takes unusually much.")
    return " ".join(out)
