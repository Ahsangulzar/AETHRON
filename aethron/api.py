"""Everything the interface can ask for. One function per action."""
import threading
import time
from pathlib import Path

import requests

from . import APP, __version__, approvals, system, tasks
from .agents import DEFAULT_AGENTS, agents
from .boot import BOOT_LABELS, boot
from .brain import brain, run_agent
from .browser import browser
from .bus import core, publish, subscribe
from .call import call
from .tongue import tongue
from .config import DATA, DEFAULTS, WORKSPACE, log, redact, settings, store, vault
from .doctor import doctor
from .llm import PROVIDERS, llm
from .missions import missions
from .phone import phone
from .scheduler import scheduler
from .stopper import scope, stopper
from .teams import TEMPLATES, teams
from .tools import GROUPS, _path, in_workspace
from .voice import voice
from . import briefing, commands, creator, design, director, leads, making
from .training import training
from . import links, mail, own_tools, privacy, seo, social, upkeep
from .guard import guard
from .minutes import minutes
from .modes import modes
from .timers import timers
from . import desktop_apps
from .connector import connector
from .watch import watch
from .share import share

ACTIONS = {}
window = {}      # filled by the desktop shell: show, hide, quit, fullscreen


def action(fn):
    ACTIONS[fn.__name__] = fn
    return fn


def providers():
    order = llm.order()
    return [{"id": pid, "name": p["name"], "tier": p["tier"], "note": p["note"], "steps": p["steps"], "key_url": p["key_url"],
             "ready": llm.ready(pid), "has_key": bool(vault.get(pid)), "model": llm.model_for(pid),
             "chosen": settings["models"].get(pid, ""), "rank": order.index(pid) + 1 if pid in order else 0,
             "needs_account": bool(p.get("needs_account")), "needs_base": bool(p.get("needs_base")), "no_key": bool(p.get("no_key")),
             "resting": llm.ready(pid) and all(llm.wait_for(c, 500) > 20 for c in llm.candidates() if c[0] == pid),
             "keys": [{"n": n, "note": llm.notes.get((pid, n), "")} for n in (llm.slots(pid) if vault.get(pid) or len(llm.slots(pid)) > 1 else [])]}
            for pid, p in PROVIDERS.items()]


def push_providers():
    publish("providers", providers=providers())


subscribe(lambda e: push_providers() if e["type"] == "providers_changed" else None)


def _monitors():
    try:
        return system.monitors()
    except Exception:
        return []


@action
def snapshot():
    return {"app": APP, "version": __version__, "settings": settings.data, "state": core.current, "agents": agents.items,
            "groups": GROUPS, "providers": providers(), "tasks": tasks.listing(), "reports": store.docs("report", 80), "missions": store.docs("mission", 60),
            "messages": store.all("SELECT id,ts AS time,role,text,source,meta FROM chat ORDER BY id DESC LIMIT 80")[::-1],
            "approvals": approvals.open_items(), "voices": voice.catalogue, "examples": commands.EXAMPLES, "voice": voice.status(), "phone": phone.status(), "connector": connector.status(), "doctor": doctor.snapshot(), "teams": teams.all(), "team_templates": TEMPLATES,
            "jobs": scheduler.listing(), "memory": memory_list(), "call": call.snapshot(),
            "calls": store.docs("call", 20), "model": llm.last, "boot": BOOT_LABELS, "boot_results": boot.results,
            "boot_finished": boot.finished, "play_intro": boot.play, "vault": vault.backend, "workspace": str(WORKSPACE), "data": str(DATA),
            "brand": design.public(), "designs": design.latest(), "videos": director.edits(), "video_jobs": [], "share": share.status(), "video_styles": [{"id": k, "name": v["name"], "about": v["about"]} for k, v in director.STYLES.items()], "pictures": _picture_services(), "training": training.snapshot(), "briefing": briefing.current(), "monitors": _monitors(), "mics": voice.devices(), "desktop": bool(window), "platform": system.OS_KIND, "stats": system.stats()}


@action
def stats():
    return system.stats()


@action
def start_boot(seconds=7):
    boot.play = False
    if settings["sfx"]:
        voice.sfx("boot", max(3, min(20, int(seconds))))
    threading.Thread(target=boot.run, daemon=True).start()


@action
def speak_greeting(text):
    text = str(text)[:600]
    if settings["intro"] and settings["voice_greeting"] and settings["speak"] != "never":
        lang = settings["greeting_language"]

        def go():
            items = briefing.gather(8) if settings["briefing"] and settings["city"] else []
            voice.say(text + (" " + briefing.words(items, lang) if items else ""), follow_up=True)
        threading.Thread(target=go, daemon=True).start()
        return True
    return False


@action
def briefing_now():
    if not settings["city"].strip():
        raise ValueError("Set your city first: Settings, You.")
    items = briefing.gather(9, fresh=True)
    if not items:
        raise ValueError("None of the sources answered. Is the internet connected?")
    return briefing.words(items, settings["greeting_language"])


@action
def set_city(city):
    """Checks that the place exists before it is kept."""
    old = settings["city"]
    settings.update({"city": " ".join(str(city).split())[:60]})
    try:
        p = briefing.place()
    except Exception as e:
        settings.update({"city": old})
        raise ValueError(str(e) if isinstance(e, ValueError) else "The place could not be looked up. Is the internet connected?") from None
    publish("settings", settings=settings.data)
    if p and settings["briefing"]:
        threading.Thread(target=briefing.gather, daemon=True).start()
    return f"{p['name']}, {p['country']}" if p else ""


# ---- training ----
@action
def save_brand(brand):
    return design.save_brand(brand)


@action
def brand_from_sample(data):
    return design.learn_style(data)


def _in_background(fn):
    """Video work started on the screen: it runs on, and Stop ends it like any other work."""
    token = stopper.token()

    def go():
        with scope(token):
            try:
                fn(token)
            except Exception as e:
                if not token.is_set():
                    publish("notice", text=f"The video was not finished: {redact(e)[:260]}", level="error")
    threading.Thread(target=go, daemon=True, name="video").start()


VIDEO_WISHES = ("brief", "style", "shape", "seconds", "captions", "music", "title", "name_strip", "progress", "steady", "mute", "end_card", "speed", "name", "visuals")


@action
def video_make(files, options=None, shorts=0):
    if not files:
        raise ValueError("Add a video first.")
    paths = [str(_inside(f)) for f in files]
    for p in paths:
        if not Path(p).is_file():
            raise ValueError(f"{Path(p).name} is not in the workspace any more.")
    o = {k: v for k, v in (options or {}).items() if k in VIDEO_WISHES and v is not None}
    if o.get("music", "auto") not in ("auto", "none", "upbeat", "calm", "cinematic"):
        o["music"] = str(_inside(o["music"]))
    if shorts:
        o = {k: o[k] for k in ("style", "captions", "music") if k in o}
        _in_background(lambda t: director.shorts(paths[0], max(1, min(8, int(shorts))), float((options or {}).get("seconds") or 40), cancel=t, **o))
    else:
        _in_background(lambda t: director.direct(paths, cancel=t, **o))


@action
def video_create(topic, options=None):
    o = {k: v for k, v in (options or {}).items() if k in ("script", "seconds", "language", "voice", "visuals", "style", "shape", "captions", "music", "title", "name", "notes", "end_card", "progress") and v not in (None, "")}
    if o.get("music", "auto") not in ("auto", "none", "upbeat", "calm", "cinematic"):
        o["music"] = str(_inside(o["music"]))
    if not str(topic).strip() and not o.get("script"):
        raise ValueError("Write what the video should be about.")
    _in_background(lambda t: creator.create(str(topic), cancel=t, **o))


@action
def video_key(name, key):
    """Keys for films and pictures. Saved like all other keys, never shown again."""
    if name not in ("pexels", "pixabay", "pollinations", "bigmodel"):
        raise ValueError("Unknown service.")
    key = str(key).strip()
    if key and name in ("pexels", "pixabay"):
        from . import films
        vault.set(name, key)
        try:
            if not getattr(films, "_" + name)("people working", True):
                raise ValueError("no films came back")
        except requests.RequestException:
            raise ValueError("The service could not be reached. The key is saved; try again when the internet is back.") from None
        except ValueError as e:
            vault.set(name, "")
            raise ValueError(f"{e}. Copy the key again, without spaces.") from None
        making.resume()
    else:
        vault.set(name, key)
    return _picture_services()


def _picture_services():
    return {**{k: bool(vault.get(k)) for k in ("pexels", "pixabay", "pollinations", "bigmodel")}, "cloudflare": bool(vault.get("cloudflare") and settings["cf_account"].strip())}


@action
def video_change(file, options):
    o = {k: v for k, v in options.items() if k in VIDEO_WISHES and v is not None}
    if o.get("music", "auto") not in ("auto", "none", "upbeat", "calm", "cinematic"):
        o["music"] = str(_inside(o["music"]))
    _in_background(lambda t: director.change(file, cancel=t, **o))


@action
def video_forget(file):
    for x in store.docs("edit"):
        if x["file"] == file:
            store.del_doc(x["id"])
    publish("videos", videos=director.edits())


@action
def pixabay_key(key):
    vault.set("pixabay", str(key).strip())
    return bool(vault.get("pixabay"))


@action
def training_snapshot():
    return training.snapshot()


@action
def add_rule(text, agent=""):
    training.add_rule(text, agent)


@action
def forget_lesson(id):
    training.forget(id)


@action
def save_skill(skill):
    return training.save_skill(skill)


@action
def delete_skill(id):
    training.delete_skill(id)


@action
def feedback(id, good, note=""):
    return training.feedback(id, good, note)


@action
def redo(id, note):
    """"This is not what I wanted": the same agent does the work again, knows what was wrong and keeps the lesson."""
    note = " ".join(str(note).split())[:600]
    if not note:
        raise ValueError("Say in one sentence what is wrong or missing.")
    r = store.doc(id)
    if not r or "agent" not in r:
        raise ValueError("This report no longer exists.")
    training.feedback(id, False, note)
    who = r["agent"] if (agents.get(r["agent"]) or {}).get("enabled") else ""
    return missions.start(f"{r.get('task') or r['title']}\n\nYou did this before, and the user is not satisfied. THE USER SAYS: {note}\nThis correction counts more than everything else. Do the work again so that it is right this time, and keep what was good.\n\n"
                          f"Your earlier result:\n{(r.get('report') or 'nothing usable')[:5000]}", kind="task", agent=who)


@action
def work_details(id):
    r = store.doc(id)
    if not r or "agent" not in r:
        raise ValueError("This report no longer exists.")
    return tasks.details(r)


# ---- email ----
@action
def mail_state():
    return mail.snapshot()


@action
def mail_connect(**form):
    allowed = ("address", "password", "kind", "name", "user", "imap", "smtp", "imap_port", "smtp_port")
    return mail.connect(**{k: v for k, v in form.items() if k in allowed})


@action
def mail_forget(id):
    mail.forget(id)


@action
def mail_update(id, **changes):
    mail.update(id, **changes)


@action
def mail_inbox(account="", days=3, unread=False, words=""):
    return [{**r, "text": r["text"][:220]} for r in mail.listing(account, days, unread, words, limit=40)]


@action
def mail_open(account, uid):
    return mail.read(account, uid)


@action
def mail_files(account, uid):
    return mail.attachments(account, uid)


@action
def mail_sort(account, uid, what):
    return mail.organise(account, uid, what)


@action
def mail_digest(days=1):
    return mail.digest(days)


@action
def mail_digest_set(on, time="08:00"):
    import re as _re
    if not _re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", time):
        raise ValueError("Give the time as 08:00.")
    settings.update({"mail_digest": {"on": bool(on), "time": time}})
    mail._push()


@action
def mail_write(wish, to="", account="", uid=None, files=None):
    return mail.compose(wish, to=", ".join(mail.people(to)), which=account, answer=mail.read(account, uid) if uid else None, files=files)


@action
def mail_save(draft):
    return mail.save_draft(draft)


@action
def mail_send(id):
    return mail.send(id)


@action
def mail_drop(id):
    mail.drop_draft(id)


@action
def mail_rule(rule):
    return mail.save_rule(rule)


@action
def mail_rule_drop(id):
    mail.drop_rule(id)


# ---- social media ----
@action
def social_state():
    return social.snapshot()


@action
def social_page(token=""):
    return social.link_page(token)


@action
def social_login(net):
    return social.open_login(net)


@action
def social_check(net):
    return social.signed_in(net)


@action
def social_plan(wish, days=7, count=0, nets=None):
    return social.week(wish, days, count, nets)


@action
def social_save(post):
    return social.save_post(post)


@action
def social_approve(ids):
    return social.approve(ids)


@action
def social_now(id):
    social.approve([id])
    threading.Thread(target=social._out, args=(id,), daemon=True).start()


@action
def social_drop(id):
    social.drop_post(id)


@action
def social_analyse():
    return social.job("Social media analysis", "scout", social.analyse)


@action
def seo_start(url):
    if not seo.SITE.fullmatch(str(url).strip()):
        raise ValueError("Give the address of a website, such as my-shop.com.")
    return seo.start(str(url).strip())


# ---- protection of data ----
@action
def security():
    return {**privacy.check(), "providers": [{"id": k, "name": p["name"]} for k, p in PROVIDERS.items() if k not in ("ollama", "custom")]}


@action
def security_set(**x):
    """Every change here is on record."""
    if "health_mode" in x:
        settings.update({"health_mode": bool(x["health_mode"])})
        if settings["health_mode"]:
            voice.live.interrupt()
            share.stop()
            if settings["connector"]:
                connector.switch(False)
            settings.update({"phone_page": False, "ntfy_on": False, "keep_days": settings["keep_days"] or 90})
        privacy.record("User", f"Health data protection {'on' if settings['health_mode'] else 'off'}")
    if "signed_ai" in x:
        settings.update({"signed_ai": [p for p in x["signed_ai"] if p in PROVIDERS]})
        privacy.record("User", "Approved AI services changed", ", ".join(settings["signed_ai"]))
    if "lock_minutes" in x:
        if not vault.get("pin"):
            raise ValueError("Set a PIN first.")
        settings.update({"lock_minutes": max(1, min(240, int(x["lock_minutes"])))})
    if "keep_days" in x:
        settings.update({"keep_days": max(0, min(3650, int(x["keep_days"])))})
        privacy.record("User", "Time that talk is kept changed", f"{settings['keep_days']} days")
    push_providers()
    voice._push()
    publish("settings", settings=settings.data)
    return security()


@action
def pin_set(pin, old=""):
    privacy.set_pin(pin, old)
    return security()


@action
def lock_now():
    if not vault.get("pin"):
        raise ValueError("Set a PIN first.")
    privacy.lock()


@action
def unlock(pin):
    return privacy.unlock(pin)


@action
def touch():
    privacy.touch()


# ---- toolbox ----
@action
def toolbox():
    return {"modes": modes.snapshot(), "timers": timers.all(), "watches": watch.all(), "minutes": minutes.snapshot(), "guard": guard.snapshot(), "own_tools": own_tools.listing(),
            "home": bool(settings["ha_url"] and vault.get("homeassistant")), "home_url": settings["ha_url"], "windows": system.WIN or system.MAC}


@action
def mode_start(id):
    return modes.start(id)


@action
def mode_stop():
    return modes.stop()


@action
def mode_save(data):
    return modes.save(data)


@action
def mode_delete(id):
    modes.delete(id)


@action
def timer_add(minutes, label=""):
    return timers.add(float(minutes) * 60, label)


@action
def timer_cancel(id=""):
    return timers.cancel(id)


@action
def clean_scan():
    return upkeep.scan()


@action
def clean_do(names):
    return upkeep.clean(names)


@action
def network_check():
    return upkeep.network()


@action
def boost():
    return upkeep.boost()


@action
def watch_add(what, target=None):
    return watch.add(what, target)


@action
def watch_check(id):
    w = store.doc(id)
    return watch.check(w) if w and str(id).startswith("wa_") else None


@action
def watch_delete(id):
    watch.delete(id)


@action
def meeting(on, title=""):
    return minutes.start(title) if on else minutes.stop()


@action
def guard_set(on):
    return guard.start() if on else guard.stop()


@action
def home_link(url, token=""):
    return links.home_connect(url, token)


@action
def home_list():
    return links.home_devices()


@action
def home_do(id, action, value=None):
    return links.home_set(id, action, value)


@action
def android_do(action, value=""):
    return links.android(action, value)


@action
def own_tool(id, what):
    if what == "delete":
        own_tools.delete(id)
    else:
        own_tools.switch(id, what == "on")


@action
def practice(ids):
    return training.practice(ids)


@action
def discord_connect(token):
    phone.discord.connect(token)
    return phone.status()


@action
def discord_unlink():
    phone.discord.unlink()
    return phone.status()


# ---- conversation ----
@action
def ask(text, files=None):
    names = [_inside(f) for f in (files or [])[:20]]
    if any(not p.is_file() for p in names):
        raise ValueError("An attached file is not there any more. Attach it again.")
    if names:
        one = len(names) == 1
        text = (text.strip()[:7000] or f"Look at the attached file{'' if one else 's'} and tell me in a few lines what {'it is' if one else 'they are'} and what you can do with {'it' if one else 'them'}.") + "\n\nAttached: " + ", ".join(p.relative_to(WORKSPACE.resolve()).as_posix() for p in names)
    brain.ask(text, "text")


@action
def stop():
    """Everything, whoever started it."""
    n = stopper.everything()
    voice.stop_listening()
    return n


@action
def hush():
    voice.hush()


@action
def clear_chat():
    store.run("DELETE FROM chat")


@action
def approve(id, yes, more=False):
    return approvals.answer(id, yes, more)


@action
def share_start(ai=True, phone=False, screen=""):
    if phone and not phone_link().remote.runner:
        raise ValueError("Open the phone page first: Phone screen, Open AETHRON on my phone.")
    return share.start(ai=ai, phone=phone, screen=screen)


def phone_link():
    return phone


@action
def share_stop():
    share.stop()


@action
def answer_question(id, text):
    if not approvals.reply(id, str(text)):
        raise ValueError("This question is no longer open.")


@action
def phone_voice_test():
    """Hear on the phone what a question sounds like."""
    if not phone.discord.linked:
        raise ValueError("Link Discord first.")
    phone.discord.speak("This is AETHRON. When I need your permission, or have a question, I will send you a voice message like this one. You can answer with your voice.")


@action
def listen(on=True, send=False):
    return voice.listen() if on else voice.stop_listening(send)


@action
def voice_meter(on=True):
    """The Voice screen shows the live microphone level while it is open."""
    voice.meter_until = time.time() + 6 if on else 0
    return voice.status()


@action
def mute(what, on):
    (voice.mute_mic if what == "mic" else voice.mute_voice)(on)
    return voice.status()


@action
def interrupt():
    """Silence now and listen: for when an answer is long enough."""
    voice.hush()
    if call.data and call.data["active"]:
        call.pause()
        return voice.call_listen()
    return voice.listen()


@action
def delete_report(id):
    store.del_doc(id)


@action
def speech_key(key, service="elevenlabs"):
    """A voice service: the key is tried with a very short sentence before it is kept."""
    if service not in ("elevenlabs", "deepgram"):
        raise ValueError("Unknown service.")
    engine, old = {"elevenlabs": "eleven", "deepgram": "deepgram"}[service], vault.get(service)
    vault.set(service, "".join(key.split()))
    voice.eleven_list, voice.eleven_bad = None, set()
    note = ""
    if key.strip():
        try:
            getattr(voice, "_tts_" + engine)("Hi.", "en-US-AndrewNeural", 0)
        except Exception as e:
            if "no voice that can be used" in str(e):
                note = "The key works, but this account has no voice for programs yet. Press Create a voice."
            else:
                vault.set(service, old)
                raise ValueError(f"{'ElevenLabs' if engine == 'eleven' else 'Deepgram'}: {e}") from None
        voice.tts_rest.pop(engine, None)
        settings.update({"tts_engine": engine})
    elif settings["tts_engine"] == engine:
        settings.update({"tts_engine": "auto"})
    publish("settings", settings=settings.data)
    voice._push()
    return note or "Connected"


@action
def eleven_voice():
    voice.eleven_create()
    voice._push()
    publish("settings", settings=settings.data)
    voice.say("Hello. This is my new voice.")
    return "AETHRON has its own voice now"


@action
def install_local_voice():
    """Speech recognition without internet or limits, installed from inside the app."""
    exe = system.python_exe()
    if voice._local_whisper():
        return "It is already installed."
    publish("notice", text="Installing offline speech recognition. This takes a few minutes.")
    import subprocess
    r = subprocess.run([exe, "-m", "pip", "install", "--prefer-binary", "faster-whisper"], capture_output=True, text=True, timeout=1500, **system.NOWIN)
    if r.returncode:
        raise ValueError("The installation did not finish. " + (r.stderr.strip().splitlines() or ["Check the internet connection."])[-1][:200])
    import importlib
    importlib.invalidate_caches()
    voice._push()
    return "Installed. The speech model, about 480 MB, is downloaded the first time you use it."


@action
def save_team(team):
    return teams.save(team)


@action
def team_template(name):
    return teams.from_template(name)


@action
def delete_team(id):
    teams.delete(id)


@action
def team_work(id, task, when="", repeat="once"):
    """Now, or at a set time and as often as wanted."""
    if when:
        t = teams.find(id)
        return scheduler.add(f"team {t['name']}: {task}", when, repeat, "run")
    return teams.work(id, task)


@action
def resume_work(id=""):
    return missions.resume(id)


@action
def doctor_run():
    doctor.start()


@action
def doctor_report():
    return doctor.report()


@action
def voice_teach(forget=False):
    """The user says Hey Aethron, and AETHRON learns how it sounds."""
    if forget:
        settings.update({"wake_learned": []})
        voice.reload.set()
        publish("settings", settings=settings.data)
        return voice._push()
    return voice.listen("teach", wait=6, chime=False)


@action
def end_talk():
    voice.live.end()


@action
def voice_test():
    return voice.listen("test", wait=6)


@action
def run_command(text):
    """Used by the buttons with example commands."""
    brain.ask(text, "text")


# ---- settings and keys ----
@action
def save_settings(changes):
    blocked = {"telegram_chat", "telegram_name", "ntfy_topic", "wa_user", "wa_name", "wa_offset", "wake_learned", "phone_page", "connector", "connector_address", "dc_user", "dc_name", "dc_channel", "dc_last", "city", "ha_url", "mail_accounts", "mail_digest", "social_pages", "social_signed", "health_mode", "signed_ai", "lock_minutes", "keep_days", "crew2"}
    changes = {k: v for k, v in changes.items() if k not in blocked}
    if "start_with_windows" in changes:
        system.autostart(changes["start_with_windows"])
    if "models" in changes:
        changes["models"] = {str(k): str(v) for k, v in changes["models"].items() if k in PROVIDERS and v}
    for base in ("custom_base", "ollama_base"):
        if changes.get(base) and not str(changes[base]).startswith(("http://", "https://")):
            raise ValueError("The address must start with http:// or https://")
    settings.update(changes)
    if {"voice_in", "mic_device"} & set(changes):
        voice.open_mic() if settings["voice_in"] else voice.close_mic()
    elif {"barge_in", "wake_word", "wake_clap", "wake_sensitivity", "clap_sensitivity", "extra_wake"} & set(changes):
        voice.reload.set()
    if "voice_mode" in changes:
        if changes["voice_mode"] != "free":
            voice.live.end(chime=False)
        voice.live.fail_until = 0
        voice.live.warm()
    if {"talk_over", "headphones"} & set(changes):        # part of what the service was told when the line was opened
        voice.live.renew()
    if "greeting_language" in changes:
        tongue.start()
    if "hotkey" in changes and window.get("hotkey"):
        window["hotkey"]()
    publish("settings", settings=settings.data)
    if {"models", "provider_order", "custom_base", "cf_account", "ollama_base"} & set(changes):
        push_providers()
    return settings.data


@action
def reset_settings():
    keep = ("setup_done", "crew", "crew2", "mail_accounts", "mail_digest", "social_pages", "social_signed", "health_mode", "signed_ai", "lock_minutes", "keep_days", "ha_url", "user_name", "city", "dc_user", "dc_name", "dc_channel", "dc_last", "telegram_chat", "telegram_name", "ntfy_topic", "ntfy_on", "wa_user", "wa_name", "wa_offset", "wake_learned", "voice_mode", "phone_page", "connector", "connector_address", "models", "provider_order", "cf_account", "custom_base")
    return save_settings({k: v for k, v in DEFAULTS.items() if k not in keep and k != "start_with_windows"})


@action
def set_key(provider, key="", account="", base=""):
    if provider not in PROVIDERS:
        raise ValueError("Unknown provider.")
    changes = {}
    if account:
        changes["cf_account"] = account.strip()
    if base:
        if not base.strip().startswith(("http://", "https://")):
            raise ValueError("The address must start with http:// or https://")
        changes["custom_base" if provider == "custom" else "ollama_base"] = base.strip()
    order = settings["provider_order"]
    if provider not in order:
        changes["provider_order"] = order + [provider]
    settings.update(changes)
    if key.strip():
        vault.set(provider, key)
    ok, text = llm.test(provider)
    if ok:
        core.set_online(True)
        if provider == "gemini":
            voice.live.fail_until, voice.live.rest = 0, {}
            voice.live.models.clear()
            voice.live.warm()
        if provider != "elevenlabs":
            able, model = llm.can_work(provider)
            n = len(agents.active())
            text = (f"{text.rstrip('.')}. Your {n} agents are ready to work with it." if able
                    else f"{text.rstrip('.')}. It answers, but {model} does not use tools, which the agents need. Choose another model below, or add a Google Gemini or Groq key as well.")
    elif provider == "ollama":
        settings.update({"provider_order": [p for p in settings["provider_order"] if p != provider]})
    log(f"{PROVIDERS[provider]['name']}: {text}", level="info" if ok else "warn")
    push_providers()
    voice._push()
    return {"ok": ok, "text": text}


@action
def add_key(provider, key):
    """A second or third key for the same service. It is used when the one before it has reached its limit."""
    if provider not in PROVIDERS or not key.strip():
        raise ValueError("Paste a key first.")
    if any(llm.key(provider, n) == key.strip() for n in range(6)):
        raise ValueError("This key is already saved.")
    slot = next((n for n in range(6) if not llm.key(provider, n)), None)
    if slot is None:
        raise ValueError("Six keys for one service is the most.")
    vault.set(provider if not slot else f"{provider}#{slot}", key)
    ok, text = llm.test(provider, slot)
    if not ok:
        vault.set(provider if not slot else f"{provider}#{slot}", "")
    push_providers()
    return {"ok": ok, "text": text}


@action
def drop_key(provider, n):
    vault.set(provider if not int(n) else f"{provider}#{int(n)}", "")
    llm.notes.pop((provider, int(n)), None)
    push_providers()
    voice._push()


@action
def test_key(provider):
    ok, text = llm.test(provider)
    push_providers()
    return {"ok": ok, "text": text}


@action
def remove_key(provider):
    for n in range(6):
        vault.set(provider if not n else f"{provider}#{n}", "")
    changes = {"provider_order": [p for p in settings["provider_order"] if p != provider]}
    if provider == "custom":
        changes["custom_base"] = ""
    settings.update(changes)
    core.set_online(bool(llm.order()))
    push_providers()
    voice._push()


@action
def list_models(provider):
    return llm.list_models(provider, refresh=True)


# ---- agents ----
@action
def save_agent(agent):
    return agents.save(agent)


@action
def delete_agent(id):
    agents.delete(id)


@action
def restore_agents():
    agents.restore()
    return len(DEFAULT_AGENTS)


@action
def agent_task(id, task):
    """A direct order to one agent, without going through AETHRON."""
    if not agents.get(id):
        raise ValueError("This agent no longer exists.")
    return missions.start(task, kind="task", agent=id)


@action
def test_voice(voice_id="", text="Hello. This is how I sound."):
    voice.hush()
    voice.say(text, voice_id, force=True)


# ---- missions, research, call ----
@action
def assign(items):
    return missions.assign(items)


@action
def start_mission(goal):
    return missions.start(goal)


@action
def start_research(topic, depth="normal"):
    n = {"quick": 3, "normal": 6, "deep": 10}.get(depth, 6)
    a = next((x for x in agents.active() if x["id"] == "atlas"), None) or next((x for x in agents.active() if "web" in x["tools"]), None)
    if not a:
        raise ValueError("No active agent has web access.")
    if not topic.strip():
        raise ValueError("Write what you want to research.")
    return missions.start(f"Research this topic: {topic.strip()}\n\nSearch from different angles and read about {n} good sources in full. "
                          "Write a report in Markdown: the answer first, then the findings, where sources disagree, and a Sources list with links you really opened.",
                          kind="research", agent=a["id"])


@action
def stop_mission(id):
    missions.stop(id)


@action
def delete_mission(id):
    missions.stop(id)
    store.del_doc(id)


@action
def call_start(people, topic=""):
    return call.start(people, topic)


@action
def call_say(text):
    call.say(text)


@action
def call_toggle(id, what):
    call.toggle(id, what)


@action
def call_pause(on=True):
    call.pause(on)


@action
def call_ask(id):
    call.ask_one(id)


@action
def call_action(index):
    call.start_action(index)


@action
def call_listen():
    voice.call_listen()


@action
def call_end():
    return call.end()


# ---- code workspace ----
@action
def files():
    out = []
    for p in sorted(WORKSPACE.rglob("*")):
        rel = p.relative_to(WORKSPACE)
        if p.is_file() and not any(x.startswith(".") or x in ("node_modules", "__pycache__", "Screenshots") for x in rel.parts):
            out.append({"path": rel.as_posix(), "size": p.stat().st_size})
        if len(out) >= 300:
            break
    return out


def _ws(path):
    if not in_workspace(path):
        raise ValueError("Only files in the workspace can be opened here.")
    return _path(path)


@action
def read_code(path):
    p = _ws(path)
    if p.stat().st_size > 600_000:
        raise ValueError("This file is too large for the editor.")
    return p.read_text("utf-8")


@action
def save_code(path, content):
    p = _ws(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, "utf-8")
    return files()


@action
def run_code(content):
    with core.hold("executing", "Your code"):
        return system.run_python(content, 60, stopper.token())


@action
def write_code(request, content=""):
    a = agents.get("forge") or next((x for x in agents.active() if "code" in x["tools"]), None)
    if not a:
        raise ValueError("No agent for software was found.")
    helper = {**a, "tools": ["web"]}
    text = run_agent(helper, f"{request}\n\n" + (f"Current code:\n```\n{content}\n```\n\n" if content.strip() else "")
                     + "Reply with one short sentence about what you did, then the complete code in a single fenced code block.", stopper.token())
    import re
    m = re.search(r"```[\w+-]*\n(.*?)```", text, re.S)
    return {"code": m.group(1).rstrip() + "\n" if m else "", "note": re.sub(r"```.*?```", "", text, flags=re.S).strip()}


# ---- computer ----
@action
def computer():
    vol = None
    try:
        vol = system.volume()
    except Exception:
        pass
    return {"stats": system.stats(), "processes": system.processes(30), "volume": vol}


@action
def app_list():
    return [a["name"] for a in system.apps()]


def _inside(value):
    p = (WORKSPACE / str(value)).resolve()
    if not p.is_relative_to(WORKSPACE.resolve()):
        raise ValueError("This file is not in the workspace.")
    return p


@action
def computer_do(what, value=None):
    table = {"open": lambda: system.open_app(value), "close": lambda: system.close_app(value), "volume": lambda: system.volume(level=value),
             "mute": lambda: system.volume(mute=value), "power": lambda: system.power(value), "media": lambda: system.media(value),
             "screenshot": lambda: f"Saved {system.save_screenshot().name} in the workspace.",
             "folder": lambda: system.open_path(DATA if value == "data" else WORKSPACE), "file": lambda: system.open_path(_inside(value)), "url": lambda: system.open_url(value),
             "mic_settings": lambda: system.start_uri("ms-settings:privacy-microphone")}
    return table[what]()


@action
def browser_do(what, value=""):
    if what == "open":
        browser.open(value)
    elif what == "close":
        return browser.close()
    elif what == "read":
        browser.read()
    elif what == "task":
        a = next((x for x in agents.active() if "browser" in x["tools"]), None)
        if not a:
            raise ValueError("No active agent can use the browser.")
        return missions.start(value, kind="browser", agent=a["id"])


# ---- memory, schedule, phone, log ----
@action
def memory_add(text):
    if text.strip():
        store.run("INSERT INTO memory(ts,text,tag) VALUES(?,?,?)", time.time(), text.strip()[:500], "you")
    return memory_list()


@action
def memory_delete(id):
    store.run("DELETE FROM memory WHERE id=?", id)
    return memory_list()


@action
def memory_list():
    return store.all("SELECT * FROM memory WHERE tag NOT LIKE 'rule%' AND tag NOT LIKE 'lesson%' ORDER BY id DESC")


@action
def job_add(text, when, repeat, action):
    return scheduler.add(text, when, repeat, action)


@action
def job_delete(id):
    scheduler.delete(id)


@action
def phone_connect(token):
    return phone.connect(token)


@action
def phone_page(on):
    phone.remote.switch(on)
    return phone.status()


@action
def phone_page_renew():
    phone.remote.renew()
    return phone.status()


# ---- Claude and ChatGPT ----
@action
def connector_switch(on):
    connector.switch(bool(on))
    return connector.status()


@action
def connector_app(app, on=True):
    """One press: a key for the app, and AETHRON in its settings."""
    if app not in ("claude", "chatgpt", "claude-code"):
        raise ValueError("Unknown app.")
    if on:
        privacy.refuse("The connection with Claude and ChatGPT")
        if app != "claude-code":
            getattr(desktop_apps, app)(True)
        connector.app(app)
    else:
        if app != "claude-code":
            getattr(desktop_apps, app)(False)
        connector.end(app)
    return connector.status()


@action
def connector_end(id):
    if id in ("claude", "chatgpt"):
        return connector_app(id, False)
    connector.end(id)
    return connector.status()


@action
def connector_web(on):
    connector.web_open() if on else connector.web_close()
    return connector.status()


@action
def connector_address(url):
    connector.own_address(url)
    return connector.status()


@action
def places_key(key):
    """Google Places is optional. A wrong key is told at once."""
    key = str(key).strip()
    vault.set("google_places", key)
    if key:
        try:
            leads.google_places("restaurant", "Lahore, Pakistan", 1)
        except ValueError as e:
            vault.set("google_places", "")
            raise ValueError(str(e)) from None
    return bool(key)


@action
def leads_start(kind, city, count=20, site="any", must=None, offer="", extra=""):
    if not llm.order():
        raise ValueError("Add a free AI key on the API keys screen first.")
    kinds, places = [k.strip()[:80] for k in str(kind).split(",") if k.strip()][:4], [c.strip()[:80] for c in str(city).split(";") if c.strip()][:6]
    if not kinds or not places:
        raise ValueError("Say which kind of business and which city.")
    return leads.start({"kinds": kinds, "places": places, "count": max(1, min(100, int(count or 20))), "site": site if site in ("any", "without", "with") else "any",
                        "must": [m for m in must or [] if m in ("phone", "email", "whatsapp", "social")], "offer": str(offer)[:200], "extra": str(extra)[:300]})


@action
def search_key(key):
    vault.set("tavily", key)


@action
def whatsapp_connect(key):
    phone.whatsapp.connect(key)
    return phone.status()


@action
def whatsapp_unlink():
    phone.whatsapp.unlink()
    return phone.status()


@action
def phone_unlink():
    phone.unlink()


@action
def phone_ntfy(on):
    return phone.ntfy(on)


@action
def phone_test():
    sent = phone.send("AETHRON is connected. Updates will arrive here.")
    if not sent:
        raise ValueError("Nothing was sent. Link a phone first, or check the activity log.")
    return sent


@action
def log_list(level=""):
    rows = store.all("SELECT * FROM log ORDER BY id DESC LIMIT 400")
    return [r for r in rows if not level or r["level"] == level]


@action
def log_clear():
    store.run("DELETE FROM log")


@action
def finish_setup(changes):
    save_settings({**changes, "setup_done": True})


@action
def app_window(what):
    fn = window.get(what)
    if not fn:
        raise ValueError("This works in the desktop window only.")
    threading.Thread(target=fn, daemon=True).start()


@action
def sfx(name):
    voice.sfx(name)


__all__ = ["ACTIONS", "Path"]
