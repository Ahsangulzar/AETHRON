"""Google Gemini through its own interface. New keys (they start with AQ.) are often refused on the OpenAI-style one."""
import json
import re

BASE = "https://generativelanguage.googleapis.com/v1beta"
NO_SIGNATURE = "skip_thought_signature_validator"        # for steps that another service has taken


def schema(p):
    """The service knows a smaller set of schema words and writes types in capitals."""
    if not isinstance(p, dict):
        return p
    out = {}
    for k, v in p.items():
        if k == "type" and isinstance(v, str):
            out[k] = v.upper()
        elif k == "properties":
            out[k] = {n: schema(q) for n, q in v.items()}
        elif k in ("description", "required", "items", "enum"):
            out[k] = schema(v)
    return out


def declarations(tools):
    out = []
    for t in tools or []:
        f = t["function"]
        d = {"name": f["name"], "description": f["description"]}
        if (f.get("parameters") or {}).get("properties"):
            d["parameters"] = schema(f["parameters"])
        out.append(d)
    return out


def _parts(content):
    if isinstance(content, str) or content is None:
        return [{"text": content}] if content else []
    out = []
    for c in content:
        if c.get("type") == "text":
            out.append({"text": c["text"]})
        elif c.get("type") == "image_url":
            kind, data = re.match(r"data:([^;]+);base64,(.+)", c["image_url"]["url"], re.S).groups()
            out.append({"inlineData": {"mimeType": kind, "data": data}})
    return out


def body(messages, tools, max_tokens):
    system, contents = [], []

    def add(role, parts):
        if not parts:
            return
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"] += parts
        else:
            contents.append({"role": role, "parts": parts})
    for m in messages:
        if m["role"] == "system":
            system += _parts(m["content"])
        elif m["role"] == "tool":
            add("user", [{"functionResponse": {"name": m.get("name") or "tool", "response": {"result": str(m["content"])}}}])
        elif m["role"] == "assistant":
            parts = _parts(m.get("content"))
            for i, c in enumerate(m.get("tool_calls") or []):
                p = {"functionCall": {"name": c["function"]["name"], "args": json.loads(c["function"]["arguments"] or "{}")}}
                sign = c.get("signature") or (NO_SIGNATURE if i == 0 else "")
                if sign:
                    p["thoughtSignature"] = sign
                parts.append(p)
            add("model", parts)
        else:
            add("user", _parts(m["content"]))
    if contents and contents[0]["role"] == "model":              # a talk always opens with the user
        contents.insert(0, {"role": "user", "parts": [{"text": "(earlier conversation)"}]})
    out = {"contents": contents, "generationConfig": {"maxOutputTokens": max(2048, max_tokens * 2)}}
    if system:
        out["systemInstruction"] = {"parts": system}
    if tools:
        out["tools"] = [{"functionDeclarations": declarations(tools)}]
    return out


def read(chunk):
    """(text, tool calls, reason) of one piece of the answer."""
    text, calls, reason = "", [], ""
    for c in chunk.get("candidates") or []:
        reason = c.get("finishReason") or reason
        for p in (c.get("content") or {}).get("parts") or []:
            if p.get("functionCall"):
                f = p["functionCall"]
                calls.append({"id": "", "type": "function", "signature": p.get("thoughtSignature", ""),
                              "function": {"name": f.get("name", ""), "arguments": json.dumps(f.get("args") or {}, ensure_ascii=False)}})
            elif p.get("text") and not p.get("thought"):
                text += p["text"]
    if not reason and (chunk.get("promptFeedback") or {}).get("blockReason"):
        reason = chunk["promptFeedback"]["blockReason"]
    return text, calls, reason


def error(status, text):
    """(message, status, seconds to wait, used up for today)"""
    try:
        e = json.loads(text)
        e = (e[0] if isinstance(e, list) else e).get("error", {})
    except (ValueError, AttributeError, IndexError):
        e = {}
    msg, wait, daily = e.get("message", text[:300]), 0.0, False
    for d in e.get("details") or []:
        if d.get("retryDelay"):
            wait = float(re.sub(r"[^0-9.]", "", d["retryDelay"]) or 0)
        for v in d.get("violations") or []:
            daily = daily or "PerDay" in str(v.get("quotaId", ""))
    if re.search(r"api key|unauthenticated|credential|auth key", msg, re.I) and status in (400, 401, 403):
        status = 401
    return msg, status, wait, daily and status == 429
