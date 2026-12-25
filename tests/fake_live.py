"""A stand-in for the Gemini Live service: checks the messages and answers like the real one."""
import asyncio
import base64
import json
import threading

import numpy as np
from aiohttp import web

log = []
plan = {"models": ["gemini-4-live", "gemini-3.8-live"], "quota_keys": set(), "quota_models": set(), "refuse_behavior": False, "dead": False, "say": None, "secs": 1.0}


def tone(secs):
    t = np.arange(int(24000 * secs)) / 24000
    return base64.b64encode((np.sin(2 * np.pi * 220 * t) * 9000).astype(np.int16).tobytes()).decode()


async def models(r):
    if r.headers.get("x-goog-api-key") == "BAD":
        return web.json_response({"error": {"message": "API key not valid"}}, status=400)
    return web.json_response({"models": [{"name": "models/" + m, "supportedGenerationMethods": ["bidiGenerateContent"]} for m in plan["models"]]
                              + [{"name": "models/gemini-3.8-flash", "supportedGenerationMethods": ["generateContent"]}]})


async def live(r):
    ws = web.WebSocketResponse(max_msg_size=0)
    await ws.prepare(r)
    first = json.loads((await ws.receive()).data)
    s = first["setup"]
    log.append(("setup", r.query.get("key") or r.headers.get("x-goog-api-key"), s))
    known = {"model", "generationConfig", "systemInstruction", "tools", "realtimeInputConfig", "inputAudioTranscription", "outputAudioTranscription", "contextWindowCompression", "sessionResumption"}
    if set(s) - known:
        return await ws.close(code=1007, message=b"Invalid JSON payload. Unknown name") or ws
    if plan["refuse_behavior"] and any("behavior" in f for f in s["tools"][0]["functionDeclarations"]):
        return await ws.close(code=1007, message=b"Invalid JSON payload received. Unknown name behavior") or ws
    if "key" in r.query and plan.get("header_only"):
        return await ws.close(code=1008, message=b"API key not valid. Please pass a valid API key.") or ws
    if (r.query.get("key") or r.headers.get("x-goog-api-key")) in plan["quota_keys"] or s["model"].split("/")[1] in plan["quota_models"]:
        return await ws.close(code=1011, message=b"You exceeded your current quota, please check your plan") or ws
    await ws.send_json({"setupComplete": {}})
    await ws.send_json({"sessionResumptionUpdate": {"newHandle": "h1", "resumable": True}})
    voiced = quiet = 0.0
    talking = None

    async def answer(text, heard=""):
        if heard:
            await ws.send_json({"serverContent": {"inputTranscription": {"text": heard}}})
        await asyncio.sleep(0.05)
        await ws.send_json({"serverContent": {"outputTranscription": {"text": text}}})
        for _ in range(int(plan["secs"] * 10)):
            await ws.send_json({"serverContent": {"modelTurn": {"parts": [{"inlineData": {"mimeType": "audio/pcm;rate=24000", "data": tone(0.1)}}]}}})
        await ws.send_json({"serverContent": {"turnComplete": True}})

    async for m in ws:
        if m.type.name not in ("TEXT", "BINARY"):
            break
        j = json.loads(m.data)
        log.append(("in", next(iter(j)), j))
        if plan["dead"]:
            continue
        if "toolResponse" in j:
            f = j["toolResponse"]["functionResponses"][0]
            await answer("Result: " + f["response"]["result"][:60])
            continue
        ri = j.get("realtimeInput", {})
        if "text" in ri:
            await answer("You said: " + ri["text"][:80])
        if "video" in ri:
            assert ri["video"]["mimeType"] == "image/jpeg" and base64.b64decode(ri["video"]["data"])[:2] == b"\xff\xd8"
            log.append(("video", len(ri["video"]["data"])))
        if "audio" in ri:
            assert ri["audio"]["mimeType"] == "audio/pcm;rate=16000"
            x = np.frombuffer(base64.b64decode(ri["audio"]["data"]), np.int16)
            if np.abs(x).max() > 1500:
                voiced, quiet = voiced + len(x) / 16000, 0
            elif voiced:
                quiet += len(x) / 16000
            if voiced > 0.2 and quiet > 0.5:
                voiced = quiet = 0
                say = plan["say"]
                if isinstance(say, dict):
                    await ws.send_json({"serverContent": {"inputTranscription": {"text": say["heard"]}}})
                    await ws.send_json({"toolCall": {"functionCalls": [{"id": "f1", "name": say["name"], "args": say["args"]}]}})
                else:
                    await answer("Hello, I heard you.", "how are you")
    if talking:
        talking.cancel()
    return ws


def serve():
    loop, box, up = asyncio.new_event_loop(), {}, threading.Event()

    async def go():
        app = web.Application()
        app.router.add_get("/v1beta/models", models)
        app.router.add_get("/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent", live)
        run = web.AppRunner(app)
        await run.setup()
        site = web.TCPSite(run, "127.0.0.1", 0)
        await site.start()
        box["port"] = site._server.sockets[0].getsockname()[1]
        up.set()

    def main():
        asyncio.set_event_loop(loop)
        loop.create_task(go())
        loop.run_forever()
    threading.Thread(target=main, daemon=True).start()
    up.wait(10)
    return f"http://127.0.0.1:{box['port']}"
