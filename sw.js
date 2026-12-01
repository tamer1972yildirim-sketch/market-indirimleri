const CACHE_VERSION = "v1";
const STATIC_CACHE = `market-indirimleri-static-${CACHE_VERSION}`;
const DATA_CACHE = `market-indirimleri-data-${CACHE_VERSION}`;

const CORE_ASSETS = [
  "./",
  "./index.html",
  "./manifest.json",
  "./icon.png"
];

// Kurulum: Temel uygulama dosyalarını önbelleğe al ve hemen etkinleştir
self.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const staticCache = await caches.open(STATIC_CACHE);
      await staticCache.addAll(CORE_ASSETS);

      // Mümkünse ilk kurulumda products.json dosyasını da önbelleğe al
      try {
        const dataCache = await caches.open(DATA_CACHE);
        const resp = await fetch("./products.json", { cache: "no-store" });
        if (resp && resp.ok) {
          await dataCache.put("./products.json", resp.clone());
        }
      } catch {
        // İlk kurulumda ağ hatası olursa kurulumu engelleme
      }

      await self.skipWaiting();
    })()
  );
});

// Etkinleştirme: Eski önbellekleri temizle ve açık sekmelerin kontrolünü hemen al
self.addEventListener("activate", (event) => {
  const validCaches = new Set([STATIC_CACHE, DATA_CACHE]);
  event.waitUntil(
    (async () => {
      const keys = await caches.keys();
      await Promise.all(
        keys
          .filter((key) => !validCaches.has(key))
          .map((key) => caches.delete(key))
      );
      await self.clients.claim();
    })()
  );
});

// products.json için Network-First (Önce Ağ, Yoksa Önbellek) stratejisi
async function handleProductsRequest(request) {
  const dataCache = await caches.open(DATA_CACHE);

  try {
    const networkResponse = await fetch(request);
    if (networkResponse && networkResponse.ok) {
      // ?t=... sorgu parametreleriyle önbelleğin şişmesini önlemek için sabit anahtarla sakla
      await dataCache.put("./products.json", networkResponse.clone());
      return networkResponse;
    }
    throw new Error(`HTTP ${networkResponse ? networkResponse.status : "error"}`);
  } catch {
    // ?t=... sorgu parametresi olsa bile önbellekteki products.json ile eşleştir
    const cached =
      (await caches.match(request, { ignoreSearch: true })) ||
      (await dataCache.match("./products.json"));

    if (cached) {
      const headers = new Headers(cached.headers);
      headers.set("X-Offline-Cache", "true");
      const body = await cached.blob();
      return new Response(body, {
        status: cached.status,
        statusText: cached.statusText,
        headers
      });
    }

    return new Response(
      JSON.stringify({
        updated_at: "Çevrimdışı",
        count: 0,
        products: []
      }),
      {
        status: 503,
        headers: {
          "Content-Type": "application/json; charset=utf-8",
          "X-Offline-Cache": "miss"
        }
      }
    );
  }
}

// Statik dosyalar için Stale-While-Revalidate stratejisi
async function handleStaticRequest(request) {
  const staticCache = await caches.open(STATIC_CACHE);
  const cached = await caches.match(request, { ignoreSearch: true });

  const networkPromise = fetch(request)
    .then((response) => {
      if (response && response.ok && response.type === "basic") {
        staticCache.put(request, response.clone());
      }
      return response;
    })
    .catch(() => null);

  if (cached) {
    return cached;
  }

  const networkResponse = await networkPromise;
  if (networkResponse) {
    return networkResponse;
  }

  // Çevrimdışı sayfa gezintisinde ana HTML kabuğuna dön
  if (request.mode === "navigate") {
    const fallback = await staticCache.match("./index.html");
    if (fallback) return fallback;
  }

  return new Response("Çevrimdışı", { status: 503, statusText: "Offline" });
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  if (url.pathname.endsWith("/products.json") || url.pathname === "/products.json") {
    event.respondWith(handleProductsRequest(request));
    return;
  }

  event.respondWith(handleStaticRequest(request));
});
