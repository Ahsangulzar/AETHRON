"""The Discord link against a stand-in that behaves like Discord's gateway and web interface."""
import asyncio
import json
import threading
import time

import pytest
from conftest import SLOW
from aiohttp import web

from aethron import approvals, discord_link as D
from aethron.config import WORKSPACE, log, settings, store, vault
from aethron.phone import phone

TOKEN = "MTIzNDU2Nzg5MDEyMzQ1Njc4." + "Gabcde." + "x" * 30
got, box = [], {"ws": None, "ids": [], "limit": 0}


async def me(r):
    if r.headers["Authorization"] != "Bot " + TOKEN:
        return web.json_response({"message": "401: Unauthorized"}, status=401)
    return web.json_response({"id": "999", "username": "aethron-bot", "bot": True})


async def post(r):
    if box["limit"]:
        box["limit"] -= 1
        return web.json_response({"retry_after": 0.1}, status=429)
    if r.content_type.startswith("multipart"):
        form = await r.post()
        got.append(("file", form["files[0]"].filename, form["files[0]"].file.read()))
    elif r.path.endswith("typing"):
        return web.Response(status=204)
    else:
        got.append((r.path.split("/")[-1], await r.json()))
    return web.json_response({"id": "1"})


async def gate(r):
    ws = web.WebSocketResponse()
    await ws.prepare(r)
    await ws.send_json({"op": 10, "d": {"heartbeat_interval": 400}})
    async for m in ws:
        j = json.loads(m.data)
        if j["op"] == 2:
            box["ids"].append(j["d"])
            box["ws"] = ws
            await ws.send_json({"op": 0, "t": "READY", "s": 1, "d": {}})
        elif j["op"] == 1:
            await ws.send_json({"op": 11})
    return ws


@pytest.fixture(scope="module", autouse=True)
def server():
    loop, up = asyncio.new_event_loop(), threading.Event()

    async def go():
        app = web.Application()
        app.router.add_get("/api/users/@me", me)
        app.router.add_post("/api/{rest:.*}", post)
        app.router.add_get("/", gate)
        run = web.AppRunner(app)
        await run.setup()
        s = web.TCPSite(run, "127.0.0.1", 0)
        await s.start()
        box["port"], box["loop"] = s._server.sockets[0].getsockname()[1], loop
        up.set()
    threading.Thread(target=lambda: (asyncio.set_event_loop(loop), loop.create_task(go()), loop.run_forever()), daemon=True).start()
    up.wait(5)
    D.API, D.GATEWAY = f"http://127.0.0.1:{box['port']}/api", f"ws://127.0.0.1:{box['port']}"
    phone.discord.start()
    phone.discord.connect(TOKEN)
    yield
    phone.discord.unlink()


def until(ok, secs=6):
    end = time.time() + secs * SLOW
    while time.time() < end:
        if ok():
            return True
        time.sleep(0.02)
    return False


n = [1000]


def say(text, who="42", t="MESSAGE_CREATE", **kw):
    n[0] += 1
    d = {"id": str(n[0]), "channel_id": "77", "author": {"id": who, "username": "anwaar"}, "content": text, **kw}
    asyncio.run_coroutine_threadsafe(box["ws"].send_json({"op": 0, "s": n[0], "t": t, "d": d}), box["loop"]).result(3)


def texts():
    return [g[1]["content"] for g in got if g[0] == "messages"]


def test_link_only_with_the_code_and_only_one_person():
    assert until(lambda: phone.discord.state == "on")
    assert box["ids"][0]["intents"] == 4096 and "client_id=999" in phone.discord.status()["invite"]
    say("hello", who="66")
    time.sleep(0.2)
    assert not got and not settings["dc_user"]
    say(phone.discord.code)
    assert until(lambda: any("Linked" in t for t in texts())) and settings["dc_user"] == "42" and phone.status()["discord"]["linked"]
    got.clear()
    say("system status", who="66")                 # a stranger cannot command anything, not even get an answer
    time.sleep(0.4)
    assert not got


def test_commands_and_long_answers():
    got.clear()
    say("system status")
    assert until(lambda: any("Processor" in t for t in texts()))
    got.clear()
    box["limit"] = 1
    phone.discord.send("line\n" * 900)
    assert len(texts()) == 3 and all(len(t) <= 2000 for t in texts()) and all(g[1]["allowed_mentions"] == {"parse": []} for g in got)


def test_buttons_answer_a_question():
    got.clear()
    out = []
    approvals.listeners.append(phone._approval)
    threading.Thread(target=lambda: out.append(approvals.request("Run a command", "echo hi", "Forge"))).start()
    assert until(lambda: any(g[1].get("components") for g in got if g[0] == "messages"))
    id_ = next(g[1]["components"][0]["components"][0]["custom_id"] for g in got if g[1].get("components"))
    say("", t="INTERACTION_CREATE", user={"id": "66"}, token="tt", data={"custom_id": id_})
    time.sleep(0.2)
    assert not out                                  # not from a stranger
    say("", t="INTERACTION_CREATE", user={"id": "42"}, token="tt", data={"custom_id": id_}, message={"content": "q"})
    assert until(lambda: out) and out == [True]
    approvals.listeners.remove(phone._approval)


def test_files_and_foreign_links():
    got.clear()
    p = WORKSPACE / "leads.txt"
    p.write_text("a")
    assert "Discord" in phone.send_file(p) and got[0][:2] == ("file", "leads.txt")
    say("", attachments=[{"url": "http://192.168.1.1/admin", "filename": "../../x", "size": 5}])
    time.sleep(0.3)
    assert not (WORKSPACE / "From phone").exists()


def test_line_comes_back():
    k = len(box["ids"])
    asyncio.run_coroutine_threadsafe(box["ws"].close(), box["loop"]).result(3)
    assert until(lambda: len(box["ids"]) > k, 9)


def test_wrong_tokens():
    for bad in ("hello", "a.b.c"):
        with pytest.raises(ValueError):
            phone.discord.connect(bad)
    with pytest.raises(ValueError, match="refused"):
        phone.discord.connect(TOKEN[:-1] + "y")
    assert vault.get("discord") == TOKEN


def test_the_token_never_reaches_the_log():
    log(f"boom https://x/?key=AIzaSyA1234567890123456789012345 {TOKEN}")
    row = store.all("SELECT text FROM log ORDER BY id DESC LIMIT 1")[0]["text"]
    assert TOKEN not in row and "AIza" not in row and "[key]" in row
