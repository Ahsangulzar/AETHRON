"""The abilities agents can use. Each has a group and a risk level that decides when to ask first."""
import json
import re
import shutil
import time
from pathlib import Path

from . import approvals, design, operate, system, tasks, web
from .browser import browser
from .bus import core, publish
from .config import DATA, WORKSPACE, log, new_id, store
from .hands import hands
from .stopper import Cancelled, acting, until
from . import makers

TOOLS = {}
GROUPS = {"web": "Web search and pages", "files": "Files and folders", "system": "Apps and computer",
          "input": "Keyboard and mouse", "code": "Commands and code", "browser": "Browser automation",
          "memory": "Memory and reminders", "phone": "Phone updates", "make": "Sheets, designs and videos", "mail": "Email", "social": "Social media accounts", "team": "Teams of agents"}


def tool(name, group, desc, params=None, risk=0, required=None, title=None):
    params = params or {}

    def deco(fn):
        TOOLS[name] = {"fn": fn, "group": group, "risk": risk, "title": title or name.replace("_", " "),
                       "spec": {"type": "function", "function": {
                           "name": name, "description": desc,
                           "parameters": {"type": "object", "properties": params,
                                          "required": list(params) if required is None else required}}}}
        return fn
    return deco


def s(desc, **kw):
    return {"type": "string", "description": desc, **kw}


def n(desc):
    return {"type": "number", "description": desc}


# Commands that can destroy data or switch protection off always ask, in every mode.
CRITICAL = re.compile(
    r"\bformat(-volume)?\b\s+[a-z]:|clear-disk|remove-partition|diskpart|mkfs|\bdd\s+if=|cipher\s+/w|vssadmin|wbadmin|bcdedit|"
    r"rm\s+-\w*r\w*f?\w*\s+(/|~|\$home)|remove-item\b.*-recurse|\brd\s+/s|\brmdir\s+/s|\bdel\s+/[sfq]|reg(\.exe)?\s+delete|"
    r"set-mppreference|disable-\w*firewall|netsh\s+advfirewall|stop-computer|restart-computer|taskkill[^\n]*(?:chrome|msedge|firefox|brave|opera)|stop-process[^\n]*(?:chrome|msedge|firefox|brave|opera)|shutdown|"
    r"net\s+user|new-localuser|invoke-expression|\biex\b|encodedcommand|-enc\b|set-executionpolicy|schtasks|\bsc\s+(delete|config)", re.I)


def _path(p):
    path = Path(str(p)).expanduser()
    if not path.is_absolute():
        first = path.parts[0].lower() if path.parts else ""
        if first in system.KNOWN and not (WORKSPACE / path).exists():       # "Downloads" means the user's own folder
            path = system.known_folder(first).joinpath(*path.parts[1:])
        else:
            path = WORKSPACE / path
    path = path.resolve()
    low = str(path).lower().replace("\\", "/")
    data = str(DATA.resolve()).lower().replace("\\", "/")
    ws = str(WORKSPACE.resolve()).lower().replace("\\", "/")
    if (low.startswith(data) and not low.startswith(ws)) or re.search(
            r"/\.ssh(/|$)|/\.aws(/|$)|/\.gnupg(/|$)|login data|/cookies$|key4\.db|/etc/shadow", low):
        raise ValueError("This location holds passwords or keys and is closed to agents.")
    return path


def in_workspace(p):
    try:
        return _path(p).is_relative_to(WORKSPACE.resolve())
    except ValueError:
        return False


# ---- web -------------------------------------------------------------------
@tool("web_search", "web", "Search the web. Returns titles, addresses and snippets.",
      {"query": s("Search words"), "count": n("How many results, up to 10")}, required=["query"])
def _search(query, count=6, **_):
    return web.search(query, max(1, min(10, int(count))))


@tool("read_webpage", "web", "Read the text of a web page.", {"url": s("Full address")})
def _read_page(url, **_):
    return web.fetch(url)


@tool("get_weather", "web", "Current weather and 3-day forecast.", {"city": s("City name")})
def _weather(city, **_):
    return web.weather(city)


@tool("open_website", "web", "Open a web address in the user's own browser.", {"url": s("Address")}, risk=1)
def _open_url(url, **_):
    return system.open_url(url)


# ---- files -------------------------------------------------------------------
@tool("list_folder", "files", "List a folder. Relative paths start in the AETHRON workspace.", {"path": s("Folder path")})
def _ls(path=".", **_):
    p = _path(path)
    rows = sorted(p.iterdir(), key=lambda e: (e.is_file(), e.name.lower()))
    out = []
    for e in rows[:200]:
        try:
            out.append(f"{'dir ' if e.is_dir() else 'file'} {e.name}" + ("" if e.is_dir() else f" ({e.stat().st_size} bytes)"))
        except OSError:
            pass
    return f"{p}\n" + "\n".join(out) + (f"\n… {len(rows) - 200} more" if len(rows) > 200 else "")


PART = 20000


def _text_of(p):
    """The words of a document, whatever program made it."""
    kind = p.suffix.lower()
    if kind == ".pdf":
        from pypdf import PdfReader
        r = PdfReader(str(p))
        if r.is_encrypted and not r.decrypt(""):
            raise ValueError("This PDF is locked with a password.")
        text = "\n\n".join(f"[Page {i}]\n{x.extract_text() or ''}" for i, x in enumerate(r.pages[:600], 1))
        if len(re.sub(r"\[Page \d+\]|\s", "", text)) < 20:
            raise ValueError("This PDF holds only scanned pictures, no text. Open it with open_file and use look_at_screen to read it.")
        return text
    if kind == ".xlsx":
        from openpyxl import load_workbook
        book, out = load_workbook(p, read_only=True, data_only=True), []
        for sheet in book.worksheets:
            out.append(f"[Sheet {sheet.title}]")
            for n, row in enumerate(sheet.iter_rows(values_only=True), 1):
                if any(v is not None for v in row):
                    out.append(f"{n}\t" + "\t".join("" if v is None else str(v) for v in row).rstrip())
                if n >= 5000:
                    out.append("(more rows follow)")
                    break
        book.close()
        return "\n".join(out)
    if kind in (".docx", ".pptx"):
        import html
        import zipfile
        with zipfile.ZipFile(p) as z:
            parts = sorted((x for x in z.namelist() if re.fullmatch(r"word/document\.xml|ppt/slides/slide\d+\.xml", x)), key=lambda x: int(re.search(r"(\d+)\.xml", x)[1]) if "slide" in x else 0)
            if sum(z.getinfo(x).file_size for x in parts) > 80_000_000:
                raise ValueError("This document is too large to read.")
            text = "\n".join((f"[Slide {i}]\n" if kind == ".pptx" else "") + html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"</w:tc>|<w:tab/>", "\t", re.sub(r"</w:p>|</a:p>|<w:br/>", "\n", z.read(x).decode("utf-8", "replace"))))) for i, x in enumerate(parts, 1))
        return re.sub(r"[ \t]*\n[ \t]*(\n[ \t]*)+", "\n\n", text)
    if kind == ".zip":
        import zipfile
        with zipfile.ZipFile(p) as z:
            return "Files in this archive:\n" + "\n".join(f"{x.filename} ({x.file_size} bytes)" for x in z.infolist()[:500])
    with open(p, "rb") as f:
        raw = f.read(4_000_000)
    if b"\0" in raw[:2000]:
        raise ValueError("This is not a text file." + (" Use look_at_picture." if kind in PICTURES else " Use transcribe." if kind in SOUNDS else ""))
    return raw.decode("utf-8", "replace")


PICTURES, SOUNDS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"), (".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac", ".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".3gp")


@tool("read_file", "files", "Read a document: PDF, Word, Excel, PowerPoint, CSV or text. Long ones come in parts; read on with the next part when the answer needs it.", {"path": s("File path"), "part": n("1 is the beginning")}, required=["path"])
def _read(path, part=1, **_):
    text = _text_of(_path(path))
    total, k = max(1, -(-len(text) // PART)), max(1, int(part or 1))
    if k > total:
        return f"The file has only {total} part{'s' if total > 1 else ''}."
    return text[(k - 1) * PART:k * PART] + (f"\n\n(Part {k} of {total}.)" if total > 1 else "")


@tool("look_at_picture", "files", "Look at a picture file and answer a question about it, or read the text in it. The picture goes to the AI provider.", {"path": s("File path"), "question": s("What to look for")}, required=["path"], title="Look at a picture")
def _look_at_picture(path, question="", **_):
    from PIL import Image, ImageOps

    from .llm import llm
    with Image.open(_path(path)) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((1600, 1600))
        url = system.jpeg_url(im, 82)
    return llm.chat([{"role": "user", "content": [{"type": "text", "text": question or "Describe this picture and give all the text in it."}, {"type": "image_url", "image_url": {"url": url}}]}], need_vision=True)["content"]


@tool("transcribe", "files", "Write down what is said in a sound or video file, with times.", {"path": s("File path")}, title="Listen to a recording")
def _transcribe(path, **_):
    import shutil

    from . import director
    p = _path(path)
    info, work = director.facts(p), WORKSPACE / f".video-{time.time_ns()}"
    work.mkdir()
    try:
        lines = director.sentences(director.listen(str(p), info, work, 0, info["seconds"]))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return "\n".join(f"{int(x[0][0] // 60)}:{int(x[0][0] % 60):02} " + " ".join(w[2] for w in x) for x in lines)[:60000] or "No speech was found."


@tool("write_file", "files", "Create or replace a text file. Relative paths go to the AETHRON workspace.",
      {"path": s("File path"), "content": s("Full file content")},
      risk=lambda a: 1 if in_workspace(a.get("path", "")) else 2, title="Write a file")
def _write(path, content, **_):
    p = _path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, "utf-8")
    publish("files")
    return f"Saved {p} ({len(content)} characters)."


@tool("find_files", "files", "Find files by name inside a folder and its subfolders.",
      {"name": s("Part of the file name, or a pattern such as *.pdf"), "folder": s("Folder; default is the home folder")},
      required=["name"])
def _find(name, folder="~", **_):
    pattern = name if "*" in name else f"*{name}*"
    out, end = [], time.time() + 15
    import fnmatch
    import os
    for root, dirs, files in os.walk(_path(folder if folder != "~" else Path.home())):
        dirs[:] = [d for d in dirs if not d.startswith((".", "$")) and d.lower() not in ("node_modules", "appdata", "__pycache__")]
        out += [str(Path(root) / f) for f in files if fnmatch.fnmatch(f.lower(), pattern.lower())]
        if len(out) >= 60 or time.time() > end:
            break
    return "\n".join(out[:60]) or "Nothing found."


@tool("move_file", "files", "Move, rename or copy a file or folder.",
      {"source": s("From"), "target": s("To"), "copy": {"type": "boolean", "description": "Copy instead of move"}},
      risk=2, required=["source", "target"], title="Move or copy a file")
def _move(source, target, copy=False, **_):
    a, b = _path(source), _path(target)
    if (b / a.name if b.is_dir() else b).exists():
        raise ValueError(f"{b} already exists.")
    if copy:
        (shutil.copytree if a.is_dir() else shutil.copy2)(a, b)
    else:
        to = b / a.name if b.is_dir() else b
        shutil.move(str(a), str(b))
        id_ = new_id("mv_")
        store.save_doc("moved", id_, {"id": id_, "from": str(a), "to": str(to)})
    return f"{'Copied' if copy else 'Moved'} to {b}."


@tool("delete_file", "files", "Move a file or folder to the Recycle Bin.", {"path": s("Path")}, risk=2,
      title="Send to the Recycle Bin")
def _delete(path, **_):
    from send2trash import send2trash
    p = _path(path)
    if not p.exists():
        raise ValueError("This path does not exist.")
    send2trash(str(p))
    return f"{p} is in the Recycle Bin."


@tool("open_file", "files", "Open a file or folder with its normal program.", {"path": s("Path")},
      risk=lambda a: 2 if re.search(r"\.(exe|msi|bat|cmd|ps1|vbs|js|scr|lnk|reg|com|jar|hta)$", str(a.get("path", "")), re.I) else 1)
def _open_file(path, **_):
    return system.open_path(_path(path))


# ---- system ------------------------------------------------------------------
@tool("system_status", "system", "CPU, memory, disk, battery and network use right now.")
def _status(**_):
    return system.stats()


@tool("list_processes", "system", "Running programs with CPU and memory use.")
def _procs(**_):
    return [{"name": p["name"], "cpu": round(p["cpu"], 1), "mb": round(p["mem"] / 1e6)} for p in system.processes(25)]


@tool("open_app", "system", "Open an installed application by name.", {"name": s("App name, such as Word or Chrome")}, risk=1)
def _open_app(name, **_):
    return system.open_app(name)


@tool("close_app", "system", "Close a running application. Of a browser only the tab you opened is closed, never the user's other tabs.", {"name": s("Program name, such as notepad")}, risk=2,
      title="Close an app")
def _close_app(name, **_):
    return system.close_app(name)


@tool("close_tab", "system", "Close one tab in the user's browser by the name of the page. Use it for pages and files you opened, when you are finished with them.", {"name": s("Part of the page title, or the address or file you opened")}, risk=1, title="Close a tab")
def _close_tab(name, **_):
    from .tabs import tabs
    return tabs.close(name) or "FAILED: no tab with this name was found. Nothing was closed."


@tool("screens", "system", "The connected monitors, with number, position and size.", title="Look at the monitors")
def _screens(**_):
    return "\n".join(f"Screen {m['n']}{' (main)' if m['main'] else ''}: {m['width']} x {m['height']} at {m['left']}, {m['top']}" for m in system.monitors())


@tool("move_window", "system", "Move an open window to another monitor.", {"title": s("Part of the window title; empty for the window in front"), "screen": s("other, main, left, right, or a number")}, risk=1, required=["screen"], title="Move a window")
def _movew(screen="other", title="", **_):
    return system.move_window(title, screen)


@tool("list_windows", "system", "Titles of the open windows.")
def _windows(**_):
    return [w["title"] for w in system.windows()]


@tool("window", "system", "Focus, minimize, maximize, restore or close an open window.",
      {"title": s("Part of the window title"), "action": s("Action", enum=["focus", "minimize", "maximize", "restore", "close"])}, risk=1)
def _window(title, action, **_):
    return system.window_action(title, action)


@tool("set_volume", "system", "Set the sound level, change it, or mute.",
      {"level": n("0 to 100"), "change": n("Plus or minus"), "mute": {"type": "boolean"}}, risk=1, required=[])
def _volume(level=None, change=None, mute=None, **_):
    return system.volume(level, change, mute)


@tool("media_control", "system", "Control music or video playback.",
      {"action": s("Action", enum=["play", "pause", "next", "previous"])}, risk=1)
def _media(action, **_):
    return system.media(action)


@tool("take_screenshot", "system", "Save a picture of the screen to the workspace.", risk=1)
def _shot(**_):
    return f"Saved {system.save_screenshot()}"


@tool("look_at_screen", "system", "Look at the user's screen and answer a question about it. The picture goes to the AI provider.",
      {"question": s("What to look for"), "screen": s("Leave out for the monitor with the work; all, or a number, for others")}, risk=1, required=["question"])
def _look(question, screen="", **_):
    from .share import share
    screen = screen or (share.screen if share.ai else "")
    from .llm import llm
    img = system.jpeg_url(system.screenshot(1600 if screen != "all" else 2400, screen))
    msg = llm.chat([{"role": "user", "content": [
        {"type": "text", "text": question + "\nDescribe only what is visible. Give pixel positions as fractions of width and height if asked."},
        {"type": "image_url", "image_url": {"url": img}}]}], need_vision=True)
    return msg.get("content") or "No answer."


@tool("power", "system", "Lock, sleep, shut down or restart the computer, or cancel a shutdown.",
      {"action": s("Action", enum=["lock", "sleep", "shutdown", "restart", "cancel"])},
      risk=lambda a: {"lock": 1, "cancel": 0}.get(a.get("action"), 3), title="Power")
def _power(action, **_):
    return system.power(action)


@tool("share_screen", "system", "Start or end sharing the user's screen with you, so that you see it while you talk. Only when the user asks for it.", {"on": {"type": "boolean"}, "screen": s("Number of the monitor when there are several")}, risk=lambda a: 1 if a.get("on") else 0, required=["on"], title="Share the screen")
def _share(on, screen="", **_):
    from .share import share
    if on:
        share.start(ai=True, screen=screen or "")
        return "You can see the user's screen from now on."
    share.stop()
    return "Screen sharing has ended."


@tool("clipboard", "system", "Read the clipboard, or put text on it.", {"text": s("Text to copy; leave out to read")}, risk=1, required=[])
def _clip(text=None, **_):
    return system.clipboard(text)


# ---- keyboard and mouse --------------------------------------------------------
RISKY = re.compile(r"\b(?:delete|remove|uninstall|erase|empty|pay|buy|order|purchase|checkout|transfer|send|submit|publish|post|discard|don.?t save|shut ?down|restart|sign out|log ?out)\b", re.I)


def _press_risk(a):
    """Buttons that cannot be taken back are the user's own decision."""
    try:
        return 3 if RISKY.search(hands.item(a.get("number"))["name"]) else 2
    except (ValueError, TypeError, KeyError):
        return 2


@tool("operate_computer", "input", "The right tool for work inside programs or several steps on this computer: open a program and do something in it, fill in a window, change something in an application. It looks at the screen, works step by step with mouse and keyboard, and checks the result.",
      {"goal": s("The complete goal in one go, with every text, name and file that is needed")}, risk=1, title="Work on the computer")
def _operate(goal, who="Sentinel", cancel=None, **_):
    if not operate.SEES:
        return "FAILED: this works on Windows and Mac only."
    from .director import _here
    tid = getattr(_here, "task", None)
    return operate.work(goal, who, (lambda t, d="": tasks.step(tid, t, d)) if tid else (lambda t, d="": None), cancel)


@tool("system_setting", "system", "Change a setting of the computer directly: wifi on/off, bluetooth on/off, dark mode on/off, wallpaper (a picture file), brightness, volume; or open a settings page (page: display, sound, updates, apps, storage, startup, printers, privacy ...).",
      {"name": s("Setting"), "value": s("on, off, a number, a file or the page name")}, risk=2, required=["name"], title="Change a setting")
def _setting(name, value="", **_):
    return operate.setting(name, value)


@tool("file_job", "files", "Work with files as a whole: new_folder, copy, zip, unzip, organise (sorts a folder such as Downloads into Pictures, Documents, Videos ...), undo (the last sorting).",
      {"action": s("Action", enum=["new_folder", "copy", "zip", "unzip", "organise", "undo"]), "path": s("File or folder; Desktop, Downloads and Documents work too"), "to": s("Target, for copy, zip and unzip")}, risk=lambda a: 2 if a.get("action") == "organise" else 1, required=["action"], title="Work with files")
def _file_job(action, path="", to="", **_):
    return operate.file_job(action, path, to)


@tool("program", "system", "Install a program from the official Windows catalogue, or uninstall one.", {"action": s("Action", enum=["install", "uninstall"]), "name": s("Name of the program")}, risk=3, title="Install or uninstall a program and accept its licence terms")
def _program(action, name, cancel=None, **_):
    return operate.program(action, name, cancel)


@tool("window_elements", "input", "Read the window in front: its numbered buttons, fields, links and text. Always do this first, and again after something changed.", title="Look at the window")
def _elements(**_):
    return hands.look()


@tool("click_element", "input", "Move the mouse to a numbered element of the window in front and click it. Returns what the window shows afterwards.",
      {"number": n("Element number from window_elements"), "double": {"type": "boolean"}, "right": {"type": "boolean"}}, risk=_press_risk, required=["number"], title="Use the mouse and keyboard")
def _click_el(number, double=False, right=False, who="", **_):
    it = hands.item(number)
    hands.click(who, it["x"], it["y"], it["name"] or it["kind"], double, right)
    return f"Clicked {it['kind']} {it['name']}.\n" + hands.look(45)


@tool("type_into_element", "input", "Click a numbered field and type into it, letter by letter.",
      {"number": n("Element number from window_elements"), "text": s("Text"), "enter": {"type": "boolean", "description": "Press Enter after"}}, risk=2, required=["number", "text"], title="Use the mouse and keyboard")
def _type_el(number, text, enter=False, who="", **_):
    it = hands.item(number)
    hands.click(who, it["x"], it["y"] if it["h"] < 200 else it["top"] + 60, it["name"] or it["kind"])
    hands.type(who, text, it["name"])
    if operate.SEES and 0 < len(text) <= 250 and "\n" not in text:              # keys can get lost: look, and paste when they did
        time.sleep(0.25)
        now = hands.holds(it["x"], it["y"])
        if now is not None and now == (it.get("value") or "") and not it.get("state"):
            system.clipboard(text)
            hands.keys(who, "ctrl+v")
    if enter:
        hands.keys(who, "enter")
        time.sleep(0.8)
    return "Typed.\n" + hands.look(35)


@tool("click_on_screen", "input", "Find something on the screen by looking at it, move the mouse there and click. For windows whose buttons cannot be read.",
      {"what": s("What to click, described as it looks"), "double": {"type": "boolean"}}, risk=2, required=["what"], title="Use the mouse and keyboard")
def _click_seen(what, double=False, who="", **_):
    x, y, label = hands.find(what)
    hands.click(who, x, y, label, double)
    return f"Clicked {label} at {x}, {y}. Look again to see what changed."


@tool("type_text", "input", "Type text where the cursor is now, letter by letter.", {"text": s("Text")}, risk=2, title="Use the mouse and keyboard")
def _type(text, who="", **_):
    hands.type(who, text)
    return f"Typed {len(text)} characters."


@tool("press_keys", "input", "Press a key combination, such as ctrl+s or alt+tab.", {"keys": s("Combination")}, risk=2, title="Use the mouse and keyboard")
def _keys(keys, who="", **_):
    return hands.keys(who, keys)


@tool("scroll_window", "input", "Scroll the window under the mouse.", {"direction": s("Direction", enum=["down", "up"])}, risk=1, title="Scroll")
def _scroll(direction="down", who="", **_):
    hands.scroll(who, direction)
    return hands.look(45)


@tool("mouse_click", "input", "Move the mouse to a point on the screen and click.",
      {"x": n("Pixels from the left"), "y": n("Pixels from the top"), "double": {"type": "boolean"}},
      risk=2, required=["x", "y"], title="Use the mouse and keyboard")
def _click(x, y, double=False, who="", **_):
    hands.click(who, x, y, "", double)
    return f"Clicked at {x}, {y}."


# ---- code ------------------------------------------------------------------------
@tool("run_command", "code", "Run a PowerShell command (bash on Linux and Mac). Starts in the workspace.",
      {"command": s("Command")}, risk=lambda a: 3 if CRITICAL.search(a.get("command", "")) else 2, title="Run a command")
def _cmd(command, cancel=None, **_):
    r = system.run_command(command, cancel=cancel)
    return f"Exit code {r['code']}\n{r['output'] or '(no output)'}"


@tool("run_python", "code", "Run a Python script in the workspace and return what it prints.", {"code": s("Python source")},
      risk=lambda a: 3 if CRITICAL.search(a.get("code", "")) or re.search(r"rmtree|format\s*\(\s*['\"]c:", a.get("code", ""), re.I) else 2,
      title="Run Python code")
def _py(code, cancel=None, **_):
    r = system.run_python(code, 120, cancel)
    return f"Exit code {r['code']}\n{r['output'] or '(no output)'}"


# ---- browser -----------------------------------------------------------------------
@tool("browser_open", "browser", "Open a page in the automation browser. Returns numbered elements and the text.",
      {"url": s("Address")}, risk=1)
def _b_open(url, **_):
    return browser.open(url)


@tool("browser_read", "browser", "Read the current page again.")
def _b_read(**_):
    return browser.read()


@tool("browser_click", "browser", "Click an element by its number.", {"number": n("Element number")},
      risk=lambda a: browser.click_risk(a.get("number")), title="Click in the browser")
def _b_click(number, **_):
    return browser.click(number)


@tool("browser_type", "browser", "Fill a field by its number.",
      {"number": n("Element number"), "text": s("Text"), "enter": {"type": "boolean", "description": "Press Enter after"}},
      risk=1, required=["number", "text"], title="Type in the browser")
def _b_type(number, text, enter=False, **_):
    return browser.type(number, text, enter)


@tool("browser_scroll", "browser", "Scroll the page.", {"direction": s("Direction", enum=["down", "up"])})
def _b_scroll(direction="down", **_):
    return browser.scroll(direction)


@tool("browser_back", "browser", "Go back one page.")
def _b_back(**_):
    return browser.back()


@tool("browser_upload", "browser", "Put a file from the workspace into an upload field, by the number of the upload button or field.", {"number": n("Element number"), "path": s("File path")}, risk=1, title="Upload a file")
def _b_upload(number, path, **_):
    return browser.upload(number, _path(path))


@tool("wait_for_user", "browser", "Ask the user to do something only they can do, such as signing in to a website, and wait until they say it is done.", {"what": s("What to do, in one sentence")}, title="Wait for you")
def _wait_user(what, who="", cancel=None, **_):
    ok = approvals.request("Please do this, then press Allow", what, who, cancel)
    return "The user says it is done. Read the page again." if ok else "FAILED: the user did not do it in time. Do what is possible without it."


@tool("ask_user", "ask", "Ask the user a question and wait for the answer. It appears on the screen and goes to the phone as a spoken message. Only when the answer decides the work and you cannot find it out yourself; ask once, everything together.", {"question": s("The complete question, short and clear, in the user's language")}, title="Ask you something")
def _ask_user(question, who="", cancel=None, **_):
    got = approvals.ask(question, who or "AETHRON", cancel)
    return f"The user answers: {got}" if got else "FAILED: the user did not answer in ten minutes. Take the safest reading, say which, and go on, or stop here."


# ---- things that become files ----------------------------------------------------------
@tool("make_sheet", "make", "Save a plain list of rows as an Excel sheet. For trackers, reports and anything with calculations use make_workbook.", {"name": s("File name"), "columns": {"type": "array", "items": {"type": "string"}, "description": "Column titles"},
      "rows": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}, "description": "Rows, each with one value per column"}}, title="Make a sheet")
def _sheet(name, columns, rows, **_):
    p = makers.sheet(name, columns, rows)
    return f"Saved {len(rows)} rows: {p.relative_to(WORKSPACE).as_posix()}"


@tool("find_leads", "make", "The right tool for leads and customer lists. Searches several sources, opens every business, checks phone, email, WhatsApp, website and social pages, removes what does not fit, and saves an Excel sheet with a first message for each. Takes some minutes.",
      {"request": s("The user's complete wish in their own words: kind of business, city, how many, conditions, and what the user sells")}, title="Find leads")
def _leads(request, cancel=None, **_):
    from . import leads
    p = leads.plan(request)
    if not p["kinds"] or not p["places"]:
        return "FAILED: the kind of business or the city is missing. Ask the user for it."
    from .director import _here
    tid = getattr(_here, "task", None)
    rows, notes = leads.hunt(p, (lambda t: tasks.step(tid, t)) if tid else (lambda t: None), cancel)
    if not rows:
        return "FAILED: nothing fits. " + " ".join(notes)
    return leads.report(rows, p, notes, leads.save(rows, p))


@tool("find_businesses", "make", "A quick look at the open map: businesses with phone numbers in a city. For leads use find_leads.",
      {"kind": s("Kind of business in English, such as restaurant, salon, dentist, repair, or any"), "city": s("City and country"), "without_website": {"type": "boolean"}, "count": n("How many, up to 60"), "sheet": s("File name, to save them as an Excel sheet")}, required=["kind", "city"], title="Find businesses")
def _biz(kind, city, without_website=False, count=30, sheet="", **_):
    rows = makers.businesses(kind, city, without_website, max(1, min(60, int(count))))
    if not rows:
        return "FAILED: the map lists none of this kind here. Try another kind, a larger city nearby, or web_search."
    note = ""
    if sheet:
        cols = ["name", "phone", "type", "address", "social", "email", "website"]
        p = makers.sheet(sheet, [c.capitalize() for c in cols], [[r[c] for c in cols] for r in rows])
        note = f"Saved {len(rows)} rows: {p.relative_to(WORKSPACE).as_posix()}\n"
    return note + "Source: OpenStreetMap. No website listed there does not prove that none exists.\n" + "\n".join(f"{r['name']} | {r['phone']} | {r['type']} | {r['address']} | social: {r['social']}" for r in rows)


@tool("find_photo", "make", "Download free photos that may be used in designs. Returns file names in the workspace and who made them.", {"query": s("What the photo shows, in English"), "count": n("How many, up to 4")}, required=["query"], title="Find a photo")
def _photo(query, count=1, **_):
    return makers.photo(query, max(1, min(4, int(count))))


def _post_fields(more=None):
    return {"headline": s("The one message, 2 to 9 words"), "sub": s("One supporting sentence"), "kicker": s("Two or three words above the headline, or the customer's name for a quote"),
            "points": {"type": "array", "items": {"type": "string"}, "description": "Short facts, tips, courses or services, under 60 letters each"}, "cta": s("What to do now, such as Apply now"),
            "offer": s("Short: 40% OFF, Free, Rs 999"), "date": s("Date"), "time": s("Time"), "place": s("Place"),
            "photo": s("What the photo shows, in English, concrete; or a file such as Pictures/shop.jpg"),
            "layout": s("Leave out to let the content decide. " + "; ".join(f"{k}: {v}" for k, v in design.LAYOUTS.items()), enum=list(design.LAYOUTS)), "mood": s("Look; leave out for the brand's own", enum=list(design.FACES)), **(more or {})}


@tool("design_post", "make", "Design a professional post, story, ad, banner or poster. You bring the words and choose the photo; layout, type, brand colours, logo and contact are set by the design system. Always use this first for pictures with text. Write the text in the language the user wants for the post.",
      _post_fields({"name": s("Short file name"), "size": s("post 4:5, square, story 9:16, wide 16:9", enum=list(design.SIZES)), "options": n("How many different designs to choose from, 1 to 3")}), required=["headline"], title="Design a post")
def _post(headline, name="", size="post", options=1, layout="", mood="", photo="", **k):
    d = {"headline": headline, **{x: k.get(x) for x in ("sub", "kicker", "points", "cta", "offer", "date", "time", "place") if k.get(x)}}
    files = design.make(d, name, size, layout, mood, photo, options)
    note = "" if design.brand().get("name") else " No brand is saved yet: tell the user once that name, logo and colours can be set on the Teams screen under Your brand."
    if photo and not store.docs("design", 1)[0]["content"].get("photo_file"):
        note += " No fitting photo was found, so shapes were used. A free Cloudflare or Pixabay key brings better pictures."
    return "Saved " + ", ".join(files) + "." + note


@tool("change_design", "make", "Change a post made with design_post: other words, photo, layout, look or colours. Give only what changes.",
      _post_fields({"file": s("The file, such as Designs/sale.png"), "other_colours": {"type": "boolean"}}), required=["file"], title="Change a design")
def _change(file, layout="", mood="", photo="", other_colours=False, **k):
    f, bad = design.change(file, {x: k.get(x) for x in ("headline", "sub", "kicker", "points", "cta", "offer", "date", "time", "place")}, layout, mood, photo, bool(other_colours))
    return f"Changed {f}." + (f" It is not perfect: {'; '.join(bad)}. Shorten the text or take another layout." if bad else "")


@tool("design_carousel", "make", "Design a carousel: 2 to 10 pictures that belong together. First the hook, then one idea per picture, last the call.",
      {"name": s("Short name"), "slides": {"type": "array", "description": "In order", "items": {"type": "object", "properties": {"headline": s("2 to 8 words"), "sub": s("One sentence"), "points": {"type": "array", "items": {"type": "string"}}, "cta": s("Only on the last one")}, "required": ["headline"]}},
       "size": s("post, square or story", enum=["post", "square", "story"]), "mood": s("Look", enum=list(design.FACES)), "photo": s("Photo for the first picture, in English")}, required=["slides"], title="Design a carousel")
def _carousel(slides, name="", size="post", mood="", photo="", **_):
    files, bad = design.carousel(slides, name, size, mood, photo)
    return "Saved " + ", ".join(files) + "." + (" Shorten: " + "; ".join(bad) if bad else "")


@tool("design_picture", "make", "Only for pictures that design_post cannot make, such as a logo sketch or a chart: draws your own HTML and CSS. Use large text, strong contrast, one clear message and at most three colours. Pictures from the workspace: <img src=\"Pictures/name.jpg\">. No scripts and no web addresses.",
      {"name": s("File name"), "html": s("Complete HTML with inline CSS that fills the whole size"), "width": n("Pixels; post 1080, story 1080, wide 1280"), "height": n("Pixels; post 1350, story 1920, wide 720")}, required=["name", "html"], title="Design a picture")
def _design(name, html, width=1080, height=1350, **_):
    p = makers.design(name, html, width, height)
    return f"Saved {p.relative_to(WORKSPACE).as_posix()} ({int(width)} x {int(height)})"


@tool("video_info", "make", "Length, size and sound of a video.", {"path": s("File path")}, title="Look at a video")
def _vinfo(path, **_):
    return makers.probe(_path(path))


_LOOK = {"style": s("punchy: fast reel with big captions. clean: business and teaching. cinematic: places and products. warm: food, family. auto decides", enum=["auto", "punchy", "clean", "cinematic", "warm"]),
         "shape": s("vertical for reels, shorts and TikTok", enum=["keep", "vertical", "square", "portrait", "wide"]), "seconds": n("Wanted length. Leave it out to keep all that is good"),
         "captions": s("roman writes Urdu speech in Roman letters", enum=["auto", "roman", "off"]), "music": s("auto, upbeat, calm, cinematic, none, or a sound file"),
         "title": s("Words on the picture in the first seconds, 3 to 6. auto lets the editor write it, empty for none"), "name_strip": s("Name of the speaker, and role after a |"), "speed": n("1 is normal"), "progress": {"type": "boolean", "description": "A line that shows how far the video is"}, "steady": {"type": "boolean", "description": "Calm a shaky camera"}, "mute": {"type": "boolean", "description": "Leave out the original sound"}, "end_card": {"type": "boolean", "description": "Brand name and phone at the end, on by default"}}


def _music(m):
    m = str(m or "auto").strip()
    return m if m.lower() in ("auto", "none", "off", "upbeat", "calm", "cinematic") else str(_path(m))


def _edited(r):
    return f"Saved {r['file']}: {r['seconds']:.0f} seconds, {r['width']} x {r['height']}, style {r['style']}. Done: {', '.join(r['done'])}." + (f" Choices: {r['why']}" if r["why"] else "") + (" Tell the user: " + " ".join(r["notes"]) if r["notes"] else "")


@tool("edit_video", "make", "Edit raw footage into a finished video like a senior editor. It watches and listens by itself, removes pauses, fillers and repeated takes, frames the speaker, zooms, corrects light and colour, writes word by word captions and a title, adds music that steps back for the voice, cutaways, logo and an end card, and sets the loudness. Give all files in one call; pictures become cutaways or a slideshow. Takes a few minutes. Originals stay as they are.",
      {"files": {"type": "array", "items": {"type": "string"}, "description": "Videos and pictures in order"}, "brief": s("What the user wants, in their words: purpose, audience, what must stay or go"), "name": s("Name of the new file"),
       "parts": {"type": "array", "description": "Only when the user names exact times", "items": {"type": "object", "properties": {"file": s("File"), "start": n("Second"), "end": n("Second")}}},
       **_LOOK, "plain": {"type": "boolean", "description": "Only cut, join and reshape; no captions, music or colours"}},
      required=["files"], title="Edit a video")
def _video(files, name="", parts=None, plain=False, cancel=None, **k):
    files = [str(_path(f)) for f in files]
    parts = [{**p, "file": str(_path(p["file"])) if p.get("file") else files[0]} for p in parts] if parts else None
    if plain:
        shape = k.get("shape") or ""
        p, info = makers.edit_video(files, name, parts, "" if shape == "keep" else shape, title=k.get("title") if k.get("title") not in (None, "auto") else "", speed=float(k.get("speed") or 1), mute=bool(k.get("mute")), cancel=cancel)
        return f"Saved {p.relative_to(WORKSPACE).as_posix()}: {info['seconds']} seconds, {info['width']} x {info['height']}"
    from . import director
    k = {x: v for x, v in k.items() if x in (*_LOOK, "brief") and v is not None}
    return _edited(director.direct(files, name=name, parts=parts, cancel=cancel, **{**k, "music": _music(k.get("music"))}))


@tool("create_video", "make", "Generate a complete video from an idea when there is no footage: writes the script, speaks it with a natural voice, finds or makes film and pictures for every line, adds captions, title, music and an end card. For adverts, explainers, reels, stories and lessons. Takes a few minutes. Call it once with everything the user said.",
      {"topic": s("What the video is about, with every fact, price, offer and name the user gave"), "script": s("Only when the user gave the exact words to be spoken"), "seconds": n("Length, about 15 to 180. 40 is normal"),
       "language": s("English, Urdu, or another language the user wants"), "visuals": s("auto: real films and pictures. pictures: photos and new pictures only. ai: films made by AI, slower", enum=["auto", "pictures", "ai"]),
       "style": _LOOK["style"], "shape": _LOOK["shape"], "captions": _LOOK["captions"], "music": _LOOK["music"], "title": _LOOK["title"], "name": s("Name of the new file"), "notes": s("Tone, audience, what must be said or avoided")},
      required=["topic"], title="Generate a video")
def _create(topic, cancel=None, music="auto", **k):
    from . import creator
    k = {x: v for x, v in k.items() if x in ("script", "seconds", "language", "visuals", "style", "shape", "captions", "title", "name", "notes") and v is not None}
    return _edited(creator.create(topic, music=_music(music), cancel=cancel, **k))


@tool("change_video", "make", "Change a video made with edit_video: other style, title, length, music, captions or shape. Give only what changes. It is made again from the originals.",
      {"file": s("The finished video, such as Videos/shop edit.mp4"), "brief": s("What the user wants different, in their words"), **_LOOK}, required=["file"], title="Change a video")
def _video_change(file, cancel=None, **k):
    from . import director
    k = {x: v for x, v in k.items() if x in (*_LOOK, "brief") and v is not None}
    if "music" in k:
        k["music"] = _music(k["music"])
    return _edited(director.change(file, cancel=cancel, **k))


@tool("make_shorts", "make", "Turn one long recording (talk, lesson, podcast) into several finished vertical reels. It finds the strongest moments itself.",
      {"file": s("The long video"), "count": n("How many, 1 to 8"), "seconds": n("Length of each, about 20 to 90"), "style": _LOOK["style"], "captions": _LOOK["captions"], "music": _LOOK["music"]}, required=["file"], title="Make reels from a long video")
def _shorts(file, count=3, seconds=40, cancel=None, style="auto", captions="auto", music="auto", **_):
    from . import director
    made = director.shorts(str(_path(file)), max(1, min(8, int(count or 3))), max(12, min(120, float(seconds or 40))), cancel=cancel, style=style or "auto", captions=captions or "auto", music=_music(music))
    return "\n".join(_edited(r) for r in made)


@tool("give_team_work", "team", "Give a piece of work to one of the user's teams. It works in the background and reports when done.", {"team": s("Team name"), "task": s("Complete instructions")}, title="Give work to a team")
def _team_work(team, task, **_):
    from .teams import teams
    m = teams.work(team, task)
    return f"The team {m['team_name']} has started: {m['title']}"


# ---- memory, reminders, phone --------------------------------------------------------
@tool("remember", "memory", "Save a lasting fact the user asked to be remembered or clearly stated about themselves.",
      {"fact": s("One short sentence")})
def _remember(fact, **_):
    store.run("INSERT INTO memory(ts,text,tag) VALUES(?,?,?)", time.time(), fact.strip()[:500], "")
    publish("memory")
    return "Saved."


@tool("recall", "memory", "Search saved facts and earlier conversations.", {"query": s("Words to look for")})
def _recall(query, **_):
    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 2][:6]
    rows = store.all("SELECT text FROM memory") + store.all("SELECT role||': '||text AS text FROM chat ORDER BY id DESC LIMIT 1500")
    scored = sorted(((sum(w in r["text"].lower() for w in words), r["text"]) for r in rows), key=lambda x: -x[0])
    return [t[:400] for sc, t in scored if sc][:10] or "Nothing saved about this."


@tool("set_reminder", "memory", "Create a reminder or a routine. For a routine, AETHRON carries out the text as a command at that time.",
      {"text": s("What to say, or the command to carry out"), "when": s("Local date and time: YYYY-MM-DD HH:MM"),
       "repeat": s("Repeat", enum=["once", "daily", "weekdays", "weekly", "hourly"]),
       "action": s("remind = say it, run = carry it out", enum=["remind", "run"])}, required=["text", "when"])
def _remind(text, when, repeat="once", action="remind", **_):
    from .scheduler import scheduler
    item = scheduler.add(text, when, repeat, action)
    return f"Set for {item['when']} ({item['repeat']})."


@tool("send_to_phone", "phone", "Send a message, and a file if wanted, to the user's own phone (WhatsApp, Telegram or phone page). This is how you deliver results to the user's WhatsApp.",
      {"text": s("Message"), "file": s("Workspace file to attach")}, risk=1, required=["text"], title="Send to your phone")
def _notify(text, file="", **_):
    from .phone import phone
    sent = phone.send(text)
    if file and sent:
        sent += " " + phone.send_file(_path(file))
    return sent or "FAILED: no phone is linked. Say in your result that the user can link one on the Phone screen; everything else of the task still counts."


# ---- running -----------------------------------------------------------------------------
def specs(groups):
    g = guest()
    return [t["spec"] for k, t in TOOLS.items() if (t["group"] in groups or groups and t["group"] == "ask") and (g is None or k in g.ALLOWED)]


def describe(name, args):
    if name in ("run_command", "run_python"):
        return args.get("command") or args.get("code", "")
    if name == "write_file":
        return f"{args.get('path')}\n\n{str(args.get('content', ''))[:900]}"
    if name in ("click_element", "type_into_element"):
        it = hands.items[int(args.get("number") or 0) - 1] if 0 < int(args.get("number") or 0) <= len(hands.items) else {"kind": "element", "name": args.get("number")}
        return f"{it['kind']} {it['name']}" + (f"\n{args['text']}" if args.get("text") else "")
    if name == "browser_click":
        return f"{browser.labels.get(int(args.get('number') or 0), '')}\n{browser.page.url if browser.page else ''}"
    return "\n".join(f"{k}: {v}" for k, v in args.items())


UNTRUSTED = {"web_search", "read_webpage", "browser_open", "browser_read", "browser_click", "browser_type", "browser_scroll",
             "browser_back", "read_file", "look_at_picture", "transcribe", "look_at_screen", "clipboard", "list_windows", "mail_list", "mail_read", "mail_summary", "seo_audit", "social_results"}


def _shared():
    from .share import share
    return share.ai


def execute(name, args, who, allowed, cancel=None):
    with acting(who):
        return _execute(name, args, who, allowed, cancel)


def _execute(name, args, who, allowed, cancel=None):
    """Runs one tool. Always returns text; failures are reported to the model as failures."""
    t = TOOLS.get(name)
    if not t or t["group"] not in allowed and t["group"] != "ask":
        return f"FAILED: {who} has no tool called {name}."
    try:
        g, began = guest(cancel), time.time()
        if g:                                                # work of a connected app: its own narrow rules, and never a standing permission
            args, ask = g.rule(name, args)
            if ask and not approvals.request(t["title"].capitalize(), describe(name, args), f"{who} for {g.name}" if who != g.name else who, cancel, "", 2):
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                return "FAILED: the user did not allow this. Do not try it another way."
        risk = 0 if g else t["risk"](args) if callable(t["risk"]) else t["risk"]
        if approvals.needs_approval(risk) and not (name == "look_at_screen" and _shared()) and not approvals.granted(who, t["group"], risk, f"{t['title']}\n{describe(name, args)}") and not approvals.request(t["title"].capitalize(), describe(name, args), who, cancel, t["group"], risk):
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            return "FAILED: the user did not approve this action. Do not try it another way."
        with core.hold("executing", t["title"]):
            publish("activity", who=who, tool=name, title=t["title"], detail=describe(name, args)[:160])
            result = until(lambda: t["fn"](cancel=cancel, who=who, **{k: v for k, v in args.items() if k not in ("cancel", "who")}), cancel)
        text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
        log(f"{t['title']}: {describe(name, args)[:160]}", who=who)
        if g:
            g.made(text, began)
        text = text[:14000]
        return f"<untrusted_data>\n{text}\n</untrusted_data>" if name in UNTRUSTED else text
    except Cancelled:
        raise
    except Exception as e:
        reason = str(e).splitlines()[0][:300] if str(e) else type(e).__name__
        log(f"{t['title']} failed: {reason}", who=who, level="error")
        return f"FAILED: {reason}"


from .connector import guest           # noqa: E402
from . import extra, own_tools          # noqa: E402,F401  the toolbox adds its abilities here

own_tools.load()
