"""A provider with a small free plan: 8,000 tokens a minute, counted with the room kept for the answer, as Groq does."""
import json
import time
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

used, seen = defaultdict(deque), []


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.reply(200, {"data": [{"id": "openai/gpt-oss-120b"}]})

    def reply(self, code, body, **head):
        b = json.dumps(body).encode()
        self.send_response(code)
        for k, v in head.items():
            self.send_header(k.replace("_", "-"), str(v))
        self.send_header("content-length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["content-length"]))
        q, key = json.loads(raw), self.headers.get("authorization", "")
        lane = (key, q["model"])          # every model has its own allowance
        size = len(json.dumps(q["messages"], ensure_ascii=False)) // 4 + len(json.dumps(q.get("tools", []))) // 4 + q.get("max_tokens", 4096)
        seen.append((key, size))
        if key.endswith("USEDUP"):
            return self.reply(429, {"error": {"message": "Rate limit reached for requests per day (RPD): Limit 100, Used 100. Please try again in 7m12s."}}, retry_after=432)
        if size > 8000:
            return self.reply(413, {"error": {"message": f"Request too large for model on tokens per minute (TPM): Limit 8000, Requested {size}, please reduce your message size and try again."}})
        d, now = used[lane], time.time()
        while d and d[0][0] < now - self.server.window:
            d.popleft()
        if sum(n for _, n in d) + size > 8000:
            return self.reply(429, {"error": {"message": "Rate limit reached (TPM): Limit 8000"}}, retry_after=round(self.server.window - (now - d[0][0]), 1) if d else 1)
        d.append((now, size))
        last, tools, calls, text = q["messages"][-1], [t["function"]["name"] for t in q.get("tools", [])], [], "Done, here is the result."
        said = str(last.get("content"))
        if last["role"] == "user" and "ask team" in said and "delegate" in tools:
            calls = [("delegate", {"tasks": [{"agent": a, "task": f"{a} part"} for a in ("Atlas", "Vector", "Quill")]})]
        elif last["role"] == "user" and "battery" in said:
            calls = [("system_status", {})] if "system_status" in tools else [("more_tools", {"areas": ["system"]})]
        delta = {"content": text} if not calls else {"tool_calls": [{"index": i, "id": f"c{i}", "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(calls)]}
        b = ("data: " + json.dumps({"choices": [{"delta": delta}]}) + "\n\ndata: [DONE]\n\n").encode()
        self.send_response(200)
        self.send_header("x-ratelimit-limit-tokens", "8000")
        self.end_headers()
        self.wfile.write(b)


def serve(window=3.0):
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    s.window = window
    import threading
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s, f"http://127.0.0.1:{s.server_port}/v1"
