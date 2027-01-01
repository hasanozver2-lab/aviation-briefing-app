/* The Aviation Briefing — Offline-First PWA Service Worker (In-Flight & Poor-Signal Ready) */
const SHELL_CACHE = "aerobrief-shell-v1-marketing";
const DATA_CACHE = "aerobrief-data-v1";
const SHELL_ASSETS = [
  "./",
  "./manifest.json",
  "./icon.svg",
  "./favicon-32.png",
  "./apple-touch-icon.png",
  "./icon-192.png",
  "./icon-512.png",
  "./aviation/reader.css?v=4",
  "./aviation/share.png",
  "./aviation/wing.jpg",
  "./aviation/engine.jpg",
  "./aviation/sky.jpg",
  "./aviation/gate.jpg",
  "./aviation/runway.jpg",
  "./aviation/sunset.jpg"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then(async (cache) => {
      // Pages mirrors put application icons under static/. A missing icon must not discard the reader.
      const assets = SHELL_ASSETS.map(path => self.location.pathname !== "/sw.js" && !path.startsWith("./aviation/") && /[.](png|svg)$/.test(path)
        ? path.replace("./", "./static/") : path);
      await Promise.all(assets.map(path => cache.add(path).catch(() => {})));
    })
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys
          .filter((key) => key !== SHELL_CACHE && key !== DATA_CACHE)
          .map((key) => caches.delete(key))
      )
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (/^\/(?:admin(?:\.html)?\/?$|marketing\/)/.test(url.pathname)) return;

  // 1. Briefing JSON API / static data payloads -> Network-first, cache fallback for in-flight offline mode
  if (url.pathname.includes("/api/briefing") || url.pathname.includes("/data/")) {
    const cacheKey = url.searchParams.get("search")
      ? req.url
      : `${url.origin}${url.pathname}${url.searchParams.get("date") ? "?date=" + url.searchParams.get("date") : ""}`;
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res && res.ok) {
            const copy = res.clone();
            caches.open(DATA_CACHE).then((cache) => cache.put(cacheKey, copy)).catch(() => {});
          }
          return res;
        })
        .catch(async () => {
          const hit = await (await caches.open(DATA_CACHE)).match(cacheKey);
          if (!hit) return Response.error();
          const headers = new Headers(hit.headers);
          headers.set("X-Briefing-Cache", "offline");
          return new Response(hit.body, { headers, status: hit.status });
        })
    );
    return;
  }

  // 2. HTML navigation -> Network-first so deployments land immediately, fallback to cached shell offline
  if (req.mode === "navigate" || (req.headers.get("accept") || "").includes("text/html")) {
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res && res.ok) {
            const copy = res.clone();
            caches.open(SHELL_CACHE).then((cache) => cache.put(req, copy)).catch(() => {});
          }
          return res;
        })
        .catch(() =>
          caches.open(SHELL_CACHE).then((cache) => cache.match(req).then((hit) => hit || cache.match("./")))
        )
    );
    return;
  }

  // 3. Static icons & manifest -> Stale-while-revalidate
  event.respondWith(
    caches.open(SHELL_CACHE).then((cache) =>
      cache.match(req).then((cached) => {
        const networkFetch = fetch(req)
          .then((res) => {
            if (res && res.ok) cache.put(req, res.clone()).catch(() => {});
            return res;
          })
          .catch(() => cached);
        return cached || networkFetch;
      })
    )
  );
});
