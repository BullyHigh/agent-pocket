// Vite supplies the exact paths and integrity hashes. Never cache runtime data.
const prefix = 'codex-shell-'
const version = prefix + files['/']

self.addEventListener('install', (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(version)
      await cache.addAll(
        Object.entries(files).map(
          ([path, integrity]) =>
            new Request(path, { integrity, redirect: 'error' }),
        ),
      )
      await self.skipWaiting()
    })(),
  )
})

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => key.startsWith(prefix) && key !== version)
            .map((key) => caches.delete(key)),
        ),
      ),
  )
})

self.addEventListener('fetch', (event) => {
  const request = event.request
  const url = new URL(request.url)
  if (
    request.method !== 'GET' ||
    url.origin !== self.location.origin ||
    url.search ||
    !files[url.pathname]
  )
    return
  // An explicit reload should pick up a new deployment immediately.
  if (
    url.pathname === '/' &&
    (request.mode !== 'navigate' ||
      request.cache === 'reload' ||
      request.cache === 'no-cache')
  )
    return
  event.respondWith(
    caches
      .match(url.pathname, { cacheName: version })
      .catch(() => undefined)
      .then((cached) => cached || fetch(request)),
  )
})
