// Shared by the enrollment page, request worker and preview socket.
const PocketKey = (() => {
  const encoder = new TextEncoder()
  const b64 = (bytes) => btoa(String.fromCharCode(...new Uint8Array(bytes)))
  const hash = async (bytes) =>
    Array.from(
      new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
      (n) => n.toString(16).padStart(2, '0'),
    ).join('')
  const plain = {
    credentials: 'omit',
    cache: 'no-store',
    redirect: 'error',
    mode: 'same-origin',
  }
  let connection
  async function store(value) {
    if (!connection)
      connection = new Promise((resolve, reject) => {
        const req = indexedDB.open('AgentPocketDevice', 1)
        req.onupgradeneeded = () => req.result.createObjectStore('signer')
        req.onerror = () => reject(req.error)
        req.onsuccess = () => resolve(req.result)
      })
    const db = await connection
    return new Promise((resolve, reject) => {
      const tx = db.transaction('signer', value ? 'readwrite' : 'readonly')
      const table = tx.objectStore('signer')
      const req = value ? table.add(value, 'browser') : table.get('browser')
      tx.oncomplete = () => resolve(req.result)
      tx.onabort = () => reject(tx.error)
    })
  }
  async function create() {
    const current = await store()
    if (current) return current
    const pair = await crypto.subtle.generateKey(
      { name: 'ECDSA', namedCurve: 'P-256' },
      false,
      ['sign', 'verify'],
    )
    if (pair.privateKey.extractable) throw new Error('浏览器未按要求保护私钥。')
    const pub = await crypto.subtle.exportKey('spki', pair.publicKey)
    await store({
      privateKey: pair.privateKey,
      publicKey: b64(pub),
      id: await hash(pub),
    })
    return store()
  }
  // A worker shares one pool across its tabs. Pages also use this helper
  // directly for enrollment and WebSocket handshakes. Never persist nonces.
  const newPool = () => ({ queue: [], flight: null })
  let pool = newPool()
  function reset() {
    pool = newPool()
  }
  function refill(bucket) {
    if (bucket.flight) return bucket.flight
    // Start the clock before dispatch, keeping 15s in reserve for network delay.
    const expires = Date.now() + 75000
    bucket.flight = fetch('/_device/nonce', {
      ...plain,
      method: 'POST',
      headers: { 'X-Agent-Pocket': 'batch' },
      signal: AbortSignal.timeout(10000),
    })
      .then(async (response) => {
        if (!response.ok) throw new Error('无法取得验证请求，请稍后重试。')
        const { nonces } = await response.json()
        if (!nonces?.length || Date.now() >= expires)
          throw new Error('随机数已失效，请重试。')
        for (const value of nonces) bucket.queue.push({ value, expires })
      })
      .finally(() => {
        bucket.flight = null
      })
    return bucket.flight
  }
  async function takeNonce(bucket, signal) {
    for (;;) {
      signal?.throwIfAborted()
      while (bucket.queue.length && bucket.queue[0].expires <= Date.now())
        bucket.queue.shift()
      // Reserve synchronously, including when many callers wake up together.
      if (bucket.queue.length) {
        const { value } = bucket.queue.shift()
        if (bucket.queue.length <= 4) refill(bucket).catch(() => {})
        return value
      }
      // An aborted caller must not cancel a shared refill.
      await refill(bucket)
    }
  }
  async function proof(
    device,
    method,
    url,
    headers,
    body,
    signal,
    bucket = pool,
  ) {
    const [nonce, checksum] = await Promise.all([
      takeNonce(bucket, signal),
      hash(body),
    ])
    const fields = ['content-type', 'x-page-version', 'x-page-append'].map(
      (key) => headers.get(key) || '',
    )
    const msg = [
      'AP1',
      self.location.origin,
      method,
      url.pathname + url.search,
      ...fields,
      checksum,
      device.id,
      nonce,
    ]
    const sig = await crypto.subtle.sign(
      { name: 'ECDSA', hash: 'SHA-256' },
      device.privateKey,
      encoder.encode(JSON.stringify(msg)),
    )
    return [device.id, nonce, checksum, b64(sig)].join('.')
  }
  async function signed(
    device,
    url,
    method = 'GET',
    src = new Headers(),
    body = new ArrayBuffer(0),
    signal,
  ) {
    if (
      url.origin !== self.location.origin ||
      !['GET', 'POST'].includes(method)
    )
      throw new Error('请求地址错误。')
    const headers = new Headers()
    for (const k of ['content-type', 'x-page-version', 'x-page-append'])
      if (src.has(k)) headers.set(k, src.get(k))
    for (let attempt = 0; attempt < 2; attempt++) {
      const bucket = pool
      headers.set(
        'x-ap-proof',
        await proof(device, method, url, headers, body, signal, bucket),
      )
      const response = await fetch(url, {
        ...plain,
        method,
        headers,
        signal,
        body: method === 'POST' ? body : undefined,
      })
      // Only retry an explicit pre-dispatch rejection, never a timeout,
      // transport failure, or an application error (especially on writes).
      if (
        response.status !== 401 ||
        response.headers.get('x-ap-nonce') !== 'stale' ||
        attempt
      )
        return response
      if (pool === bucket) reset()
    }
  }
  // Live previews are read-only. Prove possession on each new socket before
  // the application looks up the thread. Keep signatures out of URLs.
  function authenticate(socket, url) {
    if (
      url.protocol !== 'wss:' ||
      url.host !== location.host ||
      !url.pathname.startsWith('/api/live/')
    )
      throw new Error('仅允许本站实时连接。')
    // Clear pre-restart nonces before the app's normal reconnect.
    socket.addEventListener(
      'close',
      (e) => {
        if (e.code === 4001) reset()
      },
      { once: true },
    )
    socket.addEventListener(
      'open',
      async () => {
        try {
          const key = await store()
          const sig = await proof(
            key,
            'WS',
            url,
            new Headers(),
            new ArrayBuffer(0),
          )
          if (socket.readyState === WebSocket.OPEN) socket.send(sig)
        } catch {
          socket.close()
        }
      },
      { once: true },
    )
  }
  return {
    store,
    create,
    proof,
    signed,
    reset,
    authenticate,
    refilling: () => pool.flight,
  }
})()
