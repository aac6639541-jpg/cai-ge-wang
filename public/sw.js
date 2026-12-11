/* 猜歌王 Service Worker：只快取首頁與靜態檔案，讓「加到主畫面」後
   開啟更快、圖示與 manifest 離線也能讀到。
   遊戲本身一定要連網：出題要向 iTunes 抓歌、送分與排行榜都要連伺服器，
   離線時無法玩，會顯示提示頁面（見 offline 頁面）。
   P0 收尾（2026-12-11）：快取版本改為 cgw-v2-p0；導覽請求（HTML）改走
   network-first——舊版是 stale-while-revalidate（先顯示快取、背景更新），
   玩家更新後第一次打開仍會拿到舊版 HTML，舊版 HTML 會打已停用的
   POST /api/scores、GET /api/questions（回 410）而無法遊玩；改成導覽一律
   先問網路，網路失敗才退回快取／離線頁面。圖示、manifest 等靜態檔維持
   stale-while-revalidate。 */
const CACHE = "cgw-v2-p0";
const STATIC_FILES = [
  "/",
  "/index.html",
  "/manifest.json",
  "/icon-192.png",
  "/icon-512.png",
  "/apple-touch-icon.png"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(STATIC_FILES)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  // 只處理同源 GET；API 一律走網路、不快取（分數與排行榜一定要最新）
  if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/")) return;

  const isNav = event.request.mode === "navigate" ||
    (event.request.headers.get("accept") || "").includes("text/html");
  if (isNav) {
    // 導覽（HTML）：network-first。部署新版後第一次打開就拿到新 HTML，
    // 不會被舊快取困住；沒網路才退回快取，連快取都沒有就顯示離線提示。
    event.respondWith(
      fetch(event.request)
        .then((resp) => {
          if (resp && resp.ok) {
            const copy = resp.clone();
            caches.open(CACHE).then((cache) => cache.put(event.request, copy));
          }
          return resp;
        })
        .catch(() => caches.match(event.request, { ignoreSearch: true })
          .then((cached) => cached || offlineResponse(event.request)))
    );
    return;
  }

  event.respondWith(
    caches.match(event.request, { ignoreSearch: true }).then((cached) => {
      const network = fetch(event.request)
        .then((resp) => {
          if (resp && resp.ok) {
            const copy = resp.clone();
            caches.open(CACHE).then((cache) => cache.put(event.request, copy));
          }
          return resp;
        })
        .catch(() => cached);
      // 有快取先顯示快取、背景更新；沒快取就等網路；網路也失敗且是導覽請求就顯示離線提示
      return cached || network.then((resp) => resp || offlineResponse(event.request));
    }).catch(() => offlineResponse(event.request))
  );
});

function offlineResponse(request) {
  if (request.mode === "navigate" || request.headers.get("accept")?.includes("text/html")) {
    return new Response(
      "<!DOCTYPE html><html lang=\"zh-Hant\"><head><meta charset=\"UTF-8\">" +
      "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\">" +
      "<title>猜歌王・離線了</title></head><body style=\"font-family:sans-serif;text-align:center;padding:60px 20px;background:#f3efff;color:#1f1633\">" +
      "<h1>🎵 猜歌王</h1><p>目前沒有網路，猜歌王需要連網才能玩。</p>" +
      "<p>出題要連 iTunes 抓歌，送分與排行榜也要連伺服器。</p>" +
      "<p>請連上網路後再重新整理一次。</p>" +
      "<p><button onclick=\"location.reload()\" style=\"background:#7c3aed;color:#fff;border:none;border-radius:999px;padding:12px 28px;font-size:16px\">重新整理</button></p>" +
      "</body></html>",
      { headers: { "Content-Type": "text/html; charset=utf-8" } }
    );
  }
  return new Response("offline", { status: 503 });
}
