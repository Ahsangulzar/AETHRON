"""The language of the conversation. It changes when the user changes it, and never by itself."""
import re

from .config import settings

NAMES = {"en": "English", "ur": "Urdu, written in Urdu script", "roman": "Roman Urdu, that is Urdu in Latin letters"}
PLAIN = set("the is are was were what when where which who how why you your my me i we it this that to for of in on and or with from about please can could should would will do does did have has not be".split())
ASKED = [(re.compile(r"(?:speak|talk|reply|answer|write)(?: to me| with me)?(?: only)? in roman(?: urdu)?\b|roman (?:urdu )?(?:mein|main|me|mai) (?:bol|baat|bat|jawab|likh|reply)", re.I), "roman"),
         (re.compile(r"(?:speak|talk|reply|answer|write)(?: to me| with me)?(?: only)? (?:in )?urdu\b|urdu (?:mein|main|me|mai) (?:bol|baat|bat|jawab|likh|reply)|اردو میں", re.I), "ur"),
         (re.compile(r"(?:speak|talk|reply|answer|write)(?: to me| with me)?(?: only)? (?:in )?english\b|(?:english|angrezi) (?:mein|main|me|mai) (?:bol|baat|bat|jawab|likh|reply)|انگریزی میں|انگلش میں", re.I), "en")]


class Tongue:
    def __init__(self):
        self.now = settings["greeting_language"]

    def start(self):
        self.now = settings["greeting_language"]

    @property
    def language(self):
        return self.now if settings["reply_language"] == "auto" else settings["reply_language"]

    def hear(self, text):
        """Takes in what the user said and returns the language to answer in. A few words are not a change of language."""
        from .brain import language_of
        said = text.split("\nAttached:")[0]
        for pattern, to in ASKED:
            if pattern.search(said):
                self.now = to
                return self.language
        lang, words = language_of(said), re.findall(r"[^\W\d_]+", said.lower())
        if lang != self.now and (lang == "en" and len(words) >= 5 and sum(w in PLAIN for w in words) >= 2 or lang != "en" and len(words) >= 3):
            self.now = lang
        return self.language

    def rule(self):
        if settings["reply_language"] != "auto":
            return f"Always answer in {NAMES[settings['reply_language']]}."
        return (f"The conversation is in {NAMES[self.now]}. Answer in it, and stay in it: names, single foreign words, unclear sound, tool results, files and web pages are no reason to change. "
                "Only the user changes the language, by saying a whole sentence in another one or by asking for it; then follow at once. Urdu is never written in Hindi script.")


tongue = Tongue()
