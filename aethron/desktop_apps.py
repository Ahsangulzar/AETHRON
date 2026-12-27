"""Writes AETHRON into the settings of Claude Desktop and the ChatGPT desktop app, and takes it out again. Everything else in those files stays as it is."""
import json
import os
import re
import sys
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:          # Python 3.10
    import tomli as tomllib

from .config import DATA

START, END = "# >>> AETHRON", "# <<< AETHRON"


def python():
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():       # an app talks to it through its console streams
        exe = exe.with_name("python.exe")
    return str(exe)


def script():
    return str(Path(__file__).resolve().parent.parent / "AETHRON_CONNECTOR.py")


def _env():
    return {"AETHRON_HOME": str(DATA)} if os.environ.get("AETHRON_HOME") else {}


def claude_files():
    """Claude Desktop from the Microsoft Store reads a file in its own folder, so every place that exists is served."""
    if sys.platform == "win32":
        roam, local = Path(os.environ.get("APPDATA", Path.home())), Path(os.environ.get("LOCALAPPDATA", Path.home()))
        places = [roam / "Claude", *(p / "LocalCache/Roaming/Claude" for p in (local / "Packages").glob("Claude_*"))]
    elif sys.platform == "darwin":
        places = [Path.home() / "Library/Application Support/Claude"]
    else:
        places = [Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "Claude"]
    return [p / "claude_desktop_config.json" for p in places if p.is_dir()]


def chatgpt_file():
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"


def _write(path, text):
    if path.exists():
        keep = path.with_name(path.name + ".before-aethron")
        if not keep.exists():
            keep.write_bytes(path.read_bytes())
    tmp = path.with_name(path.name + ".aethron-new")
    tmp.write_text(text, "utf-8")
    tmp.replace(path)


def _json(path):
    if not path.exists() or not path.read_text("utf-8-sig").strip():
        return {}
    d = json.loads(path.read_text("utf-8-sig"))
    if not isinstance(d, dict) or not isinstance(d.get("mcpServers", {}), dict):
        raise ValueError
    return d


def claude(on):
    files = claude_files()
    if on and not files:
        raise ValueError("Claude Desktop was not found. Install it from claude.com/download, open it once, and press the button again.")
    for f in files:
        try:
            d = _json(f)
        except (OSError, ValueError):
            raise ValueError(f"The settings file of Claude Desktop has an error in it, so it was not touched: {f}") from None
        have = d.get("mcpServers", {})
        if on:
            d["mcpServers"] = {**have, "aethron": {"command": python(), "args": [script(), "claude"], **({"env": _env()} if _env() else {})}}
        elif "aethron" in have:
            have.pop("aethron")
        else:
            continue
        _write(f, json.dumps(d, indent=2, ensure_ascii=False))


def _toml(v):
    return json.dumps(v, ensure_ascii=False)               # a basic TOML string has the same escapes


def chatgpt(on):
    f = chatgpt_file()
    old = f.read_text("utf-8-sig") if f.exists() else ""
    text = re.sub(rf"\n*{re.escape(START)}.*?{re.escape(END)}\n?", "\n", old, flags=re.S)
    try:
        d = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        raise ValueError(f"The settings file of ChatGPT has an error in it, so it was not touched: {f}") from None
    if on:
        if "aethron" in (d.get("mcp_servers") or {}):
            raise ValueError("ChatGPT already has a server called aethron that was added by hand. Remove it there first: Settings, MCP servers.")
        block = [START, "[mcp_servers.aethron]", f"command = {_toml(python())}", f"args = [{_toml(script())}, \"chatgpt\"]", "startup_timeout_sec = 30", "tool_timeout_sec = 120"]
        if _env():
            block.append("env = { AETHRON_HOME = " + _toml(_env()["AETHRON_HOME"]) + " }")
        text = text.rstrip("\n") + ("\n\n" if text.strip() else "") + "\n".join([*block, END]) + "\n"
        tomllib.loads(text)
        f.parent.mkdir(parents=True, exist_ok=True)
    elif text == old:
        return
    _write(f, text)


def command(app):
    q = (lambda x: f'"{x}"')
    return f"claude mcp add --scope user aethron -- {q(python())} {q(script())} {app}"


def status():
    def has(fn):
        try:
            return bool(fn())
        except (OSError, ValueError):
            return False
    return {"claude": {"found": has(claude_files), "set": has(lambda: any("aethron" in _json(f).get("mcpServers", {}) for f in claude_files()))},
            "chatgpt": {"found": has(lambda: chatgpt_file().parent.is_dir()), "set": has(lambda: START in chatgpt_file().read_text("utf-8"))}}
