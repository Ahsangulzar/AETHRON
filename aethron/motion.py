"""Animated scenes for lines without a film: numbers that count, lists that build up, symbols in motion. Drawn frame by frame."""
import base64
import json
import re
import subprocess
import threading
from pathlib import Path

from . import design, stopper, system
from .config import WORKSPACE
from .makers import ffmpeg_exe

FONTS = Path(__file__).parent / "ui" / "fonts" / "video"
W, FPS = 720, 30

PAGE = r"""<!doctype html><meta charset=utf-8><style>%FACES%body{margin:0;background:#000}</style><canvas id=c></canvas><script>
const C=document.getElementById('c'),g=C.getContext('2d'),TAU=Math.PI*2;let W,H,A,B,S,D;
const hex=h=>{h=h.replace('#','');return[0,2,4].map(i=>parseInt(h.slice(i,i+2),16))},rgb=(c,a=1)=>`rgba(${c.map(v=>Math.round(v)).join()},${a})`,mix=(a,b,t)=>a.map((v,i)=>v+(b[i]-v)*t);
const cl=(x,a=0,b=1)=>Math.max(a,Math.min(b,x)),out=t=>1-Math.pow(1-cl(t),4),back=t=>{t=cl(t);const c=1.9;return 1+(c+1)*Math.pow(t-1,3)+c*Math.pow(t-1,2)};
const ur=s=>/[\u0600-\u06ff]/.test(s),rnd=n=>{const x=Math.sin(n*127.1+S.seed*31.7)*43758.5453;return x-Math.floor(x)};
const font=(s,px,b=700)=>{g.font=ur(s)?`${px*.82}px AeNastaliq`:`${b} ${px}px AeOutfit,'Segoe UI',sans-serif`;g.direction=ur(s)?'rtl':'ltr'};
function wrap(s,px,max,b){font(s,px,b);const L=[];let l='';for(const w of s.split(/\s+/)){const t=l?l+' '+w:w;if(g.measureText(t).width>max&&l){L.push(l);l=w}else l=t}L.push(l);return L}
function fit(s,px,max,lines,b){let L;do{L=wrap(s,px,max,b);px*=.93}while((L.length>lines||L.some(l=>g.measureText(l).width>max))&&px>16);px/=.93;font(s,px,b);return[L,px]}
function round(x,y,w,h,r){g.beginPath();g.roundRect(x,y,w,h,r)}
function ground(t){const base=mix(A,[6,8,16],.82);g.fillStyle=rgb(base);g.fillRect(0,0,W,H);
 for(let i=0;i<4;i++){const x=W*(.5+.55*Math.sin(t*(.35+i*.09)+i*1.9+S.seed)),y=H*(.42+.42*Math.cos(t*(.28+i*.07)+i*2.3)),r=W*(.75+.15*i),q=g.createRadialGradient(x,y,0,x,y,r);q.addColorStop(0,rgb(i%2?B:A,.34));q.addColorStop(1,rgb(A,0));g.fillStyle=q;g.fillRect(0,0,W,H)}
 g.save();g.translate(W/2,H*.62);g.lineWidth=1.4;for(let i=0;i<16;i++){const z=((i/16+t*.09)%1),y=Math.pow(z,2.6)*H*.42;g.strokeStyle=rgb(B,.26*z);g.beginPath();g.moveTo(-W,y);g.lineTo(W,y);g.stroke()}for(let i=-9;i<=9;i++){g.strokeStyle=rgb(B,.1);g.beginPath();g.moveTo(i*22,0);g.lineTo(i*190+Math.sin(t*.5)*30,H*.42);g.stroke()}g.restore();
 for(let i=0;i<46;i++){const d=.3+rnd(i)*.7,x=(rnd(i+9)*W+t*26*d*(i%2?1:-1)+W*4)%W,y=(rnd(i+77)*H-t*60*d+H*20)%H;g.fillStyle=rgb([255,255,255],.12+.3*d*Math.abs(Math.sin(t*1.4+i)));g.beginPath();g.arc(x,y,1+2.6*d,0,TAU);g.fill()}}
function ring(x,y,r,t,p){g.lineCap='round';g.lineWidth=r*.09;g.strokeStyle='rgba(255,255,255,.13)';g.beginPath();g.arc(x,y,r,0,TAU);g.stroke();g.strokeStyle=rgb(B);g.shadowColor=rgb(B);g.shadowBlur=30;g.beginPath();g.arc(x,y,r,-TAU/4,-TAU/4+TAU*p);g.stroke();g.shadowBlur=0;g.lineWidth=2;for(let i=0;i<3;i++){g.strokeStyle=rgb([255,255,255],.2);g.beginPath();g.arc(x,y,r*(1.18+i*.11),t*(i%2?-.8:.7)+i,t*(i%2?-.8:.7)+i+1.3);g.stroke()}}
function orbit(t,x,y,r,icons,big){icons.forEach((e,i)=>{const n=icons.length,main=i===0&&big;const a=t*.55+i/(n-1||1)*TAU,p=back((t-.12*i)*1.9),px=main?x:x+Math.cos(a)*r*1.25,py=(main?y:y+Math.sin(a)*r*.62)+Math.sin(t*2.2+i)*10,k=(main?r*1.12:r*(.42+.1*Math.sin(a)))*p;g.save();g.translate(px,py);g.rotate(Math.sin(t*1.7+i*2)*.11);g.font=`${Math.max(1,k)}px 'Segoe UI Emoji','Noto Color Emoji','Apple Color Emoji'`;g.textAlign='center';g.textBaseline='middle';g.direction='ltr';g.shadowColor='rgba(0,0,0,.45)';g.shadowBlur=30;g.shadowOffsetY=18;g.globalAlpha=1;g.fillStyle='#fff';g.fillText(e,0,0);g.restore()})}
function text(s,x,y,px,max,lines,t,b=700,col='#fff'){let[L,p]=fit(s,px,max,lines,b);const lh=p*(ur(s)?1.75:1.12);g.textAlign='center';g.textBaseline='middle';L.forEach((l,i)=>{const e=out((t-i*.12)*2.2);font(l,p,b);g.globalAlpha=e;g.fillStyle=col;g.shadowColor='rgba(0,0,0,.5)';g.shadowBlur=18;g.fillText(l,x,y+(i-(L.length-1)/2)*lh+(1-e)*50);g.shadowBlur=0;g.globalAlpha=1});return L.length*lh}
const K={
 number(t){const y=H*.4,m=/([^\d]*)([\d,.]+)(.*)/.exec(S.value)||[0,'','0',S.value],v=parseFloat(m[2].replace(/,/g,''))||0,dec=(m[2].split('.')[1]||'').length,p=out(t/Math.min(1.5,D*.5)),r=W*.31*back(t*1.6);const pct=/%|percent/.test(m[3])?v/100:1;ring(W/2,y,Math.max(1,r),t,p*cl(pct));const now=(v*p).toLocaleString('en-US',{minimumFractionDigits:dec,maximumFractionDigits:dec,useGrouping:/,/.test(m[2])||v>=10000});text(m[1]+now+m[3].trim(),W/2,y,W*.2,W*.52,1,9,700);if(S.label)text(S.label,W/2,y+W*.5,W*.075,W*.8,2,t-.35,600)},
 list(t){const n=S.items.length,h=Math.min(W*.19,H*.46/n),top=H*.4-h*n/2;if(S.label)text(S.label,W/2,top-W*.1,W*.075,W*.82,2,t,700);S.items.forEach((s,i)=>{const at=.25+i*Math.min(.8,(D-1)/n),e=back((t-at)*2),a=cl((t-at)*4),r=ur(s),x=W*.09,y=top+i*h,ww=W*.82;if(a<=0)return;g.save();g.globalAlpha=a;g.translate((1-e)*(r?-1:1)*W*.5,Math.sin(t*1.6+i)*3);round(x,y,ww,h*.82,20);g.fillStyle='rgba(255,255,255,.13)';g.fill();g.strokeStyle=rgb(B,.7);g.lineWidth=2;g.stroke();const cx=r?x+ww-h*.42:x+h*.42,cy=y+h*.41;g.fillStyle=rgb(B);g.beginPath();g.arc(cx,cy,h*.23*back((t-at-.2)*3),0,TAU);g.fill();g.strokeStyle='#0a0c14';g.lineWidth=h*.05;g.lineCap='round';g.lineJoin='round';const q=cl((t-at-.35)*4);g.beginPath();g.moveTo(cx-h*.1,cy);g.lineTo(cx-h*.02,cy+h*.08);if(q>0)g.lineTo(cx-h*.02+h*.13*q,cy+h*.08-h*.17*q);g.stroke();let[L,p]=fit(s,h*.36,ww-h*1.1,1,600);g.textAlign=r?'right':'left';g.textBaseline='middle';g.fillStyle='#fff';g.fillText(L[0],r?x+ww-h*.82:x+h*.82,cy);g.restore()})},
 steps(t){const n=S.items.length,x=W*.2,top=H*.2,gap=Math.min(H*.42/Math.max(1,n-1),W*.27),p=cl((t-.2)/(D*.75))*(n-1);g.lineWidth=8;g.lineCap='round';g.strokeStyle='rgba(255,255,255,.15)';g.beginPath();g.moveTo(x,top);g.lineTo(x,top+gap*(n-1));g.stroke();g.strokeStyle=rgb(B);g.shadowColor=rgb(B);g.shadowBlur=22;g.beginPath();g.moveTo(x,top);g.lineTo(x,top+gap*p);g.stroke();g.shadowBlur=0;S.items.forEach((s,i)=>{const on=p>=i-.05,e=on?back((t-.2-(i/(n-1||1))*D*.75)*2.4+.3):.6;g.fillStyle=on?rgb(B):'rgba(255,255,255,.25)';g.beginPath();g.arc(x,top+i*gap,W*.062*Math.max(.5,e),0,TAU);g.fill();g.fillStyle='#0a0c14';g.textAlign='center';g.textBaseline='middle';font('1',W*.06);g.fillText(i+1,x,top+i*gap+2);let[L,q]=fit(s,W*.062,W*.62,2,600);g.globalAlpha=on?1:.35;g.fillStyle='#fff';g.textAlign='left';if(ur(s)){g.textAlign='right'}L.forEach((l,j)=>g.fillText(l,ur(s)?W*.93:x+W*.12,top+i*gap+(j-(L.length-1)/2)*q*(ur(s)?1.6:1.15)));g.globalAlpha=1})},
 icons(t){const y=H*.37;ring(W/2,y,W*.36*back(t*1.4),t,.5+.5*Math.sin(t*.9));orbit(t,W/2,y,W*.36,S.icons,true);if(S.label)text(S.label,W/2,y+W*.62,W*.085,W*.84,2,t-.3,700)}};
function setup(s){S=s;W=C.width=s.w;H=C.height=s.h;A=hex(s.a);B=hex(s.b);D=s.secs}
function frame(t){g.setTransform(1,0,0,1,0,0);g.globalAlpha=1;ground(t);g.save();const z=1+.05*t/D;g.translate(W/2,H*.4);g.scale(z,z);g.rotate(Math.sin(t*.6)*.008);g.translate(-W/2,-H*.4);K[S.kind](t);g.restore();const f=cl(t*7);if(f<1){g.fillStyle=`rgba(255,255,255,${(1-f)*.3})`;g.fillRect(0,0,W,H)}}
function run(a,n){const o=[];for(let i=a;i<a+n;i++){frame(i/30);o.push(C.toDataURL('image/jpeg',.93).slice(23))}return o}
</script>"""


def spec(graphic, scene, i=0):
    """A safe drawing order from what the script asked for."""
    g = graphic if isinstance(graphic, dict) else {}
    items = [str(x).strip()[:60] for x in g.get("items") or [] if str(x).strip()][:5] if isinstance(g.get("items"), list) else []
    label, value, kind = str(g.get("label") or "").strip()[:60], str(g.get("value") or "").strip()[:16], g.get("kind")
    if kind == "number" and re.search(r"\d", value) and _said(value, scene["say"]):
        return {"kind": "number", "value": value, "label": label, "seed": i}
    if kind in ("list", "steps") and len(items) >= 2:
        return {"kind": kind, "items": items, "label": label if kind == "list" else "", "seed": i}
    icons = [str(x)[:8] for x in scene.get("icons") or [] if str(x).strip() and not re.search(r"[\w<>]", str(x))][:4]
    return {"kind": "icons", "icons": icons or ["✨", "💡", "🚀"], "label": label if label and label.lower() not in scene["say"].lower() else "", "seed": i}


def _said(value, say):
    """A number on the screen has to be one that the script says."""
    digits = re.sub(r"\D", "", value)
    return digits in re.sub(r"\D", "", say) or not re.search(r"\d", say)


def render(jobs, w, h, cancel=None):
    """jobs: [(spec, seconds, file)]. Uses the user's own Edge or Chrome, unseen."""
    from playwright.sync_api import sync_playwright
    b = design.brand()

    def hexed(c, d):
        return c if re.fullmatch(r"#[0-9a-fA-F]{6}", c or "") else d
    a_, b_ = hexed(b.get("color"), "#1c4fd8"), hexed(b.get("color2"), "#ffb52e")
    faces = "".join(f"@font-face{{font-family:{n};src:url(data:font/ttf;base64,{base64.b64encode((FONTS / f'{n}.ttf').read_bytes()).decode()})}}" for n in ("AeOutfit", "AeNastaliq"))
    ww, hh, box, token = W, round(W * h / w / 2) * 2, {}, stopper.current() or cancel
    if w > h:
        ww, hh = 1280, round(1280 * h / w / 2) * 2

    def go():
        try:
            with stopper.scope(token), sync_playwright() as pw:
                br, why = None, ""
                for ch in ("msedge", "chrome", None):
                    try:
                        br = pw.chromium.launch(headless=True, **({"channel": ch} if ch else {}))
                        break
                    except Exception as e:
                        why = str(e).splitlines()[0]
                if not br:
                    raise ValueError("Edge or Chrome could not be started: " + why[:120])
                pg = br.new_page()
                pg.set_content(PAGE.replace("%FACES%", faces))
                pg.evaluate("Promise.all([document.fonts.load('700 40px AeOutfit'),document.fonts.load('40px AeNastaliq','اب')])")
                for s, secs, out in jobs:
                    n = max(8, round(secs * FPS))
                    pg.evaluate("s=>setup(s)", json.loads(json.dumps({**s, "w": ww, "h": hh, "a": a_, "b": b_, "secs": secs})))
                    p = subprocess.Popen([ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(FPS), "-i", "-", "-vf", f"scale={w}:{h}:flags=lanczos,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", str(out)],
                                         stdin=subprocess.PIPE, stderr=subprocess.DEVNULL, **system.NOWIN)
                    try:
                        for i in range(0, n, 10):
                            stopper.check()
                            for f in pg.evaluate("([a,n])=>run(a,n)", [i, min(10, n - i)]):
                                p.stdin.write(base64.b64decode(f))
                    finally:
                        p.stdin.close()
                        p.wait(60)
                br.close()
        except BaseException as e:
            box["error"] = e
    t = threading.Thread(target=go, daemon=True, name="motion")
    t.start()
    t.join()
    if "error" in box:
        raise box["error"]
    return [o for *_, o in jobs]


def path():
    import time
    p = WORKSPACE / "Footage" / f"scene-{time.time_ns()}.mp4"
    p.parent.mkdir(exist_ok=True)
    return p
