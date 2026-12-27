/* Frame: intro, live events, command bar, approvals. */
"use strict";
const core = new Core($("#gl"), $("#hud"));
const NAMES = { idle: "Ready", listening: "Listening", thinking: "Thinking", speaking: "Speaking", executing: "Working", error: "Problem", offline: "No AI connected" };
const GROUPS = [["Work", ["home", "chat", "call", "email", "missions", "reports", "schedule"]], ["Make", ["teams", "social", "video", "research", "code", "browser", "computer", "toolbox"]], ["Agents", ["agents", "training", "memory"]], ["Setup", ["voice", "phone", "connections", "security", "keys", "check", "activity", "settings"]]];
const ORDER = GROUPS.flatMap(g => g[1]);
/* the side bar holds what is used every day, large; the rest is one press away */
const RAIL = ["home", "chat", "agents", "reports", "call", "email", "social", "video", "schedule", "toolbox", "voice", "keys", "settings"];
S.screen = "home"; S.streaming = null; S.notes = []; S.browser = null; S.ready = false; S.feed = []; S.full = false;

const ICON = { connections: "M9 7V3M15 7V3M6 7h12v4a6 6 0 0 1-12 0zM12 17v4", email: "M3 5.500h18v13H3zM3.500 6.500L12 13l8.500-6.500", social: "M6 9.500a2.700 2.700 0 1 0 .01 0M18 3.500a2.700 2.700 0 1 0 .01 0M18 15a2.700 2.700 0 1 0 .01 0M8.400 11l7.200-3.500M8.400 13.500l7.200 3", security: "M12 3l8 3v6c0 5-3.500 7.500-8 9-4.500-1.500-8-4-8-9V6zM8.500 12l2.500 2.500 4.500-5", toolbox: "M4 8h16v11H4zM9 8V5.500a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1V8M4 13h6M14 13h6M10 11.500h4v3h-4z", video: "M3 6h12v12H3zM15 10.500l6-3.500v10l-6-3.500", training: "M3 9l9-4.500 9 4.500-9 4.500zM7 11v5c0 1.500 2.300 2.700 5 2.700s5-1.200 5-2.700v-5M21 9v6", teams: "M12 4.5a3 3 0 1 0 .01 0M5 9a2.5 2.5 0 1 0 .01 0M19 9a2.5 2.5 0 1 0 .01 0M6.500 20a5.500 5.500 0 0 1 11 0M1.500 18a4 4 0 0 1 5-3.500M22.5 18a4 4 0 0 0-5-3.500", check: "M4 12h4l2.5-6 4 12 2.5-6h3", home: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8", chat: "M4 5h16v11H9l-5 4z", agents: "M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7M2.5 20a6.5 6.5 0 0 1 13 0M16 4.5a3.5 3.5 0 0 1 0 6.5M18 14a6 6 0 0 1 3.5 6", call: "M5 4h4l1.5 5-2 1.5a12 12 0 0 0 5 5l1.5-2 5 1.5v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2", reports: "M6 3h9l4 4v14H6zM14 3v5h5M9 13h6M9 17h6", missions: "M5 21V4M5 5h13l-3 4 3 4H5", research: "M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13M15.5 15.5 21 21", code: "M8 7l-5 5 5 5M16 7l5 5-5 5M14 4l-4 16", computer: "M3 4h18v12H3zM8 21h8M12 16v5", browser: "M3 5h18v14H3zM3 9.5h18M6 7.3h.1M9 7.3h.1", memory: "M12 4c4.5 0 8 1.3 8 3s-3.5 3-8 3-8-1.3-8-3 3.5-3 8-3M4 7v10c0 1.7 3.5 3 8 3s8-1.3 8-3V7M4 12c0 1.7 3.5 3 8 3s8-1.3 8-3", schedule: "M4 6h16v15H4zM4 10.5h16M8 3v5M16 3v5", voice: "M4 10v4M8 6v12M12 3v18M16 7v10M20 10v4", phone: "M7 2.5h10v19H7zM11 18.5h2", keys: "M8 8.5a5 5 0 1 0 0 7 5 5 0 0 0 1.3-2.5H21v-2.5M16.5 13v3", activity: "M3 12h4l3-8 4 16 3-8h4", settings: "M4 7h9M17 7h3M4 17h3M11 17h9M15 4.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5M9 14.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5" };

/* ---- the name, drawn letter by letter ---- */
const LETTERS = ["M0 42 L20 2 L40 42", "M62 2 H98 M62 22 H92 M62 42 H98", "M118 2 H158 M138 2 V42", "M180 2 V42 M218 2 V42 M180 22 H218", "M242 42 V2 H266 a10 10 0 0 1 0 20 H242 M260 22 L280 42", "M320 2 a20 20 0 1 1 -.1 0", "M364 42 V2 L402 42 V2"];
for (const el of [$("#mark"), $("#brand svg")]) LETTERS.forEach((d, i) => { const p = document.createElementNS("http://www.w3.org/2000/svg", "path"); p.setAttribute("d", d); p.setAttribute("pathLength", "1"); p.style.setProperty("--i", i); el.append(p); });

/* ---- layout ---- */
function layout(instant) {
  const w = innerWidth, H = innerHeight, home = S.screen === "home", B = document.body, root = document.documentElement.style, short = H < 700, n = RAIL.length + 1 - (short ? 2 : 0), row = Math.max(38, Math.min(66, (H - 74) / n));
  root.setProperty("--row", row + "px"); B.classList.toggle("short", short); B.classList.toggle("tight", row < 47);
  deck.layout(w, H, home);
  if (B.classList.contains("booting")) core.place(w / 2, H * .4, Math.min(H * .145, w * .115), 0, instant);
  else { const d = deck.centre; core.place(d.x, d.y, d.r * ([2, 5, 11].includes(core.shapeB) ? .58 : [8, 10].includes(core.shapeB) ? .7 : .66), 0, instant); }
}
addEventListener("resize", () => layout());

function go(id) {
  S.screen = id; document.body.classList.toggle("home", id === "home");
  markNav();
  $("#cmd").placeholder = id === "call" && S.call?.active ? "Say something to the team" : "Type, or say Hey Aethron";
  if (dialog.open) dialog.close(); $("#drawer").hidden = true; if (id === "reports") $("#cards").replaceChildren();
  $("#view").replaceChildren(SCREENS[id].render()); $("#view").scrollTop = id === "chat" ? 1e9 : 0; layout();
}
/* redraw the open screen without losing what is being typed, the scroll position or opened details */
let due = 0;
function refresh() {
  if (due) return; due = requestAnimationFrame(() => {
    due = 0; const v = $("#view"), a = document.activeElement, inside = v.contains(a), top = v.scrollTop;
    if (v.querySelector("video") && [...v.querySelectorAll("video")].some(x => !x.paused && !x.ended)) { due = setTimeout(() => { due = 0; refresh(); }, 1500); return; }   /* a film that plays is not cut off */
    const keep = [...v.querySelectorAll("textarea,input:not([type=checkbox]):not([type=range]),select")].map(e => [e.value, e.selectionStart]), opened = [...v.querySelectorAll("details")].map(d => d.open), idx = inside ? [...v.querySelectorAll("button,textarea,input,select")].indexOf(a) : -1;
    if (S.screen === "settings" && inside && a.matches("input,select")) return;
    const next = SCREENS[S.screen].render(); next.style.animation = "none"; v.replaceChildren(next); v.scrollTop = top;
    if (!["code", "settings", "keys", "video"].includes(S.screen)) [...v.querySelectorAll("textarea,input:not([type=checkbox]):not([type=range]),select")].forEach((e, i) => { if (keep[i] && e.tagName !== "SELECT" && keep[i][0]) e.value = keep[i][0]; });
    [...v.querySelectorAll("details")].forEach((d, i) => { if (opened[i]) d.open = true; });
    if (idx >= 0) { const e = [...v.querySelectorAll("button,textarea,input,select")][idx]; if (e && e.tagName === a.tagName) { e.focus({ preventScroll: true }); if (e.setSelectionRange && a.selectionStart != null) try { e.setSelectionRange(a.selectionStart, a.selectionEnd); } catch { } } }
  });
}
const changed = kind => { if (S.ready && SCREENS[S.screen].on.includes(kind)) refresh(); };

function drawNav() {
  const live = S.missions.filter(m => ["planning", "running", "reporting"].includes(m.status)), n = { missions: live.filter(m => ["mission", "task"].includes(m.kind)).length, research: live.filter(m => m.kind === "research").length, browser: live.filter(m => m.kind === "browser").length, call: S.call?.active ? "Live" : 0, reports: S.tasks.filter(t => t.status === "running").length, video: Object.values(S.video_jobs || {}).filter(j => j.status === "running").length };
  const nav = $("#nav"), rest = ORDER.filter(id => !RAIL.includes(id)); S.counts = n;
  if (!nav.children.length) nav.append(...RAIL.map(id => h("button", { "data-id": id, title: SCREENS[id].title, onclick: () => go(id) }, SCREENS[id].title)), h("button", { "data-id": "more", title: "All screens", onclick: allScreens }, "More"));
  for (const b of nav.querySelectorAll("button")) { const id = b.dataset.id, c = id === "more" ? rest.reduce((x, r) => x + (n[r] || 0), 0) : n[id]; b.replaceChildren(svg(id === "more" ? '<path d="M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z"/>' : `<path d="${ICON[id]}"/>`), h("span", {}, id === "more" ? "More" : { call: "Call", computer: "PC", keys: "Keys", video: "Video", social: "Social" }[id] || SCREENS[id].title), ...(c ? [h("em", {}, String(c))] : [])); }
  markNav();
}
function markNav() { for (const b of $("#nav").querySelectorAll("button")) { const on = b.dataset.id === S.screen || b.dataset.id === "more" && !RAIL.includes(S.screen); b.classList.toggle("on", on); on ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"); } }
function allScreens() {
  openDialog(h("div", { class: "launcher" }, h("h1", {}, "All screens"), GROUPS.map(([name, ids]) => h("section", {}, h("h2", {}, name), h("div", {}, ids.map(id => h("button", { class: id === S.screen ? "on" : "", onclick: () => { dialog.close(); go(id); } }, svg(`<path d="${ICON[id]}"/>`), h("span", {}, SCREENS[id].title), S.counts?.[id] ? h("em", {}, String(S.counts[id])) : null)))))));
}
function drawSide() {
  const s = S.stats, busy = Object.fromEntries(S.tasks.filter(t => t.status === "running").map(t => [t.agent, t])), crew = S.agents.filter(a => a.enabled);
  core.agents = crew.slice(0, 16); core.stats = s; deck.stats(s); drawCommand(); const was = core.running; core.running = busy; for (const id in was) if (!busy[id]) { core.finished[id] = performance.now(); deck.done(S.agents.find(a => a.id === id)?.color); }
}
function drawFeed() { drawLog(); }
setInterval(() => { if (S.ready && S.screen === "home" && S.tasks.some(t => t.status === "running")) { drawSide(); for (const t of document.querySelectorAll("#view time[data-from]")) t.textContent = clock(Date.now() / 1000 - t.dataset.from); } }, 1000);
function drawState(state, detail) {
  S.state = state; core.set(state); $("#state").textContent = detail && state !== "listening" ? detail : NAMES[state]; $("#mic").classList.toggle("on", state === "listening"); $("#mic").classList.toggle("off", !S.voice?.mic);
  $("#cut").hidden = state !== "speaking"; drawHalt();
}
/* Stop is there as long as anything at all is going on */
const working = () => ["thinking", "speaking", "executing"].includes(S.state) || S.tasks.some(t => t.status === "running") || Object.values(S.video_jobs || {}).some(j => j.status === "running") || S.missions.some(m => ["planning", "running", "reporting"].includes(m.status)) || !!(S.call?.active && (S.call.speaking || S.call.thinking.length));
function drawHalt() { const n = S.tasks.filter(t => t.status === "running").length, b = $("#halt"); b.hidden = !working(); b.textContent = n > 1 ? `Stop all ${n}` : "Stop"; }
const MIC = '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>', SPK = '<path d="M4 9.500v5h4l5 4v-13l-5 4zM16.5 9a4.5 4.5 0 0 1 0 6M19 6.500a8 8 0 0 1 0 11"/>', SLASH = '<path d="M4 4l16 16"/>';
function drawMutes() {
  for (const [id, on, inner, a, b] of [["mutemic", S.voice.mic_muted, MIC, "Mute the microphone", "Microphone is muted. Press to listen again"], ["mutevoice", S.voice.voice_muted, SPK, "Mute AETHRON's voice", "Voice is muted. Press to hear replies"]]) { const b2 = $("#" + id); b2.className = on ? "off" : ""; b2.title = on ? b : a; b2.setAttribute("aria-label", b2.title); b2.setAttribute("aria-pressed", String(!!on)); b2.replaceChildren(svg(on ? inner + SLASH : inner)); }
}
/* the result of an agent's work steps forward on whatever screen is open */
function doneCard(r) {
  if (S.screen === "reports") return; const a = agent(r.agent), first = (r.error || r.report || "").replace(/[#*`|>_-]+/g, " ").replace(/\s+/g, " ").trim().slice(0, 170), el = h("div", { class: "done-card", style: `--c:${r.status === "failed" ? "#ff6b57" : r.status === "partial" ? "#ffc24f" : a.color}` }, orb(a), h("div", { style: "min-width:0" }, h("b", {}, `${a.name}: ${r.status === "failed" ? "could not finish" : r.status === "partial" ? "not finished" : "finished"}`), h("p", {}, first), h("div", { class: "row" }, btn("Open report", () => { el.remove(); reportDialog(r); }, "btn small"), btn("Dismiss", () => el.remove(), "quiet small"))));
  $("#cards").append(el); while ($("#cards").children.length > (S.screen === "home" ? 1 : 3)) $("#cards").firstChild.remove(); setTimeout(() => el.remove(), 14000);
}
const asked = {};                                  // what is being typed as an answer survives a redraw
function drawApprovals() {
  $("#approvals").replaceChildren(...S.approvals.slice(-3).map(a => a.question
    ? h("form", { class: "ask", role: "alertdialog", "aria-label": a.title, onsubmit: act(async () => { await api("answer_question", { id: a.id, text: asked[a.id] || "" }); delete asked[a.id]; }) }, h("h2", {}, `${a.who} asks you`), h("p", { class: "say", dir: rtl(a.title) }, a.title), h("textarea", { rows: 2, "aria-label": "Your answer", value: asked[a.id] || "", oninput: e => asked[a.id] = e.target.value, onkeydown: e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); e.target.form.requestSubmit(); } } }), h("div", { class: "row" }, h("p", { class: "grow" }, "You can also say it, or answer from your phone."), btn("Skip", () => api("approve", { id: a.id, yes: false }), "quiet"), h("button", { class: "primary" }, "Answer")))
    : h("div", { class: "ask", role: "alertdialog", "aria-label": a.title }, h("h2", {}, `${a.who} asks: ${a.title}`), h("pre", {}, a.detail),
      h("p", { style: "margin-bottom:10px" }, a.everyday ? "One Allow covers this agent's everyday work for an hour. You can also say yes or no." : "You can also say yes or no."),
      a.auto > 0 ? h("p", { class: "auto" }, h("i", { style: `animation-duration:${a.auto}s;animation-delay:${Math.min(0, a.ts - Date.now() / 1000)}s` }), `Without an answer in ${a.auto} seconds, ${a.who === "Sentinel" ? "Navigator" : "Sentinel"} ${a.everyday ? "allows it and tells you" : "checks it, decides and tells you"}.`) : S.settings.auto_approve ? h("p", {}, "This one waits for you: it is too important to be decided without you.") : null,
      h("div", { class: "row" }, h("span", { class: "grow" }), a.everyday && btn("Never ask for everyday actions", async () => { S.settings = await api("save_settings", { changes: { access: "balanced" } }); await api("approve", { id: a.id, yes: true }); toast("From now on only sensitive actions ask first"); }), btn("Don't allow", () => api("approve", { id: a.id, yes: false }), "quiet"), a.again && btn("Allow for this whole work", () => api("approve", { id: a.id, yes: true, more: true })), btn("Allow", () => api("approve", { id: a.id, yes: true }), "primary")))));
}
function applyLook() { const s = S.settings; document.body.classList.toggle("calm", s.reduced_motion || matchMedia("(prefers-reduced-motion:reduce)").matches); core.onSlow = q => save({ quality: q }).catch(() => { }); core.setQuality(s.quality, s.reduced_motion);
  const [, , hue, sat = 1] = THEMES[s.theme] || THEMES.arc, root = document.documentElement.style; core.setTheme(hue, sat); const lk = LOOKS[s.look] || LOOKS.command; core.setLook(lk[1], lk[2]); if (S.ready) setTimeout(layout); { const was = document.body.dataset.look, now = LOOKS[s.look] ? s.look : "command"; document.body.dataset.look = now; if (S.ready && was !== now && S.screen === "home" && [was, now].includes("simple")) setTimeout(() => go("home")); } document.body.classList.add("cmd");
  for (const [k, c, css] of [["--cyan", [.31, .89, 1], 1], ["--blue", [.18, .53, 1], 1], ["--l", [.35, .67, .94]], ["--b", [.18, .53, 1]]]) { const v = (hue === undefined ? c : tint(c, hue, sat)).map(x => Math.round(x * 255)).join(" "); root.setProperty(k, css ? `rgb(${v})` : v); } $("#who").textContent = s.user_name || "Profile"; deck.rebuild(); }
function caption(you, ai) { if (you !== undefined) { $("#cap-you").textContent = you; $("#cap-you").dir = rtl(you) || "ltr"; } if (ai !== undefined) $("#cap-ai").replaceChildren(...(ai ? [md(ai)] : [])); document.body.classList.toggle("talking", !!($("#cap-you").textContent || $("#cap-ai").textContent)); }
let capTimer; const fade = (ms = 25000) => { clearTimeout(capTimer); capTimer = setTimeout(() => caption("", ""), ms); };
function note(text, bad) { S.notes.unshift({ text, ts: Date.now() / 1000, bad }); S.notes.length = Math.min(S.notes.length, 40); $("#bell i").hidden = false; toast(text, bad); }

/* ---- events from the engine ---- */
const put = (list, item) => { const i = list.findIndex(x => x.id === item.id); i < 0 ? list.unshift(item) : list[i] = item; };
const ON = {
  mail: e => { post.mail = e.mail; }, social: e => { net.state = e.social; }, locked: () => { lockScreen(); },
  state: e => { drawState(e.state, e.detail); if (S.screen === "call" && S.call?.active) refresh(); },
  message: e => { S.messages.push(e); if (S.messages.length > 200) S.messages.shift(); if (e.role === "user") caption(e.text, ""); else { caption(undefined, e.text); fade(); } if (e.source === "notice") { S.notes.unshift({ text: e.text.split("\n")[0], ts: e.time }); $("#bell i").hidden = false; } },
  stream_start: () => { S.streaming = ""; clearTimeout(capTimer); }, stream_reset: () => { S.streaming = ""; caption(undefined, ""); },
  stream: e => { S.streaming = (S.streaming || "") + e.text; streamDraw(); }, stream_end: () => { S.streaming = null; },
  log: e => { S.feed.push(e); if (S.feed.length > 12) S.feed.shift(); drawFeed(); }, voices: e => { S.voices = e.voices; },
  ui: e => { if (!S.ready) return; if (e.action === "screen") go(e.screen); else if (e.action === "step") go(ORDER[(ORDER.indexOf(S.screen) + e.by + ORDER.length) % ORDER.length]); else if (e.action === "intro") replayBoot(); else if (e.action === "looks") { $("#drawer").hidden = true; looksDrawer(); } else if (e.action === "hide") api("app_window", { what: "hide" }).catch(() => { }); else if (e.action === "fullscreen" && e.on !== S.full) $("#full").click(); },
  heard: e => { if (e.purpose === "test") S.heardTest = e; else if (e.text) caption(e.text, ""); }, wake: () => core.voice(.6), modes: e => { S.box && (S.box.modes = e.modes); }, timers: e => { S.timers = e.timers; if (S.box) S.box.timers = e.timers; drawPills(); }, watches: e => { S.box && (S.box.watches = e.watches); }, minutes: e => { S.minutes = e.minutes; if (S.box) S.box.minutes = e.minutes; drawPills(); }, guard: e => { S.guard = e.guard; if (S.box) S.box.guard = e.guard; drawPills(); }, own_tools: e => { S.box && (S.box.own_tools = e.own_tools); },
  activity: e => { deck.act(e.tool, e.who, e.title); $("#state").textContent = `${e.who === "AETHRON" ? "" : e.who + ": "}${e.title}`; },
  level: e => { if (e.source !== "mic" || S.state === "listening") core.voice(e.level, e.bands); const vm = $("#vmeter"); if (vm && e.source === "mic") vm.style.setProperty("--v", e.level); const t = $(".seat.talking"); if (t) t.style.setProperty("--lv", e.level); },
  approval: e => { S.approvals.push(e); drawApprovals(); api("sfx", { name: "approve" }).catch(() => { }); }, approval_done: e => { S.approvals = S.approvals.filter(a => a.id !== e.id); drawApprovals(); },
  task: e => { put(S.tasks, e.task); drawSide(); drawNav(); drawHalt(); }, mission: e => { put(S.missions, e.mission); drawNav(); drawSide(); drawHalt(); }, training: e => { S.training = e.training; }, briefing: e => { S.briefing = e; drawSide(); }, report_rated: e => put(S.reports, e.report),
  stopped: e => { S.streaming = null; caption("", ""); $("#cards").replaceChildren(); toast(e.count ? `Stopped. ${e.count} job${e.count > 1 ? "s" : ""} ended.` : "Stopped"); drawHalt(); }, agents: e => { S.agents = e.agents; drawSide(); },
  providers: e => { S.providers = e.providers; drawSide(); }, model: e => { S.model = e; drawSide(); }, settings: e => { S.settings = e.settings; applyLook(); },
  voice: e => { S.voice = e.voice; drawSide(); $("#mic").classList.toggle("off", !S.voice.mic); drawMutes(); }, report: e => { put(S.reports, e.report); if (S.ready) doneCard(e.report); }, phone: e => { S.phone = e.phone; drawSide(); }, connector: e => { S.connector = e.connector; }, jobs: e => { S.jobs = e.jobs; }, call: e => { S.call = e.call; drawNav(); },
  memory: async () => { S.memory = await api("memory_list"); }, files: () => { code.files = null; }, browser: e => { S.browser = e; }, notice: e => note(e.text, e.level === "error"),
  net: e => { $("#net").textContent = e.online ? "" : "No internet"; $("#net").className = e.online ? "" : "bad"; }, boot_step: e => bootStep(e), boot_done: e => { boot.done = e; if (boot.greet) greet(); }, doctor: e => { S.doctor = e.doctor; }, teams: e => { S.teams = e.teams; }, brand: e => { S.brand = e.brand; }, designs: e => { S.designs = e.designs; }, share: e => { S.share = e.share; drawShare(); }, videos: e => { S.videos = e.videos; }, video_job: e => { S.video_jobs = { ...S.video_jobs, [e.job.id]: e.job }; drawHalt(); if (e.job.status === "done") { film.open = e.job.file; toast(`Video finished: ${e.job.title}`); } }, hands: e => { S.hands = e; if (e.on) $("#state").textContent = `${e.who}: ${e.text}`; }, taught: e => { S.taught = e; toast(e.text, !e.ok); }
};
let sd = 0; function streamDraw() { if (sd) return; sd = setTimeout(() => { sd = 0; if (S.streaming === null) return; if (S.screen === "home") caption(undefined, S.streaming.slice(-1400)); const el = $("#stream"); if (el) { const v = $("#view"), low = v.scrollHeight - v.scrollTop - v.clientHeight < 120; el.replaceChildren(md(S.streaming), h("span", { class: "typing" })); if (low) v.scrollTop = v.scrollHeight; } }, 60); }
function connect() {
  const ws = new WebSocket(`ws://${location.host}/ws`); let was = S.lostLink;
  ws.onopen = async () => { if (was) { Object.assign(S, await api("snapshot"), { lostLink: false }); drawAll(); refresh(); } };
  ws.onmessage = async m => { const e = JSON.parse(m.data), f = ON[e.type]; if (f) await f(e); changed(e.type); };
  ws.onclose = () => { if (!S.lostLink) drawState("offline", "Engine stopped"); S.lostLink = true; setTimeout(connect, 1500); };
  return new Promise(r => ws.addEventListener("open", r));
}
function drawAll() { applyLook(); drawNav(); drawSide(); drawApprovals(); drawMutes(); drawShare(); drawState(S.state); }

/* ---- intro: the picture runs on its own clock, the words only on real results ---- */
const boot = { done: null };
function bootStep(e) { const li = $(`#boot-steps li[data-id="${e.id}"]`); if (li) { li.classList.remove("ok", "warn", "off", "fail"); li.classList.add("on", e.status); $("small", li).textContent = e.detail; } }
async function runBoot() {
  const B = document.body, calm = S.settings.reduced_motion, secs = calm ? 2 : S.settings.boot_seconds;
  /* only AETHRON's own Reduce motion setting shortens the film: many computers have Windows animations off for speed */
  core.calm = calm; core.intro = calm ? null : 0; core.cast = S.agents.filter(a => a.enabled !== false);
  B.classList.add("booting"); B.classList.remove("lit", "bang", "talking"); caption("", ""); clearTimeout(capTimer); $("#cards").replaceChildren(); $("#boot").classList.remove("gone"); $("#boot").hidden = false; $("#boot-enter").hidden = true; $("#boot-status").textContent = ""; boot.done = null; boot.skip = false; core.power = calm ? 1 : 0; core.set("thinking"); layout(true);
  $("#boot-steps").replaceChildren(...S.boot.map(s => h("li", { "data-id": s.id }, h("div", {}, s.label, h("small")))));
  await api("start_boot", { seconds: secs }); const t0 = performance.now(); let lit = false;
  await new Promise(res => { const tick = () => {
    const t = (performance.now() - t0) / 1000 / secs, real = [...$("#boot-steps").children].filter(l => /ok|warn|off|fail/.test(l.className)).length / S.boot.length;
    S.boot.forEach((s, i, l) => { const li = $("#boot-steps").children[i]; if (!li) return; const x = .06 + i * .085; if (t > x) li.classList.add("on"); li.classList.toggle("now", t > x && (t <= x + .085 || i === l.length - 1)); });
    const shown = boot.skip ? 1 : Math.min(t, 1); core.power = calm ? 1 : Math.max(core.power, Math.pow(shown, .75)); if (!calm) core.intro = Math.max(core.intro, shown); $("#boot-line i").style.width = Math.min(t, real) * 100 + "%";
    if (!lit && t > .7) { lit = true; B.classList.add("lit"); }
    if (t >= 1 || boot.skip) return res();   /* slow services finish their check behind the scenes */
    setTimeout(tick, 33); }; tick(); });
  B.classList.add("lit", "bang"); core.power = 1; core.intro = null; $("#boot-line i").style.width = "100%"; core.ignite(); core.set("speaking"); core.voice(1); setTimeout(() => core.voice(0), 260);
  const snap = await api("snapshot"); Object.assign(S, snap); $("#boot-status").textContent = boot.done ? boot.done.summary : "";
  await wait(boot.skip ? 60 : 750);
  if (!S.settings.open_dashboard) { $("#boot-enter").hidden = false; $("#boot-enter").focus(); await new Promise(r => $("#boot-enter").onclick = r); }
}
const wait = ms => new Promise(r => setTimeout(r, ms));
async function enter() {
  $("#boot").classList.add("gone"); document.body.classList.remove("booting"); go("home"); drawAll(); setTimeout(() => $("#boot").hidden = true, 800); $("#cmd").focus();
  boot.greet = S.settings.intro; if (boot.done) greet();
  if (!S.settings.setup_done) { await wait(1800); setup(0); }
}
async function greet() { if (!boot.greet || !boot.done) return; boot.greet = false; const spoken = await api("speak_greeting", { text: boot.done.greeting }); typeOut(boot.done.greeting, spoken); }
async function typeOut(text) { const words = text.split(" "); clearTimeout(capTimer); for (let i = 1; i <= words.length; i++) { if (S.streaming !== null || $("#cap-you").textContent) return; caption(undefined, words.slice(0, i).join(" ")); await wait(105); } fade(14000); }
async function replayBoot() { if (document.body.classList.contains("booting")) return; if (dialog.open) dialog.close(); $("#drawer").hidden = true; await runBoot(); await enter(); }
$("#boot-skip").onclick = () => { boot.skip = true; };

/* ---- first start ---- */
function setup(n) {
  const s = S.settings, next = (label = "Next") => h("div", { class: "row", style: "margin-top:20px" }, h("span", { class: "dimtext grow" }, `Step ${n + 1} of 3`), n > 0 && btn("Back", () => setup(n - 1), "quiet"), btn(label, step, "primary"));
  const name = h("input", { value: s.user_name, placeholder: "Your name" }), lang = h("select", {}, options([["en", "English"], ["ur", "Urdu"], ["roman", "Roman Urdu"]], s.greeting_language)), city = h("input", { value: s.city, placeholder: "Lahore" });
  const step = async () => { if (n === 0) await save({ user_name: name.value.trim(), greeting_language: lang.value }); if (n === 0 && city.value.trim() && city.value.trim() !== s.city) try { await api("set_city", { city: city.value.trim() }); } catch (x) { toast(x.message, true); } if (n < 2) return setup(n + 1); await api("finish_setup", { changes: {} }); S.settings.setup_done = true; dialog.close(); toast("Set up. Say Hey Aethron, clap twice, or type."); };
  if (n === 0) openDialog(h("h1", {}, "Let us get acquainted"), h("div", { class: "stack" }, field("What should I call you?", name), field("Introduction language", lang), field("Your city", city, "For weather, currency, the stock exchange and headlines when AETHRON starts. You can leave it empty.")), next());
  if (n === 1) openDialog(h("h1", {}, "How much may I do on this computer?"), h("p", { class: "dimtext", style: "margin-bottom:14px" }, "You can change this at any time in Settings."), accessChoice(), next());
  if (n === 2) openDialog(h("h1", {}, "Connect an AI service"), h("p", { class: "dimtext", style: "margin-bottom:14px" }, "Start with Google Gemini: one free key gives you the live voice and the agents. Add Groq as well, so one can take over when the other reaches its limit."), h("div", { class: "stack", style: "max-height:48vh;overflow:auto" }, ["gemini", "groq", "openrouter", "nvidia"].map(id => keyCard(S.providers.find(p => p.id === id), true))), next("Finish"));
}

/* ---- screen sharing: started here, always visible while it runs ---- */
function drawShare() {
  const x = S.share || {}, on = x.ai || x.phone, b = $("#sharing"); b.hidden = !on; $("#share").classList.toggle("on", !!on); $("#share").title = on ? "Your screen is being shared" : "Share the screen";
  $("span", b).textContent = x.ai && x.phone ? "AETHRON and your phone see your screen" : x.ai ? "AETHRON sees your screen" : "Your phone shows your screen";
}
$("#sharing button").onclick = act(() => api("share_stop"));
$("#share").onclick = () => {
  if (S.share?.ai || S.share?.phone) return api("share_stop");
  const many = S.monitors?.length > 1, which = h("select", {}, options([["", "The screen I am working on"], ...(S.monitors || []).map(m => [String(m.n), `Screen ${m.n}, ${m.width} x ${m.height}`])], "")), begin = o => act(async () => { S.share = await api("share_start", { ...o, screen: many ? which.value : "" }); dialog.close(); drawShare(); toast(o.phone ? "Open the AETHRON page on your phone" : "Now ask about anything on your screen"); });
  openDialog(h("h1", {}, "Share the screen"), many && field("Which screen?", which), h("div", { class: "choice", style: "margin-top:12px" },
    h("button", { type: "button", onclick: begin({ ai: true, phone: false }) }, "AETHRON looks on", h("small", {}, "In a live talk it follows your screen as it changes. When you type or use step by step voice, it looks when your question needs it. The pictures go to your AI service.")),
    h("button", { type: "button", onclick: begin({ ai: false, phone: true }) }, "Show it on my phone", h("small", {}, "On the AETHRON page of your phone, inside your home Wi-Fi. Link the phone on the Phone screen first.")),
    h("button", { type: "button", onclick: begin({ ai: true, phone: true }) }, "Both", h("small", {}, "AETHRON looks on and your phone shows it."))),
    h("p", { class: "hint", style: "margin-top:12px" }, "Close anything private first. Nothing is saved. It ends when you press Stop sharing, say stop, or after an hour."), h("div", { class: "row", style: "justify-content:flex-end;margin-top:12px" }, btn("Cancel", () => dialog.close(), "quiet")));
};

/* ---- command bar ---- */
const cmd = $("#cmd"), grow = () => { cmd.style.height = "auto"; cmd.style.height = Math.min(130, cmd.scrollHeight) + "px"; };
cmd.addEventListener("input", grow); cmd.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#bar").requestSubmit(); } });
$("#bar").addEventListener("submit", async e => {
  e.preventDefault(); const t = cmd.value.trim(), files = attached.filter(f => f.path); if (!t && !files.length) return;
  if (attached.some(f => !f.path)) return toast("A file is still being copied. One moment.");
  cmd.value = ""; attached.length = 0; drawAttached(); grow();
  try { await api("hush"); await (S.screen === "call" && S.call?.active && !files.length ? api("call_say", { text: t }) : api("ask", { text: t, files: files.map(f => f.path) })); }
  catch (x) { cmd.value = t; attached.push(...files); drawAttached(); toast(x.message, true); }
});
let held = 0; const mic = $("#mic");
mic.addEventListener("pointerdown", async () => { held = Date.now(); if (S.state === "listening") { held = 0; await api("listen", { on: false, send: true }); return; } S.screen === "call" && S.call?.active ? await api("call_listen") : await api("listen"); });
mic.addEventListener("pointerup", () => { if (held && !S.voice.live?.active && Date.now() - held > 600) setTimeout(() => api("listen", { on: false, send: true }), 150); held = 0; });
mic.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); if (!e.repeat) api("listen", { on: S.state !== "listening", send: true }); } });
$("#cut").onclick = act(() => api("interrupt")); $("#mutemic").onclick = act(() => api("mute", { what: "mic", on: !S.voice.mic_muted })); $("#mutevoice").onclick = act(() => api("mute", { what: "voice", on: !S.voice.voice_muted }));
$("#halt").onclick = act(() => api("stop"));
addEventListener("keydown", e => { if (e.key === "Escape") { if (document.body.classList.contains("booting")) boot.skip = true; else if (!dialog.open && S.ready) { if (working() || S.state === "listening") api("stop"); else if (S.screen !== "home") go("home"); } } if (e.key === "F11") { e.preventDefault(); $("#full").click(); } if (e.key === "/" && !e.target.matches("input,textarea,select") && S.ready) { e.preventDefault(); cmd.focus(); } });

/* ---- top bar ---- */
$("#brand").onclick = () => go("home"); $("#who").onclick = () => go("settings");
$("#full").onclick = act(async () => (S.full = !S.full, S.desktop) && await api("app_window", { what: "fullscreen" }).then(() => 1, () => 0) || (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen()));
$("#hide").onclick = act(() => api("app_window", { what: "hide" })); $("#quit").onclick = () => sure("Quit AETHRON?", "It stops listening and scheduled reminders will not run. To keep it in the background, use the line button instead.", "Quit", () => api("app_window", { what: "quit" }));
$("#looks").onclick = looksDrawer; $("#bell").onclick = () => { const d = $("#drawer"); d.hidden = d.dataset.kind === "bell" && !d.hidden; d.dataset.kind = "bell"; $("#bell i").hidden = true; d.replaceChildren(h("h2", { style: "font-size:17px;margin-bottom:8px" }, "Notifications"), ...(S.notes.length ? S.notes.map(n => h("div", { class: "live", style: `--c:${n.bad ? "var(--bad)" : "var(--cyan)"}` }, h("div", {}, n.text, h("small", {}, time(n.ts))))) : [h("p", { class: "dimtext" }, "Nothing new.")])); };
const tick = () => { const d = new Date(); $("#clock b").textContent = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }); $("#clock span").textContent = d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" }); }; tick(); setInterval(tick, 5000);
setInterval(async () => { if (S.ready && S.screen === "home" && !document.hidden && !S.lostLink) try { S.stats = await api("stats"); drawSide(); } catch { } }, 3000);

(async () => {
  try {
    Object.assign(S, await api("snapshot")); applyLook(); drawNav(); await connect();
    // a reload does not repeat the introduction; opening the window does
    if (S.boot_finished && !S.play_intro) { core.power = 1; $("#boot").hidden = true; document.body.classList.remove("booting"); go("home"); drawAll(); if (!S.settings.setup_done) setup(0); } else { await runBoot(); await enter(); }
    S.ready = true; S.full = S.desktop && S.settings.fullscreen; drawFeed(); if (S.screen !== "home") refresh();
  } catch (e) { $("#boot-status").textContent = e.message; $("#boot-skip").hidden = true; }
})();
