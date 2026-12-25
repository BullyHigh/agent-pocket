importScripts('/_device/key.js')
self.addEventListener('install', (event) => event.waitUntil(self.skipWaiting()))
self.addEventListener('activate', (event) =>
  event.waitUntil(self.clients.claim()),
)
// No caches. Do not sign external URLs, the enrollment endpoints, or API
// navigations from outside Pocket. Direct navigation is only needed for the shell.
self.addEventListener('fetch', (event) => {
  const r = event.request,
    url = new URL(r.url)
  if (url.origin !== location.origin || !['POST', 'GET'].includes(r.method))
    return
  const home = url.pathname === '/' && r.method === 'GET'
  if (
    !home &&
    !(
      url.pathname.startsWith('/api/') ||
      url.pathname.startsWith('/assets/') ||
      url.pathname === '/icon-192.png'
    )
  )
    return
  if (!home && (!event.clientId || r.mode === 'navigate')) return
  const work = (async () => {
    const key = await PocketKey.store()
    if (!key) return fetch(r)
    const body =
      r.method === 'POST' ? await r.arrayBuffer() : new ArrayBuffer(0)
    const response = await PocketKey.signed(
      key,
      url,
      r.method,
      r.headers,
      body,
      r.signal,
    )
    if (home && [401, 403].includes(response.status))
      return fetch('/bind', { credentials: 'omit', cache: 'no-store' })
    return response
  })()
  event.respondWith(work)
  // Keep background replenishment alive without delaying the HTTP response.
  event.waitUntil(work.then(() => PocketKey.refilling()).catch(() => {}))
})
