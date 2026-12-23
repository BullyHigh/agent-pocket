import { chromium } from 'playwright'
import { createServer } from 'node:http'
import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'

const types = {
  html: 'text/html',
  css: 'text/css',
  js: 'application/javascript',
  txt: 'text/plain; charset=utf-8',
  svg: 'image/svg+xml',
  png: 'image/png',
  webmanifest: 'application/manifest+json',
}
const server = createServer((req, res) => {
  // Chromium downloads may bypass page-level interception.
  if (
    req.url.startsWith('/api/threads/') &&
    req.url.includes('/media?') &&
    req.url.includes('download=true')
  ) {
    res.setHeader('Content-Type', 'application/octet-stream')
    res.end('测试')
    return
  }
  const demo = req.url.startsWith('/demo/')
  const file = req.url.slice(demo ? 6 : 1) || 'index.html'
  if (/^(assets\/)?[\w.-]+$/.test(file)) {
    try {
      const body = readFileSync((demo ? 'dist-demo/' : 'dist/') + file)
      res.setHeader('Content-Type', types[file.split('.').at(-1)])
      res.end(body)
      return
    } catch {}
  }
  res.writeHead(404)
  res.end()
})
await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
const browser = await chromium.launch({ executablePath: process.env.CHROME })
try {
  const page = await browser.newPage({
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
    permissions: ['clipboard-write', 'clipboard-read'],
  })
  page.setDefaultTimeout(6000)
  const errors = [],
    requests = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('request', (r) => requests.push(r))
  page.on('websocket', (s) => errors.push(s.url()))
  await page.goto(
    process.env.DEMO_URL ||
      'http://127.0.0.1:' + server.address().port + '/demo/',
  )
  assert.equal(await page.title(), 'Agent Pocket')
  const switcher = page.getByRole('button', { name: '切换会话', exact: true })
  const models = page.getByRole('button', {
    name: '模型与推理强度',
    exact: true,
  })
  const input = page.getByLabel('消息', { exact: true })
  const snapshot = async (name) => {
    if (process.env.SHOTS)
      await page.screenshot({ path: process.env.SHOTS + '/' + name + '.png' })
  }
  await page.locator('.markdown table').waitFor()
  assert.equal(await page.getByRole('dialog').count(), 0)
  assert.equal(await page.locator('.chat-bar [aria-label="刷新"]').count(), 0)
  await page
    .locator('article')
    .getByText(/查到重复的原因了/)
    .waitFor()
  assert.equal(
    await page
      .locator('article')
      .getByText(/^(进展|结果)$/)
      .count(),
    0,
  )
  const replyCopies = page.locator('article').getByLabel('复制回复', { exact: true })
  assert.equal(await replyCopies.count(), 4)
  assert.equal(await page.locator('article').filter({ hasText: '查到重复的原因了' })
    .getByLabel('复制回复').count(), 0)
  await replyCopies.last().tap()
  await page.getByLabel('已复制回复').waitFor()
  const replyText = await page.evaluate(() => navigator.clipboard.readText())
  assert.ok(replyText.startsWith('**8 项测试全部通过**'))
  assert.ok(replyText.endsWith('```bash\nnpm test -- city-search\n```'))
  assert.ok(!replyText.includes('再跑一下搜索'))
  await snapshot('home')
  const send = page.getByLabel('发送', { exact: true })
  assert.ok(await send.isDisabled())
  const box = await page.locator('.composer').boundingBox()
  const nav = await page.locator('.chat-bar').boundingBox()
  assert.ok(nav.y >= box.y + box.height)
  const arrow = await send.boundingBox()
  const cliBox = await page.locator('.cli-tools').boundingBox()
  for (const [x, y] of [
    [arrow.x + arrow.width / 2, arrow.y + arrow.height / 2],
    [box.x + box.width / 2, box.y],
    [box.x, box.y + box.height / 2],
    [box.x + box.width - 1, box.y + box.height / 2],
    [box.x + box.width / 2, box.y + box.height - 1],
    [cliBox.x + cliBox.width - 8, cliBox.y + cliBox.height / 2],
  ]) {
    await input.blur()
    await page.touchscreen.tap(x, y)
    assert.ok(
      await input.evaluate((el) => el === document.activeElement),
      `tap ${x}, ${y}`,
    )
  }
  await page.keyboard.type('test')
  assert.equal(await input.inputValue(), 'test')
  // Focus alone and small browser chrome changes shouldn't hide navigation.
  await page.setViewportSize({ width: 390, height: 780 })
  await switcher.waitFor()
  await page.setViewportSize({ width: 390, height: 450 })
  await switcher.waitFor({ state: 'hidden' })
  await snapshot('keyboard')
  // A small scroll is still inside the usual auto-follow threshold.
  const chat = page.locator('.feed')
  const settle = () => page.evaluate(() => new Promise((resolve) =>
    requestAnimationFrame(() => requestAnimationFrame(resolve)),
  ))
  await settle()
  const reading = await chat.evaluate((el) => {
    el.scrollTop -= 32
    return el.scrollTop
  })
  await settle()
  assert.ok(reading > 0)
  const movement = await chat.evaluateHandle((el) => {
    const positions = []
    const record = () => positions.push(el.scrollTop)
    el.addEventListener('scroll', record)
    return () => {
      el.removeEventListener('scroll', record)
      return positions
    }
  })
  for (const text of ['输', '入', '\n', '换行']) {
    await page.keyboard.insertText(text)
    await settle()
  }
  // Keyboards can change the viewport while composing or deleting a word.
  const ime = await page.context().newCDPSession(page)
  for (const text of ['p', 'pin', 'pinyin', 'pin']) {
    await ime.send('Input.imeSetComposition', {
      text, selectionStart: text.length, selectionEnd: text.length,
    })
    await settle()
  }
  await ime.send('Input.insertText', { text: '拼' })
  await ime.detach()
  await page.setViewportSize({ width: 390, height: 449 })
  await settle()
  await page.keyboard.press('Backspace')
  await page.setViewportSize({ width: 390, height: 450 })
  await settle()
  await input.fill('长消息\n'.repeat(8))
  await input.evaluate((el) => el.setSelectionRange(15, 15))
  await page.keyboard.type('ab')
  await page.keyboard.press('Backspace')
  await page.keyboard.press('Delete')
  await input.fill('test')
  await settle()
  const positions = await movement.evaluate((stop) => stop())
  await movement.dispose()
  positions.push(await chat.evaluate((el) => el.scrollTop))
  assert.ok(positions.every((y) => Math.abs(y - reading) <= 1),
    'editing moved the conversation from ' + reading + ' to ' + positions.join(', '))
  await chat.evaluate((el) => { el.scrollTop = el.scrollHeight })
  await settle()
  const pinnedPosition = await chat.evaluate((el) => el.scrollTop)
  await page.keyboard.type('x')
  await page.setViewportSize({ width: 390, height: 449 })
  await settle()
  assert.equal(await chat.evaluate((el) => el.scrollTop), pinnedPosition)
  await page.keyboard.press('Backspace')
  await page.setViewportSize({ width: 390, height: 450 })
  await settle()
  assert.equal(await chat.evaluate((el) => el.scrollTop), pinnedPosition)
  await page.keyboard.insertText('\n第二行')
  await settle()
  assert.ok(await chat.evaluate((el) => el.scrollHeight - el.clientHeight - el.scrollTop <= 1))
  await input.fill('test')
  // Android Back closes the keyboard while the textarea can remain focused.
  await page.setViewportSize({ width: 390, height: 844 })
  await switcher.waitFor()
  assert.ok(await input.evaluate((el) => el === document.activeElement))
  assert.equal(await input.inputValue(), 'test')
  await input.fill('')
  await models.tap()
  await page.getByLabel('搜索模型').waitFor()
  assert.ok(await input.evaluate((el) => el !== document.activeElement))
  await page.goBack()
  await page.getByRole('dialog').waitFor({ state: 'hidden' })
  await page.getByLabel('设置', { exact: true }).click()
  await page.getByText('剩余 76%').waitFor()
  await page.getByText('已用 40%').waitFor()
  assert.equal(await page.locator('.usage').getByText(/已用/).count(), 0)
  assert.deepEqual(
    await page.locator('progress').evaluateAll((bars) => bars.map((b) => b.value)),
    [76, 59],
  )
  const resetCard = page.getByRole('button', { name: '重置卡 1 张' })
  const pill = await resetCard.boundingBox()
  const time = await page.getByText(/\d+:\d+ 重置$/).last().boundingBox()
  const meter = await page.locator('progress').last().boundingBox()
  assert.ok(Math.abs(pill.y + pill.height / 2 - time.y - time.height / 2) < 1)
  assert.ok(Math.abs(pill.x + pill.width - meter.x - meter.width) < 1)
  assert.equal(await resetCard.locator('svg').count(), 0)
  await resetCard.click()
  await page.getByText(/到期/).waitFor()
  await snapshot('credits')
  await resetCard.click()
  await page.getByText(/到期/).waitFor({ state: 'hidden' })
  await page.getByRole('button', { name: '大', exact: true }).click()
  assert.equal(
    await page.locator('.feed').evaluate((e) => getComputedStyle(e).fontSize),
    '16px',
  )
  await page.getByRole('button', { name: '标准', exact: true }).click()
  await page.getByLabel('默认折叠工具调用').uncheck()
  await page.locator('.children').waitFor({ state: 'attached' })
  await page.getByLabel('默认折叠工具调用').check()
  await snapshot('settings')
  assert.equal(await page.getByText(/开源许可|Codex CLI 图标/).count(), 0)
  await page.getByLabel('关闭设置').click()
  await page.getByRole('dialog').waitFor({ state: 'hidden' })
  const group = page.locator('.tool-group').filter({ hasText: 'npm' })
  assert.equal(await group.locator('button').count(), 1)
  assert.match(await group.innerText(), /执行命令\s*npm\s*· 等 2 条/)
  assert.doesNotMatch(await group.innerText(), /已完成|异常|共/)
  await group.locator('button').click()
  await group.getByText('RecentCities.vue', { exact: true }).waitFor()
  await group.getByText('npm', { exact: true }).click()
  await group.getByText('npm test -- city-search').waitFor()
  await group.getByText(/8 tests passed/).waitFor()
  await snapshot('command')
  await group.getByText(/工具调用/).click()
  assert.equal(await group.locator('pre').count(), 0)
  const height = () =>
    page.locator('.composer').evaluate((el) => el.offsetHeight)
  await input.fill('短消息')
  const flat = await height()
  await input.fill('测试自动折行'.repeat(12))
  assert.ok((await height()) > flat)
  await input.fill('多行草稿\n'.repeat(15))
  const expanded = await height()
  assert.ok(expanded > flat && expanded <= 844 * 0.16)
  assert.ok(await input.evaluate((el) => el.scrollHeight > el.clientHeight))
  await snapshot('expanded')
  await input.fill('原会话草稿')
  assert.equal(await height(), flat)
  await switcher.click()
  await page.locator('.row[aria-current="true"]').waitFor()
  await snapshot('list')
  // The compact list and the long demo chat must fit narrow Android screens.
  await page.setViewportSize({ width: 320, height: 640 })
  await page.locator('.row').first().click()
  await page.locator('.markdown table').waitFor()
  assert.ok(
    await page
      .locator('.feed')
      .evaluate((el) => el.scrollWidth <= el.clientWidth),
  )
  // The icon shares the final line even on narrow screens and fenced code.
  assert.ok(await page.locator('.reply-copy').evaluateAll((buttons) =>
    buttons.length > 0 && buttons.every((button) => {
      const icon = button.querySelector('svg').getBoundingClientRect()
      const last = button.previousElementSibling.lastElementChild.getBoundingClientRect()
      const center = icon.y + icon.height / 2
      return center >= last.top && center <= last.bottom &&
        last.right <= icon.left && icon.right <= innerWidth
    }),
  ))
  await page.getByLabel('设置', { exact: true }).click()
  assert.equal(await page.getByText('搜索本次会话记录').count(), 0)
  await page.getByLabel('关闭设置').click()
  await switcher.click()
  const records = page.getByRole('dialog')
  assert.equal(await records.getByRole('searchbox').count(), 1)
  await records.getByRole('button', { name: '本次对话' }).click()
  await records.getByRole('button', { name: '全部', exact: true }).click()
  await records.getByText(/8 项测试全部通过/).waitFor()
  assert.equal(await records.getByText(/^(进展|结果)$/).count(), 0)
  assert.ok(await records.evaluate((el) => el.scrollWidth <= el.clientWidth))
  await records.getByLabel('关闭切换会话').click()
  await records.waitFor({ state: 'hidden' })
  await switcher.click()
  await page.waitForSelector('.row')
  await page.setViewportSize({ width: 390, height: 844 })
  const search = records.getByRole('searchbox')
  await search.fill('城市')
  const titles = records.locator('.row')
  await titles.filter({ hasText: '优化城市搜索体验' }).waitFor()
  await records.getByText('查看更多').click()
  assert.ok(await records.locator('.jump').count() > 3)
  const lastMessage = await records.locator('.jump').last().boundingBox()
  assert.ok(lastMessage.y + lastMessage.height <= (await titles.first().boundingBox()).y)
  await records.getByRole('button', { name: '本次对话' }).click()
  await search.fill('搜索')
  await titles.filter({ hasText: '搜索结果按修改时间排序' }).waitFor()
  assert.equal(await records.locator('.jump mark').count(), 3)
  await records.getByLabel('项目筛选').selectOption('notebook')
  await titles.filter({ hasText: '搜索结果按修改时间排序' }).waitFor()
  assert.equal(await records.locator('.jump').count(), 0)
  await records.getByLabel('项目筛选').selectOption('')
  await search.fill('Markdown')
  await page.waitForFunction(
    () => document.querySelectorAll('.row').length === 1,
  )
  await page.locator('.row').click()
  await page.locator('[data-copy]').click()
  assert.match(
    await page.evaluate(() => navigator.clipboard.readText()),
    /npm run dev/,
  )
  await switcher.click()
  await page.getByText('新建', { exact: true }).click()
  const directory = page.getByRole('button', { name: '工作目录', exact: true })
  const directories = page.getByRole('dialog', { name: '选择工作目录' })
  await directory.waitFor()
  assert.equal(await page.getByLabel('会话标题').count(), 0)
  assert.ok(await input.evaluate((el) => el === document.activeElement))
  const projectBox = await directory.boundingBox()
  const newBox = await page.locator('.composer').boundingBox()
  assert.ok(projectBox.y + projectBox.height <= newBox.y)
  const brandBox = await page.getByRole('heading', { name: 'Agent Pocket' }).boundingBox()
  const middle = (brandBox.y + newBox.y + newBox.height) / 2
  assert.ok(Math.abs(middle - page.viewportSize().height / 2) < 50)
  assert.ok(newBox.height > flat)
  await snapshot('new-chat')
  await page.keyboard.type('draft')
  await directory.tap()
  const browserSheet = page.getByRole('dialog', { name: '打开目录' })
  const openFolder = directories.getByRole('button', { name: '打开目录' })
  await openFolder.tap()
  await browserSheet.getByText('~/projects', { exact: true }).waitFor()
  await browserSheet.getByRole('button', { name: '新建文件夹' }).tap()
  const projectName = page.getByLabel('文件夹名称')
  await page.setViewportSize({ width: 390, height: 420 })
  await switcher.waitFor({ state: 'hidden' })
  await projectName.fill('notebook')
  const create = page.getByRole('button', { name: '创建并选中' })
  await create.click()
  await page.getByRole('alert').filter({ hasText: /已存在/ }).waitFor()
  await projectName.fill('口袋笔记')
  await snapshot('new-project')
  await create.click()
  await page.getByRole('dialog').waitFor({ state: 'hidden' })
  assert.equal(await directory.innerText(), '口袋笔记')
  const compact = await page.locator('.composer').boundingBox()
  assert.ok(compact.y > 0 && compact.y + compact.height <= 420)
  await snapshot('new-chat-keyboard')
  await page.setViewportSize({ width: 390, height: 844 })
  await switcher.waitFor()
  assert.equal(await input.inputValue(), 'draft')
  await directory.tap()
  await openFolder.tap()
  await browserSheet.getByRole('button', { name: '示例' }).tap()
  await browserSheet.getByRole('button', { name: '上一级' }).tap()
  await browserSheet.getByText('~/projects', { exact: true }).waitFor()
  await snapshot('browse-folders')
  await browserSheet.getByRole('button', { name: '示例' }).tap()
  await browserSheet.getByRole('button', { name: '笔记本' }).tap()
  await browserSheet.getByRole('button', { name: '选中此目录' }).tap()
  await browserSheet.waitFor({ state: 'hidden' })
  assert.equal(await directory.innerText(), '笔记本')
  assert.equal(await input.inputValue(), 'draft')
  await directory.tap()
  assert.equal(await directories.locator('[aria-current="true"]').innerText(), '笔记本')
  await directories.getByRole('button', { name: 'photo-tools' }).tap()
  await directories.waitFor({ state: 'hidden' })
  await directory.tap()
  assert.equal(
    await directories.locator('[aria-current="true"]').innerText(),
    'photo-tools',
  )
  await snapshot('directories')
  await page.goBack()
  await directories.waitFor({ state: 'hidden' })
  assert.equal(await directory.innerText(), 'photo-tools')
  assert.equal(await input.inputValue(), 'draft')
  await input.fill('保留草稿')
  await models.locator('span').click()
  await page.getByText('GPT-6.2-Sol', { exact: true }).waitFor()
  await snapshot('models')
  await page.getByLabel('搜索模型').fill('sol')
  await page.getByText('GPT-6.2-Sol', { exact: true }).click()
  await page.getByLabel('推理强度', { exact: true }).selectOption('low')
  await page.getByText('下次发送生效').click()
  await page.getByRole('dialog').waitFor({ state: 'hidden' })
  await page.getByLabel('本机权限 · 工作区写入').tap()
  await page.getByRole('button', { name: /只读/ }).tap()
  await page.getByLabel('关闭权限模式').tap()
  await page.getByLabel('本机权限 · 下次 · 只读').waitFor()
  await page.goBack()
  await page.locator('[data-copy]').waitFor()
  assert.doesNotMatch(await models.innerText(), /6.2-sol/i)
  await switcher.click()
  await page.getByLabel('项目筛选').selectOption('notebook')
  await page.getByText('继续新建').click()
  assert.equal(await directory.innerText(), 'photo-tools')
  await page.getByLabel('本机权限 · 下次 · 只读').waitFor()
  assert.match(await models.innerText(), /6.2-sol.*low/is)
  assert.equal(
    await page.getByLabel('消息', { exact: true }).inputValue(),
    '保留草稿',
  )
  const n = requests.length
  await page.getByLabel('消息', { exact: true }).fill('帮我核对一下这个方案')
  await page.getByLabel('发送', { exact: true }).click()
  await page.waitForSelector('.markdown')
  assert.equal(await directory.count(), 0)
  assert.match(await switcher.innerText(), /photo-tools.*帮我核对一下这个方案/s)
  assert.match(await models.innerText(), /6.2-sol.*low/is)
  await page.getByLabel('本机权限 · 只读', { exact: true }).waitFor()
  await input.fill('补充信息')
  await snapshot('running')
  await page.getByRole('button', { name: '插入', exact: true }).click()
  await page.locator('.user').filter({ hasText: '补充信息' }).waitFor()
  page.once('dialog', (d) => d.accept())
  await page.getByLabel('停止', { exact: true }).click()
  await page.getByText(/已停止/).waitFor()
  await page.getByLabel('消息', { exact: true }).fill('继续吧')
  await page.getByLabel('发送', { exact: true }).click()
  await input.fill('排队消息')
  await page.getByRole('button', { name: '排队', exact: true }).click()
  await page.getByText(/已排队 1 条/).waitFor()
  await page.locator('.user').filter({ hasText: '排队消息' }).waitFor()
  await page.locator('.chat-bar').getByText('已完成').waitFor()
  assert.ok(
    requests
      .slice(n)
      .every(
        (r) =>
          r.method() === 'GET' &&
          !r.postData() &&
          ['mark.svg', 'icon-192.png', 'app.webmanifest', 'icon-512.png'].some(
            (name) => r.url() === new URL('/demo/' + name, page.url()).href,
          ),
      ),
    requests
      .slice(n)
      .map((r) => r.url())
      .join(' '),
  )
  if (process.env.SHOTS)
    await page.screenshot({ path: process.env.SHOTS + '/chat.png' })
  assert.equal(await page.locator('.user').count(), 4)
  const history = page.getByRole('dialog')
  await switcher.click()
  await history.getByLabel('项目筛选').selectOption('')
  await history.getByRole('searchbox').fill('')
  await history.getByRole('button', { name: '本次对话' }).click()
  assert.equal(await history.locator('.jump').count(), 4)
  if (process.env.SHOTS) {
    await history.getByRole('button', { name: '全部', exact: true }).click()
    await page.screenshot({ path: process.env.SHOTS + '/records.png' })
    await history.getByText('发出的消息').click()
  }
  await history.getByRole('searchbox').fill('核对')
  await history.getByText('核对', { exact: true }).waitFor()
  await history.getByLabel('复制消息原文').click()
  assert.equal(
    await page.evaluate(() => navigator.clipboard.readText()),
    '帮我核对一下这个方案',
  )
  await history.getByText('复制会话 ID').click()
  assert.equal(
    await page.evaluate(() => navigator.clipboard.readText()),
    page.url().split('#/')[1],
  )
  await history.getByText('Codex 回复').click()
  await history.getByText(/没有匹配项/).waitFor()
  await history.getByRole('searchbox').fill('模拟回复')
  await history.locator('mark').first().waitFor()
  assert.equal(await history.locator('mark').count(), 2)
  await page.goBack()
  await history.waitFor({ state: 'hidden' })
  await page.getByText('继续吧').waitFor()
  assert.equal(
    await page.evaluate(() => document.body.scrollWidth <= innerWidth),
    true,
  )
  assert.deepEqual(errors, [])
  console.log(
    'Preview navigation, search, clipboard, new, stop, stream, zero outbound messages OK',
  )
  await page.goBack()
  await page.locator('[data-copy]').waitFor()
  await page.goForward()
  await page.getByText('继续吧').waitFor()
  await page.reload()
  await page.locator('.markdown table').waitFor()
  // A pending selection in the source thread takes precedence over its last turn.
  await models.click()
  await page.getByText('GPT-6.1-Terra', { exact: true }).click()
  await page.getByLabel('推理强度', { exact: true }).selectOption('medium')
  await page.getByText('下次发送生效').click()
  await page.locator('.permission').click()
  await page.getByRole('button', { name: /^请求审批/ }).click()
  await page.getByLabel('关闭权限模式').click()
  await switcher.click()
  await page.getByText('新建', { exact: true }).click()
  await page.getByLabel('本机权限 · 请求审批', { exact: true }).waitFor()
  assert.match(await models.innerText(), /6.1-terra.*medium/is)
  await page.close()
  const manage = await browser.newPage({
    viewport: { width: 360, height: 760 },
    isMobile: true,
    hasTouch: true,
  })
  manage.setDefaultTimeout(5000)
  manage.on('pageerror', (e) => errors.push(e.message))
  const inbox = [
    {
      id: 'first',
      version: 'a',
      text: '看一下这个文件的修改记录，给我一份简短总结。',
      files: ['说明.txt'],
    },
    { id: 'second', version: 'b', text: '接着检查一下测试结果', files: [] },
  ]
  const targetId = '33333333-3333-4333-a333-333333333333'
  const actions = []
  let unavailable = false
  let withCards = true
  let compactState
  let used = 6
  const resets = []
  let finishReset
  const pendingResponse = new Promise((resolve) => {
    finishReset = resolve
  })
  await manage.routeWebSocket('**/api/live/*', () => {})
  await manage.route('**/api/**', (r) => {
    const path = new URL(r.request().url()).pathname
    if (path === '/api/config')
      return r.fulfill({
        json: { projects: ['example-project'], writable: true, scope: 'test' },
      })
    if (path.endsWith('/context')) return r.fulfill({ json: { used: 94, limit: 100 } })
    if (path === '/api/compact') {
      assert.deepEqual(r.request().postDataJSON(), { id: targetId, turn: 't' })
      compactState = 'queued'
      return r.fulfill({ json: { status: compactState } })
    }
    if (path === '/api/usage/reset') {
      assert.equal(r.request().method(), 'POST')
      resets.push(r.request().postDataJSON())
      if (resets.length === 1) return r.abort()
      return pendingResponse.then(() => {
        withCards = false
        used = 0
        return r.fulfill({ json: { outcome: 'reset' } })
      })
    }
    if (path === '/api/usage') {
      assert.equal(new URL(r.request().url()).searchParams.get('credits'), 'true')
      return r.fulfill({
        json: {
          windows: [{ name: 'Codex', used, minutes: 10080 }],
          resetCredits: withCards ? { count: 2, expirations: [] } : undefined,
        },
      })
    }
    if (path === '/api/queue') {
      const p = r.request().postDataJSON()
      actions.push([p.action, p.item, p.version, p.turn])
      const at = inbox.findIndex((i) => i.id === p.item)
      if (p.action === 'edit')
        Object.assign(inbox[at], { text: p.text, version: 'c' })
      else if (p.action === 'up' || p.action === 'down') {
        const to = at + (p.action === 'up' ? -1 : 1)
        assert.equal(p.neighbor, inbox[to].id)
        inbox.splice(to, 0, ...inbox.splice(at, 1))
      } else inbox.splice(at, 1)
      return r.fulfill({ json: { ok: true } })
    }
    return r.fulfill({
      json: {
        thread: {
          id: targetId,
          title: '手机端测试，长标题不能把状态和设置按钮挤出屏幕',
          state: 'active',
          project: 'example-project',
          turn: 't',
          latest: 't',
          compact: compactState,
          tasks: [
            { id: 'a', name: 'DeepSeek', agent: true, info: 'Codex CLI · 只读' },
            { id: 'b', name: 'python', agent: false },
          ],
          queue: unavailable ? null : { count: inbox.length, items: inbox },
        },
        items: Array.from({ length: 30 }, (_, i) => ({
          id: 'turn/' + i,
          role: 'assistant',
          text: '用于验证底部悬浮控件的消息 ' + i,
        })),
      },
    })
  })
  await manage.goto(
    'http://127.0.0.1:' + server.address().port + '/#/' + targetId,
  )
  await manage.getByLabel('设置', { exact: true }).click()
  await manage.getByText('剩余 94%').waitFor()
  const queueCompact = manage.getByLabel('压缩上下文 /compact')
  await queueCompact.click()
  await manage.getByText('压缩已排队').waitFor()
  assert.ok(await queueCompact.isDisabled())
  await manage.getByRole('button', { name: '重置卡 2 张' }).click()
  await manage.getByText(/2 张卡暂未提供有效期/).waitFor()
  withCards = false
  used = 100
  await manage.getByLabel('刷新额度').click()
  await manage.getByText('剩余 0%').waitFor()
  assert.equal(await manage.getByRole('button', { name: /重置卡/ }).count(), 0)
  withCards = true
  await manage.getByLabel('刷新额度').click()
  await manage.getByRole('button', { name: '重置卡 2 张' }).click()
  const manual = manage.getByRole('button', { name: '手动重置' })
  assert.equal(resets.length, 0)
  const cancel = manage.waitForEvent('dialog')
  const cancelledClick = manual.click()
  const prompt = await cancel
  assert.equal(prompt.type(), 'confirm')
  assert.match(prompt.message(), /1 张重置卡/)
  await prompt.dismiss()
  await cancelledClick
  assert.equal(resets.length, 0)
  manage.once('dialog', (d) => d.accept())
  await manual.click()
  await manage.getByText(/重置结果未确认/).waitFor()
  assert.equal(resets.length, 1)
  assert.equal(await manual.count(), 0)
  await manage.getByLabel('刷新额度').click()
  await manage.getByRole('button', { name: '重置卡 2 张' }).click()
  manage.once('dialog', (d) => d.accept())
  await manual.click()
  const pendingReset = manage.getByRole('button', { name: '正在重置…' })
  await pendingReset.waitFor()
  assert.ok(await pendingReset.isDisabled())
  assert.ok(await manage.getByLabel('刷新额度').isDisabled())
  await pendingReset.evaluate((btn) => btn.click())
  finishReset()
  await manage.getByText('剩余 100%').waitFor()
  await manage.getByText(/已使用 1 张重置卡/).waitFor()
  assert.equal(resets.length, 2)
  assert.equal(resets[1].confirmed, true)
  assert.match(resets[1].request, /^[0-9a-f-]{36}$/)
  assert.equal(resets[1].request, resets[0].request)
  assert.equal(await manage.getByRole('button', { name: /重置卡/ }).count(), 0)
  await manage.getByLabel('关闭设置').click()
  await manage.getByRole('dialog').waitFor({ state: 'hidden' })
  const bar = manage.getByLabel('查看排队消息')
  await bar.getByText(/看一下这个文件/).waitFor()
  // Launch from the home-screen URL with no in-memory state or thread hash.
  unavailable = true
  await manage.goto(new URL('/', manage.url()).href)
  const retryQueue = manage.getByRole('button', { name: /队列暂时不可用/ })
  await retryQueue.waitFor()
  unavailable = false
  await retryQueue.click()
  await bar.getByText(/看一下这个文件/).waitFor()
  assert.equal(new URL(manage.url()).hash, '#/' + targetId)
  const originalText = inbox[0].text
  inbox[0].text = '另一端更新了队列'
  await manage.evaluate(() =>
    document.dispatchEvent(new Event('visibilitychange')),
  )
  await bar.getByText(inbox[0].text).waitFor()
  inbox[0].text = originalText
  await manage.reload()
  await bar.getByText(/看一下这个文件/).waitFor()
  const composer = manage.getByLabel('消息', { exact: true })
  const tray = manage.locator('.tasks')
  const helper = tray.getByRole('button', { name: /子Agent.*1/ })
  await helper.click()
  await tray.getByText(/Codex CLI · 只读/).waitFor()
  const card = await tray.boundingBox()
  assert.ok(card.y + card.height <= (await bar.boundingBox()).y)
  // A single task should fit without an extra scroll inside the card.
  assert.ok(await tray.locator('section').evaluate((el) => el.scrollHeight <= el.clientHeight))
  await tray.getByLabel('收起任务详情').click()
  assert.equal(await tray.locator('section').count(), 0)
  const unsent = '这一行输入文字应当能写到输入框的最右边，按钮在下面。'
  for (const width of [320, 390]) {
    await manage.setViewportSize({ width, height: 760 })
    await composer.fill('')
    const empty = await composer.boundingBox()
    await composer.fill(unsent)
    await manage.getByRole('button', { name: '插入', exact: true }).waitFor()
    const full = await composer.boundingBox()
    assert.equal(full.width, empty.width)
    assert.ok(width - full.x - full.width < 20)
    assert.ok(
      await manage
        .locator('.composer')
        .evaluate((el) => el.scrollWidth <= el.clientWidth),
    )
    const nav = manage.locator('.chat-bar')
    await manage.setViewportSize({ width, height: 380 })
    await nav.waitFor({ state: 'hidden' })
    await manage.waitForFunction(() => {
      const box = document.querySelector('.composer').getBoundingClientRect()
      const last = document.querySelector('.working').getBoundingClientRect()
      const queue = document.querySelector('.queued').getBoundingClientRect()
      const tray = document.querySelector('.tasks').getBoundingClientRect()
      return last.bottom <= tray.top && tray.bottom <= queue.top && Math.abs(innerHeight - box.bottom) <= 4
    })
    if (process.env.SHOTS)
      await manage.screenshot({
        path: process.env.SHOTS + '/typing-' + width + '.png',
      })
    await manage.setViewportSize({ width, height: 760 })
    await nav.waitFor()
    await manage.waitForFunction(() => {
      const last = document.querySelector('.working').getBoundingClientRect()
      const queue = document.querySelector('.queued').getBoundingClientRect()
      const tray = document.querySelector('.tasks').getBoundingClientRect()
      return last.bottom <= tray.top && tray.bottom <= queue.top
    })
    assert.ok(await nav.evaluate((el) => el.scrollWidth <= el.clientWidth))
    const title = await nav.locator('.switcher').boundingBox()
    const gear = await nav.getByLabel('设置').boundingBox()
    assert.ok(title.x > 5 && gear.x + gear.width < width - 5)
    for (const control of [bar, manage.locator('.composer')]) {
      assert.ok(
        await control.evaluate((el) => {
          const { left, top } = el.getBoundingClientRect()
          const target = document.elementFromPoint(left + 1, top + 1)
          return !!target?.closest('.feed')
        }),
      )
    }
  }
  if (process.env.SHOTS)
    await manage.screenshot({ path: process.env.SHOTS + '/composer.png' })
  await bar.click()
  const queueSheet = manage.getByRole('dialog')
  await queueSheet.getByText('说明.txt').waitFor()
  if (process.env.SHOTS)
    await manage.screenshot({ path: process.env.SHOTS + '/queue.png' })
  const entries = queueSheet.locator('.entry')
  const firstEntry = entries.first()
  const lastEntry = entries.last()
  assert.ok(await firstEntry.getByText('上移').isDisabled())
  assert.ok(await lastEntry.getByText('下移').isDisabled())
  await manage.setViewportSize({ width: 320, height: 700 })
  assert.ok(
    await firstEntry.locator('nav').evaluate((nav) => {
      const buttons = [...nav.querySelectorAll('button')]
      return nav.scrollWidth <= nav.clientWidth &&
        buttons.every((b) => b.scrollWidth <= b.clientWidth &&
          b.getBoundingClientRect().y === buttons[0].getBoundingClientRect().y)
    }),
  )
  if (process.env.SHOTS)
    await manage.screenshot({ path: process.env.SHOTS + '/queue-320.png' })
  await firstEntry.getByText('下移').click()
  await lastEntry.getByText('说明.txt').waitFor()
  await bar.getByText(/接着检查一下测试结果/).waitFor({ state: 'attached' })
  await lastEntry.getByText('上移').click()
  await firstEntry.getByText('说明.txt').waitFor()
  await firstEntry.getByText('修改', { exact: true }).click()
  await queueSheet.getByLabel('修改排队消息').fill('先看改动')
  await queueSheet.getByText('保存修改').click()
  await queueSheet.getByText(/先看改动/).waitFor()
  manage.once('dialog', (d) => d.accept())
  await lastEntry.getByText('删除', { exact: true }).click()
  await queueSheet
    .getByText('接着检查一下测试结果')
    .waitFor({ state: 'detached' })
  await queueSheet.getByText('改为插入').click()
  await queueSheet.waitFor({ state: 'hidden' })
  assert.equal(await composer.inputValue(), unsent)
  assert.equal(await bar.count(), 0)
  assert.deepEqual(actions, [
    ['down', 'first', 'a', 't'],
    ['up', 'first', 'a', 't'],
    ['edit', 'first', 'a', 't'],
    ['cancel', 'second', 'b', 't'],
    ['steer', 'first', 'c', 't'],
  ])
  const waiting = manage.locator('.inserting')
  await waiting.getByText('等待插入').waitFor()
  assert.match(await waiting.innerText(), /先看改动.*说明.txt/s)
  const steered = []
  const recorded = []
  let releaseInsert
  const delayedInsert = new Promise((resolve) => { releaseInsert = resolve })
  await manage.route('**/api/send', async (r) => {
    const body = r.request().postDataJSON()
    if (body.text === '失败时保留')
      return r.fulfill({ status: 409, json: { detail: '本轮无法插入' } })
    assert.equal(body.mode, 'steer')
    await delayedInsert
    steered.push({ clientId: body.request, text: body.text, files: [] })
    return r.fulfill({ json: { id: targetId, turn: 't', mode: 'steer' } })
  })
  await manage.route('**/api/threads/' + targetId + '**', (r) =>
    r.fulfill({ json: {
      thread: {
        id: targetId, title: '插入测试', project: 'example-project',
        turn: 't', state: 'active', inserts: steered,
      },
      items: recorded,
    } }),
  )
  const insert = manage.getByRole('button', { name: '插入', exact: true })
  const copies = manage.locator('.user').filter({ hasText: '这是补充消息' })
  await composer.fill('这是补充消息')
  await insert.click()
  await copies.waitFor()
  assert.equal(await composer.inputValue(), '')
  assert.ok((await copies.boundingBox()).y < (await composer.boundingBox()).y)
  if (process.env.SHOTS)
    await manage.screenshot({ path: process.env.SHOTS + '/inserting.png' })
  releaseInsert()
  await manage.waitForFunction(() => !document.querySelector('.composer textarea').readOnly)
  assert.equal(await copies.count(), 1)
  await composer.fill('这是补充消息')
  await insert.click()
  await copies.nth(1).waitFor()
  await manage.waitForFunction(() => !document.querySelector('.composer textarea').readOnly)
  await manage.reload()
  await copies.nth(1).waitFor()
  assert.equal(await waiting.count(), 2)
  const confirmInsert = async () => {
    const message = steered.pop()
    recorded.push({ ...message, id: 't/' + message.clientId, role: 'user' })
    await manage.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
    await manage.locator('.chat-row:not(.inserting) .user').nth(recorded.length - 1).waitFor()
    assert.equal(await copies.count(), 2)
    assert.equal(await waiting.count(), steered.length)
  }
  await confirmInsert()
  await confirmInsert()
  await composer.fill('失败时保留')
  await insert.click()
  await manage.getByText('本轮无法插入').waitFor()
  assert.equal(await waiting.count(), 0)
  assert.equal(await composer.inputValue(), '失败时保留')
  console.log('Pending insert, delayed ack, reload, duplicate text and rejection OK')
  await manage.close()
  console.log(
    'Full-width composer, queue preview, reorder, edit, delete, steer and independent draft OK',
  )
  const review = await browser.newPage({ viewport: { width: 320, height: 690 }, isMobile: true })
  review.setDefaultTimeout(5000)
  await review.clock.install()
  await review.routeWebSocket('**/api/live/*', () => {})
  const decisionLog = []
  const commandPrompt = {
    id: 'token1', title: '执行命令', command: 'npm run test -- --project example --browser chromium',
    cwd: '/workspace/example', reason: '需要启动浏览器来验证手机布局。',
    decisions: ['accept', 'cancel'],
  }
  const waitingThread = {
    id: targetId, title: '手机审批', project: 'example', turn: 'active', state: 'attention',
  }
  await review.route('**/api/**', (r) => {
    const path = new URL(r.request().url()).pathname
    if (path === '/api/config')
      return r.fulfill({ json: { projects: ['example'], scope: 'test', writable: true } })
    if (path.endsWith('/connect')) {
      waitingThread.approvals = [commandPrompt]
      return r.fulfill({ json: { ok: true } })
    }
    if (path.endsWith('/respond')) {
      decisionLog.push(r.request().postDataJSON())
      waitingThread.approvals = []
      waitingThread.state = 'active'
      return r.fulfill({ json: { ok: true } })
    }
    return r.fulfill({ json: { thread: waitingThread, items: [] } })
  })
  await review.goto('http://127.0.0.1:' + server.address().port + '/#/' + targetId)
  const badge = review.getByRole('button', { name: /待审批/ })
  await badge.click()
  const approval = review.getByRole('dialog', { name: '待处理请求' })
  await approval.getByText(commandPrompt.command).waitFor()
  assert.ok(await approval.evaluate((el) => el.scrollWidth <= el.clientWidth))
  if (process.env.SHOTS)
    await review.screenshot({ path: process.env.SHOTS + '/approval.png' })
  await review.getByLabel('关闭待处理请求').click()
  await approval.waitFor({ state: 'hidden' })
  await review.reload()
  await badge.click()
  await approval.getByText('允许一次').waitFor()
  // A second device handled this one. Do not replace the open decision with a new one.
  waitingThread.approvals = [{ ...commandPrompt, id: 'token2', command: 'git status' }]
  await review.clock.fastForward(3100)
  await approval.getByText(/已由其他客户端处理/).waitFor()
  assert.equal(await approval.getByText('允许一次').count(), 0)
  await approval.locator('.entry').click()
  await approval.getByText('git status').waitFor()
  await review.evaluate(() => window.dispatchEvent(new Event('offline')))
  const allow = approval.getByText('允许一次')
  assert.ok(await allow.isDisabled())
  await review.evaluate(() => window.dispatchEvent(new Event('online')))
  await review.waitForFunction(() => document.querySelector('.actions .accept:enabled'))
  await allow.evaluate((button) => { button.click(); button.click() })
  await approval.waitFor({ state: 'hidden' })
  await badge.waitFor({ state: 'hidden' })
  assert.deepEqual(decisionLog, [
    { id: targetId, turn: 'active', token: 'token2', decision: 'accept', answers: {} },
  ])
  await review.close()
  console.log('Approval reconnect, dismissal, stale decision and explicit response OK')
  const perms = await browser.newPage({ viewport: { width: 360, height: 780 } })
  perms.setDefaultTimeout(5000)
  let identity = 'one'
  let upgraded = false
  const access = { id: targetId, title: '权限测试', project: 'sample',
    state: 'completed', latest: 'old', sandbox: 'dangerFullAccess' }
  const permission = (name) => perms.getByLabel('本机权限 · ' + name, { exact: true })
  await perms.routeWebSocket('**/api/live/*', () => {})
  await perms.route('**/api/config', (r) => r.fulfill({
    json: {
      projects: ['sample'], scope: identity, writable: true,
      ...(upgraded ? { canSetPermissions: true } : {}),
      hasCliIcon: identity === 'two',
    },
  }))
  await perms.route('**/api/cli-icon', (r) =>
    r.fulfill({ path: 'dist/icon-192.png', contentType: 'image/png' }))
  await perms.route('**/api/usage**', (r) => r.fulfill({ json: { windows: [] } }))
  await perms.route('**/api/send', (r) => r.fulfill({
    json: { id: targetId, turn: 'next', sandbox: 'workspaceWrite' },
  }))
  let allowRead = Promise.resolve()
  await perms.route('**/api/threads/**', async (r) => {
    await allowRead
    await r.fulfill({ json: { thread: access, items: [], version: access.latest } })
  })
  await perms.goto('http://127.0.0.1:' + server.address().port + '/#/' + targetId)
  await permission('全机访问').waitFor()
  let finishRead
  allowRead = new Promise((resolve) => { finishRead = resolve })
  await perms.reload()
  await permission('上次 · 全机访问').waitFor()
  delete access.sandbox
  access.latest = 'external'
  finishRead()
  await perms.getByLabel('消息', { exact: true }).fill('验证权限')
  await perms.waitForFunction(() => !document.querySelector('.composer textarea').readOnly)
  await permission('上次 · 全机访问').waitFor()
  access.sandbox = 'readOnly'
  // A still-open tab has the old config when the server finishes upgrading.
  upgraded = true
  const recheck = perms.waitForRequest((r) => r.url().includes('checkPermission=true'))
  await permission('上次 · 全机访问').click()
  await recheck
  const permissionPanel = perms.getByRole('dialog', { name: '权限模式' })
  await permissionPanel.locator('.current').filter({ hasText: '只读' }).waitFor()
  const mode = (name) => permissionPanel.getByRole('button', { name: new RegExp('^' + name) })
  const custom = mode('自定义')
  assert.equal(await permissionPanel.getByRole('group').count(), 0)
  const fullAccessButton = mode('完全访问')
  perms.once('dialog', (dialog) => dialog.dismiss())
  await fullAccessButton.click()
  assert.equal(await fullAccessButton.getAttribute('aria-pressed'), 'false')
  await mode('请求审批').click()
  await perms.getByLabel('关闭权限模式').click()
  await permission('下次 · 请求审批').waitFor()
  allowRead = new Promise((resolve) => { finishRead = resolve })
  const permissionSend = perms.waitForRequest('**/api/send')
  await perms.getByLabel('发送', { exact: true }).click()
  const permissionPayload = (await permissionSend).postDataJSON()
  assert.equal(permissionPayload.sandbox, 'workspaceWrite')
  assert.equal(permissionPayload.approval, 'manual')
  await permission('工作区写入').waitFor()
  access.latest = 'next'
  access.sandbox = 'workspaceWrite'
  access.approval = 'manual'
  finishRead()
  await perms.waitForFunction(() => !document.querySelector('.composer textarea').readOnly)
  console.log('Cached permission, late context and send result OK')
  const terminal = perms.locator('.cli-tools svg.cli-mark')
  await terminal.waitFor()
  await perms.getByLabel('设置', { exact: true }).click()
  await perms.getByRole('button', { name: /权限模式/ }).click()
  assert.equal(await mode('请求审批').getAttribute('aria-pressed'), 'true')
  await mode('代我审批').click()
  await custom.click()
  const checked = async () => permissionPanel.locator('[role=group] [aria-pressed=true]').allTextContents()
  assert.deepEqual(await checked(), ['工作区写入', '自动审核'])
  await permissionPanel.getByRole('button', { name: '自动审核', exact: true }).click()
  assert.deepEqual(await checked(), ['工作区写入'])
  await permissionPanel.getByRole('button', { name: '撤销更改' }).click()
  await perms.getByLabel('关闭权限模式').click()
  await perms.getByRole('button', { name: /权限模式.*请求审批/ }).waitFor()
  await perms.getByLabel('关闭设置').click()
  await perms.getByRole('dialog').waitFor({ state: 'hidden' })
  for (const [name, sandbox, approval] of [
    ['代我审批', 'workspaceWrite', 'auto'],
    ['只读', 'readOnly', 'never'],
    ['完全访问', 'dangerFullAccess', 'never'],
  ]) {
    await permission('请求审批').click()
    if (name === '完全访问') perms.once('dialog', (dialog) => dialog.accept())
    await mode(name).click()
    await perms.getByLabel('关闭权限模式').click()
    await permission('下次 · ' + name).waitFor()
    await perms.getByLabel('消息', { exact: true }).fill(name)
    const sent = perms.waitForRequest('**/api/send')
    await perms.getByLabel('发送', { exact: true }).click()
    const payload = (await sent).postDataJSON()
    assert.equal(payload.sandbox, sandbox)
    assert.equal(payload.approval, approval)
  }
  await permission('请求审批').waitFor()
  identity = 'two'
  delete access.sandbox
  delete access.approval
  await perms.reload()
  await permission('发送时核实权限').waitFor()
  await perms.waitForFunction(() => document.querySelector('.cli-tools img.cli-mark')?.naturalWidth > 0)
  identity = 'one'
  await perms.reload()
  await permission('上次 · 工作区写入').waitFor()
  await terminal.waitFor()
  await perms.close()
  console.log('Shield menu, permission selection, undo and identity isolation OK')
  const idle = await browser.newPage({ viewport: { width: 360, height: 780 } })
  idle.setDefaultTimeout(5000)
  await idle.clock.install()
  const counts = { config: 0, read: 0, usage: 0, models: 0, list: 0 }
  const resting = { id: targetId, title: '空闲会话', project: 'sample', state: 'completed' }
  let refreshUsage
  const held = new Promise((resolve) => { refreshUsage = resolve })
  await idle.routeWebSocket('**/api/live/*', () => {})
  await idle.route('**/api/**', async (r) => {
    const path = new URL(r.request().url()).pathname
    if (path === '/api/config') {
      counts.config++
      return r.fulfill({ json: { projects: ['sample'], scope: 'idle', writable: true } })
    }
    if (path === '/api/models') {
      counts.models++
      return r.fulfill({ json: [{ id: 'model', name: 'Model', efforts: ['low'], defaultEffort: 'low' }] })
    }
    if (path === '/api/usage') {
      if (++counts.usage === 2) await held
      return r.fulfill({ json: { windows: [{ name: 'Codex', used: counts.usage }] } })
    }
    if (path === '/api/threads') {
      counts.list++
      return r.fulfill({ json: { threads: [resting] } })
    }
    counts.read++
    return r.fulfill({ json: { thread: resting, items: [{ id: 't/1', role: 'user', text: '空闲测试' }] } })
  })
  await idle.goto('http://127.0.0.1:' + server.address().port + '/#/' + targetId)
  await idle.getByText('空闲测试').waitFor()
  const toggle = async (hidden) => idle.evaluate((flag) => {
    Object.defineProperty(document, 'hidden', { value: flag, configurable: true })
    document.dispatchEvent(new Event('visibilitychange'))
  }, hidden)
  const openPanel = (name) => idle.getByLabel(name, { exact: true }).click()
  const hidePanel = async (name) => {
    await idle.getByLabel('关闭' + name).click()
    await idle.getByRole('dialog').waitFor({ state: 'hidden' })
  }
  await openPanel('切换会话')
  await idle.locator('.row').first().waitFor()
  await idle.clock.fastForward(18000)
  assert.deepEqual(counts, { config: 1, read: 1, usage: 0, models: 0, list: 1 })
  const secondList = idle.waitForResponse((r) => r.url().includes('/api/threads?'))
  const secondRead = idle.waitForResponse((r) => r.url().includes(targetId))
  await idle.clock.fastForward(15000)
  await Promise.all([secondList, secondRead])
  assert.equal(counts.read, 2)
  assert.equal(counts.list, 2)
  await hidePanel('切换会话')
  for (let i = 0; i < 2; i++) {
    await openPanel('设置')
    await idle.getByText('剩余 99%').waitFor()
    await hidePanel('设置')
    await openPanel('模型与推理强度')
    await idle.locator('.model-row').waitFor()
    await hidePanel('模型与推理强度')
  }
  await toggle(true)
  await idle.clock.fastForward(300000)
  assert.deepEqual(counts, { config: 1, read: 2, usage: 1, models: 1, list: 2 })
  const resumed = idle.waitForResponse((r) => r.url().includes(targetId))
  const projects = idle.waitForResponse((r) => r.url().endsWith('/api/config'))
  await toggle(false)
  await Promise.all([resumed, projects])
  assert.equal(counts.read, 3)
  assert.equal(counts.config, 2)
  await openPanel('设置')
  await idle.getByText('剩余 99%').waitFor()
  refreshUsage()
  await idle.getByText('剩余 98%').waitFor()
  await idle.getByLabel('刷新额度').click()
  await idle.getByText('剩余 97%').waitFor()
  await hidePanel('设置')
  await idle.clock.fastForward(30 * 60000)
  await openPanel('模型与推理强度')
  await idle.locator('.model-row').waitFor()
  assert.equal(counts.models, 2)
  await idle.close()
  console.log('Idle, list, background, foreground, project, model and usage cache OK')
  const real = await browser.newPage({
    viewport: { width: 360, height: 780 },
    isMobile: true,
  })
  real.setDefaultTimeout(7000)
  await real.clock.install()
  const thread = {
    id: '11111111-1111-4111-a111-111111111111',
    state: 'active',
    project: 'project',
    title: '断线恢复',
    turnStartedAt: await real.evaluate(() => Math.floor(Date.now() / 1000) - 3600),
    tasks: [
      { id: 'c', name: 'pytest', agent: false, preview: 'pytest tests/test_web.py -q' },
      { id: 'other', name: 'git status → git diff', agent: false, preview: 'git status --short → git diff --stat' },
      { id: 'agent/a', name: 'gpt-6', agent: true, effort: 'high', info: 'Codex 内置 · Atlas · 审查', preview: '审查最新提交的代码' },
      { id: 'cli', name: 'DeepSeek-Flash', agent: true, effort: 'low', info: 'Codex CLI', preview: '检查手机端运行卡片的布局和任务描述，确保超长文字不会把右上角的计时挤出屏幕' },
    ],
    turn: 'initial',
  }
  const items = [{ id: 'initial/q', role: 'user', text: '第一条' }]
  let offline = false
  let agentReads = 0
  let details = 0
  const pages = []
  let live,
    posts = 0,
    next = ''
  real.on('pageerror', (e) => errors.push(e.message))
  await real.routeWebSocket('**/api/live/*', (socket) => {
    live = socket
  })
  let finishHistory
  const historyGate = new Promise((resolve) => {
    finishHistory = resolve
  })
  await real.route('**/api/**', async (r) => {
    if (r.request().method() !== 'GET') posts++
    const url = new URL(r.request().url())
    if (offline) return r.abort('internetdisconnected')
    if (url.pathname === '/api/threads') return r.fulfill({ json: { threads: [thread] } })
    if (url.pathname.endsWith('/agent')) {
      const task = url.searchParams.get('task')
      if (task === 'batch/1/pair') {
        assert.equal(url.searchParams.get('turn'), 'turn')
        return r.fulfill({ json: {
          name: 'DeepSeek', input: '检查样式', output: '样式通过', status: 'completed',
        } })
      }
      const cli = task === 'cli'
      const done = !cli || ++agentReads > 1
      return r.fulfill({ json: {
        name: cli ? 'DeepSeek-Flash' : 'gpt-6',
        effort: cli ? 'low' : 'high',
        effortFromConfig: cli,
        info: cli ? 'Codex CLI' : 'Codex 内置 · Atlas',
        input: cli ? '检查手机端运行卡片的布局和任务描述。\n确保超长文字不会把右上角的计时挤出屏幕。' : '审查最新提交的代码',
        status: done ? 'completed' : 'inProgress',
        output: done ? '**检查通过**\n\n任务描述已保持在一行，超长内容显示省略号。' : '',
      } })
    }
    if (url.pathname.endsWith('/command')) {
      assert.equal(url.searchParams.get('item'), 'turn/c')
      details++
      return r.fulfill({
        json: {
          command: 'pytest -q\necho done',
          output:
            details === 1
              ? ''
              : '<script>bad()</script>\n' + 'z'.repeat(250) + '终点',
          exitCode: details === 1 ? undefined : 0,
        },
      })
    }
    const cursor = url.searchParams.get('cursor')
    if (cursor) pages.push(cursor)
    if (cursor === 'earlier') {
      await historyGate
      return r.fulfill({
        json: {
          thread,
          items: [{ id: 'earlier/q', role: 'user', text: '更早的代发原文' }],
        },
      })
    }
    if (cursor?.startsWith('gap')) {
      const n = Number(cursor.slice(3))
      const history = Array.from(
        { length: n === 0 || n === 2 ? 0 : 45 },
        (_, i) => ({
          id: 'past-' + n + '/' + i,
          role: 'user',
          text: '记录 ' + n + '-' + i,
        }),
      )
      return r.fulfill({
        json: {
          thread,
          items: history,
          next: n === 6 ? cursor : 'gap' + (n + 1),
        },
      })
    }
    return r.fulfill({
      json: r.request().url().endsWith('/config')
        ? { projects: ['project'], writable: true, scope: 'test' }
        : { thread, items, next },
    })
  })
  await real.goto(
    'http://127.0.0.1:' + server.address().port + '/#/' + thread.id,
  )
  await real.getByText('第一条').waitFor()
  const tasks = real.locator('.tasks')
  const commands = tasks.getByRole('button', { name: /Bash.*2/ })
  const agents = tasks.getByRole('button', { name: /子Agent.*2/ })
  await agents.waitFor()
  // Desktop turns may expose only the task list until a command finishes.
  const agentLines = real.locator('.feed .tool-line[aria-haspopup="dialog"]')
  const cliLine = agentLines.filter({ hasText: 'DeepSeek-Flash' })
  await cliLine.getByText('进行中').waitFor()
  await agentLines.filter({ hasText: 'gpt-6' }).getByText('进行中').waitFor()
  assert.equal(await agentLines.count(), 2)
  // A later reply must stay below the running agents, both live and after sync.
  const progress = { id: 'initial/progress', role: 'assistant', phase: 'commentary', text: '继续检查' }
  live.send(JSON.stringify(progress))
  await real.getByText(progress.text).waitFor()
  async function assertAgentsBeforeProgress() {
    const rows = await real.locator('.feed .chat-row').allInnerTexts()
    const question = rows.findIndex((row) => row.includes('第一条'))
    const reply = rows.findIndex((row) => row.includes(progress.text))
    assert.ok(question >= 0 && reply > question)
    for (const name of ['gpt-6', 'DeepSeek-Flash']) {
      const agent = rows.findIndex((row) => row.includes(name))
      assert.ok(question < agent && agent < reply, name + ' should stay between the question and reply')
    }
  }
  await assertAgentsBeforeProgress()
  thread.turn = 'turn'
  items.push(
    progress,
    { id: 'turn/q', role: 'user', text: '再看一下' },
    {
      id: 'turn/a',
      role: 'activity',
      text: '修改文件',
      detail: 'old.ts',
      status: 'failed',
    },
  )
  await real.clock.fastForward(3100)
  await real.getByText('old.ts').waitFor()
  assert.equal(await agentLines.count(), 2)
  await assertAgentsBeforeProgress()
  live.send(JSON.stringify({
    id: 'turn/spawn', role: 'activity', text: '子Agent', detail: 'gpt-6 · 已启动',
    agentId: 'agent/a',
  }))
  await agentLines.getByText('gpt-6 · 已启动').waitFor()
  assert.equal(await agentLines.count(), 2)
  await cliLine.getByText('进行中').waitFor()
  // One shell loop arrives via both the terminal list and the live item.
  const pair = ['检查接口', '检查样式'].map((preview, i) => ({
    id: 'batch/' + i + '/pair', name: 'DeepSeek', agent: true, preview,
  }))
  const groupEvent = { id: 'turn/pair', role: 'activity', text: '子Agent',
    agentId: 'pair', batch: pair, status: 'inProgress', hasCommand: true }
  thread.tasks.push(...pair)
  await real.clock.fastForward(3100)
  const four = tasks.getByRole('button', { name: /子Agent.*4/ })
  await four.waitFor()
  const second = real.locator('.tool-group').getByText('DeepSeek · 2', { exact: true })
  await second.waitFor()
  await second.click()
  const result = real.getByRole('dialog', { name: '子Agent 详情' })
  await result.getByText('检查样式').waitFor()
  await real.goBack()
  await result.waitFor({ state: 'hidden' })
  live.send(JSON.stringify(groupEvent))
  await agentLines.getByText('gpt-6 · 已启动').waitFor({ state: 'hidden' })
  assert.equal(await agentLines.count(), 4)
  await four.click()
  await tasks.getByText('任务 · 检查样式').click()
  await result.getByText('样式通过').waitFor()
  await real.goBack()
  await result.waitFor({ state: 'hidden' })
  await four.click()
  live.send(JSON.stringify({ ...groupEvent, status: 'completed' }))
  await agentLines.filter({ hasText: 'DeepSeek · 2' }).getByText('进行中').waitFor({ state: 'hidden' })
  assert.equal(await agentLines.count(), 4)
  thread.tasks.splice(-pair.length)
  await real.clock.fastForward(3100)
  await agents.waitFor()
  await second.click()
  await result.getByText('检查样式').waitFor()
  await real.goBack()
  await result.waitFor({ state: 'hidden' })
  // Count live CLI helpers immediately, once per ID across both sources.
  for (const [id, count] of [['second-cli', 3], ['cli', 2]]) {
    live.send(JSON.stringify({
      id: 'turn/' + id,
      role: 'activity',
      text: '执行命令',
      status: 'inProgress',
      detail: 'codex',
      hasCommand: true,
      task: { id, name: 'DeepSeek', agent: true },
    }))
    await tasks.getByRole('button', { name: new RegExp('子Agent.*' + count) }).waitFor()
    await commands.waitFor()
  }
  live.send(
    JSON.stringify({
      id: 'turn/c',
      role: 'activity',
      text: '执行命令',
      hasCommand: true,
      detail: 'pytest',
      status: 'inProgress',
    }),
  )
  const tools = real.locator('.tool-group')
  const summary = tools.getByText('· 等 2 条', { exact: true })
  await summary.waitFor()
  await agents.click()
  await tasks.getByText(/Codex 内置 · Atlas/).waitFor()
  await tasks.getByText('DeepSeek-Flash').waitFor()
  await tasks.getByText('任务 · 审查最新提交的代码').waitFor()
  const preview = tasks.getByText(/任务 · 检查手机端/)
  await preview.waitFor()
  assert.ok(await preview.evaluate((el) =>
    el.scrollWidth > el.clientWidth && getComputedStyle(el).textOverflow === 'ellipsis'))
  assert.ok(!(await tasks.innerText()).includes(thread.project))
  await real.setViewportSize({ width: 320, height: 740 })
  assert.ok(await tasks.evaluate((el) => el.scrollWidth <= el.clientWidth))
  assert.deepEqual(await tasks.locator('.agent-effort').allInnerTexts(), ['· High', '· Low'])
  await real.setViewportSize({ width: 360, height: 780 })
  assert.equal(await tasks.locator('section').count(), 1)
  if (process.env.SHOTS)
    await real.screenshot({ path: process.env.SHOTS + '/agents.png' })
  const agentPage = real.getByRole('dialog', { name: '子Agent 详情' })
  await preview.click()
  await agentPage.getByText(/等待输出/).waitFor()
  assert.equal((await agentPage.locator('.agent-effort').innerText()).trim(), '· Low')
  assert.doesNotMatch(await agentPage.innerText(), /（按配置）/)
  await agentPage.getByText(/确保超长文字/).waitFor()
  await real.clock.fastForward(3100)
  await agentPage.getByText('检查通过', { exact: true }).waitFor()
  if (process.env.SHOTS)
    await real.screenshot({ path: process.env.SHOTS + '/agent-detail.png' })
  await agentPage.getByLabel('关闭子Agent 详情').click()
  await agentPage.waitFor({ state: 'hidden' })
  await tasks.getByText('gpt-6').click()
  await agentPage.getByText('审查最新提交的代码', { exact: true }).waitFor()
  assert.equal((await agentPage.locator('.agent-effort').innerText()).trim(), '· High')
  await real.goBack()
  await agentPage.waitFor({ state: 'hidden' })
  await commands.click()
  assert.equal(await tasks.getByText(/Atlas/).count(), 0)
  await tasks.getByText('命令 · pytest tests/test_web.py -q').waitFor()
  await tasks.getByText('git status → git diff').waitFor()
  const animation = () =>
    tasks
      .locator('i')
      .first()
      .evaluate((dot) => getComputedStyle(dot).animationName)
  assert.notEqual(await animation(), 'none')
  await real.emulateMedia({ reducedMotion: 'reduce' })
  assert.equal(await animation(), 'none')
  await real.emulateMedia({ reducedMotion: 'no-preference' })
  if (process.env.SHOTS)
    await real.screenshot({ path: process.env.SHOTS + '/tasks.png' })
  await commands.click()
  // A wrapper in the transcript should not reappear as Bash while its
  // individual workers are present in the background terminal list.
  thread.tasks = ['甲', '乙'].map((name, i) => ({
    id: 'proc/' + i + '-123/c', terminalId: 'c', name, agent: true,
  }))
  await real.clock.fastForward(3100)
  await tasks.getByRole('button', { name: /Bash/ }).waitFor({ state: 'hidden' })
  await agents.waitFor()
  thread.tasks = []
  await real.clock.fastForward(3000)
  await tasks.getByRole('button', { name: /Bash.*1/ }).waitFor()
  assert.equal(await tools.locator('button').count(), 1)
  assert.match(await tools.innerText(), /执行命令\s*pytest\s*· 等 2 条/)
  assert.doesNotMatch(await tools.innerText(), /old\.ts|异常|进行中/)
  await summary.click()
  await tools.getByText('失败', { exact: true }).waitFor()
  await tools.getByText('进行中', { exact: true }).waitFor()
  assert.equal(details, 0)
  await tools.getByText('pytest', { exact: true }).click()
  await tools.getByText(/结束后自动更新/).waitFor()
  const done = {
    id: 'turn/c',
    role: 'activity',
    text: '执行命令',
    hasCommand: true,
    detail: 'pytest',
    status: 'completed',
  }
  items.push(done)
  live.send(JSON.stringify(done))
  await tools.getByText('退出码 0').waitFor()
  await tasks.waitFor({ state: 'hidden' })
  assert.equal(
    await tools.locator('pre.command').textContent(),
    'pytest -q\necho done',
  )
  assert.match(await tools.locator('pre').last().textContent(), /终点$/)
  assert.equal(await tools.locator('script').count(), 0)
  assert.equal(details, 2)
  assert.ok(
    await real
      .locator('.feed')
      .evaluate((el) => el.scrollWidth <= el.clientWidth),
  )
  await tools.getByText(/工具调用/).click()
  items.push(
    {
      id: 'turn/cli', role: 'activity', text: '子Agent', detail: 'DeepSeek-Flash',
      hasCommand: true, agentId: 'cli', status: 'completed',
    },
    {
      id: 'turn/spawn', role: 'activity', text: '子Agent', detail: 'gpt-6',
      agentId: 'agent/a', status: 'completed',
    },
    { id: 'turn/search', role: 'activity', text: '网页搜索' },
    { id: 'turn/edit', role: 'activity', text: '修改文件', detail: 'new.ts' },
  )
  await real.clock.fastForward(3100)
  await tools.getByText('new.ts').waitFor()
  const rows = (await real.locator('.feed .chat-row').allInnerTexts()).slice(-4)
  assert.match(rows[0], /pytest.*等\s*2\s*条/s)
  assert.match(rows[1], /DeepSeek-Flash/)
  assert.match(rows[2], /gpt-6/)
  assert.match(rows[3], /new\.ts.*等\s*2\s*条/s)
  const spacing = await real.locator('.feed').evaluate((feed) => {
    const lines = [...feed.querySelectorAll('.tool-line')].slice(-4)
    const tops = lines.map((line) => line.getBoundingClientRect().top)
    const height = parseFloat(getComputedStyle(feed).lineHeight)
    return tops.slice(1).map((top, i) => Math.abs(top - tops[i] - height))
  })
  assert.ok(spacing.every((difference) => difference < 1))
  if (process.env.SHOTS)
    await real.screenshot({ path: process.env.SHOTS + '/agent-history.png' })
  await tools.getByText('DeepSeek-Flash').click()
  await agentPage.getByText('检查通过', { exact: true }).waitFor()
  await agentPage.getByLabel('关闭子Agent 详情').click()
  await agentPage.waitFor({ state: 'hidden' })
  await tools.getByText('gpt-6').click()
  await agentPage.getByText('审查最新提交的代码', { exact: true }).waitFor()
  await real.goBack()
  await agentPage.waitFor({ state: 'hidden' })
  assert.equal(details, 2)
  console.log(
    'Collapsed activities, on-demand command, live completion and long output OK',
  )
  live.send(
    JSON.stringify({ id: 'turn/m', role: 'assistant', text: '部分回复' }),
  )
  await real.getByText('部分回复').waitFor()
  assert.equal(await real.getByLabel('复制回复').count(), 0)
  await real.locator('.working').getByText(/正在回复 · 1 小时/).waitFor()
  const draft = real.getByLabel('消息', { exact: true })
  await draft.fill('未发送的草稿')
  offline = true
  await real.context().setOffline(true)
  await real.getByText(/连接中断/).waitFor()
  const offlineStatus = real.locator('.working')
  await offlineStatus.getByText(/同步失败/).waitFor()
  const frozen = await offlineStatus.innerText()
  await real.clock.fastForward(2000)
  assert.equal(await offlineStatus.innerText(), frozen)
  items.push(
    {
      id: 'turn/m',
      role: 'assistant',
      phase: 'final_answer',
      text: '完整回复',
    },
    { id: 'next', role: 'user', text: '其他端消息' },
  )
  thread.turn = 'another'
  thread.turnStartedAt = await real.evaluate(() => Math.floor(Date.now() / 1000) - 60)
  offline = false
  await real.context().setOffline(false)
  await real.getByText('其他端消息').waitFor()
  live.send(
    JSON.stringify({ id: 'turn/m', role: 'assistant', text: '迟到的旧回复' }),
  )
  live.send(
    JSON.stringify({
      id: 'another/m',
      role: 'assistant',
      text: '新轮次部分回复',
    }),
  )
  await real.getByText('新轮次部分回复').waitFor()
  assert.equal(await real.getByLabel('复制回复').count(), 1)
  await real.locator('article').filter({ hasText: '完整回复' }).getByLabel('复制回复').waitFor()
  await real.locator('.working').getByText(/正在回复 · 1 分/).waitFor()
  assert.equal(await real.getByText('完整回复').count(), 1)
  assert.equal(await real.getByText('迟到的旧回复').count(), 0)
  thread.state = 'completed'
  await real.clock.fastForward(3000)
  await real.locator('.chat-bar').getByText('已完成').waitFor()
  assert.equal(await real.locator('.working').count(), 0)
  assert.deepEqual(await real.locator('.markdown').allInnerTexts(), ['继续检查', '完整回复'])
  assert.equal(await draft.inputValue(), '未发送的草稿')
  assert.equal(posts, 0)
  console.log('Foreground sync, deduplicated final answer, draft, no retry OK')
  next = 'earlier'
  items.splice(
    0,
    items.length,
    ...Array.from({ length: 24 }, (_, i) => ({
      id: 'old/' + i,
      role: 'user',
      text: '第 ' + i + ' 条历史消息',
    })),
  )
  await real.clock.fastForward(30000)
  await real.getByText('第 23 条历史消息').waitFor()
  await real.getByLabel('切换会话', { exact: true }).click()
  const sheet = real.getByRole('dialog')
  const searchHistory = real.waitForRequest((r) =>
    r.url().includes('cursor=earlier'),
  )
  await sheet.getByRole('searchbox').fill('代发')
  await searchHistory
  // A foreground refresh during a slow history read must not be discarded.
  thread.queue = {
    count: 1,
    items: [{ id: 'q1', version: 'v1', text: '翻页中排队', files: [] }],
  }
  await real.evaluate(() =>
    document.dispatchEvent(new Event('visibilitychange')),
  )
  finishHistory()
  await real.locator('.queued').getByText('翻页中排队').waitFor()
  thread.queue = { count: 0, items: [] }
  await sheet.locator('.jump').click()
  await sheet.waitFor({ state: 'hidden' })
  await real.getByLabel('回到最新').waitFor()
  const first = real.getByText('更早的代发原文')
  await real.waitForFunction(
    () => document.querySelector('.feed').scrollTop < 50,
  )
  const y = (await first.boundingBox()).y
  assert.ok(y > 0 && y < 150)
  items.push({ id: 'new/q', role: 'user', text: '新进展' })
  await real.clock.fastForward(3000)
  await real.getByText('有新消息').waitFor()
  assert.equal((await first.boundingBox()).y, y)
  items.splice(0, items.length, {
    id: 'latest/q',
    role: 'user',
    text: '锁屏期间的最新消息',
  })
  next = 'gap'
  thread.state = 'active'
  thread.turn = 'latest'
  await real.clock.fastForward(30000)
  await real.getByText(/有新消息 · 回到最新/).waitFor()
  assert.equal(
    await real.getByLabel('停止', { exact: true }).isDisabled(),
    true,
  )
  assert.equal((await first.boundingBox()).y, y)
  await real.getByLabel('回到最新').click()
  await real.getByText('锁屏期间的最新消息').waitFor()
  await real.getByText('记录 1-44', { exact: true }).waitFor()
  assert.deepEqual(pages, ['earlier', 'gap', 'gap1'])
  assert.equal(await real.getByLabel('停止', { exact: true }).isEnabled(), true)
  items.push(
    ...Array.from({ length: 30 }, (_, i) => ({
      id: 'more/' + i,
      role: 'user',
      text: '上滑测试 ' + i,
    })),
  )
  await real.clock.fastForward(3000)
  await real.getByText('上滑测试 29').waitFor()
  await real.waitForFunction(
    () => document.querySelector('.feed').scrollTop > 100,
  )
  const feed = real.locator('.feed')
  assert.equal(
    await feed.getByRole('button', { name: '加载更早消息' }).count(),
    0,
  )
  const offset = await feed.evaluate((el) => {
    el.scrollTop = 180
    return document.getElementById('message-past-1/7').getBoundingClientRect()
      .top
  })
  await real.getByText('记录 3-44', { exact: true }).waitFor()
  const after = (
    await real.getByText('记录 1-7', { exact: true }).boundingBox()
  ).y
  assert.ok(Math.abs(after - offset) <= 1, 'reading position moved on prepend')
  for (const n of [4, 5, 6]) {
    await feed.evaluate((el) => {
      el.scrollTop = 0
    })
    await real.getByText('记录 ' + n + '-44', { exact: true }).waitFor()
  }
  await feed.evaluate((el) => {
    el.scrollTop = 0
  })
  await real.getByText('记录 6-0', { exact: true }).waitFor()
  await real.getByText('上滑测试 29').waitFor({ state: 'detached' })
  assert.deepEqual(pages, [
    'earlier',
    'gap',
    'gap1',
    'gap2',
    'gap3',
    'gap4',
    'gap5',
    'gap6',
  ])
  await real.getByLabel('切换会话', { exact: true }).click()
  await sheet.getByRole('searchbox').fill('记录 1-18')
  await sheet.locator('.jump').click()
  await real.waitForFunction(() => {
    const row = document.getElementById('message-past-1/18')
    return (
      row.querySelector('.user') &&
      Math.abs(
        row.getBoundingClientRect().top -
          document.querySelector('.feed').getBoundingClientRect().top -
          14,
      ) <= 1
    )
  })
  // The scroll event starts the history release timer. Wait for it before
  // advancing the simulated clock, even if the last row is already rendered.
  await Promise.all([
    real.waitForFunction(
      () =>
        new Promise((resolve) => {
          const feed = document.querySelector('.feed')
          function atBottom() {
            // Ignore any pending scroll event from the search jump.
            if (feed.scrollHeight - feed.clientHeight - feed.scrollTop > 1) return
            feed.removeEventListener('scroll', atBottom)
            resolve(true)
          }
          feed.addEventListener('scroll', atBottom)
        }),
    ),
    real.getByLabel('回到最新').click(),
  ])
  await real.getByText('上滑测试 29').waitFor()
  await real
    .getByText('记录 6-0', { exact: true })
    .waitFor({ state: 'detached' })
  await real.clock.fastForward(31000)
  await real.waitForFunction(() => !document.getElementById('message-past-6/0'))
  assert.ok(
    await feed.evaluate(
      (el) => el.scrollHeight - el.clientHeight - el.scrollTop <= 1,
    ),
  )
  const reloadHistory = real.waitForRequest((r) =>
    r.url().includes('cursor=gap'),
  )
  await feed.evaluate((el) => {
    el.scrollTop = 0
  })
  await reloadHistory
  console.log(
    'Short and empty pages, automatic prefetch, unloading, restoring and jump OK',
  )
  assert.equal(await draft.inputValue(), '未发送的草稿')
  assert.equal(posts, 0)
  assert.deepEqual(errors, [])
  console.log('History search, paging, jump, reading position and page gap OK')
  await real.close()

  // A newly started turn can precede its entry in Codex's account list.
  const fresh = await browser.newPage({
    viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true,
  })
  fresh.setDefaultTimeout(5000)
  fresh.on('pageerror', (e) => errors.push(e.message))
  const prior = {
    id: thread.id, project: 'project', state: 'completed', title: '之前的会话',
    model: 'gpt-6.2-sol', effort: 'low', sandbox: 'workspaceWrite', approval: 'auto',
  }
  const created = {
    ...prior, id: targetId, title: '刚创建的会话',
    sandbox: 'dangerFullAccess', approval: 'never',
  }
  let sends = 0, reads = 0
  await fresh.routeWebSocket('**/api/live/*', () => {})
  await fresh.route('**/api/**', (r) => {
    const path = new URL(r.request().url()).pathname
    if (path === '/api/config')
      return r.fulfill({ json: { projects: ['project', 'other'], writable: true, scope: 'fresh', canSetPermissions: true } })
    if (path === '/api/threads') return r.fulfill({ json: { threads: [prior] } })
    if (path === '/api/send') {
      sends++
      return r.fulfill({ json: { id: created.id, turn: 'first' } })
    }
    if (path.endsWith(created.id)) {
      if (++reads <= 2) return r.fulfill({ status: 404, json: { detail: '当前账号下找不到该会话' } })
      return r.fulfill({ json: { thread: created, items: [{ id: 'u', role: 'user', text: '第一条消息' }] } })
    }
    return r.fulfill({ json: { thread: prior, items: [] } })
  })
  await fresh.goto('http://127.0.0.1:' + server.address().port + '/#/' + prior.id)
  await fresh.getByText(prior.title, { exact: true }).click()
  await fresh.getByText('新建', { exact: true }).click()
  const freshModel = fresh.getByLabel('模型与推理强度', { exact: true })
  const autoMode = fresh.getByLabel('本机权限 · 代我审批', { exact: true })
  await autoMode.waitFor()
  assert.match(await freshModel.innerText(), /6.2-sol.*low/is)
  await fresh.reload()
  await autoMode.waitFor()
  await fresh.getByLabel('工作目录', { exact: true }).click()
  await fresh.getByRole('button', { name: 'other' }).click()
  await fresh.getByRole('dialog').waitFor({ state: 'hidden' })
  await autoMode.waitFor()
  await fresh.getByLabel('消息', { exact: true }).fill('第一条消息')
  const firstSend = fresh.waitForRequest('**/api/send')
  await fresh.getByLabel('发送', { exact: true }).click()
  const firstPayload = (await firstSend).postDataJSON()
  assert.deepEqual(firstPayload.choice, { model: prior.model, effort: prior.effort })
  assert.equal(firstPayload.project, 'other')
  assert.equal(firstPayload.sandbox, prior.sandbox)
  assert.equal(firstPayload.approval, prior.approval)
  await fresh.locator('.user').filter({ hasText: '第一条消息' }).waitFor()
  assert.equal(new URL(fresh.url()).hash, '#/' + created.id)
  assert.equal(await fresh.evaluate(() => localStorage.getItem('last.fresh')), created.id)
  await fresh.getByLabel('切换会话', { exact: true }).click()
  await fresh.getByText('新建', { exact: true }).click()
  await fresh.getByLabel('本机权限 · 完全访问', { exact: true }).waitFor()
  const freshInput = fresh.getByLabel('消息', { exact: true })
  await freshInput.fill('确认前不发送')
  const confirmAccess = fresh.waitForEvent('dialog')
  const clickSend = fresh.getByLabel('发送', { exact: true }).click()
  await (await confirmAccess).dismiss()
  await clickSend
  assert.equal(await freshInput.inputValue(), '确认前不发送')
  assert.equal(sends, 1)
  // A display-only hint is not a verified choice for another conversation.
  delete created.sandbox
  delete created.approval
  created.lastSandbox = 'dangerFullAccess'
  await fresh.reload()
  await fresh.getByLabel('本机权限 · 工作区写入 · 按需审批', { exact: true }).waitFor()
  await freshInput.fill('使用默认权限')
  const fallback = fresh.waitForRequest('**/api/send')
  await fresh.getByLabel('发送', { exact: true }).click()
  const defaults = (await fallback).postDataJSON()
  assert.equal(defaults.sandbox, undefined)
  assert.equal(defaults.approval, undefined)
  await fresh.close()
  console.log('New chat stays selected while Codex indexes the first turn OK')

  const context = await browser.newContext({
    viewport: { width: 360, height: 780 },
  })
  const cached = await context.newPage()
  cached.setDefaultTimeout(5000)
  // Start paused so a slow browser cannot miss a near-future pause deadline.
  const resumeAt = Date.UTC(2026, 0, 1)
  await cached.clock.install({ time: new Date(resumeAt - 60000) })
  await cached.clock.pauseAt(new Date(resumeAt))
  cached.on('pageerror', (e) => errors.push(e.message))
  let connections = 0
  await cached.routeWebSocket('**/api/live/*', () => {
    connections++
  })
  const other = {
    ...thread,
    id: '22222222-2222-4222-a222-222222222222',
    title: '另一个会话',
    project: '其他目录',
    configuredProject: false,
  }
  const known = { ...thread, state: 'completed', title: '最近会话' }
  const question = { id: 'q', role: 'user', text: '示例问题' }
  const answer = { id: 'a', role: 'assistant', text: '旧的回复' }
  let step = 'first'
  let release
  const gate = new Promise((resolve) => {
    release = resolve
  })
  let finishPoll
  const pollGate = new Promise((resolve) => {
    finishPoll = resolve
  })
  await cached.route('**/api/**', async (r) => {
    const path = new URL(r.request().url()).pathname
    const version = r.request().headers()['x-page-version']
    if (path === '/api/config')
      return r.fulfill({
        json: { projects: ['project'], writable: true, scope: 'test' },
      })
    if (path === '/api/threads') {
      if (new URL(r.request().url()).searchParams.get('cursor') === 'page2')
        return r.fulfill({
          json: {
            threads: [{ ...other, id: 'older', title: '第二页会话' }],
            next: 'page3',
          },
        })
      return r.fulfill({ json: { threads: [known, other], next: 'page2' } })
    }
    if (path.endsWith(other.id)) {
      assert.equal(version, undefined)
      return r.fulfill({ json: { thread: other, items: [], version: 'other' } })
    }
    if (step === 'restored') {
      assert.equal(version, undefined)
      return r.fulfill({ json: { thread: known, items: [answer] } })
    }
    if (step === 'first') {
      return r.fulfill({
        json: { thread: known, items: [question, answer], version: 'one' },
      })
    }
    if (step === 'patch') {
      assert.equal(version, 'one')
      const turnStartedAt = await gate
      return r.fulfill({
        json: {
          thread: {
            ...known, state: 'active', turnStartedAt,
            tasks: [{ id: 'timer', name: 'pytest', agent: false, startedAtMs: turnStartedAt * 1000 }],
          },
          base: 'one',
          version: 'two',
          patch: [0, { ...answer, text: '更新后的回复' }],
        },
      })
    }
    assert.equal(version, 'two')
    if (step === 'same') await pollGate
    return step === 'denied'
      ? r.fulfill({ status: 403, json: { detail: '未授权' } })
      : r.fulfill({ status: 204 })
  })
  await cached.goto(
    'http://127.0.0.1:' + server.address().port + '/#/' + known.id,
  )
  await cached.getByText('旧的回复').waitFor()
  await cached.getByLabel('复制回复').waitFor()
  await cached.getByLabel('消息', { exact: true }).fill('暂存草稿')
  const switchTo = async (title) => {
    await cached.getByLabel('切换会话', { exact: true }).click()
    await cached.locator('.row').filter({ hasText: title }).click()
  }
  await switchTo(other.title)
  await cached.getByText('运行中', { exact: true }).waitFor()
  await cached.getByLabel('消息', { exact: true }).fill('其他目录也能对话')
  await cached.getByRole('button', { name: '排队', exact: true }).waitFor()
  step = 'patch'
  await switchTo(known.title)
  await cached.getByText('同步中').waitFor()
  assert.equal(await cached.getByText('旧的回复').count(), 1)
  assert.ok(await cached.getByLabel('发送', { exact: true }).isDisabled())
  // Reload a turn that started before this page was opened.
  release(resumeAt / 1000 - 59)
  await cached.getByText('更新后的回复').waitFor()
  step = 'same'
  const status = cached.locator('.working')
  await status.getByText('运行中 · 59 秒').waitFor()
  await cached.getByRole('button', { name: /Bash.*1/ }).click()
  const taskTime = cached.locator('.tasks .timer')
  await cached.clock.fastForward(1000)
  await status.getByText('运行中 · 1 分 0 秒').waitFor()
  // A 204 clears the sync warning without resetting the turn clock.
  const empty = cached.waitForResponse((r) => r.status() === 204)
  await cached.clock.fastForward(3000)
  await status.getByText('运行中 · 1 分 3 秒').waitFor()
  await cached.clock.fastForward(2000)
  await status.getByText('同步延迟 · 1 分 5 秒').waitFor()
  assert.equal(await taskTime.innerText(), '运行 1:05')
  await cached.clock.fastForward(15000)
  assert.equal(await status.innerText(), '同步延迟 · 1 分 5 秒')
  assert.equal(await taskTime.innerText(), '运行 1:05')
  finishPoll()
  await empty
  await status.getByText('运行中 · 1 分 20 秒').waitFor()
  assert.equal(await taskTime.innerText(), '运行 1:20')
  await cached.clock.resume()
  assert.equal(await cached.getByText('示例问题').count(), 1)
  assert.equal(await cached.getByText('旧的回复').count(), 0)
  assert.equal(await cached.getByText('更新后的回复').count(), 1)
  step = 'denied'
  await cached.clock.fastForward(3000)
  await cached.getByText(/未授权/).waitFor()
  assert.equal(await cached.getByText('更新后的回复').count(), 0)
  const beforeRetry = connections
  step = 'restored'
  await cached.getByText('重试', { exact: true }).click()
  await cached.getByText('旧的回复').waitFor()
  assert.equal(connections, beforeRetry + 1)
  await cached.getByLabel('切换会话', { exact: true }).click()
  await cached.getByText('加载更多会话').click()
  await cached.getByText('第二页会话').waitFor()
  await cached.clock.fastForward(30000)
  await cached.getByText('第二页会话').waitFor()
  await cached.getByLabel('搜索会话').fill('新的筛选条件')
  assert.equal(await cached.getByText('加载更多会话').count(), 0)
  assert.equal(await cached.locator('.row').count(), 0)
  assert.deepEqual(errors, [])
  console.log(
    'Cached thread switch, write guard, patch, 204 and access loss OK',
  )
  // A new window must render even if the server is unreachable. A cached
  // page must never include any of the previous window's conversation.
  await cached.waitForFunction(
    async () => !!(await navigator.serviceWorker.getRegistration())?.active,
  )
  const root = new URL('/', cached.url()).href
  await cached.close()
  const launch = await context.newPage()
  launch.setDefaultTimeout(5000)
  await context.setOffline(true)
  const shell = await launch.goto(root)
  assert.ok(shell.fromServiceWorker())
  await launch.getByText(/连接中断/).waitFor()
  assert.equal(await launch.locator('.chat-row').count(), 0)
  const paths = await launch.evaluate(async () => {
    const cache = await caches.open((await caches.keys())[0])
    return (await cache.keys()).map((r) => new URL(r.url).pathname)
  })
  assert.ok(
    paths.every((p) => p === '/' || /^\/assets\/[^/]+\.(js|css)$/.test(p)),
  )
  await launch.close()
  await context.setOffline(false)
  // Hold config until the thread arrives, then reject config. There must
  // be no serial wait and no early render of the speculative result.
  const cold = await context.newPage()
  cold.setDefaultTimeout(5000)
  await cold.addInitScript(
    (id) => localStorage.setItem('last.test', id),
    known.id,
  )
  const config = new Promise((resolve) => cold.route('**/api/config', resolve))
  await cold.route('**/api/threads/**', (r) =>
    r.fulfill({ json: { thread: known, items: [answer] } }),
  )
  const read = cold.waitForResponse((r) => r.url().includes(known.id))
  await cold.goto(root)
  await read
  await (await config).fulfill({ status: 403, json: { detail: '未授权' } })
  await cold.getByText(/未授权/).waitFor()
  assert.equal(await cold.getByText('旧的回复').count(), 0)
  await context.close()
  console.log('Offline shell, parallel startup and config denial OK')
  const files = await browser.newPage({
    viewport: { width: 360, height: 740 },
    isMobile: true,
    hasTouch: true,
  })
  files.setDefaultTimeout(5000)
  files.on('pageerror', (e) => errors.push(e.message))
  await files.routeWebSocket('**/api/live/*', () => {})
  const icon = readFileSync('dist/icon-192.png')
  const pic = { name: '图标.png', image: true }
  const note = { name: '说明.txt', image: false }
  const photos = [1, 2, 3, 4].map((i) => ({
    image: true,
    name: 'Screenshot_2026-12-20_13-51-47_Android_' + i + '.png',
  }))
  const uploads = []
  const submissions = []
  await files.route('**/api/**', async (r) => {
    const req = r.request()
    const { pathname, searchParams } = new URL(req.url())
    if (pathname === '/api/config')
      return r.fulfill({
        json: { projects: ['project'], writable: true, scope: 'test' },
      })
    if (pathname === '/api/threads')
      return r.fulfill({ json: { threads: [known] } })
    if (
      pathname.endsWith('/media') &&
      searchParams.get('item') === question.id &&
      !searchParams.has('download')
    ) {
      const index = Number(searchParams.get('index'))
      if (index < 2) {
        const [width, height] = index === 0 ? [1200, 120] : [120, 1200]
        return r.fulfill({
          contentType: 'image/svg+xml',
          body: `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}">
            <rect width="100%" height="100%" fill="orange"/>
            <rect x="10%" y="10%" width="80%" height="80%" fill="royalblue"/>
            <circle cx="50%" cy="50%" r="36" fill="white"/>
          </svg>`,
        })
      }
    }
    if (pathname.endsWith('/media'))
      return searchParams.has('download')
        ? r.continue()
        : r.fulfill({ body: icon, contentType: 'image/png' })
    if (pathname === '/api/uploads') {
      assert.equal(searchParams.get('thread'), known.id)
      uploads.push([searchParams.get('name'), req.postDataBuffer()])
      return r.fulfill({ json: { id: 'file' + uploads.length } })
    }
    if (pathname === '/api/send') {
      submissions.push(req.postDataJSON())
      return submissions.length === 1
        ? r.fulfill({ status: 409, json: { detail: '请重试' } })
        : r.fulfill({ json: { id: known.id, turn: 'new' } })
    }
    return r.fulfill({
      json: {
        thread: known,
        items: [
          {
            ...question,
            text: '帮我看看这几张图，再把说明发给我。',
            attachments: photos,
          },
          {
            id: 'tool',
            role: 'activity',
            text: '查看图片',
            attachments: [pic],
          },
          {
            ...answer,
            text: '这是蓝底的终端图标。原图和说明都在下面。',
            attachments: [pic, note],
          },
        ],
      },
    })
  })
  await files.goto(
    'http://127.0.0.1:' + server.address().port + '/#/' + known.id,
  )
  await files.getByLabel('切换会话', { exact: true }).click()
  await files.getByRole('searchbox').fill('Android_4')
  await files.locator('.jump').getByText('Android_4').click()
  await files.getByRole('dialog').waitFor({ state: 'hidden' })
  const gallery = files.locator('.user .attachments')
  await gallery.locator('.picture').last().waitFor()
  await files.locator('input[type=file]').setInputFiles(
    photos.map((photo) => ({
      name: photo.name,
      mimeType: 'image/png',
      buffer: icon,
    })),
  )
  for (const width of [320, 390]) {
    await files.setViewportSize({ width, height: 740 })
    for (const [row, selector, n] of [
      [gallery, '.picture', 2],
      [files.locator('.picked'), 'div', 3],
    ]) {
      assert.ok(
        await row.evaluate(
          (el, [selector, n]) => {
            const cards = [...el.querySelectorAll(selector)].map((x) =>
              x.getBoundingClientRect(),
            )
            return (
              cards.every((rect) => rect.top === cards[0].top) &&
              cards[n - 1].right <= el.getBoundingClientRect().right + 1 &&
              el.scrollWidth > el.clientWidth
            )
          },
          [selector, n],
        ),
      )
    }
  }
  const sizes = await gallery
    .locator('.picture img')
    .evaluateAll(async (images) =>
      Promise.all(
        images.slice(0, 2).map(async (img) => {
          await img.decode()
          const frame = img.parentElement.getBoundingClientRect()
          const rect = img.getBoundingClientRect()
          return [
            rect.width / frame.width,
            rect.height / frame.height,
            Math.abs(rect.left + rect.right - frame.left - frame.right),
            Math.abs(rect.top + rect.bottom - frame.top - frame.bottom),
          ]
        }),
      ),
    )
  for (const [w, h, dx, dy] of sizes) {
    assert.ok(Math.min(w, h) > 0.59 && Math.max(w, h) <= 1.01)
    assert.ok(dx < 1 && dy < 1)
  }
  if (process.env.SHOTS)
    await files.screenshot({ path: process.env.SHOTS + '/gallery.png' })
  await gallery.getByLabel('预览 ' + photos[1].name).click()
  const original = files.locator('dialog[open] img')
  await original.evaluate((img) => img.decode())
  const full = await original.boundingBox()
  assert.ok(Math.abs(full.height / full.width - 10) < 0.05)
  await files.getByLabel('关闭预览').click()
  await gallery.evaluate((el) => {
    el.scrollLeft = el.scrollWidth
  })
  await gallery.getByLabel('预览 ' + photos[3].name).click()
  await files.locator('dialog[open]').getByText(photos[3].name).waitFor()
  await files.getByLabel('关闭预览').click()
  for (const photo of photos)
    await files.getByLabel('移除 ' + photo.name).click()
  await files.locator('.tool-line').click()
  await files.locator('.tool-detail').getByLabel('预览 图标.png').click()
  await files.waitForFunction(
    () => document.querySelector('dialog[open] img')?.naturalWidth === 192,
  )
  await files.getByLabel('关闭预览').click()
  const saving = files.waitForEvent('download')
  await files.getByLabel('下载 说明.txt').click()
  const download = await saving
  assert.equal(download.suggestedFilename(), note.name)
  assert.equal(readFileSync(await download.path(), 'utf8'), '测试')
  const sendFiles = files.getByLabel('发送', { exact: true })
  assert.ok(await sendFiles.isDisabled())
  await files.locator('input[type=file]').setInputFiles([
    { name: pic.name, mimeType: 'image/png', buffer: icon },
    { name: note.name, mimeType: 'text/plain', buffer: Buffer.from('测试') },
    { name: '临时.txt', mimeType: 'text/plain', buffer: Buffer.from('x') },
  ])
  await files.getByLabel('移除 临时.txt').click()
  assert.equal(await files.locator('.picked button').count(), 2)
  assert.ok(
    await files
      .locator('.feed')
      .evaluate((e) => e.scrollWidth === e.clientWidth),
  )
  if (process.env.SHOTS)
    await files.screenshot({ path: process.env.SHOTS + '/attachments.png' })
  await sendFiles.click()
  await files.getByText(/请重试/).waitFor()
  assert.equal(await files.locator('.picked button').count(), 2)
  await sendFiles.click()
  await files.locator('.picked').waitFor({ state: 'hidden' })
  assert.deepEqual(uploads, [
    [pic.name, icon],
    [note.name, Buffer.from('测试')],
  ])
  assert.equal(submissions.length, 2)
  assert.equal(submissions[1].text, '')
  assert.deepEqual(submissions[1].attachments, ['file1', 'file2'])
  assert.deepEqual(errors, [])
  console.log(
    'Attachment-only send, retry, removal, image preview and file download OK',
  )
} finally {
  await browser.close()
  server.close()
}
