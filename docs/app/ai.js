/* The AI services. The key goes from this phone straight to the service that issued it, and nowhere else. */
"use strict";
const store = {
  get(k, d) { try { const v = localStorage.getItem("aethron." + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("aethron." + k, JSON.stringify(v)); return true; } catch { return false; } },
  wipe() { try { Object.keys(localStorage).filter(k => k.startsWith("aethron.")).forEach(k => localStorage.removeItem(k)); } catch { } }
};
const G = "https://generativelanguage.googleapis.com/v1beta", SERVICES = {
  gemini: { name: "Google Gemini", page: "https://aistudio.google.com/apikey", about: "Start here: it searches the web, sees photos and hears you." },
  groq: { name: "Groq", page: "https://console.groq.com/keys", about: "Very fast. Takes over when Gemini's limit is reached.", base: "https://api.groq.com/openai/v1" },
  openrouter: { name: "OpenRouter", page: "https://openrouter.ai/settings/keys", about: "Free models as a last reserve.", base: "https://openrouter.ai/api/v1" }
};
class AIError extends Error { constructor(m, next = true) { super(m); this.next = next; } }
const ai = {
  models: store.get("models", {}), rest: {},
  key: id => store.get("keys", {})[id] || "",
  ready() { return Object.keys(SERVICES).filter(id => this.key(id)); },
  async explain(r, name) {
    let m = ""; try { const j = await r.json(); m = (Array.isArray(j) ? j[0] : j)?.error?.message || ""; } catch { }
    if (r.status === 401 || r.status === 403 || /api key not valid|invalid api key/i.test(m)) return new AIError(`${name} does not accept this key. Open Settings and paste it again.`);
    if (r.status === 429) return new AIError(`The free limit of ${name} is reached for now.`);
    if (r.status >= 500) return new AIError(`${name} is overloaded at the moment.`);
    return new AIError(`${name}: ${m.slice(0, 160) || "error " + r.status}`);
  },
  /* names change every few months, so the list is read from the service */
  async list(id, key = this.key(id)) {
    if (id === "gemini") {
      const r = await fetch(`${G}/models?pageSize=200`, { headers: { "x-goog-api-key": key } }); if (!r.ok) throw await this.explain(r, "Google Gemini");
      const all = (await r.json()).models.filter(m => (m.supportedGenerationMethods || []).includes("generateContent")).map(m => m.name.replace("models/", "")), v = n => parseFloat((n.match(/gemini-([\d.]+)/) || [])[1] || 0), by = re => all.filter(n => re.test(n)).sort((a, b) => v(b) - v(a));
      return { chat: [...by(/^gemini-[\d.]+-flash$/).slice(0, 2), ...by(/^gemini-[\d.]+-flash-lite$/).slice(0, 1), ...by(/^gemini-flash-latest$/)], tts: [...by(/flash-tts/), ...by(/flash.*tts/)].slice(0, 1) };
    }
    if (id === "openrouter") { const r = await fetch(SERVICES.openrouter.base + "/key", { headers: { Authorization: "Bearer " + key } }); if (!r.ok) throw await this.explain(r, "OpenRouter"); return { chat: ["openrouter/free"] }; }
    const r = await fetch(SERVICES[id].base + "/models", { headers: { Authorization: "Bearer " + key } }); if (!r.ok) throw await this.explain(r, SERVICES[id].name);
    const all = (await r.json()).data.map(m => m.id).filter(n => !/whisper|tts|guard|orpheus|embed|safeguard/i.test(n)), rank = n => [/gpt-oss-120b/, /70b/, /gpt-oss/, /qwen/, /./].findIndex(re => re.test(n)); return { chat: all.sort((a, b) => rank(a) - rank(b)).slice(0, 2) };
  },
  async save(id, key) { const m = await this.list(id, key); if (!m.chat.length) throw new AIError("This key has no model that can talk."); const k = store.get("keys", {}); k[id] = key; store.set("keys", k); this.models[id] = m; store.set("models", this.models); },
  remove(id) { const k = store.get("keys", {}); delete k[id]; store.set("keys", k); },
  /* messages: [{role: "user"|"assistant", text, files: [{type, data}]}]. Returns {text, sources, service} */
  async ask({ system = "", messages, web = false, json = false, onText = () => { }, signal }) {
    const ids = this.ready(), errors = []; if (!ids.length) throw new AIError("Add a free AI key first."); const files = messages.some(m => m.files?.length);
    for (const id of ids) {
      if (files && id !== "gemini") continue; if (!this.models[id]?.chat?.length) try { this.models[id] = await this.list(id); store.set("models", this.models); } catch (e) { errors.push(e.message || "No internet"); continue; }
      for (const model of this.models[id].chat) {
        if ((this.rest[model] || 0) > Date.now()) continue;
        try { const out = id === "gemini" ? await this.gemini(model, { system, messages, web, json, onText, signal }) : await this.other(id, model, { system, messages, json, onText, signal }); if (!out.text.trim()) throw new AIError(`${SERVICES[id].name} gave an empty answer.`); return { ...out, service: SERVICES[id].name }; }
        catch (e) { if (e.name === "AbortError") throw e; if (/limit|overloaded/.test(e.message)) this.rest[model] = Date.now() + 60000; if (/not found|not supported/i.test(e.message)) delete this.models[id]; errors.push(e instanceof AIError ? e.message : navigator.onLine === false ? "There is no internet." : `${SERVICES[id].name} could not be reached.`); if (!this.models[id]) break; }
      }
    }
    throw new AIError(errors.at(-1) || (files ? "Photos and files need a Gemini key." : "All free limits are used up. Try again in a minute, or add a second service."));
  },
  async gemini(model, { system, messages, web, json, onText, signal }) {
    const contents = []; for (const m of messages) { const role = m.role === "assistant" ? "model" : "user", parts = [...(m.files || []).map(f => ({ inlineData: { mimeType: f.type, data: f.data } })), { text: m.text || "(see the file)" }]; contents.at(-1)?.role === role ? contents.at(-1).parts.push(...parts) : contents.push({ role, parts }); }
    if (contents[0]?.role === "model") contents.unshift({ role: "user", parts: [{ text: "(earlier talk)" }] });
    const body = { contents, generationConfig: { maxOutputTokens: 16384, ...(json ? { responseMimeType: "application/json" } : {}) } }; if (system) body.systemInstruction = { parts: [{ text: system }] }; if (web && !json) body.tools = [{ google_search: {} }];
    const r = await fetch(`${G}/models/${model}:streamGenerateContent?alt=sse`, { method: "POST", signal, headers: { "Content-Type": "application/json", "x-goog-api-key": this.key("gemini") }, body: JSON.stringify(body) }); if (!r.ok) throw await this.explain(r, "Google Gemini");
    let text = "", sources = new Map(), stopped = ""; await this.stream(r, d => { const k = d.candidates?.[0]; for (const p of k?.content?.parts || []) if (p.text && !p.thought) { text += p.text; onText(text); } for (const g of k?.groundingMetadata?.groundingChunks || []) if (g.web?.uri) sources.set(g.web.uri, g.web.title || g.web.uri); stopped = d.promptFeedback?.blockReason || stopped; });
    if (!text && stopped) throw new AIError("Google did not answer this question."); return { text, sources: [...sources].slice(0, 8).map(([url, title]) => ({ url, title })) };
  },
  async other(id, model, { system, messages, json, onText, signal }) {
    const r = await fetch(SERVICES[id].base + "/chat/completions", { method: "POST", signal, headers: { "Content-Type": "application/json", Authorization: "Bearer " + this.key(id) }, body: JSON.stringify({ model, stream: true, max_tokens: 4096, messages: [...(system ? [{ role: "system", content: system }] : []), ...messages.map(m => ({ role: m.role, content: m.text }))], ...(json ? { response_format: { type: "json_object" } } : {}) }) }); if (!r.ok) throw await this.explain(r, SERVICES[id].name);
    let text = ""; await this.stream(r, d => { const p = d.choices?.[0]?.delta?.content; if (p) { text += p; onText(text); } }); return { text, sources: [] };
  },
  async stream(r, each) {
    const reader = r.body.getReader(), dec = new TextDecoder(); let buf = "";
    const line = l => { if (!l.startsWith("data:")) return; const d = l.slice(5).trim(); if (!d || d === "[DONE]") return; let j; try { j = JSON.parse(d); } catch { return; } if (j.error) throw new AIError(j.error.message?.slice(0, 160) || "The service broke off."); each(j); };
    for (; ;) { const { value, done } = await reader.read(); buf += value ? dec.decode(value, { stream: true }) : ""; const rows = buf.split(/\r?\n/); buf = done ? "" : rows.pop(); rows.forEach(line); if (done) return; }
  },
  async json(system, text, signal) { const r = await this.ask({ system, messages: [{ role: "user", text }], json: true, signal }), m = r.text.match(/[{[][\s\S]*[}\]]/); return JSON.parse(m ? m[0] : r.text); },
  async speech(text, voice) {
    const model = this.models.gemini?.tts?.[0]; if (!model) throw new AIError("No voice model"); const r = await fetch(`${G}/models/${model}:generateContent`, { method: "POST", headers: { "Content-Type": "application/json", "x-goog-api-key": this.key("gemini") }, body: JSON.stringify({ contents: [{ parts: [{ text }] }], generationConfig: { responseModalities: ["AUDIO"], speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: voice || "Charon" } } } } }) });
    if (!r.ok) throw await this.explain(r, "Google Gemini"); const p = (await r.json()).candidates?.[0]?.content?.parts?.find(x => x.inlineData)?.inlineData; if (!p) throw new AIError("No sound"); const raw = atob(p.data), rate = +(p.mimeType.match(/rate=(\d+)/) || [])[1] || 24000, pcm = new Float32Array(raw.length >> 1); for (let i = 0; i < pcm.length; i++) { const v = raw.charCodeAt(i * 2) | raw.charCodeAt(i * 2 + 1) << 8; pcm[i] = (v > 32767 ? v - 65536 : v) / 32768; } return { pcm, rate };
  }
};
