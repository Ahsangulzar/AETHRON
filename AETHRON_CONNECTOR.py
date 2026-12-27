"""The small program that Claude Desktop, Claude Code or the ChatGPT desktop app starts to talk to AETHRON on the same computer.

It reads one message per line, passes it to AETHRON on 127.0.0.1, and writes the answer. It does no work of its own."""
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

CLOSED = "AETHRON is not open, or its connections are switched off. The user has to open AETHRON, go to Connections and switch them on. Then try again."
ENDED = "The user ended this connection in AETHRON. It can be made again on the Connections screen."


def home():
    if os.environ.get("AETHRON_HOME"):
        return Path(os.environ["AETHRON_HOME"])
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home())) / "AETHRON"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/AETHRON"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "aethron"


def state():
    try:
        return json.loads((home() / "connector.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def alone(m, d, why):
    """AETHRON does not answer: the app still learns what there is, and why a call does not work."""
    r = {"jsonrpc": "2.0", "id": m["id"]}
    if m["method"] == "initialize":
        want = (m.get("params") or {}).get("protocolVersion")
        v = want if want in ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05") else "2025-11-25"
        return {**r, "result": {"protocolVersion": v, "capabilities": {"tools": {}}, "serverInfo": {"name": "AETHRON", "version": d.get("version", "0")}, "instructions": d.get("about", "")}}
    if m["method"] == "ping":
        return {**r, "result": {}}
    if m["method"] == "tools/list":
        return {**r, "result": {"tools": d.get("tools", [])}}
    if m["method"] == "tools/call":
        return {**r, "result": {"content": [{"type": "text", "text": why}], "isError": True}}
    return {**r, "error": {"code": -32601, "message": "AETHRON does not have this method."}}


def main():
    app = sys.argv[1] if len(sys.argv) > 1 else "claude"
    out, lock = sys.stdout.buffer, threading.Lock()
    web = urllib.request.build_opener(urllib.request.ProxyHandler({}))        # never through a proxy: it is this computer

    def pass_on(line):
        try:
            m = json.loads(line)
        except ValueError:
            return
        d, asks = state(), isinstance(m, dict) and "id" in m and "method" in m
        key = (d.get("links") or {}).get(app, {}).get("key", "")
        if not asks:
            return
        if not d.get("on") or not key:
            answer = alone(m, d, ENDED if d.get("on") else CLOSED)
        else:
            req = urllib.request.Request(f"http://127.0.0.1:{d['port']}/mcp", line, {"Content-Type": "application/json", "Accept": "application/json", "Authorization": f"Bearer {key}"})
            try:
                with web.open(req, timeout=150) as r:
                    answer = json.loads(r.read())
            except urllib.error.HTTPError as e:
                answer = alone(m, d, ENDED if e.code == 401 else "AETHRON could not take this request now. Wait a minute and try again.")
            except (OSError, ValueError):
                answer = alone(m, d, CLOSED)
        with lock:
            out.write(json.dumps(answer, ensure_ascii=False).encode() + b"\n")
            out.flush()
    threads = []
    for line in sys.stdin.buffer:
        if line.strip():
            t = threading.Thread(target=pass_on, args=(line,), daemon=True)
            t.start()
            threads = [x for x in threads if x.is_alive()] + [t]
    for t in threads:
        t.join(5)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, BrokenPipeError):
        pass
