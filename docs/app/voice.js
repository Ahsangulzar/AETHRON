/* Hearing and speaking on a phone. Android Chrome recognises speech itself; elsewhere a short recording goes to Gemini. */
"use strict";
const voice = (() => {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition, IOS = /iPhone|iPad|iPod/.test(navigator.userAgent) || navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1; let ctx, src, an, rec, stream, level = 0, talk = 0, stopper = null;
  const urdu = t => /[\u0600-\u06ff]/.test(t), plain = t => t.replace(/```[\s\S]*?```/g, " ").replace(/\[([^\]]+)\]\([^)]+\)/g, "$1").replace(/https?:\S+/g, " ").replace(/^\s*[|#>*-]+/gm, " ").replace(/[*_`|]/g, "").replace(/\s+/g, " ").trim();
  const audio = () => { ctx = ctx || new (window.AudioContext || window.webkitAudioContext)(); if (ctx.state === "suspended") ctx.resume(); return ctx; };
  const meter = () => { if (!an) return level; const d = new Uint8Array(an.fftSize); an.getByteTimeDomainData(d); let s = 0; for (const v of d) s += (v - 128) ** 2; return Math.min(1, Math.sqrt(s / d.length) / 34); };
  function wav(pcm, rate) { const b = new DataView(new ArrayBuffer(44 + pcm.length * 2)), w = (o, s) => [...s].forEach((ch, i) => b.setUint8(o + i, ch.charCodeAt(0))); w(0, "RIFF"); b.setUint32(4, 36 + pcm.length * 2, true); w(8, "WAVEfmt "); b.setUint32(16, 16, true); b.setUint16(20, 1, true); b.setUint16(22, 1, true); b.setUint32(24, rate, true); b.setUint32(28, rate * 2, true); b.setUint16(32, 2, true); b.setUint16(34, 16, true); w(36, "data"); b.setUint32(40, pcm.length * 2, true); pcm.forEach((v, i) => b.setInt16(44 + i * 2, Math.max(-1, Math.min(1, v)) * 32767, true)); return new Uint8Array(b.buffer); }
  const b64 = u => { let s = ""; for (let i = 0; i < u.length; i += 32768) s += String.fromCharCode(...u.subarray(i, i + 32768)); return btoa(s); };
  const me = {
    level: () => me.speaking && !an ? .35 + .3 * Math.abs(Math.sin(performance.now() / 130)) : meter(), speaking: false, listening: false, IOS, b64,
    /* phones allow sound only after a touch */
    unlock() { try { audio(); if (window.speechSynthesis && !me.open) { me.open = true; const u = new SpeechSynthesisUtterance(" "); u.volume = 0; speechSynthesis.speak(u); } } catch { } },
    stop() { talk++; me.speaking = false; try { speechSynthesis?.cancel(); } catch { } try { src?.stop(); } catch { } src = null; an = null; stopper?.(true); },
    /* one sentence of the user; "" when nothing was said */
    async listen(lang, show) {
      me.stop(); me.listening = true; try { return SR && !IOS ? await me.recognise(lang, show) : await me.record(show); } finally { me.listening = false; an = null; stream?.getTracks().forEach(t => t.stop()); stream = null; stopper = null; }
    },
    recognise(lang, show) {
      return new Promise((ok, no) => {
        const r = rec = new SR(); let said = "", off = false; r.lang = lang || navigator.language || "en-US"; r.interimResults = true; r.maxAlternatives = 1; stopper = cut => { off = cut; try { cut ? r.abort() : r.stop(); } catch { } };
        r.onresult = e => { said = [...e.results].map(x => x[0].transcript).join(" ").trim(); level = .3 + Math.random() * .4; show(said); }; r.onend = () => { level = 0; ok(off ? "" : said); };
        r.onerror = e => { level = 0; if (e.error === "no-speech" || e.error === "aborted") return; no(new Error(e.error === "not-allowed" || e.error === "service-not-allowed" ? "The microphone is not allowed. Tap the lock beside the address, or open the phone's settings for this app, and allow it." : e.error === "network" ? "Speech recognition needs the internet." : "The microphone did not work.")); }; r.start();
      });
    },
    async record(show) {
      if (!ai.key("gemini")) throw new Error("On this phone, talking needs a free Gemini key."); try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); } catch { throw new Error("The microphone is not allowed. Open the phone's settings for this app and allow it."); }
      const a = audio(), node = a.createMediaStreamSource(stream), m = new MediaRecorder(stream), bits = []; an = a.createAnalyser(); an.fftSize = 1024; node.connect(an); m.ondataavailable = e => e.data.size && bits.push(e.data); let cut = false, heard = 0, quiet = 0, t0 = performance.now(); const ended = new Promise(r => m.onstop = r); stopper = c => { cut = c; if (m.state !== "inactive") m.stop(); }; m.start();
      const tick = setInterval(() => { const l = meter(), now = performance.now(); if (l > .09) { heard += 100; quiet = now; } if (heard > 200 && now - quiet > 1500 || !heard && now - t0 > 8000 || now - t0 > 60000) stopper(heard < 200); }, 100); await ended; clearInterval(tick); an = null; if (cut || !bits.length) return ""; show("…");
      const buf = await a.decodeAudioData(await new Blob(bits, { type: m.mimeType }).arrayBuffer()), rate = 16000, off = new OfflineAudioContext(1, Math.ceil(buf.duration * rate), rate), s = off.createBufferSource(); s.buffer = buf; s.connect(off.destination); s.start(); const pcm = (await off.startRendering()).getChannelData(0);
      const r = await ai.ask({ system: "You write down speech. Return only the exact words, in the language and script of the speaker (Urdu in Urdu script, Roman Urdu is not needed). Return nothing when there is no speech. Never answer what is said.", messages: [{ role: "user", text: "Write this down.", files: [{ type: "audio/wav", data: b64(wav(pcm, rate)) }] }] }).catch(e => { if (/empty/.test(e.message)) return { text: "" }; throw e; }); return r.text.trim();
    },
    finish() { stopper?.(false); },
    async say(text, set) {
      const words = plain(text).slice(0, 1500); if (!words) return; me.stop(); const mine = ++talk; me.speaking = true;
      try {
        if (set.voice === "ai" && ai.key("gemini")) try { const s = await ai.speech(words, set.voiceName); if (mine !== talk) return; const a = audio(), b = a.createBuffer(1, s.pcm.length, s.rate); b.getChannelData(0).set(s.pcm); src = a.createBufferSource(); src.buffer = b; an = a.createAnalyser(); an.fftSize = 1024; src.connect(an); an.connect(a.destination); await new Promise(r => { src.onended = r; src.start(); }); return; } catch { if (mine !== talk) return; }
        if (!window.speechSynthesis) return; const all = speechSynthesis.getVoices(), want = urdu(words) ? ["ur", "ar", "hi"] : [(set.lang || "en").slice(0, 2) === "ur" ? "en" : (set.lang || navigator.language || "en").slice(0, 2), "en"], v = want.map(l => all.find(x => x.lang.toLowerCase().startsWith(l))).find(Boolean); if (urdu(words) && v && !v.lang.startsWith("ur") && !set.told) { set.told = true; set.tell?.("This phone has no Urdu voice. Choose the Gemini voice in Settings."); }
        for (const part of words.match(/[^.!?۔؟]+[.!?۔؟]*\s*/g) || [words]) { if (mine !== talk) return; await new Promise(r => { const u = new SpeechSynthesisUtterance(part); if (v) { u.voice = v; u.lang = v.lang; } u.rate = 1.03; const end = setTimeout(r, 4000 + part.length * 130); u.onend = u.onerror = () => { clearTimeout(end); r(); }; speechSynthesis.speak(u); }); }
      } finally { if (mine === talk) { me.speaking = false; an = null; } }
    }
  };
  if (window.speechSynthesis) speechSynthesis.getVoices(); return me;
})();
