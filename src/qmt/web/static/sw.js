/* QMT service worker — same philosophy as MojiMakrosi's:
 *
 * The app is server-rendered and per-user (bookings, personal programmes), so
 * caching HTML would show stale sessions or another user's data on a shared
 * phone. Therefore:
 *   - NEVER cache HTML or /media (network-only),
 *   - cache only immutable static assets so the installed app has its icon,
 *   - show a small offline notice when navigation fails entirely.
 * Installability + graceful offline message; not offline functionality.
 *
 * Since 30.11.2026 also the members' notifications (qmt/push.py sends them):
 * each message shows one (a browser takes the permission away from an app
 * that gets one and shows nothing), and a tap opens the page it is about.
 * Since 10.12.2026 a chat message's also sets the number on the installed
 * app's icon (badge, below).
 */
const VERSION = "qmt-v7";   // v7 (15.12.2026): the manifest's portrait lock gone (the app turns with the phone), a cached asset; v6 (7.12.2026): the designer's second round (the offline page's colours, the manifest's: her greys); v5 (7.12.2026): the designer's palette (the offline page's colours, the manifest's); v4 (30.11.2026): notifications (push, notificationclick); v3 (29.11.2026): only a good answer is cached (an error page was kept for good), and the manifest's second shortcut is Dvoranski treninzi; v2: the icons changed (18.10.2026, white ground, the mark inside the safe zone); ?v=2 on their URLs steps past Cloudflare's 4 h cache of the old files
const STATIC = `${VERSION}-static`;
const STATIC_ASSETS = [
  "/static/icons/icon-192.png?v=2",
  "/static/icons/icon-512.png?v=2",
  "/static/logo.png",
  "/static/manifest.webmanifest",
];

// the offline notice: the dark theme's ground, text and grey and the
// Carmine's button as hexes (it cannot read base.html's variables; the
// designer's palette since 7.12.2026, her second round's greys the same
// day; tests/test_colours.py holds each to its token)
const OFFLINE_HTML = `<!doctype html><html lang="hr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Bez veze — QMT</title>
<style>body{background:#161616;color:#f2f2f2;font-family:system-ui,sans-serif;display:flex;
min-height:100vh;align-items:center;justify-content:center;margin:0;padding:24px;text-align:center}
div{max-width:22rem}h1{font-size:1.2rem;margin:0 0 .5rem}p{color:#b3b3b3;font-size:.9rem;line-height:1.5}
button{margin-top:1rem;background:#a62c37;color:#fff;border:0;border-radius:12px;padding:.6rem 1.2rem;
font-weight:600;font-size:.9rem;cursor:pointer}</style></head><body><div>
<h1>Nema internetske veze</h1>
<p>Za raspored i treninge treba veza. Provjeri mrežu pa pokušaj ponovno.</p>
<button onclick="location.reload()">Pokušaj ponovno</button></div></body></html>`;

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(STATIC).then((c) => c.addAll(STATIC_ASSETS)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== STATIC).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;

  // navigations: network-only, offline notice as the last resort
  if (e.request.mode === "navigate") {
    e.respondWith(fetch(e.request).catch(() =>
      new Response(OFFLINE_HTML, { headers: { "Content-Type": "text/html; charset=utf-8" } })));
    return;
  }
  // immutable statics: cache-first (personal /media stays network-only on purpose);
  // only a good answer is kept: a 404 or a 5xx would be served from the cache for good
  if (url.pathname.startsWith("/static/")) {
    e.respondWith(caches.match(e.request).then((hit) => hit || fetch(e.request).then((resp) => {
      if (resp.ok) {
        const copy = resp.clone();
        caches.open(STATIC).then((c) => c.put(e.request, copy));
      }
      return resp;
    })));
  }
});

self.addEventListener("push", (e) => {
  let d = {};
  try { d = (e.data && e.data.json()) || {}; } catch (err) { /* not ours: the app's name alone */ }
  e.waitUntil(Promise.all([self.registration.showNotification(d.title || "QMT", {
    body: d.body || "",
    icon: "/static/icons/icon-192.png?v=2",
    tag: d.tag || "qmt",                   // a newer one about the same thing takes its place
    lang: "hr",
    data: { url: d.url || "/" },
  }), badge(d.badge)]));
});

// A chat message's number (10.12.2026, its `badge`: the receiver's unread
// messages with it in): the number on the installed app's icon, where the
// browser has the call (an iPhone's or an iPad's app on the Home Screen, an
// installed desktop app; 0 clears it). A notification of another kind
// carries none and leaves the icon as it is. Android has no such call for a
// web app: it counts the app's notifications waiting, one a message.
function badge(n) {
  const nav = self.navigator;
  if (typeof n !== "number" || !nav) return Promise.resolve();
  try {
    return Promise.resolve(n > 0 ? nav.setAppBadge && nav.setAppBadge(n) : nav.clearAppBadge && nav.clearAppBadge())
      .catch(() => {});
  } catch (err) {
    return Promise.resolve();
  }
}

// a tap: a window already on that page comes forward, else a new one opens;
// never one that is in the middle of something led away (a training being
// written), and never an address of another site
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  let to = new URL("/", location.origin);
  try { to = new URL((e.notification.data && e.notification.data.url) || "/", location.origin); } catch (err) { /* the front page */ }
  if (to.origin !== location.origin) to = new URL("/", location.origin);
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((windows) => {
    const there = windows.find((w) => { const u = new URL(w.url); return u.origin === to.origin && u.pathname === to.pathname; });
    return there ? there.focus() : self.clients.openWindow(to.href);
  }));
});
