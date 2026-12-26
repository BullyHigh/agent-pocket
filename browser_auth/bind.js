const el = (id) => document.getElementById(id)
function message(text, error = false) {
  el('message').className = error ? 'error' : ''
  el('message').textContent = text
}
function showID(device) {
  el('reference').textContent = '浏览器编号　' + device.id.slice(0, 16)
  el('reference').hidden = false
}
async function check(device) {
  showID(device)
  const result = await PocketKey.signed(
    device,
    new URL('/_device/status', location.origin),
  )
  if (result.status === 403) return false
  if (!result.ok) throw new Error('签名验证失败，请刷新重试。')
  return (await result.json()).id === device.id.slice(0, 16)
}
async function openPocket(jump) {
  el('pair').hidden = true
  await navigator.serviceWorker.register('/pocket-worker.js', {
    scope: '/',
    updateViaCache: 'none',
  })
  await navigator.serviceWorker.ready
  if (!navigator.serviceWorker.controller)
    await new Promise((resolve) => {
      navigator.serviceWorker.addEventListener('controllerchange', resolve, {
        once: true,
      })
      setTimeout(resolve, 1500)
    })
  message('这个浏览器已获得读写权限。')
  el('home').hidden = false
  if (jump) location.replace('/' + location.hash)
}
async function start() {
  if (!crypto.subtle || !window.indexedDB || !navigator.serviceWorker)
    throw new Error('请用 Chrome 普通窗口打开本站，并允许存储网站数据。')
  const device = await PocketKey.store()
  if (device && (await check(device))) {
    await openPocket(location.pathname === '/')
    return
  }
  if (device)
    message('浏览器尚未获得授权或已停用。已停用的设备可由管理员恢复。')
  else message('首次授权后，用这个浏览器打开即可。密钥保存在当前浏览器。')
  el('pair').hidden = false
}
el('pair').onsubmit = async (event) => {
  event.preventDefault()
  const code = el('pin').value.replace(/\s/g, '')
  if (!/^\d{16}$/.test(code)) {
    message('请填写 16 位绑定码。', true)
    return
  }
  el('add').disabled = true
  try {
    message('正在验证本机密钥…')
    const key = await PocketKey.create()
    showID(key)
    const body = new TextEncoder().encode(
      JSON.stringify({ publicKey: key.publicKey, code }),
    )
    const response = await PocketKey.signed(
      key,
      new URL('/_device/enroll', location.origin),
      'POST',
      new Headers({ 'Content-Type': 'application/json' }),
      body,
    )
    if (!response.ok)
      throw new Error((await response.json()).detail || '绑定失败。')
    el('pin').value = ''
    if (!(await check(key))) throw new Error('请刷新页面检查授权。')
    await openPocket(true)
  } catch (e) {
    message(e.message || '绑定失败，请刷新后重试。', true)
  } finally {
    el('add').disabled = false
  }
}
start().catch((e) =>
  message(e.message || '无法访问浏览器存储，请用 Chrome 普通窗口重试。', true),
)
