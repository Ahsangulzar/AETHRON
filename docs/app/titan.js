/* Titan, the machine head of AETHRON: looks around, blinks, scans while it thinks, moves its mouth with the voice. */
"use strict";
const titan = (() => {
  const TAU = Math.PI * 2, mix = (a, b, t) => a + (b - a) * t, A = [88, 225, 255], B = [255, 176, 46], rgb = (p, a = 1) => `rgba(${p[0] | 0},${p[1] | 0},${p[2] | 0},${a})`, hot = (p, k) => p.map(v => mix(v, 255, k));
  let cv, c, W = 0, H = 0, D = 1, R = 100, t = 0, last = 0, turn = 0, glance = [0, 0], aim = [0, 0], lv = 0, ticks = null;
  const calm = matchMedia("(prefers-reduced-motion:reduce)").matches;
  const me = { state: "idle", level: () => 0, agents: [], attach(el) { cv = el; c = el.getContext("2d"); size(); }, size: () => size() };
  function size() {
    if (!cv) return; W = cv.clientWidth; H = cv.clientHeight; D = Math.min(2, devicePixelRatio || 1); cv.width = W * D; cv.height = H * D; R = Math.min(W * .42, H * .43); if (R < 20) return;
    ticks = document.createElement("canvas"); ticks.width = ticks.height = R * 2.4 * D; const g = ticks.getContext("2d"); g.scale(D, D); g.translate(R * 1.2, R * 1.2);
    for (let i = 0; i < 120; i++) { const a = i / 120 * TAU, m = i % 10 === 0; g.strokeStyle = rgb(m ? hot(A, .5) : A, m ? 1 : .4); g.lineWidth = m ? 2 : 1; g.beginPath(); g.moveTo(Math.cos(a) * R * (m ? .95 : .975), Math.sin(a) * R * (m ? .95 : .975)); g.lineTo(Math.cos(a) * R, Math.sin(a) * R); g.stroke(); }
    for (let i = 0; i < 6; i++) { const a = i / 6 * TAU + .32; g.strokeStyle = rgb(A, .95); g.lineWidth = R * .045; g.beginPath(); g.arc(0, 0, R * 1.07, a, a + .42); g.stroke(); }
  }
  function draw(dt) {
    const st = me.state, think = st === "thinking", eye = st === "listening" ? B : st === "error" ? [255, 80, 60] : A, s = R * .74; lv = mix(lv, me.level(), Math.min(1, dt * 14)); t += dt * (calm ? .15 : 1);
    if (t > turn) { turn = t + 1.4 + Math.random() * 3; aim = st === "listening" ? [0, 0] : [(Math.random() - .5) * 2, (Math.random() - .5) * 1.1]; } glance = glance.map((v, i) => mix(v, aim[i], Math.min(1, dt * 3)));
    c.setTransform(D, 0, 0, D, 0, 0); c.clearRect(0, 0, W, H); c.translate(W / 2, H / 2);
    const halo = c.createRadialGradient(0, 0, R * .3, 0, 0, R * 1.2); halo.addColorStop(0, rgb(eye, .2 + lv * .25)); halo.addColorStop(1, rgb(eye, 0)); c.fillStyle = halo; c.fillRect(-W / 2, -H / 2, W, H);
    if (ticks) { c.save(); c.rotate(t * (think ? .5 : .06)); c.drawImage(ticks, -R * 1.2, -R * 1.2, R * 2.4, R * 2.4); c.restore(); }
    if (think) for (let i = 0; i < 3; i++) { const a = t * (2.4 - i * .7) + i * 2; c.strokeStyle = rgb(B, .95); c.lineWidth = Math.max(2, R / 60); c.beginPath(); c.arc(0, 0, R * (.89 - i * .025), a, a + .7); c.stroke(); }
    if (st === "speaking" || st === "listening") { c.strokeStyle = rgb(hot(eye, .3), .9); c.lineWidth = 2; c.beginPath(); for (let i = 0; i < 90; i++) { const a = i / 90 * TAU, l = R * (.01 + lv * .13 * (.35 + .65 * Math.abs(Math.sin(i * 1.7 + t * 9)))); c.moveTo(Math.cos(a) * R * 1.02, Math.sin(a) * R * 1.02); c.lineTo(Math.cos(a) * (R * 1.02 + l), Math.sin(a) * (R * 1.02 + l)); } c.stroke(); }
    const gx = glance[0] * s * .055, gy = glance[1] * s * .04 + Math.sin(t * .9) * s * .012, path = q => { c.beginPath(); q.forEach(([x, y], i) => c[i ? "lineTo" : "moveTo"](x * s, y * s)); c.closePath(); }, both = f => { for (const m of [1, -1]) { c.save(); c.scale(m, 1); f(m); c.restore(); } };
    const steel = (y0, y1, k = 1) => { const g = c.createLinearGradient(0, y0 * s, 0, y1 * s); g.addColorStop(0, `rgb(${96 * k | 0},${102 * k | 0},${118 * k | 0})`); g.addColorStop(.45, `rgb(${44 * k | 0},${47 * k | 0},${58 * k | 0})`); g.addColorStop(1, `rgb(${17 * k | 0},${18 * k | 0},${25 * k | 0})`); return g; };
    c.save(); c.beginPath(); c.arc(0, 0, R * .93, 0, TAU); c.clip(); c.translate(gx * .5, gy * .5 - s * .03);
    c.fillStyle = steel(.6, 1.15, .7); path([[-.34, .62], [.34, .62], [.46, 1.16], [-.46, 1.16]]); c.fill();
    both(() => { c.fillStyle = steel(-.35, .3, .8); path([[.62, -.3], [.8, -.2], [.83, .2], [.64, .32]]); c.fill(); c.strokeStyle = rgb(A, .7); c.lineWidth = 1.4; c.stroke(); c.fillStyle = rgb(hot(A, .3), .5 + .5 * Math.sin(t * 2)); path([[.72, -.1], [.76, -.08], [.77, .1], [.73, .13]]); c.fill(); });
    c.beginPath(); c.moveTo(0, -.92 * s); c.bezierCurveTo(.5 * s, -.92 * s, .74 * s, -.6 * s, .7 * s, -.12 * s); c.lineTo(.62 * s, .34 * s); c.lineTo(.34 * s, .74 * s); c.lineTo(-.34 * s, .74 * s); c.lineTo(-.62 * s, .34 * s); c.lineTo(-.7 * s, -.12 * s); c.bezierCurveTo(-.74 * s, -.6 * s, -.5 * s, -.92 * s, 0, -.92 * s); c.closePath(); c.fillStyle = steel(-.92, .78); c.fill(); c.strokeStyle = rgb(hot(A, .25), .85); c.lineWidth = 1.6; c.stroke();
    const sh = c.createRadialGradient(-.22 * s + gx, -.66 * s, 0, -.22 * s + gx, -.6 * s, .55 * s); sh.addColorStop(0, "rgba(255,255,255,.34)"); sh.addColorStop(1, "rgba(255,255,255,0)"); c.fillStyle = sh; c.fill();
    c.lineWidth = 1.2; c.strokeStyle = "rgba(0,0,0,.65)"; both(() => { c.beginPath(); c.moveTo(.1 * s, -.91 * s); c.quadraticCurveTo(.2 * s, -.62 * s, .16 * s, -.36 * s); c.moveTo(.66 * s, .06 * s); c.lineTo(.4 * s, .3 * s); c.lineTo(.3 * s, .72 * s); c.moveTo(.4 * s, .3 * s); c.lineTo(.12 * s, .24 * s); c.stroke(); });
    c.fillStyle = rgb(hot(A, .55), .75 + (think ? .25 * Math.sin(t * 9) : 0)); path([[0, -.62], [.055, -.52], [0, -.42], [-.055, -.52]]); c.fill();
    const vis = [[-.6, -.3], [-.16, -.23], [.16, -.23], [.6, -.3], [.57, -.02], [.2, .1], [-.2, .1], [-.57, -.02]]; path(vis); c.fillStyle = "#050409"; c.fill(); c.strokeStyle = rgb(A, .75); c.lineWidth = 1.5; c.stroke(); c.save(); path(vis); c.clip();
    const blink = t % 4.7 < .13 ? .08 : 1, sx = think ? Math.sin(t * 3.2) * .42 * s : gx * 3.2, gl = c.createRadialGradient(sx, -.1 * s, 0, sx, -.1 * s, .62 * s); gl.addColorStop(0, rgb(eye, .55)); gl.addColorStop(1, rgb(eye, .04)); c.fillStyle = gl; c.fillRect(-s, -s, 2 * s, 2 * s); c.fillStyle = rgb(hot(eye, .75)); c.shadowColor = rgb(eye); c.shadowBlur = s * .14;
    if (think) { c.beginPath(); c.ellipse(sx, -.1 * s, .16 * s, .042 * s, 0, 0, TAU); c.fill(); } else both(m => { const o = sx * m, h = .084 * blink * s; c.beginPath(); c.ellipse(o + .29 * s, -.1 * s, .1 * s, Math.max(.5, h / 2), 0, 0, TAU); c.fill(); }); c.restore();
    path([[-.25, .42], [.25, .42], [.2, .62], [-.2, .62]]); c.fillStyle = "#07060b"; c.fill(); c.strokeStyle = rgb(A, .55); c.lineWidth = 1.2; c.stroke();
    for (let i = 0; i < 9; i++) { const v = st === "speaking" ? lv * (.4 + .6 * Math.abs(Math.sin(t * 13 + i * 2.1))) : .08 + .05 * Math.sin(t * 2 + i), h = Math.max(.012, Math.min(.085, v * .13)) * s; c.fillStyle = rgb(hot(A, .35), .95); c.fillRect((-.17 + i * .0425) * s - s * .011, .52 * s - h, s * .022, h * 2); } c.restore();
  }
  function loop(ms) { requestAnimationFrame(loop); if (!cv || !cv.isConnected || document.hidden || R < 20 || ms - last < (me.state === "idle" ? 38 : 24)) return; const dt = Math.min(.1, (ms - last) / 1000); last = ms; draw(dt); }
  requestAnimationFrame(loop); addEventListener("resize", size); return me;
})();
