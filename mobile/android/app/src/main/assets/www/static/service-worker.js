// static/service-worker.js
const CACHE_NAME = 'sases-cache-v213';
const STATIC_ASSETS = [
  '/static/index.html',
  '/static/offline.html',
  '/static/app.html?v=20261230-direction-fix',
  '/static/app_shell.html',
  '/static/transfer.html?v=20261221c',
  '/static/dist/app.min.js?v=20261230-direction-fix',
  '/static/modules/mobile_control_agent.js?v=20261226-remoteui8',
  '/static/file_reference.js?v=20261225-fileref1',
  '/static/favicon.svg',
  '/static/modules/main.js',
  '/static/modules/api.js',
  '/static/modules/auth.js',
  '/static/modules/messages.js',
  '/static/modules/chat.js',
  '/static/modules/chat_actions.js',
  '/static/modules/contacts.js',
  '/static/modules/discover.js',
  '/static/modules/me.js',
  '/static/modules/utils.js'
];

// 瀹夎锛氶缂撳瓨闈欐€佽祫婧?
self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => {
      return cache.addAll(STATIC_ASSETS);
    })
  );
  self.skipWaiting();
});

// 婵€娲伙細娓呯悊鏃х紦瀛?
self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => {
      return Promise.all(
        keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key))
      );
    })
  );
  self.clients.claim();
});

// 璇锋眰鎷︽埅锛氬彧澶勭悊 http/https 璇锋眰锛岄潤鎬佽祫婧愮紦瀛樹紭鍏堬紝API 缃戠粶浼樺厛
self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);

  // 蹇界暐闈?http/https 鍗忚锛堝 chrome-extension://锛?
  if (url.protocol !== 'http:' && url.protocol !== 'https:') {
    return;
  }

  // 璺宠繃璺ㄥ煙璇锋眰锛坲npkg / cdn 绛夛級锛屼氦缁欐祻瑙堝櫒鐩存帴澶勭悊
  if (url.origin !== location.origin) {
    return;
  }

  // 鍙紦瀛橀潤鎬佽祫婧愶紱鑺傜偣鍥俱€佷换鍔°€佸満鏅€乫eature flags 绛夊姩鎬佹帴鍙ｅ叏閮ㄧ洿杩炵綉缁?
  if (!url.pathname.startsWith('/static/')) {
    return;
  }

  // 涓嶇紦瀛?API 璇锋眰
  if (
    url.pathname.startsWith('/token') ||
    url.pathname.startsWith('/agent') ||
    url.pathname.startsWith('/messages') ||
    url.pathname.startsWith('/group') ||
    url.pathname.startsWith('/upload') ||
    url.pathname.startsWith('/push') ||
    url.pathname.startsWith('/models') ||
    url.pathname.startsWith('/credits') ||
    url.pathname.startsWith('/knowledge') ||
    url.pathname.startsWith('/stats') ||
    url.pathname.startsWith('/auth') ||
    url.pathname.startsWith('/api') ||
    url.pathname.startsWith('/seeds') ||
    url.pathname.startsWith('/devices') ||
    url.pathname.startsWith('/transfer') ||
    url.pathname.startsWith('/agi') ||
    url.pathname.startsWith('/user') ||
    url.pathname.startsWith('/friends') ||
    url.pathname.startsWith('/health') ||
    url.pathname.endsWith('/link.html')
  ) {
    return;
  }

  const networkFirst = event.request.method === 'GET' && (
    event.request.destination === 'document' ||
    url.pathname.endsWith('.html') ||
    url.pathname.endsWith('.js')
  );
  event.respondWith(
    (networkFirst
      ? fetch(event.request).then((response) => {
          if (response.status === 200) {
            const clone = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(event.request, clone));
          }
          return response;
        }).catch(() => caches.match(event.request).then(function(r){return r || (event.request.destination === 'document' ? caches.match('/static/offline.html') : undefined);}))
      : caches.match(event.request).then((cached) => {
          if (cached) return cached;
          return fetch(event.request).then((response) => {
            if (response.status === 200 && event.request.method === 'GET') {
              const clone = response.clone();
              caches.open(CACHE_NAME).then((cache) => cache.put(event.request, clone));
            }
            return response;
          });
        })
    )
  );
});
self.addEventListener('push', function (event) {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (e) { data = { body: event.data ? event.data.text() : '' }; }
  event.waitUntil(self.registration.showNotification(data.title || 'SASES', {
    body: data.body || '', icon: '/static/icon-192.png', data: { url: data.url || '/static/app.html' }
  }));
});
self.addEventListener('notificationclick', function (event) {
  event.notification.close();
  const url = (event.notification.data && event.notification.data.url) || '/static/app.html';
  event.waitUntil(clients.matchAll({type: 'window', includeUncontrolled: true}).then(function (list) {
    for (const c of list) { if ('focus' in c) { c.navigate(url); return c.focus(); } }
    if (clients.openWindow) return clients.openWindow(url);
  }));
});

























