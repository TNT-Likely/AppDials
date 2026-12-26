/* AppDials Service Worker——手写，零依赖，策略只有三条：
 *
 *   /api/**        绝不缓存。这是运营数据看板，陈旧数据比没有数据更有害
 *                  （这个仓库为数据口径修过的 bug 足以说明）。
 *   /assets/**     cache-first。vite 产物带内容哈希，天然不可变，
 *                  不需要预缓存清单——用到哪个缓存哪个。
 *   页面导航        network-first。保证部署新版后刷新即得；
 *                  离线时退回缓存的 index.html（壳还能开，数据请求各自报错）。
 *
 * 升级：改 VERSION 触发旧缓存清理；skipWaiting 让新 SW 立即接管。
 */

const VERSION = "appdials-v1";
const RUNTIME = `${VERSION}-runtime`;

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(RUNTIME)
      .then((cache) => cache.add("/").catch(() => null))   // 预热壳，失败不阻塞安装
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((k) => (k.startsWith("appdials-") || k.startsWith("beemetrics-")) && k !== RUNTIME)
            .map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/")) return;   // 数据永远走网络

  // 不可变静态资源：cache-first
  if (url.pathname.startsWith("/assets/") || url.pathname.startsWith("/icons/")) {
    event.respondWith(
      caches.match(event.request).then((hit) => hit
        || fetch(event.request).then((resp) => {
          if (resp.ok) {
            const copy = resp.clone();
            caches.open(RUNTIME).then((cache) => cache.put(event.request, copy));
          }
          return resp;
        }))
    );
    return;
  }

  // 页面导航：network-first，离线退回缓存壳
  if (event.request.mode === "navigate") {
    event.respondWith(
      fetch(event.request).then((resp) => {
        if (resp.ok) {
          const copy = resp.clone();
          caches.open(RUNTIME).then((cache) => cache.put("/", copy));
        }
        return resp;
      }).catch(() => caches.match("/"))
    );
  }
});
