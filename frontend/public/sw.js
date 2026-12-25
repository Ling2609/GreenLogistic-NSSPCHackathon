// Keeps the app itself on the phone so it opens without signal. Data never goes through here: /api is left alone,
// and the driver page keeps its own copy of the runs.
const CACHE = 'gl-app'
// Servers answer with Vary headers, and these files are the same whatever the request looked like
const PATIENCE_MS = 3000
const SAME = { ignoreVary: true }

async function saveApp(response) {
  const cache = await caches.open(CACHE)
  const html = await response.clone().text()
  const old = await cache.match('/', SAME)
  if (old && (await old.text()) === html) return
  // A new release: get its files first, then drop the old ones, so a lost connection never leaves half an app
  const files = [...html.matchAll(/(?:src|href)="(\/[^"]+)"/g)].map(m => m[1])
  await cache.addAll(files)
  await cache.put('/', response.clone())
  for (const request of await cache.keys()) {
    const path = new URL(request.url).pathname
    if (path !== '/' && !files.includes(path)) await cache.delete(request)
  }
}

self.addEventListener('install', event => {
  event.waitUntil(fetch('/', { cache: 'no-cache' }).then(saveApp).then(() => self.skipWaiting()))
})
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()))

self.addEventListener('fetch', event => {
  const url = new URL(event.request.url)
  if (event.request.method !== 'GET' || url.origin !== location.origin || url.pathname.startsWith('/api/')) return
  if (event.request.mode === 'navigate') {
    const fresh = fetch(event.request).then(response => {
      if (response.ok && (response.headers.get('Content-Type') || '').includes('text/html')) event.waitUntil(saveApp(response.clone()).catch(() => {}))
      return response
    })
    event.waitUntil(fresh.catch(() => {})) // a late answer still brings the new release
    // With a weak signal or a server that is waking up, open the saved app instead of a blank page
    const saved = async () => (await caches.match('/', SAME)) || fresh
    event.respondWith(Promise.race([fresh.catch(saved), new Promise(done => setTimeout(done, PATIENCE_MS)).then(saved)]).catch(() => Response.error()))
    return
  }
  event.respondWith(caches.match(event.request, SAME).then(hit => hit || fetch(event.request).then(response => {
    // Fonts and other files the page asks for later
    if (response.ok && url.pathname.startsWith('/assets/')) {
      const copy = response.clone()
      event.waitUntil(caches.open(CACHE).then(c => c.put(event.request, copy)))
    }
    return response
  })))
})
