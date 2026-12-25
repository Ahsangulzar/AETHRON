"""WhatsApp and Telegram, against stand-ins for both services."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from conftest import SLOW

from aethron import phone as P, whatsapp as W
from aethron.config import settings, vault

box = {"in": [], "out": [], "offset": 7, "polls": 0}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, body=None):
        b = json.dumps(body).encode() if body is not None else b""
        self.send_response(code)
        self.send_header("content-length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.headers["authorization"] != "Bearer good-key-123456":
            return self.reply(400, {"error": {"code": 100, "message": "bad token"}})
        if "/media/" in self.path:
            return self.reply(200, {"id": "m", "url": f"http://127.0.0.1:{self.server.server_port}/file/x", "mime_type": "application/pdf", "file_size": 4})
        if "/file/" in self.path:
            return self.reply(200, "PDF")
        box["polls"] += 1
        box["last"] = self.path
        end = time.time() + 0.6
        while not box["in"] and time.time() < end:
            time.sleep(0.02)
        if not box["in"]:
            return self.reply(204)
        msgs, box["in"] = box["in"], []
        box["offset"] += len(msgs)
        self.reply(200, {"next_offset": box["offset"], "entry": [{"changes": [{"value": {"contacts": [{"wa_id": "user:1", "profile": {"name": "Anwaar"}}], "messages": msgs}}]}]})

    def do_POST(self):
        body = self.rfile.read(int(self.headers["content-length"]))
        j = json.loads(body) if b"messaging_product" in body and body[:1] == b"{" else {}
        box["out"].append((self.path.split("/")[-1], j))
        self.reply(200, {"success": True, "id": "media1", "messages": [{"id": "x"}]})


@pytest.fixture
def wa(monkeypatch):
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(W, "API", f"http://127.0.0.1:{s.server_port}")
    box.update({"in": [], "out": [], "polls": 0})
    ph = P.Phone()
    yield ph
    vault.set("whatsapp", "")
    settings.update({"wa_user": "", "wa_name": "", "wa_offset": 0})
    s.shutdown()


def until(fn, secs=9):
    end = time.time() + secs * SLOW
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.03)


def msg(id_, text, **more):
    return {"id": id_, "from": "user:1", "timestamp": str(int(time.time())), "type": "text", "text": {"body": text}, **more}


def texts():
    return [j["text"]["body"] for p, j in box["out"] if p == "messages" and j.get("type") == "text"]


def test_whatsapp_refuses_a_wrong_key(wa):
    with pytest.raises(ValueError, match="refused this key"):
        wa.whatsapp.connect("wrong-key-000000")
    assert not vault.get("whatsapp")


def test_whatsapp_links_answers_and_never_twice(wa):
    wa.whatsapp.connect(" good-key-123456 \n")
    wa.whatsapp.start()
    box["in"] = [msg("a", "/agents"), msg("a", "/agents")]
    assert until(lambda: any("Atlas, Research" in t for t in texts()))
    assert settings["wa_name"] == "Anwaar" and texts()[0].startswith("Linked")
    time.sleep(0.3)
    assert sum("Atlas, Research" in t for t in texts()) == 1
    assert any(p == "statuses" and j.get("typing_indicator") for p, j in box["out"])
    assert settings["wa_offset"] == box["offset"]
    assert "WhatsApp" in wa.send("**Done** now")
    assert texts()[-1] == "*Done* now"


def test_whatsapp_ignores_old_messages_and_saves_files(wa):
    from aethron.config import WORKSPACE
    wa.whatsapp.connect("good-key-123456")
    wa.whatsapp.start()
    old = msg("b", "/agents")
    old["timestamp"] = str(int(time.time()) - 5000)
    box["in"] = [old, {**msg("c", ""), "type": "document", "document": {"id": "m", "filename": "plan../x.pdf"}}]
    assert until(lambda: any("Saved in the workspace" in t for t in texts()))
    assert not any("Atlas" in t for t in texts())
    assert [f.name for f in (WORKSPACE / "From WhatsApp").iterdir()]


def test_blocked_telegram_keeps_the_token_and_says_why(monkeypatch):
    ph = P.Phone()
    ph.API = "http://127.0.0.1:9"
    tok = "123456789:" + "A" * 35
    try:
        s = ph.connect(f"Use this token to access the HTTP API:\n{tok}\nKeep your token secure")
        assert vault.get("telegram") == tok and "block" in s["error"]
    finally:
        vault.set("telegram", "")
