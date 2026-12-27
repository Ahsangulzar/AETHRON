"""A temporary public address for claude.ai and chatgpt.com, made with Cloudflare's own free program (cloudflared).

It is fetched once, only after the user pressed the button, in a fixed version whose checksum is checked before it ever runs."""
import hashlib
import io
import os
import platform
import re
import subprocess
import sys
import tarfile
import threading
import time

import requests

from .config import DATA, log

VERSION = "2026.12.2"
FILES = {("win32", "amd64"): ("cloudflared-windows-amd64.exe", "6957105acaf646bd45a85f651057bde93738a7124dc41d6324f8abfe530a7264", 56),
         ("darwin", "arm64"): ("cloudflared-darwin-arm64.tgz", "9a01239dc2fbdb1af4b7ea7230db612069ae2e6a2ca4466ee70e18b04b7156e3", 20),
         ("darwin", "amd64"): ("cloudflared-darwin-amd64.tgz", "f64432dc7b116f78f70853900cc2bb2fd8bc2d9b38acd704b23dcdce2cacfa97", 22),
         ("linux", "amd64"): ("cloudflared-linux-amd64", "758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2", 41)}
HOME = DATA / "tunnel"
EXE = HOME / (f"cloudflared-{VERSION}" + (".exe" if sys.platform == "win32" else ""))
ADDRESS = re.compile(r"https://[a-z0-9]+(?:-[a-z0-9]+)+\.trycloudflare\.com")


def wanted():
    arch = {"x86_64": "amd64", "amd64": "amd64", "arm64": "arm64", "aarch64": "arm64"}.get(platform.machine().lower(), "")
    if sys.platform == "win32":
        arch = "amd64"                          # Windows on ARM runs it too
    return FILES.get((sys.platform, arch))


def fetch(progress=lambda pct: None):
    if EXE.exists():
        return EXE
    w = wanted()
    if not w:
        raise ValueError("There is no tunnel program for this computer. Use an address of your own.")
    name, want, _ = w
    data, total = io.BytesIO(), 0
    with requests.get(f"https://github.com/cloudflare/cloudflared/releases/download/{VERSION}/{name}", stream=True, timeout=30) as r:
        r.raise_for_status()
        size = int(r.headers.get("Content-Length") or 0) or 1
        for part in r.iter_content(1 << 18):
            data.write(part)
            total += len(part)
            if total > 150_000_000:
                raise ValueError("The download is larger than it should be.")
            progress(min(99, int(total * 100 / size)))
    raw = data.getvalue()
    if hashlib.sha256(raw).hexdigest() != want:
        raise ValueError("The downloaded program is not the one expected, so it was thrown away.")
    if name.endswith(".tgz"):
        with tarfile.open(fileobj=io.BytesIO(raw)) as t:
            raw = t.extractfile("cloudflared").read()
    HOME.mkdir(parents=True, exist_ok=True)
    for old in HOME.glob("cloudflared-*"):
        try:
            old.unlink()
        except OSError:
            pass
    tmp = EXE.with_suffix(".part")
    tmp.write_bytes(raw)
    os.chmod(tmp, 0o755)
    tmp.replace(EXE)
    return EXE


class Tunnel:
    def __init__(self, changed):
        self.changed, self.proc = changed, None
        self.url, self.state, self.error, self.pct, self.turn = "", "off", "", 0, 0
        self.lock = threading.Lock()

    def status(self):
        w = wanted()
        return {"state": self.state, "error": self.error, "pct": self.pct, "ready": EXE.exists(), "size": w[2] if w else 0}

    def _set(self, turn, **k):
        if turn == self.turn:
            self.__dict__.update(k)
            self.changed()

    def start(self, port):
        with self.lock:
            if self.proc and self.proc.poll() is None or self.state in ("getting", "starting"):
                return
            self.turn += 1
            self.url, self.error, self.state, self.pct = "", "", "starting" if EXE.exists() else "getting", 0
            threading.Thread(target=self._run, args=(port, self.turn), daemon=True, name="tunnel").start()

    def stop(self):
        with self.lock:
            self.turn += 1
            p, self.proc = self.proc, None
            self.url, self.state, self.error = "", "off", ""
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(4)
            except subprocess.TimeoutExpired:
                p.kill()

    @staticmethod
    def _leftover():
        """After a crash the program of the last time could still be running."""
        import psutil
        try:
            p = psutil.Process(int((HOME / "pid").read_text()))
            if p.name().startswith("cloudflared"):
                p.kill()
        except (OSError, ValueError, psutil.Error):
            pass

    def _run(self, port, turn):
        try:
            last = [0]

            def progress(pct):
                if turn != self.turn:
                    raise InterruptedError
                if pct >= last[0] + 5:
                    last[0] = pct
                    self._set(turn, pct=pct)
            exe = fetch(progress)
            self._leftover()
            self._set(turn, state="starting")
            (HOME / "none.yml").write_text("", "utf-8")            # a tunnel of the user's own stays out of this
            env = {k: v for k, v in os.environ.items() if not k.startswith("TUNNEL_")}
            with self.lock:
                if turn != self.turn:
                    return
                p = self.proc = subprocess.Popen([str(exe), "tunnel", "--no-autoupdate", "--config", str(HOME / "none.yml"), "--url", f"http://127.0.0.1:{port}"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                                 stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", env=env, **({"creationflags": 0x08000000} if sys.platform == "win32" else {}))
            (HOME / "pid").write_text(str(p.pid))
            url, why = "", ""
            threading.Timer(60, lambda: self.state == "starting" and turn == self.turn and p.kill()).start()
            for line in p.stderr:
                m = ADDRESS.search(line)
                if m and "api." not in m[0]:
                    url = m[0]
                if " ERR " in line or "failed" in line.lower():
                    why = re.sub(r"^\S+\s+\w+\s+", "", line.strip())[:200]
                if url and self.state == "starting" and "Registered tunnel connection" in line:
                    time.sleep(1)
                    log("The temporary address for connected apps is open")
                    self._set(turn, state="on", url=url)
            p.wait()
            self._set(turn, state="failed", url="", error=why or "The tunnel ended. Check the internet connection and try again.")
        except InterruptedError:
            pass
        except Exception as e:
            log(f"Tunnel: {type(e).__name__}: {e}", level="warn")
            self._set(turn, state="failed", url="", error=str(e)[:200] if isinstance(e, ValueError) else "The tunnel program could not be fetched. Check the internet connection and try again.")
