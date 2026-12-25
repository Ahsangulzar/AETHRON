"""Google Gemini through its own interface, against a stand-in that is as strict as the real one."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from aethron import brain as B, gemini
from aethron.config import vault
from aethron.llm import llm

seen = []


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def out(self, code, body, kind="application/json"):
        b = body.encode()
        self.send_response(code)
        self.send_header("content-length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        q = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if self.headers.get("authorization") or not self.headers.get("x-goog-api-key", "").startswith("AQ."):
            return self.out(401, json.dumps({"error": {"message": "Request had invalid authentication credentials."}}))
        if self.headers["x-goog-api-key"] == "AQ.used":
            return self.out(429, json.dumps({"error": {"message": "You exceeded your current quota", "details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}, {"retryDelay": "31s"}]}}))
        seen.append(q)
        prev = None
        for c in q["contents"]:
            assert c["role"] in ("user", "model") and c["role"] != prev and c["parts"]
            prev = c["role"]
            calls = [p for p in c["parts"] if "functionCall" in p]
            if calls and not calls[0].get("thoughtSignature"):
                return self.out(400, json.dumps({"error": {"message": "Function call is missing a thought_signature"}}))
        assert q["contents"][0]["role"] == "user"
        text = json.dumps(q["tools"]) if q.get("tools") else ""
        assert '"type": "string"' not in text and "additionalProperties" not in text
        last = q["contents"][-1]["parts"][-1]
        if "functionResponse" in last:
            parts = [[{"text": "thinking", "thought": True}, {"text": "Memory is "}], [{"text": "fine."}]]
        else:
            parts = [[{"functionCall": {"name": "system_status", "args": {}}, "thoughtSignature": "SIG1"}, {"functionCall": {"name": "list_windows", "args": {}}}]]
        self.out(200, "".join("data: " + json.dumps({"candidates": [{"content": {"role": "model", "parts": p}}]}) + "\r\n\r\n" for p in parts))


@pytest.fixture
def google(monkeypatch):
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(gemini, "BASE", f"http://127.0.0.1:{s.server_port}")
    monkeypatch.setattr(llm, "order", lambda: ["gemini"])
    seen.clear()
    llm.cool.clear()
    llm.used.clear()
    vault.set("gemini", "AQ.good")
    yield
    vault.set("gemini", "")
    vault.set("gemini#1", "")
    llm.cool.clear()
    s.shutdown()


def test_agent_works_with_a_new_style_key(google):
    out = B.run_loop([{"role": "system", "content": "x"}, {"role": "assistant", "content": "old"}, {"role": "user", "content": "memory?"}], ["system"], "T", threading.Event())
    assert out == "Memory is fine."
    sent = seen[-1]["contents"]
    assert [p.get("thoughtSignature") for c in sent for p in c["parts"] if "functionCall" in p] == ["SIG1", None]
    assert sum("functionResponse" in p for c in sent for p in c["parts"]) == 2


def test_steps_of_another_service_are_accepted(google):
    msgs = [{"role": "user", "content": "a"}, {"role": "assistant", "content": None, "tool_calls": [{"id": "1", "type": "function", "function": {"name": "system_status", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "1", "name": "system_status", "content": "ok"}]
    assert llm.chat(msgs)["content"] == "Memory is fine."


def test_used_up_for_today_moves_to_the_next_key(google):
    vault.set("gemini", "AQ.used")
    vault.set("gemini#1", "AQ.good")
    assert llm.chat([{"role": "user", "content": "a"}])["tool_calls"]
    assert "today" in llm.notes[("gemini", 0)]


def test_pictures_are_sent(google):
    llm.chat([{"role": "user", "content": [{"type": "text", "text": "what"}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,QUJD"}}]}], need_vision=True)
    assert seen[-1]["contents"][0]["parts"][1]["inlineData"] == {"mimeType": "image/jpeg", "data": "QUJD"}
