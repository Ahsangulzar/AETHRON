"""The phone page: AETHRON in the phone's browser over the same Wi-Fi. No account and no app; one scan of a code links it."""
import asyncio
import ipaddress
import json
import secrets
import socket
import time

from aiohttp import web

from . import approvals, tasks
from .config import WORKSPACE, log, settings, store, vault

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="theme-color" content="#040b18"><title>AETHRON</title><style>
*{box-sizing:border-box}body{margin:0;background:#040b18;color:#eaf6ff;font:16px/1.45 system-ui,sans-serif;height:100dvh;display:flex;flex-direction:column}
header{display:flex;align-items:center;gap:10px;padding:14px 16px;padding-top:max(14px,env(safe-area-inset-top));border-bottom:1px solid #16335c}header b{letter-spacing:.24em;font-weight:300;font-size:18px;flex:1}#dot{width:10px;height:10px;border-radius:50%;background:#ff6b57}#dot.on{background:#3cf0a0;box-shadow:0 0 12px #3cf0a0}
#log{flex:1;overflow:auto;padding:14px 16px;display:flex;flex-direction:column;gap:10px}.m{max-width:86%;padding:10px 13px;border-radius:14px;background:#0c2142;white-space:pre-wrap;overflow-wrap:anywhere}.m.user{align-self:flex-end;background:#12559b}.m a{color:#4fe3ff}.m img{max-width:100%;border-radius:8px;display:block}
#ask{padding:0 16px}.ask{border:1px solid #ffc24f;border-radius:14px;padding:12px;margin-bottom:10px;background:#1b1a10}.ask p{margin:4px 0 10px;color:#cfe0f2;overflow-wrap:anywhere}button{font:inherit;color:#eaf6ff;background:#12305a;border:0;border-radius:11px;padding:11px 15px}button.p{background:#4fe3ff;color:#02101f;font-weight:600}
#quick{display:flex;gap:8px;overflow:auto;padding:8px 16px}#quick button{white-space:nowrap;padding:8px 13px;font-size:14px}form{display:flex;gap:9px;padding:10px 16px;padding-bottom:max(12px,env(safe-area-inset-bottom))}textarea{flex:1;font:inherit;color:inherit;background:#081a35;border:1px solid #1d4a80;border-radius:12px;padding:11px;resize:none;height:48px}#see{padding:10px 16px 0;position:relative}#see[hidden]{display:none}#see img{width:100%;border-radius:12px;border:1px solid #1d4a80;display:block}#see button{position:absolute;right:24px;bottom:8px;padding:6px 11px;font-size:13px;opacity:.9}#see.big{position:fixed;inset:0;z-index:9;background:#000;padding:0;overflow:auto}#see.big img{width:auto;height:100dvh;max-width:none;border:0;border-radius:0}#see.big button{position:fixed;right:14px;bottom:18px}#now{color:#9dbbd6;font-size:14px;padding:0 16px}
</style></head><body><header><b>AETHRON</b><span id="dot"></span></header><div id="see" hidden><img id="scr" alt="Screen of the computer"><button id="big">Full size</button></div><div id="log"></div><div id="ask"></div><div id="now"></div><div id="quick"></div><form id="f"><textarea id="t" placeholder="Write, or use the microphone of your keyboard" aria-label="Command"></textarea><button class="p">Send</button></form><script>
const $=i=>document.getElementById(i),post=(p,b)=>fetch('/m/'+p,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});let last=0,first=true;
for(const [t,c] of [['Status','system status'],['Screenshot','/screenshot'],['Continue last work','continue the last work'],['Stop','/stop']]){const b=document.createElement('button');b.textContent=t;b.onclick=()=>post('ask',{text:c});$('quick').append(b)}
$('f').onsubmit=e=>{e.preventDefault();const v=$('t').value.trim();if(!v)return;$('t').value='';post('ask',{text:v})};$('t').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();$('f').requestSubmit()}};
let seeing=false;$('big').onclick=()=>{const b=$('see').classList.toggle('big');$('big').textContent=b?'Close':'Full size'};
async function watch(){if(seeing)return;seeing=true;$('see').hidden=false;while(seeing){await new Promise(done=>{const n=new Image();n.onload=()=>{$('scr').src=n.src;done()};n.onerror=()=>setTimeout(done,1500);n.src='/m/screen?'+Date.now()});await new Promise(r=>setTimeout(r,document.hidden?4000:700))}$('see').hidden=true;$('see').className=''}
async function go(){for(;;){try{const r=await fetch('/m/news?after='+last);if(r.status===403){$('now').textContent='This link has ended. Scan the code again.';$('dot').className='';return}const j=await r.json();$('dot').className='on';
for(const m of j.messages){last=Math.max(last,m.id);const d=document.createElement('div');d.className='m '+m.role;d.dir='auto';if(m.file){if(/\\.(png|jpe?g|webp)$/i.test(m.file)){const i=document.createElement('img');i.src=m.url;i.alt=m.file;d.append(i)}const a=document.createElement('a');a.href=m.url;a.textContent=m.file;a.download=m.file;d.append(a)}else d.textContent=m.text;$('log').append(d)}
if(j.messages.length)$('log').scrollTop=1e9;$('now').textContent=j.now;if(j.screen)watch();else seeing=false;$('ask').replaceChildren(...j.asks.map(a=>{const d=document.createElement('div');d.className='ask';const b=document.createElement('b');b.textContent=a.who+': '+a.title;const p=document.createElement('p');p.textContent=a.detail.slice(0,300);const y=document.createElement('button');y.className='p';y.textContent='Allow';y.onclick=()=>post('answer',{id:a.id,yes:true});const n=document.createElement('button');n.textContent="Don't allow";n.style.marginLeft='8px';n.onclick=()=>post('answer',{id:a.id,yes:false});d.append(b,p,y,n);return d}))}catch(e){$('dot').className='';$('now').textContent='Not connected. Is the computer on, and is the phone in the same Wi-Fi?'}await new Promise(r=>setTimeout(r,1500))}}go()
</script></body></html>"""


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))              # nothing is sent; this only asks which card would be used
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


class Remote:
    PORT = 48555

    def __init__(self, phone):
        self.phone, self.runner, self.loop, self.port = phone, None, None, 0
        self.seen, self.files, self.error = 0.0, {}, ""

    def status(self):
        on = bool(self.runner)
        url = f"http://{lan_ip()}:{self.port}/m?k={self._key()}" if on else ""
        return {"on": on, "url": url, "qr": self._qr(url) if on else "", "linked": on and time.time() - self.seen < 20, "ever": self.seen > 0, "error": self.error}

    @staticmethod
    def _key():
        k = vault.get("phone_page")
        if not k:
            k = secrets.token_urlsafe(24)
            vault.set("phone_page", k)
        return k

    @staticmethod
    def _qr(url):
        try:
            import io

            import segno
            b = io.BytesIO()
            segno.make(url, error="m").save(b, kind="svg", scale=5, border=2, dark="#02101f", light="#ffffff", xmldecl=False, svgns=True)
            import base64
            return "data:image/svg+xml;base64," + base64.b64encode(b.getvalue()).decode()
        except Exception:
            return ""

    def switch(self, on):
        settings.update({"phone_page": bool(on)})
        if on and not self.runner:
            asyncio.run_coroutine_threadsafe(self._up(), self.loop).result(12)
        elif not on and self.runner:
            run, self.runner = self.runner, None
            asyncio.run_coroutine_threadsafe(run.cleanup(), self.loop).result(8)
        self.phone._push()

    def renew(self):
        """Ends every phone that was linked before."""
        vault.set("phone_page", "")
        self.seen = 0.0
        self.phone._push()

    async def _up(self):
        app = web.Application(client_max_size=256 * 1024)
        for path, fn in (("/m", self._page), ("/m/news", self._news), ("/m/file/{id}", self._file), ("/m/screen", self._screen)):
            app.router.add_get(path, fn)
        app.router.add_post("/m/ask", self._ask)
        app.router.add_post("/m/answer", self._answer)
        run = web.AppRunner(app, access_log=None)
        await run.setup()
        for port in (self.PORT, 0):
            try:
                site = web.TCPSite(run, "0.0.0.0", port)
                await site.start()
                break
            except OSError as e:
                self.error = str(e)
        else:
            await run.cleanup()
            return
        self.port, self.runner, self.error = site._server.sockets[0].getsockname()[1], run, ""

    def _ok(self, req):
        try:                                       # only from the home network, never from the internet
            near = ipaddress.ip_address(req.remote).is_private
        except ValueError:
            near = False
        k = req.cookies.get("aethron_phone", "")
        return near and secrets.compare_digest(k, self._key())

    async def _page(self, req):
        if secrets.compare_digest(req.query.get("k", ""), self._key()):
            r = web.HTTPFound("/m")
            r.set_cookie("aethron_phone", self._key(), httponly=True, samesite="Strict", max_age=90 * 86400)
            raise r
        if not self._ok(req):
            return web.Response(status=403, text="Scan the code on AETHRON's Phone screen.")
        return web.Response(text=PAGE, content_type="text/html", headers={"Cache-Control": "no-store"})

    async def _news(self, req):
        if not self._ok(req):
            return web.json_response({}, status=403)
        new = time.time() - self.seen > 20
        self.seen = time.time()
        if new:
            log("The phone page is open on a phone")
            self.phone._push()
        after = int(req.query.get("after", 0) or 0)
        rows = store.all("SELECT id,role,text,meta FROM chat WHERE id>? ORDER BY id DESC LIMIT 40", after)[::-1]
        out = []
        for r in rows:
            f = json.loads(r["meta"] or "{}").get("file")
            out.append({"id": r["id"], "role": r["role"], "text": r["text"], **({"file": f["name"], "url": "/m/file/" + f["id"]} if f and f["id"] in self.files else {})})
        run = tasks.running()
        from .share import share
        return web.json_response({"messages": out, "screen": share.phone, "asks": [a for a in approvals.open_items() if not a.get("question")], "now": f"{len(run)} agent{'s' if len(run) > 1 else ''} working: {run[0]['title'][:60]}" if run else ""}, dumps=lambda o: json.dumps(o, ensure_ascii=False))

    async def _ask(self, req):
        if not self._ok(req) or req.content_type != "application/json":
            return web.json_response({}, status=403)
        text = str((await req.json()).get("text", ""))[:4000]
        asyncio.get_running_loop().run_in_executor(None, lambda: self.phone.command(text, lambda t: None if store.all("SELECT 1 FROM chat WHERE text=? ORDER BY id DESC LIMIT 1", t) else self.say(t), self.give))
        return web.json_response({"ok": True})

    async def _answer(self, req):
        if not self._ok(req) or req.content_type != "application/json":
            return web.json_response({}, status=403)
        j = await req.json()
        return web.json_response({"ok": approvals.answer(str(j.get("id")), bool(j.get("yes")))})

    async def _screen(self, req):
        """One picture of the computer's screen, only while the user shares it with the phone."""
        from .share import share
        if not self._ok(req) or not share.phone:
            return web.Response(status=403)
        try:
            data = await asyncio.get_running_loop().run_in_executor(None, lambda: share.jpeg(1440, 58))
        except Exception:
            return web.Response(status=503)
        return web.Response(body=data, content_type="image/jpeg", headers={"Cache-Control": "no-store"})

    async def _file(self, req):
        p = self.files.get(req.match_info["id"])
        if not self._ok(req) or not p or not p.is_file():
            return web.Response(status=404)
        return web.FileResponse(p)

    @staticmethod
    def say(text):
        from .brain import brain
        brain.add_message("assistant", text, "phone")

    def give(self, path, caption=""):
        from .brain import brain
        id_ = secrets.token_urlsafe(10)
        self.files[id_] = path
        name = path.relative_to(WORKSPACE).as_posix() if path.is_relative_to(WORKSPACE) else path.name
        brain.add_message("assistant", f"File: {name}", "phone", file={"id": id_, "name": path.name})


