"""The toolbox as abilities for the agents."""
import time

from .config import WORKSPACE, store
from .tools import _path, n, s, tool


HOUSE = ("lock", "door", "gate", "garage", "alarm", "tala", "darwaza", "cover.")          # what protects a home always asks


@tool("work_mode", "system", "Switch a work mode on or off, such as coding, study, gaming, office: opens its programs and pages and sets sound and power.", {"name": s("Name of the mode, or off")}, risk=1, title="Work mode")
def _mode(name, **_):
    from .modes import modes
    return modes.stop() if str(name).lower() in ("off", "stop", "none") else modes.start(name)


@tool("start_timer", "memory", "Start a countdown. For a clock time use set_reminder.", {"minutes": n("Minutes, 0.5 is half a minute"), "label": s("What for")}, required=["minutes"], title="Timer")
def _timer(minutes, label="", **_):
    from .timers import timers, words
    timers.add(float(minutes) * 60, label)
    return f"Timer set for {words(float(minutes) * 60)}."


@tool("clean_computer", "system", "See what leftovers fill the disk, or clear chosen ones. First scan, then clean with the names from the scan.",
      {"action": s("Action", enum=["scan", "clean"]), "names": {"type": "array", "items": {"type": "string"}, "description": "Names from the scan"}},
      risk=lambda a: 0 if a.get("action") != "clean" else 3 if "Recycle Bin" in (a.get("names") or []) else 2, required=["action"], title="Clear up the disk")
def _clean(action, names=None, **_):
    from . import upkeep
    if action == "clean":
        return upkeep.clean(names)
    r = upkeep.scan()
    return {"total": upkeep.human(r["total"]), "rows": [f"{x['name']}: {upkeep.human(x['size'])}, {x['files']} files" for x in r["rows"]], "large downloads": [f"{b['name']}: {upkeep.human(b['size'])}, {b['days']} days old" for b in r["big"]]}


@tool("network_check", "system", "Check this computer's network: what others could reach, firewall, Wi-Fi protection, delay and speed. With site: is the certificate of that site in order?", {"site": s("Optional address of a site")}, required=[], title="Check the network")
def _net(site="", **_):
    from . import upkeep
    return upkeep.certificate(site) if site else upkeep.network()


@tool("boost_computer", "system", "Make room for heavy work: fastest power plan, and what takes the most.", risk=1, title="Speed up the computer")
def _boost(**_):
    from . import upkeep
    return upkeep.boost()


@tool("watch", "web", "Keep an eye on something and tell the user when it changes: the price of a product page (give target), a website that must stay reachable, or a GitHub project. action: add, list, delete.",
      {"action": s("Action", enum=["add", "list", "delete"]), "url": s("Address, for add"), "target": n("Tell the user when the price is at or below this"), "id": s("For delete")}, risk=lambda a: 0 if a.get("action") == "list" else 1, required=["action"], title="Keep watch")
def _watch(action, url="", target=None, id="", **_):
    from .watch import watch
    if action == "list":
        return [{k: w.get(k) for k in ("id", "kind", "name", "url", "text", "target", "error")} for w in watch.all()]
    if action == "delete":
        watch.delete(id)
        return "I stopped watching it."
    w = watch.add(url, target)
    return f"Watching {w['name']}: {w['text']}."


@tool("record_meeting", "make", "Record a meeting with the microphone and write its minutes. Only when the user asks for it.", {"action": s("Action", enum=["start", "stop"]), "title": s("Title")}, risk=2, required=["action"], title="Meeting notes")
def _meeting(action, title="", **_):
    from .minutes import minutes
    return minutes.start(title) if action == "start" else minutes.stop()


@tool("guard_computer", "system", "Guard the computer while the user is away: when someone touches it, it is locked and the phone is told. Only when the user asks for it.", {"on": {"type": "boolean"}}, risk=2, title="Guard")
def _guard(on, **_):
    from .guard import guard
    return guard.start() if on else guard.stop()


@tool("smart_home", "system", "Lights, switches, climate and other devices in Home Assistant. list shows them; on, off, toggle, or level with a value (brightness, temperature).",
      {"action": s("Action", enum=["list", "on", "off", "toggle", "level"]), "device": s("Name of the device"), "value": n("For level")},
      risk=lambda a: 0 if a.get("action") == "list" else 3 if any(w in str(a.get("device", "")).lower() for w in HOUSE) else 1, required=["action"], title="Smart home")
def _home(action, device="", value=None, **_):
    from . import links
    if action == "list":
        return [f"{d['name']}: {d['state']}{d['unit']}" for d in links.home_devices()][:150]
    hit = links.home_find(device)
    guards = hit["kind"] == "lock" or hit["kind"] == "cover" and any(w in hit["name"].lower() for w in HOUSE)
    if guards and not any(w in str(device).lower() for w in HOUSE):       # its name did not show that it guards the house
        raise ValueError(f"{hit['name']} is a door lock or gate. Call it by its id {hit['id']}, so that the user is asked first.")
    return links.home_set(hit["id"], action, value)


@tool("android_phone", "phone", "An Android phone on the USB cable: info, screenshot, open (app or address), list (folder), get (file from the phone), send (file to the phone), install (.apk), mirror (show its screen here).",
      {"action": s("Action", enum=["info", "screenshot", "open", "list", "get", "send", "install", "mirror"]), "value": s("App, address, folder or file"), "to": s("Target folder, for get")},
      risk=lambda a: 3 if a.get("action") == "install" else 0 if a.get("action") == "info" else 2, required=["action"], title="Android phone")
def _android(action, value="", to="", **_):
    from . import links
    return links.android(action, value, to)


@tool("git", "code", "Version control of a project folder: status, changes, branch, commit (writes the message by itself), pull, push, start.",
      {"action": s("Action", enum=["status", "changes", "branch", "commit", "pull", "push", "start"]), "folder": s("Project folder"), "text": s("Message, branch or file")},
      risk=lambda a: {"status": 0, "changes": 0, "push": 3}.get(a.get("action"), 2), required=["action", "folder"], title="Git")
def _git(action, folder, text="", **_):
    from . import links
    return links.git(action, _path(folder), text)


@tool("make_tool", "code", "Write a new tool for yourself when none fits and the need will come again. Python with a function run(...) that returns text. It is tested, the user sees the code, and it stays. Not for deleting files or changing the system.",
      {"name": s("Short name with _"), "about": s("What it does and when to use it"), "params": {"type": "object", "description": "Name and meaning of each parameter"}, "code": s("The whole Python source, under 5000 characters"), "test": {"type": "object", "description": "Values for a harmless test run"}},
      risk=3, required=["name", "about", "code"], title="Add a new tool")
def _make(name, about, code, params=None, test=None, cancel=None, **_):
    from . import own_tools
    return own_tools.make(name, about, code, params, test, cancel)


@tool("make_workbook", "make", "The right tool for every Excel file: trackers, reports, budgets, schedules. Give the complete wish with all data in one call; it designs the columns, formulas, choice lists, summary and chart and builds a finished workbook.",
      {"request": s("The user's complete wish with every name, number and condition"), "data": s("Facts or rows to put in, as text")}, required=["request"], title="Make an Excel workbook")
def _workbook(request, data="", cancel=None, **_):
    from . import workbook
    return workbook.told(*workbook.make(request, material=data))


# ---- email ----
@tool("mail_list", "mail", "The user's emails, newest first: sender, subject, beginning, number. Search by words or sender.",
      {"days": n("How far back, 1 to 365"), "unread": {"type": "boolean"}, "words": s("Words in the mail"), "sender": s("Name or address of the sender"), "account": s("Address of the account, when there are several")}, required=[], title="Read the inbox")
def _mails(days=3, unread=False, words="", sender="", account="", who="", **_):
    from . import mail
    return [{"account": r["account"], "uid": r["uid"], "from": r["from"], "address": r["address"], "subject": r["subject"], "time": time.strftime("%a %d %b %H:%M", time.localtime(r["time"])), "unread": r["unread"], "files": r["files"], "sender could not be verified": r["doubtful"], "text": r["text"][:400]} for r in mail.listing(account, days or 3, unread, words, sender, 25, who)]


@tool("mail_read", "mail", "One whole email.", {"account": s("From mail_list"), "uid": n("From mail_list"), "save_files": {"type": "boolean", "description": "Also save its files to the workspace"}}, required=["account", "uid"], title="Read an email")
def _mail(account, uid, save_files=False, who="", **_):
    from . import mail
    r = mail.read(account, uid, who)
    return {**{k: r[k] for k in ("from", "address", "to", "cc", "subject", "text", "files", "doubtful")}, **({"saved": mail.attachments(account, uid, who)} if save_files else {})}


@tool("mail_summary", "mail", "The important emails of all accounts, judged and sorted.", {"days": n("1 to 30")}, required=[], title="Summarise the inbox")
def _mail_sum(days=1, **_):
    from . import mail
    return mail.words(mail.digest(max(1, min(30, int(days or 1)))))


@tool("mail_write", "mail", "Write a new email or answer one, then show it to the user and send it with their yes. The receiver must come from the user or from the mail that is answered.",
      {"wish": s("What the mail should say, with every fact"), "to": s("Addresses; leave out for an answer"), "account": s("Account id for an answer"), "uid": n("Number of the mail that is answered"), "files": {"type": "array", "items": {"type": "string"}}, "only_draft": {"type": "boolean", "description": "Prepare it without asking to send"}}, required=["wish"], title="Write an email")
def _mail_write(wish, to="", account="", uid=None, files=None, only_draft=False, who="", **_):
    from . import mail
    d = mail.compose(wish, to=", ".join(mail.people(to)), which=account, answer=mail.read(account, uid, who) if uid else None, files=files)
    return "The draft is on the Email screen." if only_draft else mail.ask_and_send(d, who)


@tool("mail_organise", "mail", "Mark an email as read, unread or starred, archive it or move it to the bin.", {"account": s("From mail_list"), "uid": n("From mail_list"), "what": s("Action", enum=["read", "unread", "star", "unstar", "archive", "trash"])}, risk=lambda a: 3 if a.get("what") == "trash" else 2 if a.get("what") == "archive" else 1, title="Sort an email")
def _mail_sort(account, uid, what, who="", **_):
    from . import mail
    return mail.organise(account, uid, what, who)


# ---- social media and websites ----
@tool("social_plan", "social", "Write and design social media posts for the coming days as drafts. The user approves them on the Social screen, then they go out at their time.",
      {"wish": s("Subject, business, tone, language, offers"), "days": n("For how many days"), "count": n("How many posts"), "networks": {"type": "array", "items": {"type": "string"}, "description": "facebook, instagram, linkedin, x, tiktok, youtube"}}, required=["wish"], title="Plan posts")
def _social_plan(wish, days=7, count=0, networks=None, **_):
    from . import social
    return [f"{p['when']}: {p['title']}" for p in social.plan(wish, days or 7, count or 0, networks)] + ["They wait for the user's approval on the Social screen."]


@tool("social_post", "social", "Put one finished post in the list and ask the user to approve it. With a time it goes out then, otherwise at once.",
      {"text": s("The complete text"), "networks": {"type": "array", "items": {"type": "string"}}, "picture": s("Picture file in the workspace"), "when": s("YYYY-MM-DD HH:MM, or empty for now"), "title": s("Short title")}, risk=3, required=["text", "networks"], title="Publish a post")
def _social_post(text, networks, picture="", when="", title="", who="", **_):
    from . import social
    p = social.save_post({"texts": {"all": text}, "nets": [str(x).lower() for x in networks], "picture": picture, "when": when, "title": title or text[:50]})
    social.approve([p["id"]])                                # the question before this tool showed text, network and time
    if when:
        return f"It goes out on {p['when']}."
    p = social.publish_now(p["id"], who)
    return p["error"] and "FAILED: " + p["error"] or f"Published: {p['results']}"


@tool("social_results", "social", "Numbers of the linked Facebook Page and Instagram: best posts, days, times, with advice and an Excel sheet.", title="Read social media results")
def _social_results(**_):
    from . import social
    return social.analyse()


@tool("seo_audit", "web", "Complete check of a website: technical, on-page, local, off-page and risky tricks, with score, plan, better titles and an Excel sheet. Takes two to four minutes.", {"url": s("Address of the site"), "wish": s("What the user wants to know")}, required=["url"], title="Check a website")
def _seo(url, wish="", **_):
    from . import seo
    from .social import tasks_step
    return seo.full(url, tasks_step, wish)


@tool("undo_move", "files", "Put the last moved or renamed file back where it was.", risk=2, title="Undo the last move")
def _undo(**_):
    import shutil
    from pathlib import Path
    m = next(iter(store.docs("moved", 1)), None)
    if not m:
        raise ValueError("Nothing was moved lately.")
    a, b = Path(m["from"]), Path(m["to"])
    if a.exists() or not b.exists():
        raise ValueError("It cannot be put back: one of the places has changed since.")
    a.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(b), str(a))
    store.del_doc(m["id"])
    return f"{a.name} is back in {a.parent if not a.is_relative_to(WORKSPACE) else a.parent.relative_to(WORKSPACE)}."
