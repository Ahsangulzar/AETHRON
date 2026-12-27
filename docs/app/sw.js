/* Keeps the app itself on the phone, so it opens without internet. Talk with the AI services is never stored here. */
const V = "aethron-2.3.0", FILES = ["./", "index.html", "style.css", "titan.js", "ai.js", "voice.js", "app.js", "saira.woff2", "manifest.webmanifest", "icon-192.png", "icon-180.png", "icon-512.png"];
self.addEventListener("install", e => e.waitUntil(caches.open(V).then(c => c.addAll(FILES)).then(() => self.skipWaiting())));
self.addEventListener("activate", e => e.waitUntil(caches.keys().then(k => Promise.all(k.filter(x => x.startsWith("aethron-") && x !== V).map(x => caches.delete(x)))).then(() => self.clients.claim())));
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url); if (e.request.method !== "GET" || u.origin !== location.origin) return;
  /* newest version first, the stored one when there is no internet */
  e.respondWith(fetch(e.request).then(r => { if (r.ok) { const copy = r.clone(); caches.open(V).then(c => c.put(e.request, copy)); } return r; }).catch(() => caches.match(e.request, { ignoreSearch: true }).then(r => r || caches.match("index.html"))));
});
self.addEventListener("notificationclick", e => { e.notification.close(); e.waitUntil(self.clients.matchAll({ type: "window" }).then(l => l[0] ? l[0].focus() : self.clients.openWindow("./"))); });
