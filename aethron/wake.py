"""Wake detection. Runs entirely on this computer: no sound leaves it until AETHRON is awake."""
import os
import re
import tempfile
import zlib
from collections import deque
from pathlib import Path

import numpy as np

RATE = 16000
SAYINGS = ["EY TH R AA N", "EY TH R AH N", "EH TH R AA N", "EH TH R AH N", "IY TH R AA N", "AE TH R AA N",
                       "EY T R AA N", "EY T R AH N", "EH T R AA N", "AY TH R AA N",
           "EY TH R AO N", "EY TH R OW N"]   # incl. South Asian "t" for "th"


MODEL = Path(__file__).with_name("wake_model")


def encoder():
    """The largest part of the model is packed, so that the source is small. It is unpacked once into the user's own folder."""
    import lzma
    from .config import DATA
    packed = (MODEL / "encoder.onnx.xz").read_bytes()
    out = DATA / "wake_model" / f"encoder-{zlib.crc32(packed):08x}.onnx"
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_bytes(lzma.decompress(packed))
        tmp.replace(out)
    return str(out)


class Onset:
    """How long someone has been talking without a pause. A call to AETHRON opens a sentence."""

    def __init__(self):
        self.noise, self.quiet, self.talk, self.last_talk, self.peak = 0.004, 1.0, 0.0, 0.0, 6000.0

    def onset(self, pcm):
        dt = len(pcm) / RATE
        rms = float(np.sqrt(np.mean((pcm.astype(np.float32) / 32768) ** 2)) + 1e-9)
        self.noise += (rms - self.noise) * (0.2 if rms < self.noise else 0.01)
        self.quiet = 0.0 if rms > max(0.0012, self.noise * 2.5) else self.quiet + dt
        self.talk = 0.0 if self.quiet > 0.28 else self.talk + dt

    def level_up(self, pcm):
        """Quiet microphones: bring speech to a normal level before looking for the name."""
        self.peak = max(float(np.max(np.abs(pcm.astype(np.int32)))), self.peak * 0.996)
        gain = min(24.0, 7000.0 / max(self.peak, 1.0))
        return np.clip(pcm * gain, -32768, 32767).astype(np.int16) if gain > 1.15 else pcm


class WakeWord(Onset):
    """A small neural network that knows many voices and accents. It runs on this computer, without internet."""
    engine = "neural"

    def __init__(self, sensitivity=75, extra="", learned=()):
        import sherpa_onnx
        super().__init__()
        self.vocab = {line.rsplit(" ", 1)[0] for line in (MODEL / "tokens.txt").read_text("utf-8").splitlines() if line.strip()}
        score, thr = 1.3 + sensitivity / 100, 0.30 - sensitivity * 0.0024          # 75 -> 2.05 and 0.12
        lines = [f"{t} :{score:.2f} #{max(0.05, thr):.3f} @AETHRON" for t in (MODEL / "phrases.txt").read_text("utf-8").splitlines() if t]
        lines += [f"{t} :{score:.2f} #{max(0.05, thr):.3f} @AETHRON" for t in learned if t and all(x in self.vocab for x in t.split())]
        self.skipped = []
        for phrase in re.split(r"[,\n]", extra):
            phrase = re.sub(r"[^A-Z' ]", "", phrase.upper()).strip()
            if not phrase:
                continue
            pieces = self.pieces(phrase)
            if len(phrase.replace(" ", "")) < 6 or not pieces:
                self.skipped.append(phrase.lower())
            else:
                lines.append(f"{pieces} :1.50 #0.200 @{phrase.replace(' ', '_')}")
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write("\n".join(dict.fromkeys(lines)) + "\n")
        self.kws = sherpa_onnx.KeywordSpotter(
            tokens=str(MODEL / "tokens.txt"), encoder=encoder(), decoder=str(MODEL / "decoder.onnx"),
            joiner=str(MODEL / "joiner.onnx"), keywords_file=f.name, num_threads=1, max_active_paths=8)
        os.unlink(f.name)
        self.stream, self.fed = self.kws.create_stream(), 0

    def pieces(self, phrase):
        out = []
        for word in phrase.split():
            word = "\u2581" + word
            while word:
                part = next((word[:n] for n in range(len(word), 0, -1) if word[:n] in self.vocab), None)
                if not part:
                    return ""
                out.append(part)
                word = word[len(part):]
        return " ".join(out)

    def feed(self, pcm, anywhere=False):
        self.onset(pcm)
        self.stream.accept_waveform(RATE, self.level_up(pcm).astype(np.float32) / 32768)
        self.fed += len(pcm)
        while self.kws.is_ready(self.stream):
            self.kws.decode_stream(self.stream)
            hit = self.kws.get_result(self.stream)
            if hit:
                talk = self.last_talk = self.talk
                self.reset()
                name = "Hey Aethron" if hit == "AETHRON" else hit.replace("_", " ").lower()
                return name if talk < 2.1 or anywhere else None
        if self.fed > RATE * 60 and self.quiet > 0.8:
            self.reset()
        return None

    def reset(self):
        self.stream, self.fed = self.kws.create_stream(), 0


def hear_phrase(pcm):
    """What the network makes of one spoken Hey Aethron: used to learn how this user says it."""
    import sherpa_onnx
    r = sherpa_onnx.OnlineRecognizer.from_transducer(
        tokens=str(MODEL / "tokens.txt"), encoder=encoder(), decoder=str(MODEL / "decoder.onnx"),
        joiner=str(MODEL / "joiner.onnx"), num_threads=1, decoding_method="greedy_search")
    out = []
    x = pcm.astype(np.float32)
    x = x * (7000 / max(1.0, float(np.max(np.abs(x))))) / 32768
    for shift in (0, 1600, 3200):                     # the same sound, cut differently, is heard a little differently
        s = r.create_stream()
        s.accept_waveform(RATE, np.concatenate([np.zeros(4800 + shift, np.float32), x, np.zeros(9600, np.float32)]))
        s.input_finished()
        while r.is_ready(s):
            r.decode_stream(s)
        t = " ".join(r.tokens(s))
        if t:
            out.append(t)
    return list(dict.fromkeys(out))


def open_wake(sensitivity=75, extra="", learned=()):
    """The neural engine, or the older one where it cannot run."""
    try:
        return WakeWord(sensitivity, extra, learned)
    except Exception as e:
        from .config import log
        log(f"The neural wake word is not available ({type(e).__name__}: {str(e)[:90]}). Using the simple one.", level="warn")
        return SimpleWake(sensitivity, extra)


class SimpleWake:
    engine = "simple"

    def __init__(self, sensitivity=75, extra=""):
        from pocketsphinx import Decoder
        self.dec = Decoder(samprate=RATE, lm=None, logfn="/dev/null" if not _win() else "NUL")
        names = []                                        # keyword search ignores alternative pronunciations,
        for i, phones in enumerate(SAYINGS):              # so every way of saying it is its own word
            names.append("aethron" + "abcdefghijkl"[i])
            self.dec.add_word(names[-1], phones, i == len(SAYINGS) - 1)
        exp = round(16 + sensitivity * 0.28)              # 0 -> 1e-16 (strict), 100 -> 1e-44 (eager)
        lines = [f"{lead} {name} /1e-{exp}/" for name in names for lead in ("hey", "hello")]
        self.skipped = []
        for phrase in re.split(r"[,\n]", extra):
            phrase = re.sub(r"[^a-z' ]", "", phrase.lower()).strip()
            if not phrase:
                continue
            missing = [w for w in phrase.split() if self.dec.lookup_word(w) is None]
            if missing or len(phrase.replace(" ", "")) < 6:
                self.skipped.append(phrase)
            else:
                lines.append(f"{phrase} /1e-{exp}/")
        with tempfile.NamedTemporaryFile("w", suffix=".kws", delete=False) as f:
            f.write("\n".join(lines) + "\n")
        self.dec.add_kws("wake", f.name)
        self.dec.activate_search("wake")
        self.dec.start_utt()
        self.fed = 0
        self.noise, self.quiet, self.talk = 0.004, 1.0, 0.0
        self.peak, self.last_talk = 6000.0, 0.0

    def _onset(self, pcm):
        """How long someone has been talking without a pause."""
        dt = len(pcm) / RATE
        rms = float(np.sqrt(np.mean((pcm.astype(np.float32) / 32768) ** 2)) + 1e-9)
        self.noise += (rms - self.noise) * (0.2 if rms < self.noise else 0.01)
        self.quiet = 0.0 if rms > max(0.0012, self.noise * 2.5) else self.quiet + dt
        self.talk = 0.0 if self.quiet > 0.28 else self.talk + dt

    def feed(self, pcm, anywhere=False):
        self._onset(pcm)
        # quiet microphones: bring speech to a normal level before looking for the name
        self.peak = max(float(np.max(np.abs(pcm.astype(np.int32)))), self.peak * 0.985)
        gain = min(24.0, 7000.0 / max(self.peak, 1.0))
        if gain > 1.15:
            pcm = np.clip(pcm * gain, -32768, 32767).astype(np.int16)
        self.dec.process_raw(pcm.tobytes(), False, False)
        self.fed += len(pcm)
        hyp = self.dec.hyp()
        if hyp is not None:
            phrase = re.sub(r"aethron[a-l]", "Aethron", hyp.hypstr.split("  ")[0].strip())
            talk = self.last_talk = self.talk
            self.reset()
            # A call to AETHRON opens a sentence. The same sounds in the middle of a conversation do not count.
            return phrase if talk < 1.75 or anywhere else None
        if self.fed > RATE * 20:
            self.reset()
        return None

    def reset(self):
        self.dec.end_utt()
        self.dec.start_utt()
        self.fed = 0


def _win():
    import sys
    return sys.platform == "win32"


class ClapDetector:
    """Two sharp claps, 0.15 to 0.8 seconds apart, with quiet around them.

    A clap is a sudden broadband burst that dies away within a tenth of a second.
    Speech, music and knocks on the desk fail on at least one of: rise, width, brightness, silence after."""
    HOP = 160   # 10 ms

    def __init__(self, sensitivity=50):
        self.floor = 0.004
        self.min_peak = 0.34 * 0.965 ** sensitivity       # 0.34 strict, 0.057 at 50, 0.01 eager
        self.env = deque([0.0] * 60, maxlen=60)           # 10 ms peaks
        self.hop_no = 0
        self.claps = []
        self.cand = None
        self.rest = np.zeros(0, np.float32)
        self.prev = 0.0

    def feed(self, pcm):
        x = np.concatenate([self.rest, pcm.astype(np.float32) / 32768])
        hits = False
        n = len(x) // self.HOP
        for i in range(n):
            hits = self._hop(x[i * self.HOP:(i + 1) * self.HOP]) or hits
        self.rest = x[n * self.HOP:]
        return hits

    def _hop(self, h):
        self.hop_no += 1
        peak = float(np.max(np.abs(h)))
        rms = float(np.sqrt(np.mean(h * h)))
        d = np.diff(h, prepend=self.prev)
        self.prev = float(h[-1])
        bright = float(np.sqrt(np.mean(d * d))) / (rms + 1e-6)     # white noise 1.41, voiced speech below 0.5
        before = max(list(self.env)[-3:])
        fired = False
        if self.cand:
            c = self.cand
            c["peak"] = max(c["peak"], peak)
            c["bright"] = max(c["bright"], bright if peak > c["peak"] * 0.5 else 0)
            age = self.hop_no - c["at"]
            if age >= 9:                                          # 90 ms later it must be nearly gone
                if peak < c["peak"] * 0.22 and c["bright"] > 0.55:
                    self.claps.append(c["at"])
                else:
                    self.claps = []
                self.cand = None
        elif peak > self.min_peak and peak > 9 * self.floor and peak > 3.5 * (before + 1e-4):
            self.cand = {"at": self.hop_no, "peak": peak, "bright": bright}
        elif peak > self.min_peak * 0.8 and self.claps and self.hop_no - self.claps[-1] > 12:
            self.claps = []                                       # something else is making noise
        if not self.cand:
            self.floor += (min(peak, 0.2) - self.floor) * (0.02 if peak > self.floor else 0.08)
        if len(self.claps) >= 2:
            gap = self.claps[-1] - self.claps[-2]
            quiet = self.hop_no - self.claps[-1]
            if len(self.claps) > 2 or not 15 <= gap <= 80:
                if quiet > 80 or len(self.claps) > 2:
                    self.claps = [] if quiet > 45 else self.claps
                else:
                    self.claps = self.claps[-1:]
            elif quiet >= 38 and not self.cand:                   # no third clap: this is a deliberate double
                self.claps = []
                fired = True
        elif self.claps and self.hop_no - self.claps[-1] > 90:
            self.claps = []
        self.env.append(peak)
        return fired


class Endpointer:
    """Finds where a spoken command starts and ends."""

    def __init__(self, wait=7.0, silence=0.9, longest=28.0, grace=0.0, noise=0.004):
        self.wait, self.silence, self.longest = wait, silence, longest
        self.noise, self.time, self.voiced, self.quiet, self.started = max(0.0002, min(noise, 0.02)), 0.0, 0.0, 0.0, False
        self.grace = grace                       # our own chime plays at the start
        self.pre = deque(maxlen=14)
        self.audio = []

    def feed(self, pcm):
        """None while listening, 'end' when a command is complete, 'none' when nobody spoke."""
        x = pcm.astype(np.float32) / 32768
        dt, rms = len(x) / RATE, float(np.sqrt(np.mean(x * x)) + 1e-9)
        self.time += dt
        loud = rms > max(0.0012, self.noise * 2.6)
        if not loud or not self.started:
            self.noise += (rms - self.noise) * (0.25 if rms < self.noise else 0.03)
        if not self.started:
            self.pre.append(pcm)
            if self.time < self.grace:
                return None
            self.voiced = self.voiced + dt if loud else max(0.0, self.voiced - dt * 0.7)
            if self.voiced > 0.12:
                self.started, self.audio = True, list(self.pre)
            elif self.time > self.wait:
                return "none"
            return None
        self.audio.append(pcm)
        self.quiet = 0.0 if loud else self.quiet + dt
        if loud:
            self.voiced += dt
        if self.quiet > self.silence or self.time > self.longest:
            return "end" if self.voiced > 0.25 else "none"
        return None

    def pcm(self):
        return np.concatenate(self.audio) if self.audio else np.zeros(0, np.int16)
