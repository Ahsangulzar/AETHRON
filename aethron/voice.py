"""Ears and voice: microphone, wake up, speech to text, text to speech and sound effects."""
import asyncio
import hashlib
import io
import itertools
import queue
import re
import subprocess
import sys
import threading
import time
import wave
from collections import OrderedDict, deque

import numpy as np
import requests

from .stopper import Cancelled, stopper
from . import commands, voices
from .brain import brain, language_of
from .bus import core, publish
from .config import log, settings, vault
from .wake import RATE, ClapDetector, Endpointer, open_wake

FEMALE = re.compile("|".join(n for part in voices._BASE.values() for n in part.split("|")[1].split()))
OUT = 24000
GHOSTS = {"thank you", "thanks for watching", "thank you for watching", "you", "bye", "please subscribe", "subtitles by the amara.org community",
          "شکریہ", "سبسکرائب کریں"}   # what speech models invent for near silence


# ---- sound effects, all made with arithmetic ------------------------------------------------
def _env(n, a=0.01, r=0.2):
    e = np.ones(n, np.float32)
    a, r = max(1, int(a * OUT)), max(1, int(r * OUT))
    e[:a] = np.linspace(0, 1, a)
    e[-r:] *= np.linspace(1, 0, r) ** 2
    return e


def _tone(freqs, secs, gap=0.0, r=0.2, amp=0.25):
    out = np.zeros(int(OUT * (secs + gap * (len(freqs) - 1))), np.float32)
    n = int(OUT * secs)
    t = np.arange(n) / OUT
    for i, f in enumerate(freqs):
        s0 = int(i * gap * OUT)
        out[s0:s0 + n] += amp * _env(n, 0.006, r) * (np.sin(2 * np.pi * f * t) + 0.3 * np.sin(4 * np.pi * f * t + 0.4))
    return out


def _low(x, hz):
    """A gentle low-pass filter, done in the spectrum."""
    f = np.fft.rfft(x)
    return np.fft.irfft(f / (1 + (np.fft.rfftfreq(len(x), 1 / OUT) / hz) ** 4), len(x)).astype(np.float32)


def _brass(f0, secs, a=0.5):
    """One heavy cinematic chord: many slightly detuned saw waves that open and close."""
    n = int(OUT * secs)
    t = np.arange(n) / OUT
    x = np.zeros(n, np.float32)
    for r, g in ((1, 1), (1.4983, 0.6), (2, 0.55), (0.5, 0.8)):
        for d in (-0.006, 0, 0.005):
            x += g * (2 * ((f0 * r * (1 + d) * t) % 1) - 1)
    x = _low(x, 320) + 0.35 * _low(x, 1300) * np.exp(-t * 3)
    return a * x / 5 * np.minimum(1, t / 0.03) * np.exp(-t * 2.1 / secs * 1.6)


def _boot(seconds):
    """The sound of the film: a deep corridor, three locks, a rise, a breath of silence and the impact."""
    n, tail = int(OUT * seconds), int(OUT * 4)
    x = np.zeros(n + tail, np.float32)
    t = np.arange(n) / OUT
    u = t / seconds
    rng = np.random.default_rng(7)
    drone = np.sin(2 * np.pi * 41 * t) + 0.5 * np.sin(2 * np.pi * 61.7 * t + 0.8 * np.sin(2 * np.pi * 0.31 * t)) + 0.25 * np.sin(2 * np.pi * 82.6 * t)
    x[:n] += 0.2 * np.minimum(1, u * 6) * drone
    air = _low(rng.standard_normal(n).astype(np.float32), 700)
    x[:n] += 0.5 * air * np.clip((u - 0.04) * 8, 0, 1) * np.clip((0.66 - u) * 5, 0, 1) * (0.5 + 0.5 * np.sin(2 * np.pi * 0.9 * t) ** 2)      # the gates rush past
    ph = 2 * np.pi * np.cumsum(70 * 2 ** (3.4 * np.clip((u - 0.6) / 0.37, 0, 1))) / OUT
    rise = np.clip((u - 0.6) / 0.37, 0, 1) ** 2
    x[:n] += 0.2 * rise * (np.sin(ph) + 0.6 * np.sin(1.503 * ph) + 0.4 * np.sin(2.01 * ph)) + 0.3 * rise * _low(rng.standard_normal(n).astype(np.float32), 5000) * (0.55 + 0.45 * np.sign(np.sin(2 * np.pi * np.cumsum(4 + 18 * rise) / OUT)))

    def put(at, s):
        k = int(at)
        m = min(len(s), len(x) - k)
        x[k:k + m] += s[:m]
    for at, f in ((0.02, 36.7), (0.48, 43.65), (0.62, 49.0), (0.76, 55.0)):            # opening and the three collars
        put(n * at, _brass(f * 2, 1.7, 0.5))
        q = np.arange(int(OUT * 0.7)) / OUT
        put(n * at, 0.55 * np.sin(2 * np.pi * (44 * q + 7 * (1 - np.exp(-q * 26)))) * np.exp(-q * 6) + 0.1 * np.sin(2 * np.pi * 1870 * q) * np.exp(-q * 30))
    for i in range(12):                                                                  # the agents dock one by one
        q = np.arange(int(OUT * 0.12)) / OUT
        put(n * (0.6 + i * 0.034), 0.08 * np.sin(2 * np.pi * (880 * 2 ** ([0, 3, 5, 7, 10, 12][i % 6] / 12)) * q) * np.exp(-q * 32))
    x[:n] *= np.clip((0.992 - u) * 90, 0, 1)                                               # a breath before the impact
    tt = np.arange(tail) / OUT
    hit = 0.95 * np.sin(2 * np.pi * (34 * tt + 11 * (1 - np.exp(-tt * 8)))) * np.exp(-tt * 1.3)
    hit += 0.5 * _low(rng.standard_normal(tail).astype(np.float32), 1600) * np.exp(-tt * 3.2)
    for f in (220, 329.63, 440, 554.37, 659.25, 987.77):
        hit += 0.05 * np.sin(2 * np.pi * f * tt + 0.6 * np.sin(2 * np.pi * 4.7 * tt)) * np.exp(-tt * 1.1) * (1 - np.exp(-tt * 14))
    x[n:] += hit + np.pad(_brass(73.4, 3.4, 0.75), (0, tail))[:tail]
    return (np.tanh(x * 1.15) * 0.85 * np.minimum(1, (len(x) - np.arange(len(x))) / (OUT * 0.6))).astype(np.float32)


SFX = {"wake": lambda: _tone([660, 990], 0.16, 0.07), "sleep": lambda: _tone([740, 494], 0.16, 0.08, amp=0.16),
       "approve": lambda: _tone([523, 523, 784], 0.14, 0.13), "notify": lambda: _tone([784, 1175], 0.3, 0.1, 0.28),
       "error": lambda: _tone([220, 175], 0.24, 0.14), "connect": lambda: _tone([392, 523, 659, 784], 0.26, 0.09),
       "disconnect": lambda: _tone([659, 440], 0.24, 0.12), "click": lambda: _tone([1800], 0.03, r=0.025, amp=0.08)}


def split_speech(text):
    """Text as it should be spoken."""
    text = re.sub(r"```.*?(```|\Z)", " ", text, flags=re.S)
    text = re.sub(r"!?\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[*_`#>|~]+", "", text)
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.M)
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27bf]", "", text)
    return re.sub(r"\s+", " ", text).strip()


class NotForThisText(Exception):
    """This engine cannot do it, but it is not broken."""


class Voice:
    reopened = 0                        # Mac: how often the microphone was opened again after it stayed silent

    def __init__(self):
        self.gen = itertools.count(1)
        self.epoch = 0                     # everything queued before the current epoch is dropped
        self.synth_q, self.play_q = queue.Queue(), queue.Queue()
        self.mode = "sleep"                # sleep | listen
        self.ep = None
        self.mic_ok = False
        self.mic_error = "Not started"
        self.wake_error = ""
        self.tts_error = ""
        self.speaking = False
        self.quiet_until = 0.0
        self.call = None
        self.on_wake = None
        self.wake = None
        self.clap = None
        self.stream = None
        self.audio_q = queue.Queue(maxsize=400)
        self.reload = threading.Event()
        self._sfx = {}
        self.sfx_stream_lock = threading.Lock()
        self.last_level = 0.0
        self.pending_speech = 0
        self.catalogue = voices.load()
        self.bad_voices = set()
        self.tts_rest, self.tts_now, self.spoken = {}, "", OrderedDict()
        self.saying = ""
        self.barge = None
        self.silent, self.heard_sound = 0.0, False
        self.meter_until = 0.0             # the Voice screen asks for a live level
        self.noise = 0.004
        self.recent = deque(maxlen=int(2.1 * RATE / 512))      # the last two seconds, in memory only
        self.peek = None                   # just woken: is the command already being spoken?
        self.purpose, self.hold, self.with_name = "command", threading.Event(), False
        self.last_heard = {"text": "", "engine": "", "secs": 0}
        self.lock = threading.Lock()
        from .live import Echo, Live
        self.live = Live(self)
        self.echo, self.out_level = Echo(), 0.0
        self.eleven_list, self.eleven_bad = None, set()

    def start(self):
        threading.Thread(target=self.live.show_loop, daemon=True, name="live-voice").start()
        threading.Thread(target=self.live.warm, daemon=True).start()
        for fn, name in ((self._synth_loop, "synth"), (self._play_loop, "speaker"), (self._ear_loop, "ears")):
            threading.Thread(target=fn, daemon=True, name=name).start()
        threading.Thread(target=self._refresh_voices, daemon=True).start()
        if settings["voice_in"]:
            self.open_mic()

    def _refresh_voices(self):
        try:
            found = voices.refresh()
            if found:
                self.catalogue = found
                publish("voices", voices=found)
        except Exception:
            pass          # the built-in list stays

    def info(self, id_):
        return next((v for v in self.catalogue if v["id"] == id_), None) or voices._entry(id_, "female" if FEMALE.search(id_) else "male")

    def status(self):
        return {"last_heard": self.last_heard, "silent": self.silent > 4 and not self.heard_sound, "mic": self.mic_ok, "mic_error": self.mic_error, "wake": bool(self.wake), "wake_error": self.wake_error,
                "clap": bool(self.clap), "mode": self.mode, "mic_muted": settings["mic_muted"], "voice_muted": settings["voice_muted"], "tts_error": self.tts_error, "stt": self.stt_engine(), "live": self.live.status(), "wake_engine": getattr(self.wake, "engine", ""), "taught": len(settings["wake_learned"]), "tts": self.tts_now, "local_stt": bool(self._local_whisper()), "eleven": bool(vault.get("elevenlabs")), "eleven_voices": self.eleven_list or [], "deepgram": bool(vault.get("deepgram")), "groq": bool(vault.get("groq")),
                "stt_warning": "" if vault.get("groq") else "Add a free Groq key for the most accurate recognition, above all for Urdu."}

    def _push(self):
        publish("voice", voice=self.status())

    @staticmethod
    def muted_voice():
        return settings["voice_muted"] or settings["speak"] == "never"

    def mute_mic(self, on):
        settings.update({"mic_muted": bool(on)})
        if on:
            self.stop_listening()
        self._push()

    def mute_voice(self, on):
        """Replies stay on screen. A reply that is being spoken stops at once."""
        settings.update({"voice_muted": bool(on)})
        if on:
            self.hush()
        self._push()

    # ---- microphone ------------------------------------------------------------------
    @staticmethod
    def devices():
        try:
            import sounddevice as sd
            return sorted({d["name"] for d in sd.query_devices() if d["max_input_channels"] > 0})
        except Exception:
            return []

    def open_mic(self):
        self.close_mic()
        try:
            import sounddevice as sd
            device = settings["mic_device"] or None
            rate = RATE
            try:
                sd.check_input_settings(device=device, samplerate=RATE, channels=1, dtype="int16")
            except Exception:
                rate = int(sd.query_devices(device, "input")["default_samplerate"])

            def cb(data, frames, t, flags):
                try:
                    self.audio_q.put_nowait((rate, data[:, 0].copy()))
                except queue.Full:
                    pass
            self.stream = sd.InputStream(samplerate=rate, channels=1, dtype="int16", blocksize=int(rate * 0.032),
                                         device=device, callback=cb)
            self.stream.start()
            self.mic_ok, self.mic_error, self.silent, self.heard_sound = True, "", 0.0, False
        except Exception as e:
            self.stream, self.mic_ok = None, False
            if settings["mic_device"]:              # the chosen microphone was unplugged
                settings.update({"mic_device": ""})
                return self.open_mic()
            self.mic_error = "No microphone was found." if "querying device" in str(e).lower() or "invalid" in str(e).lower() else str(e)[:160]
        self.reload.set()
        self._push()
        return self.mic_ok

    def _until_allowed(self):
        """The Mac keeps an open microphone silent until the user allows it. Then it has to be opened once more."""
        from .mac import mic_allowed
        end = time.time() + 900
        while time.time() < end and self.stream and not self.heard_sound and self.reopened < 3:
            if mic_allowed():
                self.reopened += 1
                self.open_mic()
                return
            time.sleep(2)

    def close_mic(self):
        if self.stream:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
        self.stream, self.mic_ok, self.mic_error = None, False, "Microphone is off"
        self.mode, self.ep = "sleep", None
        self._push()

    def _load_wake(self):
        self.wake = self.clap = self.barge = None
        self.wake_error = ""
        if settings["wake_word"]:
            try:
                self.wake = open_wake(settings["wake_sensitivity"], settings["extra_wake"], settings["wake_learned"])
                if settings["barge_in"]:
                    self.barge = open_wake(max(10, settings["wake_sensitivity"] - 8), "", settings["wake_learned"])
                if self.wake.skipped:
                    self.wake_error = "These phrases cannot be used: " + ", ".join(self.wake.skipped) + ". Use common English words, two or more."
            except Exception as e:
                self.wake_error = f"The wake word is not available: {type(e).__name__}. The double clap and shortcut still work."
        if settings["wake_clap"]:
            self.clap = ClapDetector(settings["clap_sensitivity"])
        self._push()

    @staticmethod
    def _resample(rate, x):
        if rate == RATE:
            return x
        n = int(len(x) * RATE / rate)
        if rate > RATE:                                        # light smoothing against aliasing
            k = max(1, round(rate / RATE))
            x = np.convolve(x.astype(np.float32), np.ones(k) / k, "same")
        return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.int16)

    def feed(self, pcm):
        """One block of 16 kHz sound from the microphone."""
        if settings["mic_muted"]:              # nothing is analysed, recorded or sent while muted
            return
        x = pcm.astype(np.float32) / 32768
        level, secs = float(np.sqrt(np.mean(x * x))), len(x) / RATE
        # Windows can hand over pure silence when microphone access is blocked
        if not self.heard_sound:
            if float(np.max(np.abs(x))) > 0.0004:
                self.heard_sound = True
                if self.silent > 4:
                    self._push()
            else:
                was, self.silent = self.silent, self.silent + secs
                if was <= 4 < self.silent:
                    if sys.platform == "darwin":
                        from .mac import MIC
                        log(MIC, level="warn")
                        threading.Thread(target=self._until_allowed, daemon=True).start()
                    else:
                        log("The microphone gives only silence. Check Windows Settings, Privacy, Microphone.", level="warn")
                    self._push()
        if self.mode == "listen" or time.time() < self.meter_until:
            if time.time() - self.last_level > 0.05 and not self.speaking:
                self.last_level = time.time()
                publish("level", source="mic", level=min(1.0, level * 9 + (level / (self.noise * 40 + 1e-6)) * 0.25))
        self.recent.append(pcm)
        if self.live.active:
            if level < self.noise * 2.8:
                self.noise += (level - self.noise) * (0.2 if level < self.noise else 0.01)
            if self.speaking:                        # a reminder or a typed answer is being read out
                return
            if self.live.speaking:
                if self.barge and self.barge.feed(pcm, anywhere=True) and "aethron" not in self.live.said[-60:].lower() and (settings["headphones"] or self.live.echo.someone()):
                    self.live.interrupt()
                    publish("wake", by="hey Aethron")
            elif time.time() - self.last_level > 0.05:
                self.last_level = time.time()
                publish("level", source="mic", level=min(1.0, level * 9 + (level / (self.noise * 40 + 1e-6)) * 0.25))
            if self.live.feed(pcm, level, self.noise) == "end":
                self.live.end()
            return
        if self.live.speaking and self.mode != "listen":
            return
        if self.peek:
            # "Hey Aethron, open Chrome" in one breath: go straight on. Only the name: chime and wait.
            pk = self.peek
            pk["secs"] += secs
            pk["voiced"] += secs if level > max(0.0012, self.noise * 2.6) else 0
            if pk["voiced"] >= 0.12 or pk["talk"] > 1.25:
                self.peek = None
                self.listen(chime=False, pre=list(self.recent))
            elif pk["secs"] >= 0.42:
                self.peek = None
                self.listen()
            return
        if self.mode == "listen":
            if self.speaking:
                return
            result = self.ep.feed(pcm)
            if result:
                audio, held, purpose = self.ep.pcm(), self.hold, self.purpose
                self.mode, self.ep = "sleep", None
                held.set()
                if result == "end":
                    threading.Thread(target=self._understand, args=(audio, purpose), daemon=True).start()
                else:
                    publish("heard", text="", final=True, purpose=purpose)
                    if purpose == "command":
                        self.sfx("sleep")
                self._push()
            return
        if not self.speaking:
            self.noise += (level - self.noise) * (0.2 if level < self.noise else 0.002)
        if self.speaking:
            self.echo.feed(level, self.out_level, self.noise, secs)
            # "Hey Aethron" also interrupts a long answer, unless AETHRON is saying its own name
            if self.barge and "aethron" not in self.saying.lower() and self.barge.feed(pcm, anywhere=True) and (settings["headphones"] or self.echo.someone()):
                log("Interrupted by voice")
                publish("wake", by="hey Aethron")
                self.listen()
            return
        if time.time() < self.quiet_until:                     # never wake up from its own voice
            return
        phrase = self.wake.feed(pcm) if self.wake else None
        if not phrase and self.clap and self.clap.feed(pcm):
            phrase = "double clap"
        if phrase:
            log(f"Woken by: {phrase}")
            publish("wake", by=phrase)
            if self.on_wake:
                self.on_wake()
            if phrase == "double clap":
                self.listen()
            else:
                self.peek = {"secs": 0.0, "voiced": 0.0, "talk": self.wake.last_talk}

    def _ear_loop(self):
        self._load_wake()
        self.reload.clear()
        while True:
            if self.reload.is_set():
                self.reload.clear()
                self._load_wake()
            if settings["voice_mode"] == "free" and not self.live.active and self.live.usable() and self.mode == "sleep" and not settings["mic_muted"] and self.mic_ok and not (self.call and self.call.data and self.call.data["active"]):
                self.live.begin()
            try:
                rate, data = self.audio_q.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                self.feed(self._resample(rate, data))
            except Exception as e:
                log(f"Listening problem: {e}", level="error")
                time.sleep(0.5)

    # ---- listening ----------------------------------------------------------------------
    def listen(self, purpose="command", wait=7.0, chime=True, pre=None):
        if settings["mic_muted"]:
            if purpose in ("follow", "call"):
                return False
            self.mute_mic(False)               # pressing the microphone or the shortcut switches it on again
        if not self.mic_ok:
            publish("notice", text="The microphone is not available. " + self.mic_error, level="error")
            return False
        self.hush()
        if purpose in ("command", "follow"):
            if self.live.usable():
                if chime and not self.live.active:
                    self.sfx("wake")
                self.live.begin(pre)
                return True
        elif self.live.active:
            self.live.end(chime=False)
        with self.lock:
            if self.mode == "listen":
                return True
            self.purpose, self.hold = purpose, threading.Event()
            self.speaking = False
            self.ep = Endpointer(wait=wait, silence=0.7, noise=self.noise, grace=0.38 if chime and settings["sfx"] else 0.0)
            if pre:
                self.ep.started, self.ep.voiced, self.ep.audio = True, 0.3, list(pre)
            self.with_name = bool(pre)
            hold = self.hold

        def show():
            with core.hold("listening"):
                hold.wait(60)
        if chime:
            self.sfx("wake")
            time.sleep(0.12)
        self.mode = "listen"
        threading.Thread(target=show, daemon=True).start()
        self._push()
        return True

    def stop_listening(self, send=False):
        if self.live.active:
            self.live.end()
        if self.mode != "listen":
            return
        ep, self.mode, self.ep = self.ep, "sleep", None
        self.hold.set()
        if send and ep and ep.audio:
            threading.Thread(target=self._understand, args=(ep.pcm(), self.purpose), daemon=True).start()
        self._push()

    def live_failed(self, sound, why):
        """The live line did not come up: what was just said is handled step by step instead."""
        publish("notice", text=f"Live voice is not available: {why}. Going on step by step.", level="error")
        pcm = np.concatenate(sound) if sound else np.zeros(0, np.int16)
        if len(pcm) > RATE * 0.4 and float(np.sqrt(np.mean((pcm / 32768.0) ** 2))) > self.noise * 1.5:
            threading.Thread(target=self._understand, args=(pcm[-RATE * 25:], "command"), daemon=True).start()
        elif settings["voice_mode"] != "free":
            self.listen()

    def _teach(self, audio):
        """Learns how this user says Hey Aethron, from one example."""
        from .wake import hear_phrase
        try:
            new = [t for t in hear_phrase(audio) if 3 <= len(t.split()) <= 12]
        except Exception as e:
            publish("taught", ok=False, text=f"This needs the new wake engine: {type(e).__name__}")
            return
        if not new:
            publish("taught", ok=False, text="That was too short or too quiet. Say Hey Aethron once more, a little louder.")
            return
        settings.update({"wake_learned": list(dict.fromkeys(settings["wake_learned"] + new))[-18:]})
        self.reload.set()
        publish("settings", settings=settings.data)
        publish("taught", ok=True, text="Learned.")

    def call_listen(self):
        if self.mic_ok and self.call and self.call.data and self.call.data["active"]:
            self.listen("call", wait=25, chime=False)

    def _understand(self, audio, purpose):
        if purpose == "teach":
            return self._teach(audio)
        t0 = time.time()
        try:
            with core.hold("thinking", "Recognizing speech"):
                text, engine = self.transcribe(audio)
        except Exception as e:
            log(f"Speech recognition failed: {e}", level="error")
            publish("heard", text="", final=True, purpose=purpose, error=str(e))
            publish("notice", text=f"Speech recognition failed: {e}", level="error")
            self.say("I heard you, but speech recognition is not reachable. Please check the internet connection.")
            return
        text = text.strip()
        if purpose == "command" and self.with_name and commands.strip_wake(text) == text:
            # the recording starts with the name, however the recognizer chose to spell it
            text = re.sub(r"^\s*(?:(?:hey|hay|hi|hello|ok|okay|a|ہے|ہیلو)[\s,]+)[\w']+[\s,.!?]*", "", text, flags=re.I) or "Aethron"
        plain = re.sub(r"[^\w\s]", "", text.lower()).strip()
        if plain in GHOSTS and np.sqrt(np.mean((audio / 32768.0) ** 2)) < 0.02:
            text = ""
        self.last_heard = {"text": text, "engine": engine, "secs": round(time.time() - t0, 1)}
        publish("heard", text=text, final=True, purpose=purpose, engine=engine)
        self._push()
        if purpose == "test":
            return
        if not text:
            if purpose == "command":
                self.sfx("sleep")
                publish("notice", text="I heard a sound but no words. Speak a little closer to the microphone.")
            return
        only_name = not commands.strip_wake(text)
        if purpose == "call":
            if commands.stop_kind(text):
                brain.ask(text, "voice")
            elif re.fullmatch(r"(end|finish|stop) (the )?(call|meeting)|(team )?call (khatam|band|end) (karo|kar do)", plain):
                self.call.end()
            else:
                self.call.say(text)
        elif only_name:                       # said the name twice: keep listening
            self.listen()
        else:
            brain.ask(text, "voice")

    # ---- speech to text --------------------------------------------------------------------
    @staticmethod
    def _local_whisper():
        try:
            import faster_whisper
            return faster_whisper
        except ImportError:
            return None

    def stt_engine(self):
        from .privacy import health
        if health():                                          # what is said may be about a patient: it stays on this computer
            return "local"
        want = settings["stt_engine"]
        if want == "groq" or want == "auto" and vault.get("groq"):
            return "groq"
        if want == "eleven" and vault.get("elevenlabs") or want == "auto" and vault.get("elevenlabs") and not vault.get("gemini"):
            return "eleven"
        if want == "deepgram" and vault.get("deepgram"):
            return "deepgram"
        if want == "gemini" or want == "auto" and vault.get("gemini"):
            return "gemini"
        if want == "local" or want == "auto" and self._local_whisper():
            return "local"
        return "google"

    def transcribe(self, pcm):
        peak = max(1, int(np.max(np.abs(pcm.astype(np.int32)))))
        pcm = (pcm * min(8.0, 24000 / peak)).astype(np.int16)      # quiet microphones
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(pcm.tobytes())
        first = self.stt_engine()
        errors = []
        from .privacy import health
        for engine in [first] if health() else dict.fromkeys([first] + [e for e, k in (("eleven", "elevenlabs"), ("gemini", "gemini"), ("deepgram", "deepgram")) if vault.get(k)] + ["google"]):
            try:
                return getattr(self, "_stt_" + engine)(buf.getvalue(), pcm), engine
            except Exception as e:
                errors.append(f"{engine}: {str(e)[:120] or type(e).__name__}")
        raise RuntimeError("; ".join(errors))

    def transcribe_file(self, data, name):
        from .privacy import refuse
        refuse("Writing down recordings")
        if vault.get("groq"):
            try:
                return self._groq(data, name)
            except Exception:
                if not vault.get("gemini"):
                    raise
        if vault.get("gemini"):
            return self._gemini(data, "audio/ogg" if name.endswith("ogg") else "audio/wav")
        raise ValueError("Voice notes need a free Gemini or Groq key (API keys screen).")

    def _stt_gemini(self, wav, pcm):
        return self._gemini(wav, "audio/wav")

    @staticmethod
    def _gemini(data, kind):
        import base64
        body = {"contents": [{"parts": [{"inlineData": {"mimeType": kind, "data": base64.b64encode(data).decode()}},
                {"text": "Write down exactly what is said. The speaker may mix English, Urdu and Roman Urdu; keep English words in English letters and write Urdu in Urdu script. Reply with the words only, or with nothing when there is no speech."}]}],
                "generationConfig": {"temperature": 0}}
        why = "no Gemini key"
        for n in range(6):
            key = vault.get("gemini" if not n else f"gemini#{n}")
            for model in ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite") if key else ():
                r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", timeout=9, headers={"x-goog-api-key": key}, json=body)
                if r.status_code == 200:
                    return "".join(p.get("text", "") for c in r.json().get("candidates") or [] for p in (c.get("content") or {}).get("parts") or [])
                why = {429: "limit reached", 400: "key refused", 403: "key refused"}.get(r.status_code, f"HTTP {r.status_code}")
        raise RuntimeError(why)

    def segments(self, data, secs):
        """Speech with times, for captions."""
        errors = []
        for n_ in range(6):
            key = vault.get("groq" if not n_ else f"groq#{n_}")
            if key:
                r = requests.post("https://api.groq.com/openai/v1/audio/transcriptions", timeout=120, headers={"Authorization": "Bearer " + key}, files={"file": ("a.mp3", data)},
                                  data={"model": "whisper-large-v3-turbo", "response_format": "verbose_json", "timestamp_granularities[]": "segment"})
                if r.status_code == 200:
                    return self._short([(s["start"], s["end"], s["text"].strip()) for s in r.json().get("segments", []) if s["text"].strip()])
                errors.append(f"Groq {r.status_code}")
        if vault.get("elevenlabs"):
            r = requests.post(self.ELEVEN + "/speech-to-text", headers={"xi-api-key": vault.get("elevenlabs")}, timeout=180, files={"file": ("a.mp3", data)}, data={"model_id": "scribe_v2", "tag_audio_events": "false"})
            if r.status_code == 200:
                words = [w for w in r.json().get("words", []) if w.get("type") == "word"]
                return [(g[0]["start"], g[-1]["end"], " ".join(w["text"] for w in g)) for g in (words[i:i + 5] for i in range(0, len(words), 5))]
            errors.append("ElevenLabs " + self._eleven_why(r))
        fw = self._local_whisper()
        if fw:
            import io as io_
            self._whisper = getattr(self, "_whisper", None) or fw.WhisperModel("small", device="cpu", compute_type="int8")
            return self._short([(s.start, s.end, s.text.strip()) for s in self._whisper.transcribe(io_.BytesIO(data))[0]])
        raise ValueError("Captions need a free Groq or ElevenLabs key." + (" " + "; ".join(errors) if errors else ""))

    def words(self, data):
        """Every spoken word with its own time: [(start, end, word)]. The video editor cuts and captions with these."""
        errors = []
        for n_ in range(6):
            key = vault.get("groq" if not n_ else f"groq#{n_}")
            if key:
                r = requests.post("https://api.groq.com/openai/v1/audio/transcriptions", timeout=180, headers={"Authorization": "Bearer " + key}, files={"file": ("a.mp3", data)},
                                  data={"model": "whisper-large-v3-turbo", "response_format": "verbose_json", "temperature": "0", "timestamp_granularities[]": ["word", "segment"]})
                if r.status_code == 200:
                    j = r.json()
                    if j.get("words"):
                        return self._punctuate([(float(w["start"]), float(w["end"]), str(w["word"]).strip()) for w in j["words"] if str(w["word"]).strip()], " ".join(x["text"] for x in j.get("segments", [])))
                    return self._spread([(x["start"], x["end"], x["text"]) for x in j.get("segments", [])])
                errors.append(f"Groq {r.status_code}")
        if vault.get("elevenlabs"):
            r = requests.post(self.ELEVEN + "/speech-to-text", headers={"xi-api-key": vault.get("elevenlabs")}, timeout=240, files={"file": ("a.mp3", data)}, data={"model_id": "scribe_v2", "tag_audio_events": "false"})
            if r.status_code == 200:
                return [(w["start"], w["end"], w["text"].strip()) for w in r.json().get("words", []) if w.get("type") == "word" and w["text"].strip()]
            errors.append("ElevenLabs " + self._eleven_why(r))
        fw = self._local_whisper()
        if fw:
            import io as io_
            self._whisper = getattr(self, "_whisper", None) or fw.WhisperModel("small", device="cpu", compute_type="int8")
            return [(w.start, w.end, w.word.strip()) for x in self._whisper.transcribe(io_.BytesIO(data), word_timestamps=True)[0] for w in x.words if w.word.strip()]
        raise ValueError("Captions need a free Groq or ElevenLabs key." + (" " + "; ".join(errors) if errors else ""))

    @staticmethod
    def _punctuate(words, text):
        """Word times come without commas and full stops; the text has them. Puts them back when both hold the same words."""
        full = text.split()
        return [(a, b, t) for (a, b, _), t in zip(words, full)] if len(full) == len(words) else words

    @staticmethod
    def _spread(segs):
        out = []
        for a, b, text in segs:
            ws = text.split()
            total, at = sum(len(w) + 1 for w in ws) or 1, a
            for w in ws:
                step = (b - a) * (len(w) + 1) / total
                out.append((at, at + step, w))
                at += step
        return out

    @staticmethod
    def _short(segs):
        """Captions of a few words each, spread over the time they are spoken."""
        out = []
        for a, b, text in segs:
            words = text.split()
            parts = [" ".join(words[i:i + 5]) for i in range(0, len(words), 5)]
            step = (b - a) / max(1, len(parts))
            out += [(a + i * step, a + (i + 1) * step, p) for i, p in enumerate(parts)]
        return out

    def _stt_groq(self, wav, pcm):
        return self._groq(wav, "speech.wav")

    @staticmethod
    def _groq(data, name):
        keys = [k for k in (vault.get("groq" if not n else f"groq#{n}") for n in range(6)) if k]
        if not keys:
            raise ValueError("no Groq key")
        form = {"model": "whisper-large-v3-turbo", "temperature": "0", "response_format": "json",
                "prompt": "Hey Aethron, open Chrome. Aethron, volume 40. Agents dikhao. YouTube par gana chalao."}
        if settings["stt_language"] != "auto":
            form["language"] = settings["stt_language"]
        for key in keys:
            r = requests.post("https://api.groq.com/openai/v1/audio/transcriptions", timeout=15,
                              headers={"Authorization": "Bearer " + key}, files={"file": (name, data)}, data=form)
            if r.status_code == 200:
                break
        if r.status_code != 200:
            raise RuntimeError({401: "key refused", 429: "limit reached"}.get(r.status_code, f"HTTP {r.status_code}"))
        return r.json().get("text", "")

    def _stt_local(self, wav, pcm):
        fw = self._local_whisper()
        if not fw:
            raise RuntimeError("the offline engine is not installed (run OFFLINE VOICE.bat in the program folder)")
        if not getattr(self, "_whisper", None):
            publish("notice", text="Loading the offline speech model. The first time this downloads it.")
            self._whisper = fw.WhisperModel("small", device="cpu", compute_type="int8")
        lang = None if settings["stt_language"] == "auto" else settings["stt_language"]
        segments, _ = self._whisper.transcribe(pcm.astype(np.float32) / 32768, language=lang, vad_filter=True)
        return " ".join(s.text.strip() for s in segments)

    def _stt_google(self, wav, pcm):
        """English and Urdu are tried side by side, and the more certain one wins."""
        import speech_recognition as sr
        rec, audio = sr.Recognizer(), sr.AudioData(pcm.tobytes(), RATE, 2)
        rec.operation_timeout = 12
        want = {"en": ["en-IN"], "ur": ["ur-PK"]}.get(settings["stt_language"], ["en-IN", "ur-PK"])
        got, errors = {}, []

        def one(lang):
            try:
                r = rec.recognize_google(audio, language=lang, show_all=True)
                best = (r or {}).get("alternative", [{}])[0] if isinstance(r, dict) else {}
                if best.get("transcript"):
                    got[lang] = (best["transcript"], best.get("confidence", 0.5))
            except sr.UnknownValueError:
                pass                       # it answered, but heard no words
            except Exception as e:
                errors.append(str(e) or type(e).__name__)
        ts = [threading.Thread(target=one, args=(x,), daemon=True) for x in want]
        [t.start() for t in ts]
        [t.join(14) for t in ts]
        if not got:
            if errors and len(errors) == len(want):
                raise RuntimeError(f"no connection ({errors[0][:80]})")
            return ""
        if len(got) == 2:
            en, ur = got["en-IN"], got["ur-PK"]
            # a phrase AETHRON knows as a command counts for more than the score
            if commands.known(en[0]):
                return en[0]
            if commands.known(ur[0]):
                return ur[0]
            return ur[0] if ur[1] > en[1] + 0.08 else en[0]
        return next(iter(got.values()))[0]

    # ---- text to speech ------------------------------------------------------------------------
    def batch(self):
        return self.epoch

    def say(self, text, voice="", batch=None, follow_up=False, who="", done=None, force=False):
        if batch is not None and batch != self.epoch:
            return
        text = split_speech(text)
        with self.lock:
            self.pending_speech += 1
        self.synth_q.put({"text": text, "voice": voice, "epoch": self.epoch, "follow_up": follow_up, "who": who, "done": done, "force": force})

    def say_wait(self, text, voice, cancel, who=""):
        done = threading.Event()
        self.say(text, voice, who=who, done=done)
        end = time.time() + 60
        while not done.wait(0.1) and time.time() < end:
            if cancel.is_set():
                self.hush()
                return

    def hush(self):
        self.epoch = next(self.gen)
        self.live.interrupt()

    def pick_voice(self, text, voice=""):
        base = self.info(voice or settings["tts_voice"])
        lang = language_of(text)
        from .tongue import tongue
        if lang == "en" and tongue.language != "en" and not voice and len(text.split()) < 14:       # a short sentence keeps the voice of the conversation
            lang = "roman"
        if lang == "ur":
            loc = "ur-PK"
        elif lang == "roman":                     # only a South Asian voice pronounces Roman Urdu well
            loc = "en-IN"
        else:
            loc = base["locale"] if base["locale"].startswith("en") else "en-US"
        if base["locale"] == loc and base["id"] not in self.bad_voices:
            return base["id"]
        pool = [v for v in self.catalogue if v["id"] not in self.bad_voices] or self.catalogue
        return voices.find(pool, loc, base["gender"])["id"]

    TTS = {"edge": "Microsoft online voices", "eleven": "ElevenLabs", "deepgram": "Deepgram", "groq": "Groq Orpheus", "google": "Google voice", "windows": "Mac voice" if sys.platform == "darwin" else "Windows voice"}

    def tts_order(self):
        """The chosen engine first, then every other one that can work without asking for anything."""
        from .privacy import health
        if health():
            return ["windows"]
        want = settings["tts_engine"]
        auto = ["edge"] + (["eleven"] if vault.get("elevenlabs") else []) + (["deepgram"] if vault.get("deepgram") else []) + ["google"] + (["windows"] if sys.platform in ("win32", "darwin") else [])
        order = ([want] if want in self.TTS else []) + [e for e in auto if e != want]
        now = time.time()
        return sorted(order, key=lambda e: self.tts_rest.get(e, 0) > now)       # engines that just failed go last

    def synthesize(self, text, voice=""):
        """Returns (samples, rate)."""
        chosen, rate = self.pick_voice(text, voice), settings["tts_rate"]
        key = hashlib.sha1(f"{settings['tts_engine']}|{chosen}|{rate}|{text}".encode()).hexdigest()
        with self.lock:
            if key in self.spoken:
                self.spoken.move_to_end(key)
                return self.spoken[key]
        errors = []
        for engine in self.tts_order():
            try:
                audio = getattr(self, "_tts_" + engine)(text, chosen, rate)
                if len(audio[0]) < 400:
                    raise RuntimeError("empty audio")
                self.tts_error, self.tts_now = "", engine
                self.tts_rest.pop(engine, None)
                if len(text) < 200:                 # repeated phrases need no new request
                    with self.lock:
                        self.spoken[key] = audio
                        while len(self.spoken) > 60:
                            self.spoken.popitem(last=False)
                return audio
            except Exception as e:
                errors.append(f"{self.TTS[engine]}: {str(e)[:70] or type(e).__name__}")
                if not isinstance(e, NotForThisText):
                    fresh = self.tts_rest.get(engine, 0) < time.time()
                    self.tts_rest[engine] = time.time() + 300
                    if fresh:
                        log(f"{self.TTS[engine]}: not answering ({type(e).__name__}). Using the next voice.", level="warn")
        raise RuntimeError("No voice is available right now. " + "; ".join(errors))

    def narrate(self, text, voice=""):
        """A sentence for a film: (samples, rate, [(start, end, word)]). The Microsoft voices tell the time of each word; for others it is worked out."""
        chosen = self.pick_voice(text, voice)
        if settings["tts_engine"] in ("auto", "edge") and self.tts_rest.get("edge", 0) < time.time():
            try:
                import edge_tts

                async def get():
                    data, marks = b"", []
                    async for c in edge_tts.Communicate(text, chosen, rate="+4%", boundary="WordBoundary", connect_timeout=8, receive_timeout=20).stream():
                        if c["type"] == "audio":
                            data += c["data"]
                        elif c["type"] == "WordBoundary":
                            marks.append((c["offset"] / 1e7, (c["offset"] + c["duration"]) / 1e7, c["text"]))
                    return data, marks
                data, marks = asyncio.run(asyncio.wait_for(get(), 40))
                x, rate = self._mp3(data)
                if marks:
                    full = text.split()
                    return x, rate, [(a, b, w) for (a, b, _), w in zip(marks, full)] if len(full) == len(marks) else marks
            except Cancelled:
                raise
            except Exception as e:
                log(f"Narration: {type(e).__name__}. Using the next voice.", level="warn")
        x, rate = self.synthesize(text, voice)
        loud = np.flatnonzero(np.abs(x) > .02)
        a, b = (loud[0] / rate, loud[-1] / rate) if len(loud) else (0, len(x) / rate)
        return x, rate, self._spread([(a, b, text)])

    @staticmethod
    def _mp3(data):
        import miniaudio
        dec = miniaudio.decode(data, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1, sample_rate=OUT)
        return np.frombuffer(dec.samples, np.int16).astype(np.float32) / 32768, OUT

    def _tts_edge(self, text, chosen, rate):
        import edge_tts
        same = [v["id"] for v in self.catalogue if v["locale"] == self.info(chosen)["locale"] and v["gender"] == self.info(chosen)["gender"] and v["id"] != chosen and v["id"] not in self.bad_voices]
        last = None
        for name in [chosen] + same[:1]:            # one busy voice does not mean the service is down
            async def get(name=name):
                data = b""
                async for c in edge_tts.Communicate(text, name, rate=f"{rate:+d}%", connect_timeout=6, receive_timeout=12).stream():
                    if c["type"] == "audio":
                        data += c["data"]
                return data
            try:
                return self._mp3(asyncio.run(asyncio.wait_for(get(), 14)))
            except edge_tts.exceptions.NoAudioReceived as e:
                last = e
                if type(e).__name__ == "NoAudioReceived":
                    self.bad_voices.add(name)
        raise last

    @staticmethod
    def _tts_google(text, chosen, rate):
        from gtts import gTTS
        loc = chosen[:5]
        lang = {"ur": "ur", "hi": "hi", "ar": "ar", "bn": "bn", "tr": "tr"}.get(loc[:2], "en")
        tld = {"en-GB": "co.uk", "en-AU": "com.au", "en-CA": "ca", "en-IN": "co.in", "en-IE": "ie", "en-ZA": "co.za", "en-NG": "com.ng"}.get(loc, "com")
        buf = io.BytesIO()
        gTTS(text, lang=lang, tld=tld if lang == "en" else "com", lang_check=False, timeout=12).write_to_fp(buf)
        x, sr = Voice._mp3(buf.getvalue())
        return x, int(sr * (1.06 + rate / 260))        # this voice is a little slow

    ELEVEN = "https://api.elevenlabs.io/v1"

    def eleven_voices(self, fresh=False):
        """The voices this account may really use. Built-in ones end in 2026 and library voices need a paid plan, so nothing is assumed."""
        if self.eleven_list is None or fresh:
            r = requests.get(self.ELEVEN + "/voices", headers={"xi-api-key": vault.get("elevenlabs")}, timeout=12)
            if r.status_code != 200:
                raise RuntimeError(self._eleven_why(r))
            own = {"cloned": 0, "generated": 0, "premade": 1, "professional": 2}
            self.eleven_list = sorted(({"id": v["voice_id"], "name": v.get("name", ""), "gender": (v.get("labels") or {}).get("gender", ""), "kind": v.get("category", "")} for v in r.json().get("voices", [])),
                                      key=lambda v: own.get(v["kind"], 3))
        return self.eleven_list

    @staticmethod
    def _eleven_why(r):
        try:
            d = r.json().get("detail", "")
            code, text = (d.get("status") or d.get("code") or "", d.get("message", "")) if isinstance(d, dict) else ("", str(d))
        except (ValueError, AttributeError):
            code, text = "", ""
        if "permission" in code or "permission" in text:
            return "this key is missing a permission. In ElevenLabs open the key and allow Text to Speech, Speech to Text and Voices"
        if "quota" in code or "credits" in text:
            return "the monthly credits are used up"
        return {401: "the key was refused", 402: "this voice needs a paid plan", 403: "this voice needs a paid plan", 429: "limit reached"}.get(r.status_code) or f"HTTP {r.status_code} {text[:120]}"

    def _tts_eleven(self, text, chosen, rate):
        key = vault.get("elevenlabs")
        if not key:
            raise NotForThisText("no key saved")
        voices_ = self.eleven_voices()
        want = "female" if FEMALE.search(chosen) else "male"
        mine = settings["eleven_voice"]
        order = [v["id"] for v in voices_ if v["id"] == mine] + [v["id"] for v in voices_ if v["gender"] == want and v["id"] != mine] + [v["id"] for v in voices_ if v["gender"] != want and v["id"] != mine]
        order = [v for v in order if v not in self.eleven_bad]
        if not order:
            raise RuntimeError("this account has no voice that can be used from a program. Press Create a voice on the Voice screen")
        why = ""
        for id_ in order[:5]:
            r = requests.post(f"{self.ELEVEN}/text-to-speech/{id_}", params={"output_format": "mp3_44100_64"}, timeout=25, headers={"xi-api-key": key},
                              json={"text": text, "model_id": "eleven_v3" if language_of(text) == "ur" else "eleven_flash_v2_5"})
            if r.status_code == 200:
                return self._mp3(r.content)
            why = self._eleven_why(r)
            if r.status_code in (402, 403, 404) or "paid plan" in why:
                self.eleven_bad.add(id_)              # this one voice is closed to the account; the next may not be
                continue
            break
        raise RuntimeError(why)

    def eleven_create(self):
        """Designs a voice of its own for AETHRON. Designed voices work on the free plan too."""
        head = {"xi-api-key": vault.get("elevenlabs")}
        about = "A calm, confident male assistant voice in his thirties with a clear neutral American accent. Warm, quick and precise, studio quality."
        r = requests.post(self.ELEVEN + "/text-to-voice/design", headers=head, timeout=90, json={"voice_description": about, "auto_generate_text": True, "model_id": "eleven_ttv_v3"})
        if r.status_code != 200:
            raise RuntimeError(self._eleven_why(r))
        id_ = r.json()["previews"][0]["generated_voice_id"]
        r = requests.post(self.ELEVEN + "/text-to-voice", headers=head, timeout=60, json={"voice_name": "AETHRON", "voice_description": about, "generated_voice_id": id_})
        if r.status_code != 200:
            raise RuntimeError(self._eleven_why(r))
        self.eleven_list = None
        settings.update({"eleven_voice": r.json()["voice_id"]})

    def _stt_eleven(self, wav, pcm):
        lang = {"en": "eng", "ur": "urd"}.get(settings["stt_language"])
        r = requests.post(self.ELEVEN + "/speech-to-text", headers={"xi-api-key": vault.get("elevenlabs")}, timeout=25, files={"file": ("speech.wav", wav)},
                          data={"model_id": "scribe_v2", "tag_audio_events": "false", **({"language_code": lang} if lang else {})})
        if r.status_code != 200:
            raise RuntimeError(self._eleven_why(r))
        return r.json().get("text", "")

    @staticmethod
    def _deep(r):
        if r.status_code != 200:
            raise RuntimeError({401: "the key was refused", 402: "the credit is used up", 429: "limit reached"}.get(r.status_code, f"HTTP {r.status_code}"))
        return r

    def _stt_deepgram(self, wav, pcm):
        lang = {"en": "en", "ur": "ur"}.get(settings["stt_language"], "multi")
        r = self._deep(requests.post("https://api.deepgram.com/v1/listen", params={"model": "nova-3", "language": lang, "smart_format": "true"}, data=wav, timeout=20,
                                     headers={"Authorization": "Token " + vault.get("deepgram"), "Content-Type": "audio/wav"}))
        return r.json()["results"]["channels"][0]["alternatives"][0]["transcript"]

    def _tts_deepgram(self, text, chosen, rate):
        if not vault.get("deepgram") or language_of(text) != "en":
            raise NotForThisText("no key saved" if not vault.get("deepgram") else "English only")
        r = self._deep(requests.post("https://api.deepgram.com/v1/speak", params={"model": "aura-2-thalia-en" if FEMALE.search(chosen) else "aura-2-orion-en", "encoding": "linear16", "sample_rate": 24000, "container": "none"},
                                     json={"text": text[:1900]}, headers={"Authorization": "Token " + vault.get("deepgram")}, timeout=25))
        return np.frombuffer(r.content[:len(r.content) // 2 * 2], np.int16).astype(np.float32) / 32768, 24000

    @staticmethod
    def _tts_groq(text, chosen, rate):
        key = vault.get("groq")
        if not key or language_of(text) != "en":
            raise NotForThisText("no Groq key" if not key else "English only")
        r = requests.post("https://api.groq.com/openai/v1/audio/speech", timeout=25, headers={"Authorization": "Bearer " + key},
                          json={"model": "canopylabs/orpheus-v1-english", "voice": "hannah" if FEMALE.search(chosen) else "daniel", "input": text[:200], "response_format": "wav"})
        if len(text) > 200:
            raise NotForThisText("too long for this voice")
        if r.status_code != 200:
            raise RuntimeError({400: "accept the terms of the Orpheus model once in the Groq console", 429: "limit reached"}.get(r.status_code, f"HTTP {r.status_code}"))
        return Voice._mp3(r.content)

    def _tts_windows(self, text, chosen, rate):
        if sys.platform not in ("win32", "darwin"):
            raise NotForThisText("Windows and Mac only")
        if language_of(text) == "ur":
            raise NotForThisText("no Urdu voice in Windows")
        return self._sapi(text, rate)

    @staticmethod
    def _sapi(text, rate):
        import os
        import tempfile
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        script = ("Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  "$v=$s.GetInstalledVoices()|?{$_.Enabled}|%{$_.VoiceInfo}; "
                  "$p=($v|?{$_.Culture.Name -eq 'en-US' -and $_.Gender -eq 'Male'}|select -First 1); "
                  "if(!$p){$p=($v|?{$_.Gender -eq 'Male'}|select -First 1)}; if($p){$s.SelectVoice($p.Name)}; "
                  f"$s.Rate={max(-10, min(10, round(rate / 10)))}; $s.SetOutputToWaveFile('{path}'); "
                  "[Console]::InputEncoding=[Text.Encoding]::UTF8; $s.Speak([Console]::In.ReadToEnd()); $s.Dispose()")
        try:
            if sys.platform == "darwin":
                from . import mac
                mac.say(text, path, rate)
            else:
                subprocess.run(["powershell", "-NoProfile", "-Command", script], input=text, text=True, encoding="utf-8",
                           timeout=40, check=True, capture_output=True, creationflags=0x08000000)
            with wave.open(path) as w:
                data, sr = np.frombuffer(w.readframes(w.getnframes()), np.int16), w.getframerate()
                if w.getnchannels() == 2:
                    data = data[::2]
            return data.astype(np.float32) / 32768, sr
        finally:
            os.unlink(path)

    def _synth_loop(self):
        while True:
            job = self.synth_q.get()
            job["audio"] = None
            if settings["voice_muted"] and not job.get("force"):
                job["text"] = ""
            if job["text"] and re.search(r"\w", job["text"]) and job["epoch"] == self.epoch:
                try:
                    job["audio"] = self.synthesize(job["text"], job["voice"])
                except Exception as e:
                    if not self.tts_error:
                        log(str(e), level="error")
                        publish("notice", text=f"{e}. Replies stay on screen.", level="error")
                    self.tts_error = str(e)
                    self._push()
            self.play_q.put(job)

    def _play_loop(self):
        while True:
            job = self.play_q.get()
            try:
                while self.live.speaking and job["epoch"] == self.epoch:
                    time.sleep(0.05)
                if job["audio"] and job["epoch"] == self.epoch:
                    self.speaking, self.saying = True, job["text"]
                    self.echo.start()
                    with core.hold("speaking", job["who"]):
                        publish("speaking", text=job["text"], who=job["who"])
                        self._play(*job["audio"], job["epoch"])
            except Exception as e:
                self.tts_error = f"No speaker is available ({type(e).__name__})."
                self._push()
            finally:
                with self.lock:
                    self.pending_speech -= 1
                    idle = self.pending_speech == 0
                if idle or job["epoch"] != self.epoch:
                    self.speaking, self.out_level = False, 0.0
                    self.quiet_until = time.time() + 0.6
                    publish("level", source="voice", level=0, bands=[])
                if job["done"]:
                    job["done"].set()
                if job["follow_up"] and job["epoch"] == self.epoch and settings["follow_up"] and self.mic_ok:
                    time.sleep(0.35)
                    self.listen("follow", wait=6, chime=False)

    def _play(self, x, rate, epoch):
        import sounddevice as sd
        x = x * (settings["tts_volume"] / 100)
        block = int(rate * 0.04)
        win = np.hanning(block)
        with sd.OutputStream(samplerate=rate, channels=1, dtype="float32", blocksize=block, latency="low") as out:
            for i in range(0, len(x), block):
                if epoch != self.epoch:
                    return
                b = x[i:i + block]
                if len(b) < block:
                    b = np.pad(b, (0, block - len(b)))
                spec = np.abs(np.fft.rfft(b * win))[1:200]
                self.out_level = float(np.sqrt(np.mean(b * b)))
                bands = [float(min(1, np.log1p(p.mean() * 3) / 2.6)) for p in np.array_split(spec, 16)]
                publish("level", source="voice", level=float(min(1, np.sqrt(np.mean(b * b)) * 5)), bands=bands)
                out.write(b.astype(np.float32).reshape(-1, 1))

    # ---- effects ------------------------------------------------------------------------------------
    def sfx(self, name, seconds=0):
        if not settings["sfx"]:
            return

        def run():
            try:
                import sounddevice as sd
                key = (name, seconds)
                if key not in self._sfx:
                    self._sfx[key] = _boot(seconds or 7) if name == "boot" else SFX[name]()
                x = self._sfx[key] * settings["sfx_volume"] / 100
                self.quiet_until = max(self.quiet_until, time.time() + len(x) / OUT + 0.15) if self.mode != "listen" else self.quiet_until
                with sd.OutputStream(samplerate=OUT, channels=1, dtype="float32") as out:
                    out.write(x.astype(np.float32).reshape(-1, 1))
            except Exception:
                pass      # effects are optional
        threading.Thread(target=run, daemon=True).start()


voice = Voice()
brain.voice = voice
stopper.on_stop(voice.hush)
stopper.on_stop(lambda: voice.live.halt())
