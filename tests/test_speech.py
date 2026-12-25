"""ElevenLabs as a free account of 2026 sees it, and Deepgram."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest

from aethron import api
from aethron.config import settings, vault
from aethron.voice import Voice, voice

acc = {"voices": [], "said": []}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def out(self, code, body):
        b = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("content-length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self.out(200, {"voices": acc["voices"]}) if self.headers["xi-api-key"] == "good" else self.out(401, {"detail": {"status": "invalid_api_key", "message": "Invalid API key"}})

    def do_POST(self):
        self.rfile.read(int(self.headers["content-length"]))
        if self.path.endswith("/design"):
            return self.out(200, {"previews": [{"generated_voice_id": "g1"}]})
        if self.path.endswith("/text-to-voice"):
            acc["voices"].append({"voice_id": "own", "name": "AETHRON", "category": "generated"})
            return self.out(200, {"voice_id": "own"})
        if self.path.endswith("/speech-to-text"):
            return self.out(200, {"text": "کروم کھولو"})
        id_ = self.path.split("/")[-1].split("?")[0]
        acc["said"].append(id_)
        self.out(402, {"detail": {"status": "payment_required", "message": "Library voices need a paid plan"}}) if id_ == "library" else self.out(200, b"mp3")


@pytest.fixture
def eleven(monkeypatch):
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(Voice, "ELEVEN", f"http://127.0.0.1:{s.server_port}/v1")
    monkeypatch.setattr(voice, "_mp3", lambda d: (np.ones(9000, np.float32), 24000))
    acc.update(voices=[], said=[])
    yield
    vault.set("elevenlabs", "")
    settings.update({"tts_engine": "auto", "eleven_voice": ""})
    voice.eleven_list, voice.eleven_bad = None, set()
    s.shutdown()


def test_closed_voice_is_skipped(eleven):
    acc["voices"] = [{"voice_id": "library", "name": "L", "category": "premade", "labels": {"gender": "male"}}, {"voice_id": "mine", "name": "M", "category": "professional"}]
    assert api.speech_key("good") == "Connected" and settings["tts_engine"] == "eleven"
    assert acc["said"] == ["library", "mine"]
    voice._tts_eleven("Again", "en-US-AndrewNeural", 0)
    assert acc["said"] == ["library", "mine", "mine"]


def test_account_without_voices_gets_its_own(eleven):
    assert "Create a voice" in api.speech_key("good")
    api.eleven_voice()
    voice._tts_eleven("Hello", "en-US-AndrewNeural", 0)
    assert acc["said"][-1] == "own"
    assert voice._stt_eleven(b"", None) == "کروم کھولو"


def test_wrong_key_is_explained(eleven):
    with pytest.raises(ValueError, match="key was refused"):
        api.speech_key("bad")
    assert not vault.get("elevenlabs")
