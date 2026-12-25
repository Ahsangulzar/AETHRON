"""Voices and accents. The list below works at once; the full current list is fetched from the service when online."""
import json
import re

from .config import DATA

ACCENT = {"en-US": "American", "en-GB": "British", "en-AU": "Australian", "en-CA": "Canadian", "en-IE": "Irish", "en-IN": "South Asian", "en-NZ": "New Zealand",
          "en-ZA": "South African", "en-NG": "Nigerian", "en-KE": "Kenyan", "en-SG": "Singaporean", "en-PH": "Filipino", "en-HK": "Hong Kong", "en-TZ": "Tanzanian",
          "ur-PK": "Urdu, Pakistan", "ur-IN": "Urdu, India", "hi-IN": "Hindi", "ar-SA": "Arabic, Saudi", "ar-AE": "Arabic, Emirates", "ar-EG": "Arabic, Egypt", "fa-IR": "Persian",
          "ps-AF": "Pashto", "bn-BD": "Bangla", "tr-TR": "Turkish"}
ORDER = list(ACCENT)
_BASE = {"en-US": "Andrew Brian Christopher Eric Guy Roger Steffan|Ava Emma Aria Jenny Michelle Ana", "en-GB": "Ryan Thomas|Sonia Libby Maisie", "en-AU": "William|Natasha",
         "en-CA": "Liam|Clara", "en-IE": "Connor|Emily", "en-IN": "Prabhat|Neerja", "en-NZ": "Mitchell|Molly", "en-ZA": "Luke|Leah", "en-NG": "Abeo|Ezinne", "en-KE": "Chilemba|Asilia",
         "en-SG": "Wayne|Luna", "en-PH": "James|Rosa", "en-HK": "Sam|Yan", "en-TZ": "Elimu|Imani", "ur-PK": "Asad|Uzma", "ur-IN": "Salman|Gul", "hi-IN": "Madhur|Swara",
         "ar-SA": "Hamed|Zariyah", "ar-AE": "Hamdan|Fatima", "ar-EG": "Shakir|Salma", "fa-IR": "Farid|Dilara", "ps-AF": "GulNawaz|Latifa", "bn-BD": "Pradeep|Nabanita", "tr-TR": "Ahmet|Emel"}
FILE = DATA / "voices.json"


def _entry(id_, gender):
    loc = "-".join(id_.split("-")[:2])
    name = re.sub(r"(Multilingual|Expressive)?Neural$", lambda m: f" {m[1].lower()}" if m[1] else "", id_.split("-", 2)[2])
    return {"id": id_, "name": name, "locale": loc, "accent": ACCENT.get(loc, loc), "gender": gender}


def builtin():
    return [_entry(f"{loc}-{n}Neural", g) for loc, names in _BASE.items() for g, part in zip(("male", "female"), names.split("|")) for n in part.split()]


def load():
    try:
        saved = json.loads(FILE.read_text("utf-8"))
        if len(saved) > 20:
            return saved
    except (OSError, ValueError):
        pass
    return builtin()


def refresh():
    """Asks the service which voices exist today."""
    import asyncio

    import edge_tts
    found = [_entry(v["ShortName"], v["Gender"].lower()) for v in asyncio.run(asyncio.wait_for(edge_tts.list_voices(), 20)) if v["Locale"] in ACCENT]
    if len(found) > 20:
        found.sort(key=lambda v: (ORDER.index(v["locale"]), v["gender"] != "male", v["name"]))
        FILE.write_text(json.dumps(found, ensure_ascii=False), "utf-8")
        return found
    return None


def find(catalogue, locale, gender="male", avoid=""):
    prefer = {"en-US-AndrewNeural": 0, "en-US-AvaNeural": 0, "en-GB-RyanNeural": 0, "en-GB-SoniaNeural": 0}
    pool = [v for v in catalogue if v["locale"] == locale and v["id"] != avoid] or [v for v in catalogue if v["locale"] == locale] or catalogue
    return min(pool, key=lambda v: (v["gender"] != gender, prefer.get(v["id"], 1), "multilingual" in v["name"]))
