"""A request for a video or a reel goes straight to the video maker. No model has to guess which tool is meant."""
import re
import threading
import time
from pathlib import Path

from . import stopper, tasks
from .bus import publish
from .config import log, redact, settings, store
from .tongue import tongue

THING = r"(?:reels?|videos?|vidoes?|vedios?|shorts|short film|clip|film|vlog|ریل|ریلز|ویڈیو|وڈیو)"
MADE = r"(?:make|create|generate|produce|prepare|build|bana\w*|bna\w*|tayy?ar|tyar|بنا\w*|تیار)"
WANT = re.compile(rf"\b{MADE}\b(?:\W+\w+){{0,7}}?\W+{THING}\b|\b{THING}\b(?:\W+\w+){{0,14}}?\W+{MADE}\b", re.I)
# the video is not what is to be made, or not the only thing: then the agents decide
PART = r"(?:script|captions?|ideas?|thumbnails?|hashtags?|title|cover|outline|storyboard|calendar)"
ELSE = r"(?:posts?|posters?|flyers?|banners?|carousels?|website|web ?page|app|program|software|slides|presentation|logo)"
OTHER = re.compile(rf"\bhow (?:to|do|can|does)\b|\b(?:kaise|kese|kasy|kesy)\b|\b(?:[2-9]|[1-9]\d|two|three|four|five|six|seven|ten|do|teen|char|chaar|paanch|panch)\s+(?:reels|videos|shorts|reel|video)\b|{THING}\W+(?:editor|studio|screen|games?|call|player|downloader|playlist|{PART})\b"
                   rf"|{THING}\W+(?:ke|ki|ka|k|ky|kay)\W+(?:(?:liye|liay|ly|lye)\W+)?(?:\w+\W+)?{PART}\b|\b{PART}\b(?:\W+\w+){{0,3}}?\W+(?:for|of)\b"
                   rf"|\b{ELSE}\W+(?:and|aur|or|plus)\b|\b(?:and|aur|plus)\W+(?:\w+\W+){{0,2}}(?:{ELSE}|{PART})\b|\b(?:make|create|build)\W+(?:(?:me|a|an|the|my)\W+)*(?:\w+\W+)?(?:{ELSE}|{PART})\b", re.I)
EMPTY = set("""a an the me my i we us our you your please make create generate produce prepare build want need would like can could reel reels video videos vidoe vedio vedios short shorts film clip vlog new good nice best one now
 for about on of in to and some something it this that with second seconds sec minute minutes min long professional viral instagram facebook tiktok youtube whatsapp status insta fb quickly just
 mujhe mujy mujay mujh muje ek aik ak achi achha acha achii bana banao bna bnao banado bnado do dedo de dy dein den kar kr karo kro ke ky kay ki ka ko k liye ly liay ab abhi yar yaar bhai zara plz pls hai he ha hun hoon chahiye chye chahye tum ap aap main mein
 us is iski iska uski uska wali wala phir se dobara achi si koi koei ye ya wo pe par per bare baare
 ریل ویڈیو بنا بناؤ دو ایک مجھے کر کے کی کا کو میں ہے اس پر لیے""".split())
FILMS = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".3gp", ".mts")
STILLS = (".jpg", ".jpeg", ".png", ".webp")
waiting = {"until": 0.0, "wish": None}


def wish(text):
    """What kind of video is asked for, or None when the request is something else."""
    said, _, tail = text.partition("\nAttached:")
    if len(said) > 1500 or not WANT.search(said) or OTHER.search(said):
        return None
    files = [f.strip() for f in re.split(r"[,\n]", tail) if f.strip()] if tail else []
    if files and not all(Path(f).suffix.lower() in FILMS + STILLS for f in files):
        return None                                      # documents have to be read first
    m = re.search(r"(\d{1,3})\s*-?\s*(sec\w*|s\b|min\w*|سیکنڈ|منٹ)", said, re.I)
    secs = int(m[1]) * (60 if m[2].lower().startswith("m") or m[2] == "منٹ" else 1) if m else 0
    wide = re.search(r"\b(?:wide|landscape|horizontal|16\W?9|youtube video|long video)\b", said, re.I)
    lang = "Urdu" if re.search(r"\burdu\b|اردو", said, re.I) else "English" if re.search(r"\b(?:english|angrezi)\b|انگریزی|انگلش", said, re.I) else ""
    return {"topic": said.strip(), "seconds": max(8, min(300, secs)) if secs else 0, "shape": "wide" if wide else "vertical", "language": lang, "files": files}


def thin(topic):
    """Nothing in the words says what the video is about."""
    return not [w for w in re.findall(r"[^\W\d_]+", topic.lower()) if w not in EMPTY and w not in ("urdu", "english", "اردو", "انگریزی")]


def _from_talk(w):
    """'Make a reel of it': what 'it' is stands in the conversation."""
    from .llm import llm, parse_json
    rows = store.all("SELECT role,text FROM chat WHERE role IN ('user','assistant') AND ts>? ORDER BY id DESC LIMIT 9", time.time() - 2700)[1:][::-1]
    if not rows or not llm.order():
        return ""
    try:
        d = parse_json(llm.complete("Conversation:\n" + "\n".join(f"{r['role']}: {r['text'][:700]}" for r in rows) + f"\n\nThe user now says: {w['topic']}",
                                    'The user wants a video. Return only JSON {"topic":"what the video is about, with every fact the user gave, in the user\'s language"}. Use only what the user clearly refers to. When the conversation does not say it, return {"topic":""}.', max_tokens=500, patience=15))
        return str(d.get("topic") or "").strip()[:1500]
    except stopper.Cancelled:
        raise
    except Exception:
        return ""


def _say(en, ur):
    return en if tongue.language == "en" else ur


def handle(text):
    """Starts the video and returns what to tell the user, or None when the request is for someone else."""
    if held["wish"] and WITHOUT.fullmatch(text):
        w, held["wish"] = held["wish"], None
        settings.update({"video_without": True})
        return start(w)
    w = wish(text)
    if not w and waiting["wish"] and time.time() < waiting["until"]:
        w, waiting["wish"] = waiting["wish"], None
        if re.match(r"\s*(?:no|nahi|nhi|cancel|leave it|rehne do|chhoro|choro)\b", text, re.I) or len(text) > 1500:
            return None
        from . import commands
        if commands.known(text):
            return None
        w = {**w, "topic": f"{text.strip()}"}
    if not w:
        return None
    waiting["wish"] = None
    held["wish"] = None
    if not w["files"] and thin(w["topic"]):
        topic = _from_talk(w)
        if not topic:
            waiting.update(wish=w, until=time.time() + 240)
            return _say("What should the reel be about? Tell me the subject, and any price, offer or name that must be in it.", "Reel kis cheez ke bare mein honi chahiye? Topic bata dein, aur koi price, offer ya naam ho to wo bhi.")
        w["topic"] = topic
    from . import films
    if not w["files"] and not films.keys() and not settings["video_without"]:
        held["wish"] = w
        publish("ui", action="screen", screen="video")
        return _say("For a real film with moving footage I need the free Pexels key. The Video studio is open: press Get key, copy it, paste it and save. It takes a minute, only once, and then I make this video by myself. To have it animated without footage, say: without key.",
                    "Asli chalti hui footage ke liye free Pexels key chahiye. Video studio khol diya hai: Get key dabayein, key copy kar ke paste karein aur Save karein. Sirf aik dafa ka kaam hai, aik minute lagta hai, phir yeh video main khud bana dunga. Baghair footage ke animated video chahiye to kahein: baghair key.")
    return start(w)


held = {"wish": None}
WITHOUT = re.compile(r"\s*(?:make it )?(?:without (?:the |a )?key|animated|baghai?r key|bina key|key ke? (?:baghai?r|bina)|bagair key|بغیر کی|کی کے بغیر).{0,30}", re.I)


def resume():
    """The key was saved: the video that waited for it starts."""
    w, held["wish"] = held["wish"], None
    if w:
        _tell(start(w))



def start(w):
    from .director import job_task
    films = [f for f in w["files"] if Path(f).suffix.lower() in FILMS]
    title = re.sub(r"\s+", " ", w["topic"])[:80]
    tid = tasks.start("Video: " + title, "reel")
    token = stopper.stopper.token()

    def go():
        from . import creator, director, tools
        try:
            with stopper.scope(token), job_task(tid):
                if w["files"]:
                    rec = director.direct([str(tools._path(f)) for f in w["files"]], brief=w["topic"], shape=w["shape"], seconds=w["seconds"] or None, cancel=token)
                else:
                    rec = creator.create(w["topic"], seconds=w["seconds"] or 35, shape=w["shape"], language=w["language"], cancel=token)
        except stopper.Cancelled:
            return tasks.finish(tid, "stopped")
        except Exception as e:
            if token.is_set():
                return tasks.finish(tid, "stopped")
            why = redact(e)[:260] or type(e).__name__
            log(f"Video: {why}", who="Reel", level="error")
            tasks.finish(tid, "failed", error=why)
            return _tell(_say(f"The video could not be finished: {why}", f"Video mukammal nahi ho saki. Wajah: {why}"))
        report = f"**{rec['title'] or title}**\n\nFile: {rec['file']}, {rec['seconds']:.0f} seconds.\n\n" + "\n".join("- " + x for x in rec["done"]) + ("\n\n" + "\n".join(rec["notes"]) if rec["notes"] else "")
        tasks.finish(tid, "done", report)
        publish("ui", action="screen", screen="video")
        if any("Pexels key" in x for x in rec["notes"]):
            return _tell(_say("Your video is ready and open in the Video studio, but some lines are animated instead of filmed. Add the free Pexels key in the Video studio, then ask me to make it again.",
                              "Video tayyar hai aur Video studio mein khuli hai, lekin kuch lines par film ki jagah animation hai. Video studio mein free Pexels key add kar dein, phir mujhe dobara banane ko kahein."))
        _tell(_say(f"Your video is ready, {rec['seconds']:.0f} seconds. It is open in the Video studio. Tell me if something should be different.", f"Aap ki video tayyar hai, {rec['seconds']:.0f} seconds. Video studio mein khol di hai. Kuch badalna ho to bata dein."))
    threading.Thread(target=go, daemon=True, name="video").start()
    if films:
        return _say("Reel is editing your footage now. You can watch the progress on the main screen.", "Reel aap ki footage edit kar raha hai. Progress main screen par nazar aayegi.")
    return _say("Reel is making the video now: script, voice, real footage, captions and music. It takes a few minutes and you can watch the progress on the main screen.",
                "Reel ab video bana raha hai: script, awaz, asli footage, captions aur music. Chand minute lagenge, progress main screen par nazar aayegi.")


def _tell(text):
    from .brain import brain
    brain.announce(text)
