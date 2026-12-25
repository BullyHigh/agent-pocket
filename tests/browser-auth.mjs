// Run with "uv run --locked node tests/browser-auth.mjs" after npm run build.
// The origin, certificate, signing keys, home and workspace are disposable.
import assert from 'node:assert/strict'
import { execFileSync, spawn } from 'node:child_process'
import { X509Certificate, createHash } from 'node:crypto'
import { once } from 'node:events'
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { createServer } from 'node:net'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { setTimeout as sleep } from 'node:timers/promises'
import { chromium } from 'playwright'

const root = mkdtempSync(join(tmpdir(), 'pocket-test-'))
let child, browser
try {
  const reservation = createServer()
  reservation.listen(0, '127.0.0.1')
  await once(reservation, 'listening')
  const { port } = reservation.address()
  await new Promise((resolve) => reservation.close(resolve))
  const origin = 'https://pocket.test:' + port
  const workspace = join(root, 'sample')
  mkdirSync(workspace)
  const auth = join(root, 'state')
  const env = {
    PATH: process.env.PATH,
    HOME: root,
    CODEX_HOME: join(root, 'isolated'),
    WEB_ORIGIN: origin,
  }
  const admin = (...args) =>
    execFileSync('python', ['-m', 'browser_auth', auth, ...args], {
      env,
      encoding: 'utf8',
    }).trim()
  const cert = join(root, 'test.crt'),
    key = join(root, 'test.key')
  execFileSync(
    'openssl',
    [
      'req',
      '-x509',
      '-newkey',
      'ec',
      '-pkeyopt',
      'ec_paramgen_curve:prime256v1',
      '-nodes',
      '-days',
      '1',
      '-subj',
      '/CN=pocket.test',
      '-addext',
      'subjectAltName=DNS:pocket.test',
      '-keyout',
      key,
      '-out',
      cert,
    ],
    { stdio: 'ignore' },
  )
  const code = admin('invite')
  child = spawn(
    'python',
    [
      '-B',
      'server.py',
      '--port',
      String(port),
      '--browser-auth',
      auth,
      '--tls-cert',
      cert,
      '--tls-key',
      key,
      '--write',
      workspace,
    ],
    { env, stdio: 'ignore' },
  )
  const spki = new X509Certificate(readFileSync(cert)).publicKey.export({
    format: 'der',
    type: 'spki',
  })
  const pin = createHash('sha256').update(spki).digest('base64')
  browser = await chromium.launch({
    executablePath: process.env.CHROME,
    args: [
      '--no-proxy-server',
      '--host-resolver-rules=MAP pocket.test 127.0.0.1',
      '--ignore-certificate-errors-spki-list=' + pin,
    ],
  })
  const context = await browser.newContext({
    isMobile: true,
    hasTouch: true,
    viewport: { width: 390, height: 844 },
  })
  let page = await context.newPage()
  for (let i = 0; ; i++) {
    try {
      await page.goto(origin + '/bind')
      break
    } catch (e) {
      if (i > 60 || child.exitCode !== null) throw e
      await sleep(100)
    }
  }
  const loaded = async (action) => {
    const [r] = await Promise.all([
      page.waitForResponse(
        (r) => r.url() === origin + '/api/config' && r.ok(),
        { timeout: 8000 },
      ),
      action(),
    ])
    assert.equal((await r.json()).writable, true)
    assert.equal(r.headers()['set-cookie'], undefined)
  }
  await page.locator('#pin').fill(code)
  await loaded(() => page.locator('#add').click())
  assert.equal((await context.cookies()).length, 0)
  const ref = await page.evaluate(async () => {
    const device = await PocketKey.store()
    if (device.privateKey.extractable) throw Error('Unexpected extractable key')
    return device.id.slice(0, 16)
  })
  await page.close()
  page = await context.newPage()
  await loaded(() => page.goto(origin + '/'))
  const status = await page.evaluate(async () => {
    const query = new URLSearchParams({ project: 'sample', name: 'notes.txt' })
    const result = await fetch('/api/uploads?' + query, {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: new Blob(['sample']),
    })
    return result.status
  })
  assert.equal(status, 200)
  await page.goto(origin + '/account')
  await page.locator('#home').waitFor()
  // Delay the second refill. The requests with stock should finish anyway.
  const counters = await page.evaluate(async () => {
    const key = await PocketKey.store()
    const url = new URL('/_device/status', location.origin)
    const original = window.fetch
    let count = 0,
      release
    let timer
    const gate = new Promise((resolve, reject) => {
      release = resolve
      timer = setTimeout(
        () => reject(Error('Refill blocked a signed request')),
        8000,
      )
    })
    PocketKey.reset()
    const seen = new Set()
    window.fetch = async (input, opts) => {
      if (input === '/_device/nonce') {
        if (++count === 2) await gate
      } else seen.add(opts.headers.get('x-ap-proof').split('.')[1])
      return original(input, opts)
    }
    const request = async () => {
      const result = await PocketKey.signed(key, url)
      if (!result.ok) throw Error('Concurrent verification failed')
      await result.json()
    }
    try {
      await Promise.race([
        Promise.all(Array.from({ length: 12 }, request)),
        gate,
      ])
      const afterFirst = count
      release()
      await Promise.all(Array.from({ length: 28 }, request))
      return [afterFirst, count, seen.size]
    } finally {
      clearTimeout(timer)
      release()
      window.fetch = original
    }
  })
  assert.deepEqual(counters, [2, 3, 40])
  const configStatus = () =>
    page.evaluate(async () => (await fetch('/api/config')).status)
  admin('disable', ref)
  assert.equal(await configStatus(), 403)
  admin('enable', ref)
  assert.equal(await configStatus(), 200)
  const fresh = await browser.newPage()
  await fresh.goto(origin + '/')
  assert.equal(
    await fresh.evaluate(async () => (await fetch('/api/config')).status),
    401,
  )
  console.log(
    'Browser enrollment, reopen, upload, concurrent refill, disable/enable and profile isolation OK',
  )
} finally {
  await browser?.close()
  if (child && child.exitCode === null) {
    const done = once(child, 'exit')
    child.kill()
    await done
  }
  rmSync(root, { recursive: true, force: true })
}
