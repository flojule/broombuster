// Caches the app shell; API calls always go to the network.
// The server fills in the three double-underscore names below (api/web.py, service_worker_response).
const CACHE = 'broombuster-__VERSION__';
const API_PATHS = __API_PATHS__;
const SHELL = __SHELL__;
const PAGE_WAIT_MS = 2500;

// A sweep reminder (api/push.py): {title, body, tag, item}; a later one of the same sweep replaces it.
self.addEventListener('push', event => {
  let m = {};
  try { m = event.data.json(); } catch (_) {}
  event.waitUntil(self.registration.showNotification(m.title || 'BroomBuster',
    { body: m.body || '', tag: m.tag, icon: '/icon-192.png', data: m.item }));
});
// Tapped: the car's or home's page (js/app.js), in the app's open window if there is one.
self.addEventListener('notificationclick', event => {
  event.notification.close();
  const item = event.notification.data;
  event.waitUntil(clients.matchAll({ type: 'window' }).then(([win]) => {
    if (!win) return clients.openWindow(item ? `/#item=${item}` : '/');
    if (item) win.postMessage({ item });
    return win.focus();
  }));
});

self.addEventListener('install', event => {
  event.waitUntil(
    // A file unchanged since the last release (same ?v=) is copied, not downloaded.
    caches.open(CACHE).then(cache => Promise.all(SHELL.map(async url => {
      const hit = url.includes('?v=') ? await caches.match(url) : null;
      return hit?.headers.get('Cache-Control')?.includes('immutable') ? cache.put(url, hit) : cache.add(url);
    }))).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', event => {
  const url = new URL(event.request.url);
  // Other origins, API calls and street tiles (range requests Safari mishandles) skip the worker.
  if (url.origin !== location.origin || url.pathname.startsWith('/tiles/')
      || API_PATHS.some(p => url.pathname.startsWith(p))) return;
  const nav = event.request.mode === 'navigate', get = event.request.method === 'GET';
  const cached = () => caches.match(event.request, { ignoreSearch: true })
    .then(hit => hit || (nav ? caches.match('/') : undefined));
  // A content-hashed file (?v=) never changes: cache first.
  if (get && url.searchParams.has('v')) {
    event.respondWith(caches.match(event.request).then(hit => hit || fetch(event.request).then(res => {
      if (res.status === 200) {
        const copy = res.clone();
        event.waitUntil(caches.open(CACHE).then(cache => cache.put(event.request, copy)));
      }
      return res;
    }, cached)));
    return;
  }
  // Else network first; the cache offline, on a 5xx or 429, or for a page slower than PAGE_WAIT_MS.
  const net = fetch(event.request)
    .then(res => (get && (res.status >= 500 || res.status === 429) ? cached().then(hit => hit || res) : res))
    .catch(cached);
  if (!nav) { event.respondWith(net); return; }
  const slow = new Promise(resolve => setTimeout(resolve, PAGE_WAIT_MS)).then(cached).then(hit => hit || net);
  event.respondWith(Promise.race([net, slow]));
});
