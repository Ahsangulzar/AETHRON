"""Local server between the interface and the engine. Reachable from this computer only, with a secret per start."""
import asyncio
import json
import re
import secrets
import threading
import time
from pathlib import Path

from aiohttp import WSMsgType, web

from .api import ACTIONS
from .bus import subscribe
from . import privacy
from .config import redact

UI = Path(__file__).resolve().parent / "ui"
UPLOADS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mpg", ".mpeg", ".3gp", ".wmv", ".jpg", ".jpeg", ".png", ".webp", ".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac"}
PAPERS = {".pdf", ".docx", ".xlsx", ".pptx", ".csv", ".tsv", ".txt", ".md", ".json", ".xml", ".srt", ".log", ".rtf", ".zip", ".gif", ".bmp"}
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self'; connect-src 'self' ws://127.0.0.1:*; "
       "script-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


def _answer(fn, args):
    """Runs one action. A StopIteration (an id that does not exist) cannot travel through a future: before Python 3.12 the request would wait for ever."""
    try:
        return fn(**args)
    except StopIteration:
        raise ValueError("That entry no longer exists.") from None


class Server:
    def __init__(self, port=0):
        self.port, self.token = port, secrets.token_urlsafe(32)
        self.loop, self.socks, self.ready = None, set(), threading.Event()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/?k={self.token}"

    def start(self):
        threading.Thread(target=lambda: asyncio.run(self._main()), daemon=True, name="server").start()
        if not self.ready.wait(15):
            raise RuntimeError("The local server did not start.")
        subscribe(self._event)

    def _event(self, event):
        if self.socks:
            text = json.dumps(event, ensure_ascii=False, default=str)
            self.loop.call_soon_threadsafe(lambda: [q.put_nowait(text) for q in list(self.socks) if q.qsize() < 2000])

    def _allowed(self, req):
        host = req.headers.get("Host", "")
        origin = req.headers.get("Origin")
        return (host == f"127.0.0.1:{self.port}" and origin in (None, f"http://127.0.0.1:{self.port}")
                and secrets.compare_digest(req.cookies.get("aethron", ""), self.token))

    async def _index(self, req):
        if secrets.compare_digest(req.query.get("k", ""), self.token) and req.headers.get("Host") == f"127.0.0.1:{self.port}":
            res = web.HTTPFound("/")
            res.set_cookie("aethron", self.token, httponly=True, samesite="Strict")
            raise res
        if not self._allowed(req):
            return web.Response(status=403, text="Open AETHRON from its desktop icon.")
        return web.FileResponse(UI / "index.html", headers={"Content-Security-Policy": CSP, "Cache-Control": "no-store"})

    async def _static(self, req):
        path = (UI / req.match_info["path"]).resolve()
        if not path.is_relative_to(UI) or not path.is_file():
            return web.Response(status=404)
        return web.FileResponse(path, headers={"Cache-Control": "no-cache"})

    async def _picture(self, req):
        """Pictures of the workspace, for this window only."""
        from .config import WORKSPACE
        path = (WORKSPACE / req.match_info["path"]).resolve()
        if privacy.locked() or not self._allowed(req) or not path.is_relative_to(WORKSPACE.resolve()) or path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".mp4") or not path.is_file():
            return web.Response(status=404)
        return web.FileResponse(path, headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})

    async def _upload(self, req):
        """A video, picture or song dropped on the window goes to the workspace in pieces, so its size does not matter."""
        from pathlib import Path

        from .config import WORKSPACE
        if privacy.locked() or not self._allowed(req) or req.content_type != "application/octet-stream":     # other sites cannot send this without asking first
            return web.json_response({"error": "Not allowed"}, status=403)
        name = re.sub(r"[^\w .()\u0600-\u06ff-]+", "_", Path(req.query.get("name", "").replace("\\", "/")).name).strip(" .")[-120:]
        paper = req.query.get("to") == "files"
        if Path(name).suffix.lower() not in (UPLOADS | PAPERS if paper else UPLOADS):
            return web.json_response({"error": "This kind of file cannot be used. Give a PDF, Word, Excel, PowerPoint, text, picture, sound or video file." if paper else "This kind of file cannot be used. Give a video, a picture or music."}, status=400)
        folder = WORKSPACE / ("Files" if paper else "Footage")
        folder.mkdir(exist_ok=True)
        part = folder / f".{time.time_ns()}.part"
        try:
            with part.open("wb") as f:
                async for chunk in req.content.iter_chunked(1 << 18):
                    f.write(chunk)
            if not part.stat().st_size:
                raise ValueError("The file is empty.")
            path, n = folder / name, 2
            while path.exists():
                path, n = folder / f"{Path(name).stem} {n}{Path(name).suffix}", n + 1
            part.replace(path)
        except Exception as e:
            return web.json_response({"error": redact(e)[:300]}, status=400)
        finally:
            part.unlink(missing_ok=True)
        return web.json_response({"result": path.relative_to(WORKSPACE).as_posix()})

    async def _api(self, req):
        if not self._allowed(req) or req.content_type != "application/json":
            return web.json_response({"error": "Not allowed"}, status=403)
        if privacy.locked() and req.match_info["name"] not in ("unlock", "app_window"):
            return web.json_response({"error": "AETHRON is locked", "locked": True}, status=423)
        fn = ACTIONS.get(req.match_info["name"])
        if not fn:
            return web.json_response({"error": "Unknown action"}, status=404)
        try:
            args = await req.json()
            if not isinstance(args, dict):
                raise ValueError("The request is not valid.")
            result = await self.loop.run_in_executor(None, _answer, fn, args)
            return web.json_response({"result": result}, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))
        except Exception as e:
            return web.json_response({"error": redact(e)[:400] or type(e).__name__}, status=400)

    async def _ws(self, req):
        if not self._allowed(req):
            return web.Response(status=403)
        ws = web.WebSocketResponse(heartbeat=25)
        await ws.prepare(req)
        q = asyncio.Queue()
        self.socks.add(q)

        async def pump():
            while True:
                text = await q.get()
                if not privacy.locked() or '"locked"' in text[:60]:      # nothing leaves while the PIN is asked
                    await ws.send_str(text)
        task = asyncio.create_task(pump())
        try:
            async for msg in ws:
                if msg.type == WSMsgType.ERROR:
                    break
        finally:
            self.socks.discard(q)
            task.cancel()
        return ws

    async def _main(self):
        from concurrent.futures import ThreadPoolExecutor
        self.loop = asyncio.get_running_loop()
        self.loop.set_default_executor(ThreadPoolExecutor(16))
        app = web.Application(client_max_size=4 * 1024 * 1024)
        app.router.add_get("/", self._index)
        app.router.add_get("/ws", self._ws)
        app.router.add_post("/api/{name}", self._api)
        app.router.add_get("/ui/{path:.+}", self._static)
        app.router.add_post("/upload", self._upload)
        app.router.add_get("/picture/{path:.+}", self._picture)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", self.port)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]
        self.ready.set()
        await asyncio.Event().wait()
