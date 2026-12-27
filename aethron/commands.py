"""Everyday voice commands in English, Roman Urdu and Urdu. No AI service and no key is needed for these.

Each rule returns what AETHRON says, or None so that the AI takes over."""
import ast
import operator
import random
import re
import threading
from datetime import datetime, timedelta
from urllib.parse import quote_plus

from . import system, tasks, web
from .bus import publish
from .config import settings, store

SCREENS = {
    "email": "email|emails|mail|mails|inbox|gmail screen", "social": "social|social media|social screen|posts screen", "security": "security|security screen|privacy|hipaa|data protection",
    "toolbox": "toolbox|tool box|tools|modes|timers|watch list|auzaar",
    "home": "home|main|main screen|command center|command centre|dashboard|hud", "chat": "chat|chats|conversation",
    "agents": "agents|agent|agent center|agents center|team members|workforce", "call": "team call|call|conference|meeting",
    "missions": "missions|mission|workflows", "reports": "reports|report|agent reports|work board|tasks|results", "video": "video|video studio|videos|video editor|video screen", "research": "research|research center", "code": "code|coding|coding assistant",
    "computer": "computer|computer control|system|pc control", "browser": "browser|browser automation", "memory": "memory|memories",
    "schedule": "schedule|scheduler|reminders|routines", "phone": "phone|mobile|phone link", "connections": "connections|connection screen|connected apps|connectors", "teams": "teams|my teams|team screen", "training": "training|training screen|skills", "check": "system check screen|check screen|diagnosis", "keys": "api keys|api key|keys|api",
    "voice": "voice|voice settings|microphone|accents", "activity": "activity|activity log|logs|log|history", "settings": "settings|setting|preferences"}
SCREEN_BY_NAME = {n: sid for sid, names in SCREENS.items() for n in names.split("|")}
NEEDS_WORD = {"email", "emails", "mail", "mails", "social", "security", "privacy", "hipaa", "video", "videos", "browser", "code", "computer", "phone", "connections", "connectors", "system", "call", "voice", "mobile", "main", "api", "log", "history", "tasks", "team members", "report", "results"}
SITES = {"youtube": "youtube.com", "google": "google.com", "gmail": "mail.google.com", "email": "mail.google.com", "facebook": "facebook.com",
         "github": "github.com", "whatsapp web": "web.whatsapp.com", "whatsapp": "web.whatsapp.com", "instagram": "instagram.com", "twitter": "x.com",
         "linkedin": "linkedin.com", "chatgpt": "chatgpt.com", "claude": "claude.ai", "maps": "maps.google.com", "google maps": "maps.google.com",
         "drive": "drive.google.com", "google drive": "drive.google.com", "netflix": "netflix.com", "daraz": "daraz.pk", "wikipedia": "wikipedia.org",
         "google docs": "docs.google.com", "google sheets": "sheets.google.com", "news": "news.google.com", "spotify": "open.spotify.com", "canva": "canva.com"}
URDU = {"کھولو": "kholo", "کھول دو": "kholo", "کھولیں": "kholo", "کھول": "kholo", "بند کرو": "band karo", "بند کر دو": "band karo", "بند کریں": "band karo",
        "چلاؤ": "chalao", "چلا دو": "chalao", "دکھاؤ": "dikhao", "دکھا دو": "dikhao", "تلاش کرو": "search karo", "سرچ کرو": "search karo",
        "آواز": "awaz", "والیوم": "volume", "زیادہ کرو": "zyada karo", "بڑھاؤ": "barhao", "کم کرو": "kam karo", "وقت کیا ہوا ہے": "time kya hai",
        "کیا وقت ہے": "time kya hai", "ٹائم کیا ہے": "time kya hai", "تاریخ کیا ہے": "date kya hai", "موسم": "mausam", "کا": "ka", "پر": "par", "کو": "ko",
        "سکرین": "screen", "اسکرین": "screen", "سکرین شاٹ": "screenshot", "لو": "lo", "یوٹیوب": "youtube", "گوگل": "google", "کروم": "chrome",
        "واٹس ایپ": "whatsapp", "فیس بک": "facebook", "ورڈ": "word", "ایکسل": "excel", "کیلکولیٹر": "calculator", "نوٹ پیڈ": "notepad", "ایجنٹس": "agents",
        "ایجنٹ": "agents", "سیٹنگز": "settings", "سیٹنگ": "settings", "ٹیم": "team", "کال": "call", "کرو": "karo", "رکو": "ruko", "رک جاؤ": "ruk jao",
        "لاہور": "lahore", "کراچی": "karachi", "اسلام آباد": "islamabad", "پشاور": "peshawar", "ملتان": "multan", "کمپیوٹر": "computer", "لاک": "lock",
        "گانا": "gana", "اگلا": "agla", "ہیلو": "hello", "شکریہ": "shukriya", "کیسے ہو": "kaise ho", "کون ہو": "kaun ho", "تم": "tum", "آپ": "aap"}
NAME = r"(?:aethron|ethron|athron|aithron|aetheron|etheron|atheron|aytheron|ath?ron|eathron|a throne|a thron|aythron|ethrone|athrone|ithron|aethon)"
ACCENTS = {"american": "en-US", "us": "en-US", "british": "en-GB", "uk": "en-GB", "english": "en-GB", "australian": "en-AU", "canadian": "en-CA",
           "irish": "en-IE", "indian": "en-IN", "pakistani": "en-IN", "south asian": "en-IN", "new zealand": "en-NZ", "south african": "en-ZA", "nigerian": "en-NG",
           "kenyan": "en-KE", "singapore": "en-SG", "singaporean": "en-SG", "filipino": "en-PH", "philippine": "en-PH", "hong kong": "en-HK", "tanzanian": "en-TZ",
           "urdu": "ur-PK", "hindi": "hi-IN"}
WMO = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "foggy", 48: "foggy", 51: "light drizzle", 53: "drizzle", 55: "drizzle", 61: "light rain",
       63: "rain", 65: "heavy rain", 71: "light snow", 73: "snow", 75: "heavy snow", 80: "showers", 81: "showers", 82: "heavy showers", 95: "thunderstorms", 96: "thunderstorms", 99: "thunderstorms"}
RULES = []


def rule(*patterns):
    def deco(fn):
        RULES.extend((re.compile(p + r"\Z"), fn) for p in patterns)
        return fn
    return deco


def strip_wake(text):
    return re.sub(rf"^\s*(?:(?:hey|hi|hello|ok|okay|hay|wake up|ہیلو|ہے)[\s,]+)?(?:{NAME}|ایتھرون|ایتھران)\b[\s,.!?:-]*", "", text, flags=re.I).strip()


def normalise(text):
    t = strip_wake(text).lower()
    for ur in sorted(URDU, key=len, reverse=True):
        t = t.replace(ur, " " + URDU[ur] + " ")
    t = re.sub(r"[^\w\s.%+*/x:'-]", " ", t.replace("’", "'"))
    t = re.sub(r"\s+", " ", t).strip(" .-")
    lead = r"^(?:please|can you|could you|would you|will you|kindly|zara|yaar|yar|acha|ok|okay|now|ab|just|jaldi se|jaldi|i want you to|i want to|mujhe|mujy|mujhay|you can|to)\s+"
    while re.match(lead, t):
        t = re.sub(lead, "", t, count=1)
    t = re.sub(r"\s+(?:please|now|jaldi|for me|yaar|yar|na|ji|sir)$", "", t)
    # one spelling for the verbs people say in many ways
    t = re.sub(r"\b(?:khol do|khol dein|khol dena|kholo na|khol|open kr do|open krdo|open kar do|open kardo|open karo|open kro|open krna|launch karo|start karo|kholna|kholein|khulo)$", "kholo", t)
    t = re.sub(r"\b(?:band kr do|band krdo|band kardo|band kar do|band kro|band karein|close karo|close kar do|close kardo|close krdo|bnd kro|bnd krdo)$", "band karo", t)
    t = re.sub(r"\b(?:chala do|chalado|chla do|chlao|play karo|play kar do|laga do|lagao)$", "chalao", t)
    t = re.sub(r"\b(?:dikha do|dikhado|dikhaen|show karo|show kro|le jao|par jao|pe jao)$", "dikhao", t)
    t = re.sub(r"\b(?:search kr do|search kro|search kar do|search krdo|search kardo|dhoondo|talash karo)$", "search karo", t)
    return t


# These work at any moment and never wait behind other work.
STOP_ALL = re.compile(
    r"(?:aethron )?(?:stop|halt|abort|cancel)(?: (?:it|this|that|now|here|please|everything|all|it all|all of it|working|(?:the |your |all )*(?:work|job|jobs|task|tasks|mission|missions|agents?|teams?)))?(?: now| please)?(?: aethron)?"
    r"|stop stop(?: stop)*|(?:bas )?(?:ruko|ruk|rukko|roko|rok do|rukiye|rukein|ruk ja|ruk jao|ruk jayein|ruk jaen)(?: ruko| zara| abhi| sab)?"
    r"|(?:sab kuch|sab|sara kaam|saray kaam|kaam|agents?|agents ko|sab agents|team|mission)(?: ko)? (?:stop|roko|rok do|rok dein|band karo|bandh karo|khatam karo|cancel karo|cancel|stop karo|stop kr do|stop kro|stop kar do)"
    r"|(?:stop|cancel) (?:karo|kro|kr do|krdo|kar do|kardo|ho jao|hojao)|(?:kaam|ye|yeh) (?:chhor|chor) do|rehne do|mat karo")
QUIET = re.compile(r"never ?mind|enough|that is enough|that's enough|quiet|be quiet|stop talking|shut up|chup|chup karo|chup ho jao|bas|bas karo|bas kro|khamosh")


def stop_kind(text):
    """'all' ends every job, 'quiet' ends the present answer only, '' is neither."""
    if len(text) > 60:
        return ""
    t = strip_wake(text).lower()
    for ur, roman in {"سب کچھ": "sab kuch", "سب": "sab", "کام": "kaam", "روک دو": "rok do", "روکو": "roko", "رک جاؤ": "ruk jao", "رکو": "ruko", "بند کرو": "band karo", "بس کرو": "bas karo", "بس": "bas", "چپ": "chup", "خاموش": "khamosh", "سٹاپ": "stop", "اسٹاپ": "stop"}.items():
        t = t.replace(ur, f" {roman} ")
    t = re.sub(r"\s+", " ", re.sub(r"[^\w\s']", " ", t)).strip()
    t = re.sub(r"^(?:(?:ok|okay|please|no|no no|yar|yaar|yr|acha|bhai|oye|hey|abhi|jaldi|just|aur|or|nahi|nh)\s+)+(?=\S)", "", t)
    t = re.sub(r"(?:\s+(?:yar|yaar|yr|bhai|please|plz))+$", "", t)
    return "all" if STOP_ALL.fullmatch(t) else "quiet" if QUIET.fullmatch(t) else ""


class Ctx:
    def __init__(self, lang):
        self.lang = lang

    def say(self, en, ur=None):
        want = settings["reply_language"]
        return ur if ur and (want in ("roman", "ur") or want == "auto" and self.lang != "en") else en


def show(screen):
    publish("ui", action="screen", screen=screen)


# ---- AETHRON's own screens -------------------------------------------------------------------
_names = "|".join(sorted(map(re.escape, SCREEN_BY_NAME), key=len, reverse=True))


@rule(r"(?:stop|end|close)(?: the| my)? (?:screen ?shar(?:e|ing)|sharing(?: my| the)? screen|sharing)", r"screen ?(?:share|sharing) (?:band|khatam|rok)(?: karo| kar do| do)?")
def _share_end(c, m):
    from .share import share
    share.stop()
    return c.say("I no longer see your screen.", "Ab mujhe aap ki screen nazar nahi aa rahi.")


@rule(r"(?:start |begin )?(?:screen ?shar(?:e|ing)|share(?: my| the)? screen|see my screen while we talk)", r"(?:meri )?screen ?(?:share|sharing) (?:karo|kar do|shuru karo|chalu karo|on karo|on)")
def _share_begin(c, m):
    from .share import share
    share.start(ai=True, screen="")
    return c.say("I see your screen now. Ask me anything about it. Say stop sharing to end it.", "Ab mujhe aap ki screen nazar aa rahi hai. Is ke bare mein kuch bhi poochein. Band karne ke liye kahein: screen share band karo.")


@rule(r"(?:play|show|replay|start)(?: me)?(?: the| your)? intro(?:duction)?(?: again)?", r"intro (?:dikhao|chalao|play karo|lagao|dobara chalao)")
def _intro(c, m):
    publish("ui", action="intro")
    return c.say("Watch this.", "Yeh lijiye.")


@rule(r"(?:run |do |start )?(?:a |the )?(?:system check|self check|diagnostics|check yourself|test everything)", r"(?:system|sab kuch|apna aap) check karo")
def _check(c, m):
    show("check")
    from .doctor import doctor
    doctor.start()
    return c.say("Checking every part now.", "Har cheez check kar raha hoon.")


@rule(r"(?:ask |tell )?team (?P<n>[\w ]{2,40}?)(?: ko)?\s*(?::|, | ko bolo | to )\s*(?P<t>.{6,})")
def _team(c, m):
    from .teams import teams
    if not teams.find(m["n"]):
        return None
    got = teams.work(m["n"], m["t"])
    return c.say(f"The {got['team_name']} team is on it.", f"{got['team_name']} team ne kaam shuru kar diya.")


@rule(r"(?:continue|resume|finish|go on with)(?: the| my| our)? (?:last|previous|unfinished|old|yesterday'?s?) (?:work|task|mission|job)", r"(?:pichla|purana|last|adhoora) (?:wala )?(?:kaam|task) (?:jari rakho|continue karo|mukammal karo|poora karo|shuru karo|karo)")
def _resume(c, m):
    from .missions import missions
    got = missions.resume()
    return c.say(f"Going on with: {got['title']}", f"Yeh kaam aage barha raha hoon: {got['title']}")


# ---- the lock ----
@rule(r"lock (?:yourself|aethron|the app)", r"(?:apne ap ko |apne aap ko |aethron ko )lock (?:karo|kar do|kro)")
def _lock(c, m):
    from . import privacy
    from .config import vault
    if not vault.get("pin"):
        show("security")
        return c.say("Set a PIN first, here on the Security screen.", "Pehle yahan Security screen par PIN lagayein.")
    privacy.lock()
    return c.say("Locked.", "Lock ho gaya.")


# ---- the toolbox ----
@rule(r"(?:start |begin |turn on |switch to |set |activate )?(?P<n>[\w ]{2,30}?) (?:mode|setup|mod)(?: on| chalu| lagao| on karo| chalu karo| lagao| laga do| karo| kar do| shuru karo| chalao)?")
def _work_mode(c, m):
    from .modes import modes
    from .training import training
    if not modes.find(m["n"]) or training.match(m[0]):               # what the user taught comes first
        return None
    got = modes.start(m["n"])
    return c.say(got, got)


@rule(r"(?:turn off|end|stop|exit|leave)(?: the)?(?: work| [\w]+)? mode", r"(?:[\w]+ )?mode (?:off|band)(?: karo| kar do)?")
def _mode_off(c, m):
    from .modes import modes
    return modes.stop() if modes.active else None


@rule(r"(?:cancel|stop|delete)(?: the| my| all)?(?: the)? timers?", r"timers? (?:band|cancel|khatam)(?: karo| kar do)?")
def _timer_off(c, m):
    from .timers import timers
    k = timers.cancel()
    return c.say("The timer is off." if k else "No timer is running.", "Timer band kar diya." if k else "Koi timer nahi chal raha.")


@rule(r"(?:clean|clean up|clear|tidy)(?: my| the)? (?:computer|pc|laptop|disk|junk|temp files?|cache)", r"(?:computer|pc|laptop|disk) (?:saaf|safai|clean)(?: karo| kar do)?", r"(?:junk|temp|kachra) (?:saaf|clean|delete) karo")
def _tidy(c, m):
    from . import upkeep
    show("toolbox")
    r = upkeep.scan()
    if r["total"] < 2e6:
        return c.say("There is hardly anything to clear.", "Saaf karne ko kuch khaas nahi hai.")
    return c.say(f"{upkeep.human(r['total'])} can be cleared. Choose on the screen what goes.", f"{upkeep.human(r['total'])} saaf ho sakta hai. Screen par chunein ke kya hatana hai.")


@rule(r"(?:check|scan|test)(?: my| the)? (?:network|wifi|wi-fi|internet|internet speed|connection|security)", r"(?:network|wifi|internet|net|security)(?: ki| ka)?(?: speed)? (?:check|scan|test)(?: karo| kar do)?")
def _netcheck(c, m):
    from . import upkeep
    show("toolbox")
    r = upkeep.network()
    bad = [x["text"] for x in r["notes"] if x["bad"]]
    en = f"Score {r['score']} of 100." + (f" Download {r['speed']} megabits per second." if r["speed"] else "") + (" " + " ".join(bad[:2]) if bad else " Nothing risky was found.")
    return c.say(en, f"Score 100 mein se {r['score']}." + (f" Download speed {r['speed']} megabit." if r["speed"] else "") + (" " + " ".join(bad[:2]) if bad else " Koi khatra nahi mila."))


@rule(r"(?:boost|speed up|optimi[sz]e)(?: my| the)? (?:computer|pc|laptop|system)", r"(?:overdrive|turbo)(?: on)?", r"(?:computer|pc|laptop|system) (?:tez|fast) karo")
def _boost(c, m):
    from . import upkeep
    return upkeep.boost()


@rule(r"(?:start |begin )?(?:record|recording)(?: the| this| my| a)? ?(?:meeting|conversation|lecture|class)?(?: recording)?", r"(?:meeting|lecture|class)(?: ki)? (?:record|recording|note|notes)(?: karo| shuru karo| lo| banao)?")
def _record(c, m):
    if not re.search("meeting|lecture|class|conversation", m[0]):
        return None
    from .minutes import minutes
    minutes.start()
    return c.say("I am recording now. Please tell everyone in the room. Say stop recording when it ends.", "Recording shuru hai. Sab ko bata dein. Khatam hone par kahein: recording band karo.")


@rule(r"(?:stop|end|finish)(?: the| this)? (?:recording|meeting recording|meeting)", r"(?:meeting )?recording (?:band|khatam|stop)(?: karo| kar do)?")
def _record_end(c, m):
    from .minutes import minutes
    if not minutes.on:
        return None
    minutes.stop()
    return c.say("The recording has ended. I am writing the minutes.", "Recording band. Main meeting ke notes likh raha hoon.")


@rule(r"(?:guard|protect|watch)(?: my| the) (?:computer|pc|laptop)", r"(?:start |turn on )?(?:the )?(?:guard|sentry)(?: mode)?(?: on)?", r"(?:computer|pc|laptop)(?: ki| ka)? (?:nigrani|nigarani|hifazat|pehra)(?: karo| do)?")
def _guard_on(c, m):
    from .guard import GRACE, guard
    guard.start()
    return c.say(f"The guard starts in {GRACE} seconds. If someone touches the computer, I lock it and tell your phone.", f"{GRACE} second mein pehra shuru. Kisi ne computer chhua to lock kar ke aap ke phone par bata doonga.")


@rule(r"(?:stop|end|turn off)(?: the)? (?:guard|sentry)(?: mode)?", r"(?:guard|sentry|nigrani|nigarani|pehra)(?: mode)? (?:off|band|khatam)(?: karo| kar do)?", r"i am back|i'm back|main wapas aa gaya|main aa gaya")
def _guard_off(c, m):
    from .guard import guard
    if not guard.on and "guard" not in m[0]:
        return None
    guard.stop()
    return c.say("The guard is off.", "Pehra khatam.")


LOOKS = {"command": "gold", "warp": "azure", "radar": "emerald", "mandala": "violet", "titan": "arc", "simple": "arc", "gyro": "arc", "orbit": "arc", "reactor": "gold", "galaxy": "violet", "crystal": "ice", "neural": "emerald", "vortex": "crimson", "city": "solar", "helix": "rose", "planet": "teal", "cube": "azure", "pulse": "lime"}
SAID = {"jarvis": "command", "robot": "titan", "machine": "titan", "minimal": "simple", "sada": "simple", "saada": "simple", "commander": "command", "earth": "planet", "globe": "planet", "world": "planet", "dna": "helix", "hypercube": "cube", "chehra": "titan", "face": "titan", "rings": "gyro", "gyroscope": "gyro", "shehr": "city", "eye": "city", "wave": "pulse"}
COLOURS = {"blue": "arc", "neela": "arc", "gold": "gold", "golden": "gold", "yellow": "gold", "green": "emerald", "sabz": "emerald", "red": "crimson", "laal": "crimson", "lal": "crimson", "purple": "violet", "violet": "violet", "white": "ice", "orange": "solar", "pink": "rose", "gulabi": "rose", "teal": "teal", "azure": "azure", "lime": "lime"}


@rule(r"(?:change|switch|next|new)(?: the| your)? (?:look|looks|design|theme|style)(?: to(?: the)? (?P<n>\w+))?", r"(?P<n>orbit|reactor|galaxy|crystal|neural|vortex)(?: look| mode| theme| wala look)?(?: lagao| chalao| karo| on)?",
      rf"(?P<n>{'|'.join([*LOOKS, *SAID])}) (?:look|mode|theme|wala look|lagao|chalao)(?: lagao| chalao| karo| on)?",
      rf"(?:play|put on|set|open|show)(?: me)?(?: the)? (?P<n>{'|'.join([*LOOKS, *SAID])}) (?:look|mode|theme|wala look)",
      r"(?:look|design|theme) (?:badlo|change karo|badal do)", r"looks dikhao|show (?:me )?(?:the )?looks")
def _look(c, m):
    n = m.groupdict().get("n")
    n = SAID.get(n, n)
    if n in COLOURS:
        return _paint(n)
    if "dikhao" in m[0] or m[0].startswith("show"):
        publish("ui", action="looks")
        return c.say("Take your pick.", "Pasand kar lein.")
    if n and n not in LOOKS:
        return None
    names = list(LOOKS)
    n = n or names[(names.index(settings["look"]) + 1) % len(names) if settings["look"] in names else 0]
    settings.update({"look": n, "theme": LOOKS[n]})
    publish("settings", settings=settings.data)
    return c.say(f"{n.capitalize()}.", f"{n.capitalize()} look laga diya.")


def _paint(n):
    settings.update({"theme": COLOURS[n]})
    publish("settings", settings=settings.data)
    return f"{n.capitalize()} it is."


@rule(rf"(?:make (?:it|yourself) |turn |change (?:the )?colou?r to )?(?P<n>{'|'.join(COLOURS)})(?: colou?r| theme| rang)?(?: karo| lagao| kar do)?")
def _colour(c, m):
    return _paint(m["n"]) if len(m[0].split()) > 1 else None


@rule(rf"(?:open|show|show me|go to|goto|switch to|take me to|display|launch|start)(?: the| my)? (?P<n>{_names})(?P<w> screen| page| panel| tab| window)?",
      rf"(?P<n>{_names})(?P<w> screen| page| wali screen| ka page| panel)?(?: ko| par| pe)? (?:kholo|dikhao)", rf"(?P<n>{_names})(?P<w> screen| page| panel)")
def _screen(c, m):
    n = m["n"]
    if n in NEEDS_WORD and not m["w"]:
        return None
    show(SCREEN_BY_NAME[n])
    label = {"home": "Command centre", "call": "Team call", "keys": "API keys", "check": "System check"}.get(SCREEN_BY_NAME[n], SCREEN_BY_NAME[n].capitalize())
    return c.say(f"{label}.", f"{label} screen khol di.")


@rule(r"(?:next screen|next page|agli screen)(?: dikhao| kholo)?", r"(?:previous|last) (?:screen|page)", r"(?:pichli screen)(?: dikhao| kholo)?")
def _step(c, m):
    publish("ui", action="step", by=-1 if re.search("previous|last|pichli", m[0]) else 1)
    return c.say("Here it is.", "Yeh lijiye.")


@rule(r"(?:go )?back", r"wapas(?: jao| chalo)?", r"go home", r"home")
def _home(c, m):
    show("home")
    return c.say("Command centre.", "Main screen.")


@rule(r"(?:go |enter |make it |open )?full ?screen(?: mode)?(?: karo| kar do| kholo)?", r"exit full ?screen", r"full ?screen (?:band karo|off)", r"leave full ?screen")
def _full(c, m):
    publish("ui", action="fullscreen", on=not re.search("exit|band|off|leave", m[0]))
    return c.say("Done.", "Ho gaya.")


@rule(r"(?:go to sleep|sleep now|hide|hide yourself|minimize yourself|stand ?by|so jao|chup jao|background main jao|background mein jao|chale jao)")
def _sleep(c, m):
    publish("ui", action="hide")
    return c.say("Standing by. Call me when you need me.", "Theek hai, main background mein hoon. Zaroorat ho to awaz dein.")


@rule(r"(?:mute|turn off|switch off|disable) (?:the |your |my )?(?:mic|microphone|listening)", r"(?:mic|microphone) (?:off|mute|band karo)", r"stop listening", r"sunna band karo", r"mat suno")
def _mic_off(c, m):
    from .voice import voice
    voice.mute_mic(True)
    return c.say("Microphone muted. Press the microphone button or Control Alt A when you want me again.", "Mic mute kar diya. Dobara ke liye mic button ya Control Alt A dabayein.")


@rule(r"(?:mute yourself|mute your voice|voice off|stop speaking|do not speak|don't speak|be silent|silent mode|(?:apni )?(?:awaz|voice) mute karo|khamosh ho jao|chup raho|bolna band karo)")
def _voice_off(c, m):
    from .voice import voice
    voice.mute_voice(True)
    return c.say("I will answer on the screen only.", "Ab main sirf screen par jawab doonga.")


@rule(r"(?:unmute yourself|unmute your voice|voice on|speak again|start speaking|you can speak|bolo|dobara bolo|bolna shuru karo|(?:apni )?(?:awaz|voice) on karo)")
def _voice_on(c, m):
    from .voice import voice
    voice.mute_voice(False)
    return c.say("My voice is back.", "Ji, awaz wapas aa gayi.")


# ---- talk ------------------------------------------------------------------------------------
@rule(r"(?:hello|hi|hey|salam|assalam o alaikum|assalamualaikum|as salam o alaikum|aoa)(?: there)?")
def _hello(c, m):
    if "sal" in m[0] or m[0] == "aoa":
        return "Walaikum assalam! Hukm karein." if c.lang != "en" else "Wa alaikum assalam. What shall we do?"
    return c.say(random.choice(["Hello. What shall we do?", "I am here. Go ahead."]), "Ji, boliye. Kya karna hai?")


@rule(r"(?:who are you|what are you|what is your name|what's your name|introduce yourself|tum kaun ho|aap kaun (?:ho|hain)|apna (?:taaruf|introduction) (?:do|karwao|karao))")
def _who(c, m):
    from .agents import agents
    n = len(agents.active())
    return c.say(f"I am AETHRON, your personal artificial intelligence. I run this computer for you and lead a team of {n} agents.",
                 f"Main AETHRON hoon, aap ka personal AI assistant. Yeh computer sambhalta hoon aur {n} agents ki team chalata hoon.")


@rule(r"(?:how are you|how are you doing|kaise ho|kaisay ho|aap kaise (?:ho|hain)|tum kaise ho|kya haal hai)")
def _how(c, m):
    s = system.stats()
    return c.say(f"Running well. The processor is at {s['cpu']:.0f} percent and I am ready.", f"Bilkul theek. Processor {s['cpu']:.0f} percent par hai aur main tayyar hoon.")


@rule(r"(?:thanks|thank you|thank you very much|great|well done|good job|shukriya|shabash|bohat acha|zabardast)")
def _thanks(c, m):
    return c.say("Always a pleasure.", "Hamesha haazir.")


@rule(r"(?:help|what can you do|what can i say|commands|show commands|voice commands|kya kar sakte ho|kya kya kar sakte ho|tum kya kar sakte ho|aap kya kar sakte hain)")
def _help(c, m):
    show("voice")
    return c.say("I can open and close apps, search the web, play music, control sound and windows, set reminders, check the weather, run my agents and much more. The list is on your screen.",
                 "Main apps khol aur band kar sakta hoon, search, gane, awaz, windows, reminders, mausam aur apne agents ka kaam sambhalta hoon. Poori list screen par hai.")


# ---- time and status ----------------------------------------------------------------------------
@rule(r"(?:what time is it|what's the time|what is the time|tell me the time|time|current time|time (?:kya|kia) (?:hai|ho raha hai|hua hai)|time batao|kitne baje hain|kya time (?:hai|hua hai|ho raha hai))")
def _time(c, m):
    t = datetime.now().strftime("%I:%M %p").lstrip("0")
    return c.say(f"It is {t}.", f"Abhi {t} hue hain.")


@rule(r"(?:what (?:day|date) is it(?: today)?|what is (?:the|today's) date|what's (?:the|today's) date|date|today's date|aaj (?:kya|kia|kaun sa) (?:din|date) hai|date (?:kya|kia) hai|aaj kya tareekh hai)")
def _date(c, m):
    d = datetime.now()
    return c.say(f"Today is {d:%A, %B} {d.day}, {d.year}.", f"Aaj {d:%A}, {d.day} {d:%B} {d.year} hai.")


@rule(r"(?:my |the |give me (?:the |a |my )?|daily |morning )?(?:briefing|brief|update)(?: me)?(?: do| dein| dedo| sunao)?", r"brief me", r"(?:aaj ki|aj ki|taza) (?:khabrein|khabren|khabar|update|updates)(?: sunao| batao| do)?", r"(?:stock|stock market|stock exchange|dollar|currency|psx)(?: ka| ki)?(?: rate| price| update| haal)?(?: kya hai| batao| today)?")
def _briefing(c, m):
    from . import briefing
    if not settings["city"].strip():
        show("settings")
        return c.say("Tell me your city first: Settings, You, City.", "Pehle apna sheher set karein: Settings, You, City.")
    items = briefing.gather(9)
    if re.search("stock|psx", m[0]):
        items = [i for i in items if i["id"] == "market"]
    elif re.search("dollar|currency", m[0]):
        items = [i for i in items if i["id"] == "money"]
    return briefing.words(items, "en" if c.lang == "en" else "roman") or c.say("The sources did not answer just now.", "Abhi koi source jawab nahi de raha.")


@rule(r"(?:when|whenever) i say (?P<p>.{4,60}?),? (?:then )?(?P<s>(?:do|open|make|write|send|start|find|search|tell|run|check|play|close|create|prepare|give|show)\b.{3,})", r"(?:jab|jb) (?:main|me|mein) (?:kahun|kahoon|bolun|boloon) (?P<p>.{4,60}?),? (?:to|tu|tab) (?P<s>.{5,})")
def _teach(c, m):
    from .training import training
    s = training.save_skill({"name": m["p"].strip(" ,").capitalize(), "phrases": [m["p"].strip(" ,")], "steps": m["s"]})
    return c.say(f"Learned. When you say {s['phrases'][0]}, I will do it.", f"Seekh liya. Jab aap {s['phrases'][0]} kahenge, main yeh kar doonga.")


@rule(r"(?:system status|status|status report|computer status|system (?:ka|ki) (?:status|haal)|computer ka haal|how is my computer|check my computer)(?: batao| dikhao)?")
def _status(c, m):
    s = system.stats()
    bat = f", battery {s['battery']} percent" if s["battery"] is not None else ""
    return f"Processor at {s['cpu']:.0f} percent, memory at {s['ram']:.0f} percent, disk {s['disk']:.0f} percent full{bat}."


@rule(r"(?:battery|battery status|how much battery(?: is left)?|battery (?:kitni|kitna) (?:hai|bachi hai|reh gayi hai))")
def _battery(c, m):
    s = system.stats()
    if s["battery"] is None:
        return c.say("This computer has no battery.", "Is computer mein battery nahi hai.")
    return c.say(f"Battery at {s['battery']} percent{', charging' if s['charging'] else ''}.", f"Battery {s['battery']} percent hai{', charge ho rahi hai' if s['charging'] else ''}.")


@rule(r"(?:what are (?:the|my|your) agents doing|agents (?:kya|kia) kar (?:rahe|rhy|rahay) (?:hain|hai|hen)|agent status|agents status|who is working|kaun kaam kar raha hai|kon kaam kar raha hai|kaun sa agent (?:kya )?kaam kar raha hai)")
def _agents(c, m):
    from .agents import agents
    show("home")
    run = tasks.running()
    if not run:
        return c.say(f"All {len(agents.active())} agents are free.", f"Saare {len(agents.active())} agents free hain.")
    show("reports")
    parts = [f"{(agents.get(t['agent']) or {'name': t['agent']})['name']}: {t['title'][:70]}" for t in run[:4]]
    return c.say(f"{len(run)} at work. ", f"{len(run)} agents kaam par hain. ") + ". ".join(parts) + "."


# ---- sound, screen, power -------------------------------------------------------------------------
@rule(r"(?:set |make )?(?:the )?(?:volume|sound|awaz) (?:to |at |ko )?(?P<n>\d{1,3})(?: ?%| percent| par)?(?: karo| kar do| set karo)?")
def _vol(c, m):
    return f"Volume {system.volume(level=min(100, int(m['n'])))['level']} percent."


@rule(r"(?:turn |make )?(?:the |it )?(?:volume|sound|awaz)? ?(?P<d>up|down|louder|quieter|higher|lower|barhao|zyada karo|tez karo|oonchi karo|kam karo|kam kar do|halki karo|ahista karo)", r"(?P<d>increase|decrease|raise|lower|reduce) (?:the )?(?:volume|sound)")
def _vol_step(c, m):
    if m[0] in ("up", "down", "higher", "lower", "zyada karo", "kam karo", "kam kar do"):
        return None
    up = m["d"] in ("up", "louder", "higher", "barhao", "zyada karo", "tez karo", "oonchi karo", "increase", "raise")
    return f"Volume {system.volume(change=15 if up else -15)['level']} percent."


@rule(r"(?:mute|mute (?:it|sound|volume|karo|kar do)|awaz band karo|sound off)")
def _mute(c, m):
    system.volume(mute=True)
    return c.say("Muted.", "Awaz band.")


@rule(r"(?:unmute|unmute (?:it|sound|karo)|awaz (?:kholo|chalao|on karo)|sound on)")
def _unmute(c, m):
    system.volume(mute=False)
    return c.say("Sound is on.", "Awaz khol di.")


@rule(r"(?:set )?(?:the )?(?:screen )?brightness (?:to |at |ko )?(?P<n>\d{1,3})(?: ?%| percent)?(?: karo| kar do)?", r"(?:turn )?(?:the )?(?:screen )?brightness (?P<d>up|down|barhao|zyada karo|kam karo)", r"(?P<d>increase|decrease|reduce) (?:the )?(?:screen )?brightness")
def _bright(c, m):
    g = m.groupdict()
    lv = system.brightness(level=int(g["n"])) if g.get("n") else system.brightness(change=20 if g["d"] in ("up", "barhao", "zyada karo", "increase") else -20)
    return f"Brightness {lv} percent."


@rule(r"(?P<a>pause|play|resume|stop) (?:the )?(?:music|song|video|media)", r"(?P<a>next|previous|skip)(?: the)?(?: song| track| video)?", r"(?:gana|music|video) (?P<a>roko|rok do|band karo|chalao)", r"(?P<a>agla|pichla) (?:gana|song)(?: chalao)?")
def _media(c, m):
    a = m["a"]
    act = "next" if a in ("next", "skip", "agla") else "previous" if a in ("previous", "pichla") else "play"
    system.media(act)
    return c.say({"next": "Next one.", "previous": "Previous one."}.get(act, "Done."), "Ho gaya.")


@rule(r"(?:take (?:a )?)?screen ?shot(?: lo| le lo| lay lo| karo)?", r"capture (?:the |my )?screen")
def _shot(c, m):
    p = system.save_screenshot()
    return c.say(f"Screenshot saved as {p.name} in your workspace.", f"Screenshot le liya, workspace mein {p.name} ke naam se.")


@rule(r"(?:lock|lock (?:the |my |this )?(?:computer|pc|laptop|screen)|(?:computer|pc|laptop|screen) lock(?: karo| kar do)?)")
def _lock(c, m):
    system.power("lock")
    return c.say("Locked.", "Lock kar diya.")


@rule(r"(?P<a>shut ?down|restart|reboot|turn off|sleep) (?:the |my |this )?(?:computer|pc|laptop|system)", r"(?:computer|pc|laptop|system) (?P<a>shut ?down|restart|band|sleep)(?: karo| kar do)?")
def _power(c, m):
    from .tools import execute
    a = {"restart": "restart", "reboot": "restart", "sleep": "sleep"}.get(m["a"], "shutdown")
    r = execute("power", {"action": a}, "AETHRON", ["system"])
    return c.say("Cancelled.", "Theek hai, nahi kiya.") if "did not approve" in r else r.removeprefix("FAILED: ")


@rule(r"(?:cancel|stop) (?:the )?(?:shutdown|restart)", r"(?:shutdown|restart) cancel(?: karo)?")
def _cancel_power(c, m):
    return system.power("cancel")


@rule(r"(?:turn |switch )?(?P<v>on|off) (?:the )?(?P<n>wi ?-?fi|bluetooth|dark mode)", r"(?:turn |switch )?(?:the )?(?P<n>wi ?-?fi|bluetooth|dark mode) (?:ko )?(?P<v>on|off|band|chalu)(?: karo| kar do| krdo| kr do)?", r"(?P<n>wi ?-?fi|bluetooth) (?P<v>band|chalu) (?:karo|kar do|krdo)")
def _switch(c, m):
    from .tools import execute
    n, v = re.sub(r"[ -]", "", m["n"]) if m["n"].startswith("wi") else m["n"], {"band": "off", "chalu": "on"}.get(m["v"], m["v"])
    return execute("system_setting", {"name": n, "value": v}, "Sentinel", ["system"]).removeprefix("FAILED: ")


@rule(r"(?:sort|organi[sz]e|clean up|tidy) (?:up )?(?:my |the )?(?P<f>downloads?|desktop|documents)(?: folder)?", r"(?P<f>downloads?|desktop|documents)(?: folder)?(?: ko)? (?:saaf|saf|organi[sz]e|sort|tarteeb)(?: karo| kar do| krdo| do)?")
def _tidy(c, m):
    from .tools import execute
    return execute("file_job", {"action": "organise", "path": {"download": "Downloads", "downloads": "Downloads", "desktop": "Desktop"}.get(m["f"], "Documents")}, "Sentinel", ["files"]).removeprefix("FAILED: ")


# ---- apps, windows, web -------------------------------------------------------------------------------
@rule(r"(?:minimi[sz]e (?:all|everything|all windows)|show (?:the )?desktop|sab minimize karo|desktop dikhao)")
def _desktop(c, m):
    system.show_desktop()
    return c.say("Desktop.", "Desktop saamne hai.")


@rule(r"(?P<a>minimi[sz]e|maximi[sz]e|switch to|focus) (?P<n>[\w .+-]{2,40})")
def _window(c, m):
    a = "focus" if m["a"] in ("switch to", "focus") else re.sub("ise$", "ize", m["a"])
    try:
        system.window_action(m["n"], a)
    except ValueError as e:
        return str(e) if a != "focus" else None
    return c.say("Done.", "Ho gaya.")


@rule(r"(?:how many|kitni|kitne|which) (?:screens?|monitors?)(?: are connected| do i have| hain| hai| lagi hain| lage hain| connected hain)?", r"(?:check|show|dekho) (?:my |the )?(?:screens|monitors)", r"(?:monitors?|screens) check karo")
def _screens(c, m):
    rows = system.monitors()
    if len(rows) == 1:
        return c.say("One screen is connected.", "Aik hi screen connected hai.")
    return c.say(f"{len(rows)} screens are connected. ", f"{len(rows)} screens connected hain. ") + ", ".join(f"{x['width']} by {x['height']}{' main' if x['main'] else ''}" for x in rows) + "."


@rule(r"(?:move|send|take|put|shift) (?:the |my )?(?P<n>[\w .+-]{2,40}?)(?: window)? (?:to|on|onto) (?:the |my )?(?P<s>other|second|first|main|left|right|external|laptop|big|\d) (?:screen|monitor|display)",
      r"(?P<n>[\w .+-]{2,40}?)(?: ko)? (?P<s>doosri|dusri|pehli|main|laptop|second|other|left|right) (?:wali )?(?:screen|monitor|display) (?:par|pe|per) (?:le jao|lay jao|bhejo|karo|kro|kar do|dikhao)")
def _to_screen(c, m):
    n = "" if m["n"] in ("it", "this", "this window", "isko", "is", "ye", "yeh") else m["n"]
    out = system.move_window("AETHRON" if n in ("yourself", "aethron", "khud", "apne aap") else n, "other" if m["s"] in ("other", "doosri", "dusri", "second") and len(system.monitors()) == 2 else m["s"])
    return c.say(out.split(":")[0] + ".", "Doosri screen par le gaya.")


@rule(r"(?:close|quit|exit) (?:all of |all |the whole |whole |entire |complete )(?:the |my )?(?P<n>chrome|google chrome|edge|microsoft edge|firefox|brave|opera|browser)(?: completely| windows)?", r"(?:poora|pora|pura|sara|saara) (?P<n>chrome|edge|firefox|brave|opera|browser) band karo")
def _close_all(c, m):
    app = system.find_app(m["n"])
    return system.close_window(m["n"], app["name"] if app else "", everything=True)


@rule(r"close (?:this |the |that |my |last )?tab", r"(?:ye |yeh |is |apna |last )?(?:wala )?tab(?: ko)? band karo", r"close (?:the )?(?P<n>[\w .+-]{2,40}?) tab", r"(?P<n>[\w .+-]{2,40}?)(?: ka| wala)? tab(?: ko)? band karo")
def _close_tab(c, m):
    from .tabs import tabs
    n = m.groupdict().get("n")
    out = tabs.close(n) if n else tabs.close_mine()
    return out or c.say("I found no such tab, so nothing was closed.", "Aisa koi tab nahi mila, is liye kuch band nahi kiya.")


@rule(r"(?:close|quit|exit|end) (?:the )?(?P<n>[\w .+-]{2,40}?)(?: app| window| program)?", r"(?P<n>[\w .+-]{2,40}?)(?: ko)? band karo")
def _close(c, m):
    if m["n"] in ("yourself", "aethron", "it", "this", "isko", "is"):
        return None
    app = system.find_app(m["n"]) if m["n"] not in SITES or m["n"].startswith("whatsapp") else None
    return system.close_window(m["n"], app["name"] if app else "")


@rule(r"(?:play|chalao) (?P<q>.+?)(?: on youtube| from youtube)?", r"(?:youtube par |youtube pe )?(?P<q>.+?)(?: youtube par| youtube pe| on youtube)?(?: gana| song)? chalao")
def _play(c, m):
    q = re.sub(r"^(?:the |a |some |youtube par |youtube pe )", "", m["q"]).strip()
    if system.find_app(q) and "youtube" not in m[0]:
        system.open_app(q)
        return c.say(f"Opening {q}.", f"{q} khol raha hoon.")
    system.open_url(web.youtube(q))
    return c.say(f"Playing {q} on YouTube.", f"YouTube par {q} chala raha hoon.")


@rule(r"(?:search for|search|google|look up) (?!par |pe )(?P<q>.+?)(?: (?:on|in) (?P<w>google|youtube|wikipedia|daraz))?", r"(?P<w>google|youtube|wikipedia|daraz) (?:par|pe) (?P<q>.+?)(?: search karo)", r"(?P<q>.+?) (?:search karo|google karo)", r"search (?P<w>google|youtube|wikipedia|daraz) for (?P<q>.+)")
def _search(c, m):
    q, w = re.sub(r"^(?:for|google for|the web for) ", "", m["q"]), m.groupdict().get("w") or "google"
    if len(q.split()) > 14:
        return None
    base = {"google": "https://www.google.com/search?q=", "youtube": "https://www.youtube.com/results?search_query=",
            "wikipedia": "https://en.wikipedia.org/w/index.php?search=", "daraz": "https://www.daraz.pk/catalog/?q="}[w]
    system.open_url(base + quote_plus(q))
    return c.say(f"Here is {q} on {w.capitalize()}.", f"{w.capitalize()} par {q} dhoond diya.")


@rule(r"(?:open|launch|start|run|go to)(?: the| my| up)? (?P<n>[\w .+-]{2,40}?)(?: app| website| site)?", r"(?P<n>[\w .+-]{2,40}?)(?: ko| app)? (?:kholo|chalao)")
def _open(c, m):
    n = m["n"].strip()
    if re.search(r" (?:and|then|aur|phir) ", n):              # more than opening: the agents do it
        return None
    if n in ("windows settings", "computer settings", "pc settings"):
        system.start_uri("ms-settings:")
    elif re.fullmatch(r"[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|pk|io|ai|edu|gov|co)(?:/[\w./-]*)?", n):
        system.open_url(n)
    elif system.find_app(n):
        n = system.find_app(n)["name"]
        system.open_app(n)
    elif n in SITES:
        system.open_url(SITES[n])
    elif not m[0].startswith("run ") and len(n.split()) <= 3 and not re.search(r"\b(?:file|folder|report|document|email|heart|mind|the|my)\b", n):
        return c.say(f"I could not find an app called {n}. Is it installed?", f"{n} naam ki app nahi mili. Kya yeh install hai?")
    else:
        return None
    return c.say(f"Opening {n}.", f"{n} khol raha hoon.")


# ---- information ------------------------------------------------------------------------------------------
@rule(r"(?:what is the |what's the |how is the |how's the |tell me the )?weather(?: like)?(?: today)?(?: (?:in|for|at|of) (?P<p>[\w .'-]{2,40}?))(?: today)?", r"(?P<p>[a-z .'-]{2,40}?) (?:ka|ki|mein|main) (?:mausam|weather)(?: kaisa hai| kya hai| batao| dikhao)?")
def _weather(c, m):
    w = web.weather(m["p"].replace("aaj ", "").strip())
    cur, d = w["current"], w["daily"]
    desc, rain = WMO.get(cur["weather_code"], "changing"), d["precipitation_probability_max"][0]
    return f"{w['place'].split(',')[0]}: {cur['temperature_2m']:.0f} degrees and {desc}. High {d['temperature_2m_max'][0]:.0f}, low {d['temperature_2m_min'][0]:.0f}, chance of rain {rain or 0} percent."


OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Mod: operator.mod, ast.USub: operator.neg}


def calculate(expr):
    def go(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            return OPS[type(n.op)](go(n.left), go(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in OPS:
            return OPS[type(n.op)](go(n.operand))
        raise ValueError
    return go(ast.parse(expr, mode="eval").body)


@rule(r"(?:calculate|what is|what's|how much is|kitna hai|hisab karo)? ?(?P<e>[\d.]+(?: ?(?:%|percent|\+|-|\*|x|/|plus|minus|times|multiplied by|into|zarb|divided by|over|taqseem|of|jama|manfi) ?[\d.]*)+)(?: (?:kitna|kitne|kitni) (?:hota hai|hai|hua|hote hain|banta hai))?(?: kya hai)?")
def _math(c, m):
    e = m["e"]
    e = re.sub(r"(?:percent|%) of", "/100*", e)
    for a, b in ((r"multiplied by|times|into|zarb|\bx\b|(?<=\d)x(?=\d)", "*"), (r"divided by|over|taqseem", "/"), (r"plus|jama", "+"), (r"minus|manfi", "-"), (r"percent|%", "/100")):
        e = re.sub(a, b, e)
    try:
        r = calculate(e.replace(" ", ""))
    except (ValueError, SyntaxError, ZeroDivisionError):
        return None
    return c.say(f"That is {round(r, 4):,g}." if abs(r) < 1e6 else f"That is {r:,.0f}.", f"Jawab hai {round(r, 4):,g}." if abs(r) < 1e6 else f"Jawab hai {r:,.0f}.")


# ---- reminders and memory --------------------------------------------------------------------------------------
UNIT = r"(?P<u>seconds?|minutes?|mins?|hours?|ghantay|ghante|ghanta|minat|second)"


@rule(rf"(?:set |start )?(?:a )?(?:timer|alarm) (?:for )?(?P<n>\d+|a|an|one|ek) ?{UNIT}", rf"(?P<n>\d+|ek) ?{UNIT} (?:ka )?timer(?: lagao| laga do| set karo| chalao)?",
      rf"remind me (?:in|after) (?P<n>\d+|a|an|one) ?{UNIT}(?: (?:to|that|about) (?P<t>.+))?", rf"remind me (?:to|about) (?P<t>.+?) (?:in|after) (?P<n>\d+|a|an|one) ?{UNIT}",
      rf"(?P<n>\d+|ek) ?{UNIT} (?:baad|bad|mein|main) (?:yaad (?:dilao|dila do|dilana|karwao)|remind karo|batana)(?: (?:ke|ky|keh|k) (?P<t>.+))?")
def _timer(c, m):
    g = m.groupdict()
    n = int(g["n"]) if g["n"].isdigit() else 1
    secs = n * (1 if g["u"].startswith("sec") else 3600 if g["u"][0] in "hg" else 60)
    what = g.get("t") or c.say("your timer is finished", "aap ka timer poora ho gaya")
    if "timer" in m[0]:
        from .timers import timers
        timers.add(secs, g.get("t") or "")
    elif secs < 120:
        def ring():
            from .brain import brain
            if brain.voice:
                brain.voice.sfx("notify")
            brain.announce(c.say("Time is up: ", "Waqt ho gaya: ") + what)
        t = threading.Timer(secs, ring)
        t.daemon = True
        t.start()
    else:
        from .scheduler import scheduler
        scheduler.add(what, f"{datetime.now() + timedelta(seconds=secs + 30):%Y-%m-%d %H:%M}")
    unit = "second" if secs < 60 else "hour" if g["u"][0] in "hg" else "minute"
    return c.say(f"Set for {n} {unit}{'' if n == 1 else 's'} from now.", f"Theek hai, {n} {unit} baad bata doonga.")


@rule(r"remind me (?:to|about) (?P<t>.+?) (?:at|by) (?P<h>\d{1,2})(?::(?P<mi>\d\d))? ?(?P<ap>am|pm|a\.m|p\.m)?(?P<tom> tomorrow)?", r"remind me (?P<tom>tomorrow )?at (?P<h>\d{1,2})(?::(?P<mi>\d\d))? ?(?P<ap>am|pm|a\.m|p\.m)? (?:to|about|that) (?P<t>.+)")
def _remind(c, m):
    from .scheduler import scheduler
    h, mi, ap = int(m["h"]), int(m["mi"] or 0), (m["ap"] or "").replace(".", "")
    if h > 23 or mi > 59:
        return None
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    now = datetime.now()
    d = now.replace(hour=h, minute=mi, second=0, microsecond=0)
    if m["tom"]:
        d += timedelta(days=1)
    elif d <= now:
        d += timedelta(hours=12) if not ap and h < 12 and d + timedelta(hours=12) > now else timedelta(days=1)
    scheduler.add(m["t"], f"{d:%Y-%m-%d %H:%M}")
    return f"I will remind you {'tomorrow' if d.date() != now.date() else 'today'} at {d.strftime('%I:%M %p').lstrip('0')}: {m['t']}."


@rule(r"(?:remember|remember that|note that|yaad rakho|yaad rakhna|yaad rakho ke) (?P<t>.{4,300})")
def _remember(c, m):
    import time
    store.run("INSERT INTO memory(ts,text,tag) VALUES(?,?,?)", time.time(), m["t"], "voice")
    publish("memory")
    return c.say("I will remember that.", "Yaad rakh liya.")


# ---- voice and accent -----------------------------------------------------------------------------------------------
_acc = "|".join(sorted(ACCENTS, key=len, reverse=True))


@rule(rf"(?:change|switch|set)(?: your| the)? (?:accent|voice)(?: to)?(?: an?)? ?(?P<a>{_acc})?(?: accent)? ?(?P<g>male|female|man|woman)?(?: voice)?", rf"(?:speak|talk|reply)(?: to me)? (?:in|with)(?: an?)? (?P<a>{_acc})(?: (?P<g>male|female))? (?:accent|voice)",
      rf"(?P<a>{_acc}) (?P<g>male |female )?accent(?: main| mein)?(?: bolo| karo| lagao| kar do)?", r"(?P<g>male|female) voice(?: lagao| karo| main bolo| mein bolo)?", rf"accent (?P<a>{_acc}) (?:karo|kar do)")
def _accent(c, m):
    from .voices import find
    from .voice import voice
    g = m.groupdict()
    cur = voice.info(settings["tts_voice"])
    a, sex = ACCENTS.get((g.get("a") or "").strip()), (g.get("g") or "").strip()
    if not a and not sex:
        show("voice")
        return c.say("Choose an accent on the screen, or name one, such as American, British or Australian.", "Screen par accent chunein, ya naam lein, jaise American, British ya Australian.")
    v = find(voice.catalogue, a or cur["locale"], {"man": "male", "woman": "female"}.get(sex, sex) or cur["gender"], avoid=settings["tts_voice"] if not a else "")
    settings.update({"tts_voice": v["id"]})
    publish("settings", settings=settings.data)
    return f"This is {v['name']}, {v['accent']} accent. How do I sound?"


# ---- the team ----------------------------------------------------------------------------------------------------------
@rule(r"(?:call|start a call with|start) (?:the |my )?(?:team|everyone|all agents|agents|team call|a team call|meeting)", r"(?:team|sab|agents|sab agents) ko call karo", r"team call (?:karo|shuru karo|start karo|lagao)", r"call (?P<who>[\w ,]+)")
def _call(c, m):
    from .agents import agents
    from .call import call
    from .llm import llm
    who = m.groupdict().get("who")
    picked = [a for a in agents.active() if who and re.search(r"\b" + re.escape(a["name"].lower()) + r"\b", who)]
    if who and not picked:
        return None
    if not llm.order():
        show("keys")
        return no_ai(c)
    show("call")
    call.start([a["id"] for a in picked or agents.active()[:4]])
    return c.say("Your team is on the line.", "Team line par hai.")


@rule(r"(?:start a mission to|start mission|new mission|mission start karo) (?P<t>.{6,400})", r"(?P<r>research)(?: about| on)? (?P<t>.{4,300})", r"(?P<t>.{4,200}?) (?:par|pe) (?P<r>research) karo")
def _mission(c, m):
    from .api import start_mission, start_research
    from .llm import llm
    if not llm.order():
        show("keys")
        return no_ai(c)
    r = m.groupdict().get("r")
    (start_research if r else start_mission)(m["t"])
    show("research" if r else "missions")
    return c.say("The team is on it. I will tell you when it is finished.", "Team kaam par lag gayi hai. Mukammal hote hi bata doonga.")


def no_ai(c):
    return c.say("That needs an AI service, and none is connected yet. I have opened the API keys screen. One free Groq key is enough.",
                 "Is ke liye AI service chahiye jo abhi connect nahi hai. API keys ki screen khol di hai, Groq ki ek free key kaafi hai.")


def run(text, lang="en"):
    t = normalise(text)
    if not t or len(t) > 420:
        return None
    c = Ctx(lang)
    for pattern, fn in RULES:
        m = pattern.match(t)
        if m:
            out = fn(c, m)
            if out:
                return out
    return None


def known(text):
    """True when the words are one of these commands (nothing is carried out)."""
    t = normalise(text)
    return bool(t) and any(p.match(t) for p, fn in RULES if fn is not _work_mode)


EXAMPLES = [
    ("Apps and web", ["Open Chrome", "Word kholo", "Close Notepad", "Search electric bikes on YouTube", "Play relaxing music", "Google par Lahore hotels search karo"]),
    ("Screens", ["Open the agents screen", "Missions dikhao", "Next screen", "Go back", "Full screen", "Go to sleep"]),
    ("Computer", ["Volume 40", "Awaz kam karo", "Brightness up", "Take a screenshot", "Show desktop", "Lock my computer", "System status"]),
    ("Information", ["What time is it", "Weather in Lahore", "What is 15 percent of 2400", "Battery kitni hai"]),
    ("Reminders", ["Set a timer for 10 minutes", "Remind me at 5 pm to call the office", "20 minute baad yaad dilao ke meeting hai", "Remember that my report is due on Friday"]),
    ("Video", ["Make a 30 second reel about our winter sale", "Edit the last video from my phone", "Cut five reels from the lecture", "Open the video studio"]),
    ("Email and accounts", ["Check my email", "Important emails ki summary do", "Reply to Ali's email that Friday is fine", "Send an email to ali@example.com about the meeting", "One week social media plan for my shop", "SEO check my-shop.com", "Lock yourself"]),
    ("Toolbox", ["Coding mode", "Clean my computer", "Check my network", "Record the meeting", "Recording band karo", "Guard my computer", "Computer tez karo"]),
    ("Looks", ["Change look", "Galaxy look", "Reactor look", "Make it red"]),
    ("Voice", ["Mute yourself", "Unmute yourself", "Mic off", "Speak in an American accent", "Change accent to Australian", "Female voice"]),
    ("Team", ["Call the team", "What are the agents doing", "Reports dikhao", "Research solar panels for homes", "Start mission plan a product launch"]),
]
