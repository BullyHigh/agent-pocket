import { chromium } from 'playwright'
import { createServer } from 'node:http'
import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'

const types = {
  html: 'text/html',
  css: 'text/css',
  js: 'application/javascript',
  mjs: 'application/javascript',
  txt: 'text/plain; charset=utf-8',
  png: 'image/png',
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
  assert.equal(await page.locator('article time').count(), 4)
  assert.equal(await page.locator('article').filter({ hasText: '查到重复的原因了' })
    .getByLabel('复制回复').count(), 0)
  await replyCopies.last().tap()
  await page.getByLabel('已复制回复').waitFor()
  const replyText = await page.evaluate(() => navigator.clipboard.readText())
  assert.ok(replyText.startsWith('**8 项测试全部通过**'))
  assert.ok(replyText.endsWith('```bash\nnpm test -- city-search\n```'))
  assert.ok(!replyText.includes('再跑一下搜索'))
  await snapshot('home')
  const add = page.getByRole('button', { name: '添加', exact: true })
  const plus = await add.locator('svg').boundingBox()
  // A slightly off-center tap in the left padding still belongs to the plus.
  await page.touchscreen.tap(plus.x - 6, plus.y + plus.height / 2)
  assert.equal(await page.getByRole('button', { name: '远程桌面' }).count(), 0)
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '添加文件' }).tap()
  await (await chooser).setFiles({
    name: '主对话.txt', mimeType: 'text/plain', buffer: Buffer.from('测试'),
  })
  await page.getByLabel('移除 主对话.txt').waitFor()
  await input.fill('主对话草稿')
  await add.tap()
  await page.getByRole('button', { name: '侧栏提问' }).tap()
  const sideDemo = page.getByRole('dialog', { name: '侧栏提问' })
  const demoChip = page.locator('.tasks').getByText('侧栏提问')
  await sideDemo.getByLabel('折叠侧栏').tap()
  await sideDemo.waitFor({ state: 'hidden' })
  assert.equal(await demoChip.count(), 0)
  await add.tap()
  await page.getByRole('button', { name: '侧栏提问' }).tap()
  await sideDemo.getByLabel('侧栏消息').fill('侧问草稿')
  await page.goBack()
  await sideDemo.waitFor({ state: 'hidden' })
  assert.equal(await demoChip.count(), 0)
  await add.tap()
  await page.getByRole('button', { name: '侧栏提问' }).tap()
  assert.equal(await sideDemo.getByLabel('侧栏消息').inputValue(), '侧问草稿')
  const demoPicker = sideDemo.getByRole('button', { name: '侧栏模型与推理强度' })
  const demoEffort = page.getByRole('dialog', { name: '推理强度' })
  await demoPicker.tap()
  await demoEffort.getByText('切换模型').tap()
  await page.getByLabel('搜索模型').waitFor()
  await page.goBack()
  await demoEffort.getByText('切换模型').waitFor()
  await demoEffort.getByRole('button', { name: /^medium$/i }).tap()
  await demoEffort.waitFor({ state: 'hidden' })
  assert.match(await demoPicker.innerText(), /medium/i)
  assert.equal(await sideDemo.getByLabel('侧栏消息').inputValue(), '侧问草稿')
  await sideDemo.getByLabel('关闭侧栏').tap()
  await sideDemo.waitFor({ state: 'hidden' })
  assert.equal(await input.inputValue(), '主对话草稿')
  await input.fill('')
  await page.getByLabel('移除 主对话.txt').tap()
  const send = page.getByLabel('发送', { exact: true })
  assert.ok(await send.isDisabled())
  const height = () =>
    page.locator('.composer').evaluate((el) => el.offsetHeight)
  const box = await page.locator('.composer').boundingBox()
  const nav = await page.locator('.chat-bar').boundingBox()
  assert.ok(nav.y >= box.y + box.height)
  const arrow = await send.boundingBox()
  const cliBox = await page.locator('.cli-tools').boundingBox()
  const modelText = await models.locator('span').boundingBox()
  const effortText = await models.locator('b').boundingBox()
  for (const [x, y] of [
    [arrow.x + arrow.width / 2, arrow.y + arrow.height / 2],
    [box.x + box.width / 2, box.y],
    [box.x, box.y + box.height / 2],
    [box.x + box.width - 1, box.y + box.height / 2],
    [box.x + box.width / 2, box.y + box.height - 1],
    [cliBox.x + cliBox.width - 8, cliBox.y + cliBox.height / 2],
    [modelText.x + modelText.width / 2, modelText.y - 3],
    [effortText.x + 6, effortText.y + effortText.height + 3],
    [effortText.x - 2, effortText.y + effortText.height / 2],
    [effortText.x + effortText.width + 2, effortText.y + effortText.height / 2],
  ]) {
    await input.blur()
    await page.touchscreen.tap(x, y)
    assert.ok(
      await input.evaluate((el) => el === document.activeElement),
      `tap ${x}, ${y}`,
    )
  }
  // Focus alone and small browser chrome changes shouldn't hide navigation.
  await page.setViewportSize({ width: 390, height: 780 })
  await switcher.waitFor()
  const chat = page.locator('.feed')
  const lastRow = chat.locator('.chat-row').last()
  const settle = (target = page) => target.evaluate(() => new Promise((resolve) =>
    requestAnimationFrame(() => requestAnimationFrame(resolve)),
  ))
  // Chrome can give back some height as the keyboard finishes opening.
  const openKeyboard = async () => {
    const gap = () => lastRow.evaluate((row) =>
      document.querySelector('.composer').getBoundingClientRect().top -
      row.getBoundingClientRect().bottom)
    await page.setViewportSize({ width: 390, height: 420 })
    await switcher.waitFor({ state: 'hidden' })
    await settle()
    const before = await gap()
    await page.setViewportSize({ width: 390, height: 450 })
    await settle()
    assert.ok(Math.abs(await gap() - before) <= 1, 'keyboard left a gap above the composer')
  }
  await openKeyboard()
  assert.equal(await height(), box.height)
  await snapshot('keyboard')
  await page.keyboard.type('test')
  assert.equal(await input.inputValue(), 'test')
  assert.equal(await height(), box.height)
  // A small scroll is still inside the usual auto-follow threshold.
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
  // An unconfirmed phrase should wrap before the user selects a candidate.
  const dictation = await page.context().newCDPSession(page)
  const setComposition = async (text) => {
    await dictation.send('Input.imeSetComposition', {
      text, selectionStart: text.length, selectionEnd: text.length,
    })
    await settle()
  }
  await setComposition('pinyin'.repeat(9))
  assert.ok((await height()) > box.height)
  assert.ok(await input.evaluate((el) => el.scrollHeight <= el.clientHeight))
  await setComposition('')
  assert.equal(await height(), box.height)
  // Revised dictation can grow further, but shouldn't bounce between sizes.
  await setComposition('语'.repeat(70))
  const lastY = (await lastRow.boundingBox()).y
  for (const n of [10, 65, 1, 70]) {
    await setComposition('语'.repeat(n))
    assert.ok(Math.abs((await lastRow.boundingBox()).y - lastY) <= 1,
      'dictation moved the last message at length ' + n)
  }
  await dictation.send('Input.insertText', { text: '语音转写'.repeat(25) })
  await dictation.detach()
  await settle()
  assert.ok(await input.evaluate((el) => el.scrollHeight > el.clientHeight))
  assert.ok((await height()) > box.height)
  assert.ok(await chat.evaluate((el) => el.scrollHeight - el.clientHeight - el.scrollTop <= 1))
  assert.equal(await page.evaluate(() => window.scrollY), 0)
  await input.fill('test')
  await settle()
  assert.ok(Math.abs(await chat.evaluate((el) => el.scrollTop) - pinnedPosition) <= 1)
  await page.keyboard.type('x')
  await page.setViewportSize({ width: 390, height: 449 })
  await settle()
  assert.ok(Math.abs(await chat.evaluate((el) => el.scrollTop) - pinnedPosition) <= 1)
  await page.keyboard.press('Backspace')
  await page.setViewportSize({ width: 390, height: 450 })
  await settle()
  assert.ok(Math.abs(await chat.evaluate((el) => el.scrollTop) - pinnedPosition) <= 1)
  await page.keyboard.insertText('\n第二行')
  await settle()
  assert.ok(await chat.evaluate((el) => el.scrollHeight - el.clientHeight - el.scrollTop <= 1))
  // Showing a candidate strip once may move the last message out of its
  // way. Repeated toggles should not bounce it back and forth.
  await page.setViewportSize({ width: 390, height: 420 })
  await settle()
  const withCandidates = (await lastRow.boundingBox()).y
  for (const height of [450, 420, 450]) {
    await page.setViewportSize({ width: 390, height })
    await settle()
    assert.ok(Math.abs((await lastRow.boundingBox()).y - withCandidates) <= 1)
  }
  await input.fill('test')
  // Android Back closes the keyboard while the textarea can remain focused.
  await page.setViewportSize({ width: 390, height: 844 })
  await switcher.waitFor()
  assert.ok(await input.evaluate((el) => el === document.activeElement))
  assert.equal(await input.inputValue(), 'test')
  await openKeyboard()
  await page.setViewportSize({ width: 390, height: 844 })
  await switcher.waitFor()
  await input.fill('')
  await models.locator('b').tap()
  const efforts = page.getByRole('dialog', { name: '推理强度', exact: true })
  const changeModel = efforts.getByRole('button', { name: /^切换模型/ })
  const high = efforts.getByRole('button', { name: /^high$/i, pressed: true })
  await high.waitFor()
  assert.equal(await page.getByLabel('搜索模型').count(), 0)
  await snapshot('efforts')
  assert.ok(await input.evaluate((el) => el !== document.activeElement))
  await changeModel.tap()
  await page.getByLabel('搜索模型').fill('sol')
  await page.goBack()
  await high.waitFor()
  await changeModel.tap()
  assert.equal(await page.getByLabel('搜索模型').inputValue(), '')
  await page.getByLabel('返回推理强度').tap()
  await high.waitFor()
  await page.goBack()
  await page.getByRole('dialog').waitFor({ state: 'hidden' })
  await page.getByLabel('配置', { exact: true }).click()
  await page.getByText('剩余 76%').waitFor()
  await page.getByText('剩余 155K / 258.4K tokens').waitFor()
  await page.getByText('已用 40%').waitFor()
  assert.equal(await page.locator('.usage').getByText(/已用/).count(), 0)
  assert.deepEqual(
    await page.getByLabel('剩余额度', { exact: true }).evaluateAll((bars) => bars.map((b) => b.value)),
    [76, 59],
  )
  const resetCard = page.getByRole('button', { name: '重置卡 1 张' })
  const pill = await resetCard.boundingBox()
  const time = await page.getByText(/\d+:\d+ 重置$/).last().boundingBox()
  const meter = await page.getByLabel('剩余额度', { exact: true }).last().boundingBox()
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
  await page.getByLabel('关闭配置').click()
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
  // Both sheets replace the entire bar, including the settings tap target.
  const originalChat = page.url()
  const returnButton = page.getByRole('button', { name: '返回对话' })
  for (const trigger of [switcher, page.getByLabel('配置', { exact: true })]) {
    const { x, y, width, height } = await trigger.boundingBox()
    const tapBar = () => page.touchscreen.tap(x + width / 2, y + height / 2)
    await tapBar()
    await returnButton.waitFor()
    assert.deepEqual(await returnButton.boundingBox(), nav)
    await tapBar()
    await page.getByRole('dialog').waitFor({ state: 'hidden' })
    assert.equal(page.url(), originalChat)
    assert.equal(await input.inputValue(), '原会话草稿')
  }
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
  // Time and copy share the final line even on narrow screens and fenced code.
  assert.ok(await page.locator('.reply-meta').evaluateAll((groups) =>
    groups.length > 0 && groups.every((group) => {
      const time = group.querySelector('time').getBoundingClientRect()
      const icon = group.querySelector('svg').getBoundingClientRect()
      const button = group.querySelector('button').getBoundingClientRect()
      const edge = group.parentElement.getBoundingClientRect().right
      const block = group.previousElementSibling.lastElementChild
      const range = document.createRange()
      range.selectNodeContents(block)
      const last = block.matches('p')
        ? [...range.getClientRects()].at(-1)
        : block.getBoundingClientRect()
      const center = icon.y + icon.height / 2
      return center >= last.top && center <= last.bottom &&
        Math.abs(time.y + time.height / 2 - center) < 1 &&
        last.right <= time.left && time.right <= icon.left &&
        button.left <= edge && edge <= button.right && icon.right <= innerWidth
    }),
  ))
  await page.getByLabel('配置', { exact: true }).click()
  assert.equal(await page.getByText('搜索本次会话记录').count(), 0)
  await page.getByLabel('关闭配置').click()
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
  const trashButton = directories.getByLabel('删除目录 笔记本')
  await trashButton.tap()
  const trashDialog = page.getByRole('dialog', { name: '移到回收站' })
  await trashDialog.getByText('~/projects/示例/笔记本', { exact: true }).waitFor()
  await snapshot('confirm-trash')
  await trashDialog.getByText('取消').tap()
  await trashButton.tap()
  await trashDialog.getByText('确认移到回收站').tap()
  await directories.getByText(/已移到回收站/).waitFor()
  assert.equal(await trashButton.count(), 0)
  assert.equal(await directories.locator('[aria-current="true"]').count(), 0)
  await directories.getByRole('button', { name: 'photo-tools', exact: true }).tap()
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
  await changeModel.click()
  await page.getByText('GPT-6.2-Sol', { exact: true }).waitFor()
  await snapshot('models')
  await page.getByLabel('搜索模型').fill('sol')
  await page.getByText('GPT-6.2-Sol', { exact: true }).click()
  await page.getByRole('dialog').waitFor({ state: 'hidden' })
  assert.match(await models.innerText(), /6.2-sol.*high/is)
  await models.locator('span').click()
  await efforts.getByRole('button', { name: /^low$/i }).click()
  await page.getByRole('dialog').waitFor({ state: 'hidden' })
  await page.getByLabel('本机权限 · 工作区写入').tap()
  await page.getByRole('button', { name: /只读/ }).tap()
  await page.getByLabel('关闭权限模式').tap()
  await page.getByLabel('本机权限 · 下次 · 只读').waitFor()
  await page.goBack()
  await page.locator('[data-copy]').waitFor()
  assert.doesNotMatch(await models.innerText(), /6.2-sol/i)
  await switcher.click()
  await page.getByRole('button', { name: '管理项目' }).tap()
  const projectManager = page.getByRole('dialog', { name: '管理项目' })
  await projectManager.getByLabel('刷新项目').tap()
  const removeNote = projectManager.getByLabel('移除项目 口袋笔记')
  await removeNote.tap()
  const removeDialog = page.getByRole('dialog', { name: '移除项目' })
  await removeDialog.getByText('~/projects/口袋笔记', { exact: true }).waitFor()
  await removeDialog.getByText('取消').tap()
  await removeNote.tap()
  await removeDialog.getByText('确认移除项目').tap()
  const addNote = projectManager.getByLabel('添加已有目录 ~/projects/口袋笔记')
  await addNote.waitFor()
  assert.equal(await removeNote.count(), 0)
  await addNote.tap()
  await page.getByLabel('项目筛选').waitFor()
  assert.equal(await page.getByLabel('项目筛选').inputValue(), '口袋笔记')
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
  await page.locator('.queued').filter({ hasText: '排队消息' }).waitFor()
  await page.locator('.user').filter({ hasText: '排队消息' }).waitFor()
  await page.locator('.chat-bar').getByText('已完成').waitFor()
  assert.ok(
    requests
      .slice(n)
      .every(
        (r) =>
          r.method() === 'GET' &&
          !r.postData() &&
          r.url() === new URL('/demo/icon-192.png', page.url()).href,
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
  await changeModel.click()
  await page.getByText('GPT-6.1-Terra', { exact: true }).click()
  await page.getByRole('dialog').waitFor({ state: 'hidden' })
  await models.click()
  await efforts.getByRole('button', { name: /^medium$/i }).click()
  await page.getByRole('dialog').waitFor({ state: 'hidden' })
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
  let used = 6
  let compactState, releaseQueuedCompact
  let compactRequestId, compactCancels = 0
  const queuedCompactAck = new Promise((resolve) => { releaseQueuedCompact = resolve })
  let contextUsed = 100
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
    if (path === '/api/threads/' + targetId + '/context') return r.fulfill({ json: { used: contextUsed, limit: 400 } })
    if (path === '/api/compact') {
      assert.deepEqual(r.request().postDataJSON(), { id: targetId, turn: 't' })
      return queuedCompactAck.then(() => {
        compactState = 'queued'
        compactRequestId = crypto.randomUUID()
        return r.fulfill({ json: { status: compactState } })
      })
    }
    if (path === '/api/compact/cancel') {
      assert.equal(r.request().method(), 'POST')
      assert.deepEqual(r.request().postDataJSON(), { id: targetId, request: compactRequestId })
      compactCancels++
      compactState = undefined
      return r.fulfill({ json: { ok: true } })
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
          title: '手机端测试，长标题不能把状态和配置按钮挤出屏幕',
          state: 'active',
          project: 'example-project',
          turn: 't',
          latest: 't',
          compact: compactState,
          compactRequest: compactState === 'queued' ? compactRequestId : undefined,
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
  await manage.locator('.chat-bar').getByText('运行中', { exact: true }).tap()
  await manage.getByText('剩余 94%').waitFor()
  await manage.getByText('剩余 300 / 400 tokens').waitFor()
  const ring = manage.getByRole('meter', { name: '上下文已用比例' })
  assert.equal(await ring.getAttribute('aria-valuenow'), '25')
  const queueCompact = manage.getByLabel('压缩上下文 /compact')
  await queueCompact.click()
  await queueCompact.getByLabel('等待送达').waitFor()
  assert.equal(await manage.getByText(/正在压缩上下文/).count(), 0)
  releaseQueuedCompact()
  const settingsCancel = manage
    .getByRole('dialog')
    .getByRole('button', { name: '取消排队压缩' })
  await settingsCancel.waitFor()
  assert.doesNotMatch(await manage.locator('.context').innerText(), /会话空闲后自动压缩|可关闭页面/)
  // Cancel from the settings sheet, then queue again.
  await settingsCancel.click()
  await settingsCancel.waitFor({ state: 'detached' })
  assert.ok(await queueCompact.isEnabled())
  await queueCompact.click()
  await settingsCancel.waitFor()
  // Cancel from the chat hint, then queue again.
  await manage.getByLabel('关闭配置').click()
  await manage.getByRole('dialog').waitFor({ state: 'hidden' })
  const hintCancel = manage.locator('.compact-hint').getByLabel('取消排队压缩')
  const centers = await manage.locator('.working, .compact-hint, .compact-hint button')
    .evaluateAll(nodes => nodes.map(node => {
      const box = node.getBoundingClientRect()
      return box.y + box.height / 2
    }))
  assert.ok(Math.max(...centers) - Math.min(...centers) < 1)
  await hintCancel.click()
  await hintCancel.waitFor({ state: 'detached' })
  await manage.locator('.chat-bar').getByText('运行中', { exact: true }).tap()
  await queueCompact.click()
  await settingsCancel.waitFor()
  assert.equal(compactCancels, 2)
  await manage.getByRole('button', { name: '重置卡 2 张' }).click()
  await manage.getByText(/2 张卡暂未提供有效期/).waitFor()
  withCards = false
  used = 100
  contextUsed = 400
  await manage.getByLabel('刷新额度').click()
  await manage.getByText('剩余 0%').waitFor()
  await manage.getByText('已用 100%').waitFor()
  assert.equal(await ring.getAttribute('aria-valuenow'), '100')
  assert.equal(await manage.getByRole('button', { name: /重置卡/ }).count(), 0)
  withCards = true
  contextUsed = 0
  await manage.getByLabel('刷新额度').click()
  await manage.getByText('已用 0%').waitFor()
  assert.equal(await ring.getAttribute('aria-valuenow'), '0')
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
  await manage.getByLabel('关闭配置').click()
  await manage.getByRole('dialog').waitFor({ state: 'hidden' })
  const bar = manage.getByLabel('查看排队消息')
  await bar.getByText(/看一下这个文件/).waitFor()
  // Reopen the site root without in-memory state or a thread hash.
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
  // Simulate the toolbar retracting before the chat layout catches up.
  const staleHeight = await manage.addStyleTag({ content: 'main { height: 760px }' })
  await manage.setViewportSize({ width: 360, height: 816 })
  assert.ok(await manage.locator('.chat-bar').evaluate((nav) =>
    nav.contains(document.elementFromPoint(innerWidth / 2, innerHeight - 1)),
  ), 'chat navigation must cover the newly exposed bottom edge')
  await staleHeight.evaluate((style) => style.remove())
  await manage.setViewportSize({ width: 360, height: 760 })
  const composer = manage.getByLabel('消息', { exact: true })
  const tray = manage.locator('.tasks')
  const helper = tray.getByRole('button', { name: /子Agent.*1/ })
  await helper.click()
  await tray.getByText(/Codex CLI · 只读/).waitFor()
  const card = await tray.locator('section').boundingBox()
  assert.ok(card.y + card.height <= (await bar.boundingBox()).y)
  // A single task should fit without an extra scroll inside the card.
  assert.ok(await tray.locator('section').evaluate((el) => el.scrollHeight <= el.clientHeight))
  await tray.getByLabel('收起任务详情').click()
  assert.equal(await tray.locator('section').count(), 0)
  const unsent = '这一行输入文字应当能写到输入框的最右边，按钮在下面。'
  for (const width of [320, 390]) {
    await manage.setViewportSize({ width, height: 760 })
    // Let Chrome deliver the width change before simulating the keyboard.
    await manage.evaluate(() => new Promise((resolve) => requestAnimationFrame(resolve)))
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
    const sliders = await nav.getByLabel('配置').boundingBox()
    assert.ok(title.x > 0 && sliders.x + sliders.width < width)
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
  await manage.locator('input[type=file]').setInputFiles({
    name: '草稿.txt', mimeType: 'text/plain', buffer: Buffer.from('草稿'),
  })
  const draftFile = manage.getByLabel('移除 草稿.txt')
  await draftFile.waitFor()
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
  await queueSheet.waitFor({ state: 'hidden' })
  assert.equal(await composer.inputValue(), originalText)
  assert.ok(await composer.evaluate(el => el === document.activeElement))
  await manage.getByText('保留附件 · 说明.txt').waitFor()
  assert.ok(await draftFile.isHidden())
  const saveEdit = manage.getByRole('button', { name: '保存修改' })
  if (process.env.SHOTS)
    await manage.screenshot({ path: process.env.SHOTS + '/queue-edit.png' })
  await composer.fill('还没改完')
  assert.equal(await manage.evaluate(id => localStorage.getItem('draft.test.' + id), targetId), unsent)
  Object.assign(inbox[0], { text: '电脑上修改过的消息', version: 'a2' })
  await manage.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
  await manage.getByText(/原消息已变化或出队/).waitFor()
  assert.ok(await saveEdit.isDisabled())
  assert.equal(await composer.inputValue(), '还没改完')
  await manage.getByRole('button', { name: '取消', exact: true }).click()
  assert.equal(await composer.inputValue(), unsent)
  await draftFile.waitFor()
  await bar.click()
  await firstEntry.getByText('修改', { exact: true }).click()
  await queueSheet.waitFor({ state: 'hidden' })
  assert.equal(await composer.inputValue(), inbox[0].text)
  await composer.fill('先看改动')
  await saveEdit.click()
  await bar.getByText('先看改动').waitFor()
  assert.equal(await composer.inputValue(), unsent)
  await draftFile.click()
  await bar.click()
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
    ['edit', 'first', 'a2', 't'],
    ['cancel', 'second', 'b', 't'],
    ['steer', 'first', 'c', 't'],
  ])
  let releaseQueueSend
  const queueSendAck = new Promise((resolve) => { releaseQueueSend = resolve })
  await manage.route('**/api/send', async (r) => {
    const body = r.request().postDataJSON()
    assert.equal(body.mode, 'queue')
    await queueSendAck
    inbox.push({ id: body.request, version: body.text, text: body.text, files: [] })
    return r.fulfill({ json: { id: targetId, turn: 't' } })
  })
  await composer.fill('排队确认')
  await manage.getByRole('button', { name: '排队', exact: true }).click()
  const queuedCopy = manage.locator('.feed .user').filter({ hasText: '排队确认' })
  await queuedCopy.waitFor()
  assert.equal(await composer.inputValue(), '')
  releaseQueueSend()
  await bar.getByText('排队确认').waitFor()
  assert.equal(await queuedCopy.count(), 0)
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
  const formPage = await browser.newPage({
    viewport: { width: 320, height: 760 }, isMobile: true, hasTouch: true,
  })
  formPage.setDefaultTimeout(5000)
  const formThread = { id: targetId, state: 'active', turn: 'turn', latest: 'turn',
    project: 'example', title: '手机回答' }
  const messages = [{ id: 'turn/q', role: 'assistant', phase: 'final_answer',
    text: '请选择颜色\n- 蓝色\n- 绿色\n补充说明',
    questions: [{ title: '请选择颜色', options: ['蓝色', '绿色'] },
      { title: '补充说明', options: [] }] }]
  const replies = []
  let rejectSkip = false
  let formSocket
  await formPage.routeWebSocket('**/api/live/*', (socket) => { formSocket = socket })
  await formPage.route('**/api/config', (r) => r.fulfill({
    json: { projects: ['example'], scope: 'test', writable: true },
  }))
  await formPage.route('**/api/send', (r) => {
    if (rejectSkip) {
      rejectSkip = false
      return r.fulfill({ status: 409, json: { detail: '本次未发送' } })
    }
    replies.push(r.request().postDataJSON())
    return r.fulfill({ json: { id: targetId, turn: 'turn' } })
  })
  await formPage.route('**/api/threads/**', (r) =>
    r.fulfill({ json: { thread: formThread, items: messages } }))
  await formPage.goto('http://127.0.0.1:' + server.address().port + '/#/' + targetId)
  const answerButton = (name) => formPage.getByRole('button', { name, exact: true })
  const notes = formPage.getByLabel('补充说明', { exact: true })
  const ordinary = formPage.getByLabel('消息', { exact: true })
  await ordinary.fill('原来的草稿')
  await formPage.locator('input[type=file]').first().setInputFiles({
    name: 'draft.txt', mimeType: 'text/plain', buffer: Buffer.from('draft'),
  })
  await answerButton('蓝色').tap()
  assert.equal(await answerButton('蓝色').getAttribute('aria-pressed'), 'true')
  const insertAnswer = answerButton('插入本轮')
  assert.ok(await insertAnswer.isDisabled())
  await notes.fill('浅色')
  assert.equal(replies.length, 0)
  const lastUpdate = { id: 'turn/update', role: 'assistant', text: '后续进展\n'.repeat(40) }
  const notePosition = (await notes.boundingBox()).y
  messages.push(lastUpdate)
  formSocket.send(JSON.stringify(lastUpdate))
  await formPage.getByText(/后续进展/).waitFor()
  assert.ok(Math.abs((await notes.boundingBox()).y - notePosition) <= 1)
  await insertAnswer.evaluate((b) => { b.click(); b.click() })
  await formPage.getByText('已提交回答').waitFor()
  assert.equal(replies.length, 1)
  assert.equal(replies[0].mode, 'steer')
  assert.equal(replies[0].turn, 'turn')
  function formAnswers(index, key) {
    const [open, body, close] = replies[index].text.trim().split('\n')
    assert.equal(open, '<send_user_message_question_reply>')
    assert.equal(close, '</send_user_message_question_reply>')
    return JSON.parse(body).map((row, i) => {
      assert.equal(row.questionItemId, JSON.stringify(['request_user_input_async', key, i]))
      assert.equal(row.question, messages[0].questions[i].title)
      return row.answer
    })
  }
  assert.deepEqual(formAnswers(0, 'q'), ['蓝色', '浅色'])
  await formPage.locator('.user').getByText('1. 蓝色 2. 浅色').waitFor()
  assert.deepEqual(replies[0].attachments, [])
  assert.equal(await ordinary.inputValue(), '原来的草稿')
  await formPage.getByText('draft.txt').waitFor()
  const skip = answerButton('跳过')
  assert.equal(await skip.count(), 0)
  messages.pop()
  // A partial form can be skipped without sharing the selection or chat draft.
  messages[0] = { ...messages[0], id: 'turn/another-form' }
  formSocket.send(JSON.stringify(messages[0]))
  const partialChoice = formPage.locator('.questions').filter({ has: skip }).getByText('绿色')
  await partialChoice.tap()
  rejectSkip = true
  await skip.tap()
  await formPage.getByText('本次未发送').waitFor()
  assert.equal(await partialChoice.getAttribute('aria-pressed'), 'true')
  await skip.evaluate(b => { b.click(); b.click() })
  await formPage.getByText('已跳过').waitFor()
  assert.equal(replies.length, 2)
  assert.equal(replies[1].mode, 'steer')
  assert.equal(replies[1].turn, 'turn')
  assert.deepEqual(formAnswers(1, 'another-form'), Array(2).fill('跳过这份表单，不作选择。'))
  assert.deepEqual(replies[1].attachments, [])
  assert.equal(await ordinary.inputValue(), '原来的草稿')
  await formPage.getByText('draft.txt').waitFor()
  formThread.state = 'completed'
  delete formThread.turn
  await formPage.reload()
  await formPage.getByLabel('请选择颜色', { exact: true }).fill('红色')
  await notes.fill('深色')
  await answerButton('发送回答').tap()
  await formPage.getByText('已提交回答').waitFor()
  assert.equal(replies[2].mode, 'start')
  assert.deepEqual(formAnswers(2, 'another-form'), ['红色', '深色'])
  await formPage.reload()
  await skip.tap()
  await formPage.getByText('已跳过').waitFor()
  assert.equal(replies[3].mode, 'start')
  assert.equal(replies[3].text, replies[1].text)
  formThread.latest = 'other'
  await formPage.reload()
  await answerButton('绿色').tap()
  await notes.fill('浅色')
  await answerButton('填入输入框').tap()
  await skip.waitFor()
  assert.equal(await ordinary.inputValue(), '原来的草稿\n1. 绿色\n2. 浅色')
  assert.equal(replies.length, 4)
  // Read the submitted reply as a different client would, in a later turn.
  messages.push({ id: 'other/native', role: 'user', text: replies[2].text })
  await formPage.reload()
  await formPage.getByText('已提交回答').waitFor()
  assert.equal(await skip.count(), 0)
  assert.doesNotMatch(await formPage.locator('.feed').innerText(), /questionItemId/)
  messages[1].text = replies[3].text
  await formPage.reload()
  await formPage.getByText('已跳过').waitFor()
  assert.equal(await skip.count(), 0)
  await formPage.close()
  console.log('Mobile inline question choices, skipping, retries, draft and turn isolation OK')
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
  await custom.click()
  const fullAccessButton = permissionPanel.getByRole('button', { name: '全机访问', exact: true })
  await fullAccessButton.click()
  assert.equal(await fullAccessButton.getAttribute('aria-pressed'), 'true')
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
  await perms.getByLabel('配置', { exact: true }).click()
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
  await perms.getByLabel('关闭配置').click()
  await perms.getByRole('dialog').waitFor({ state: 'hidden' })
  for (const [name, sandbox, approval] of [
    ['代我审批', 'workspaceWrite', 'auto'],
    ['只读', 'readOnly', 'never'],
    ['完全访问', 'dangerFullAccess', 'never'],
  ]) {
    await permission('请求审批').click()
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
  const resting = { id: targetId, title: '空闲会话', project: 'sample', state: 'completed', model: 'prior', effort: 'high' }
  let compactions = 0, releaseCompact
  const holdCompact = new Promise((resolve) => { releaseCompact = resolve })
  let refreshUsage
  const held = new Promise((resolve) => { refreshUsage = resolve })
  let liveConnections = 0, failNextRead = false
  await idle.routeWebSocket('**/api/live/*', () => { liveConnections++ })
  await idle.route('**/api/**', async (r) => {
    const path = new URL(r.request().url()).pathname
    if (path === '/api/threads/' + targetId + '/context') {
      return r.fulfill({ json: { used: compactions ? 5000 : 300000, limit: 500000 } })
    }
    if (path === '/api/compact') {
      assert.equal(r.request().method(), 'POST')
      assert.deepEqual(r.request().postDataJSON(), { id: targetId, turn: 'original' })
      compactions++
      await holdCompact
      Object.assign(resting, { state: 'completed', turn: undefined, compact: 'completed' })
      return r.fulfill({ json: { status: 'completed' } })
    }
    if (path === '/api/send') throw new Error('Compaction must not send a chat message')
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
    if (failNextRead) {
      failNextRead = false
      return r.abort('connectionreset')
    }
    return r.fulfill({ json: { thread: resting, items: [{ id: 't/1', role: 'user', text: '空闲测试\n' }] } })
  })
  await idle.goto('http://127.0.0.1:' + server.address().port + '/#/' + targetId)
  await idle.getByText('空闲测试').waitFor()
  // A template space after the final newline would create a second line.
  assert.equal(await idle.locator('.user').textContent(), '空闲测试\n')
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
    await openPanel('配置')
    await idle.getByText('剩余 99%').waitFor()
    await hidePanel('配置')
    await openPanel('模型与推理强度')
    await idle.getByRole('button', { name: /^切换模型/ }).click()
    await idle.locator('.model-row').waitFor()
    await hidePanel('切换模型')
  }
  await toggle(true)
  await idle.clock.fastForward(300000)
  assert.deepEqual(counts, { config: 1, read: 2, usage: 1, models: 1, list: 2 })
  const priorMessage = await idle.getByText('空闲测试').elementHandle()
  const resumed = idle.waitForResponse((r) => r.url().includes(targetId))
  const projects = idle.waitForResponse((r) => r.url().endsWith('/api/config'))
  await toggle(false)
  await Promise.all([resumed, projects])
  assert.ok(await priorMessage.isVisible())
  assert.equal(counts.read, 3)
  assert.equal(counts.config, 2)
  const compose = idle.getByLabel('消息', { exact: true })
  await compose.fill('切回后保留')
  await toggle(true)
  await idle.evaluate(() => window.dispatchEvent(new Event('offline')))
  await idle.clock.fastForward(3000)
  failNextRead = true
  const recovered = idle.waitForResponse((r) => r.url().includes(targetId))
  await toggle(false)
  await recovered
  assert.equal(counts.read, 5)
  assert.equal(liveConnections, 3)
  assert.ok(await priorMessage.isVisible())
  assert.equal(await compose.inputValue(), '切回后保留')
  assert.equal(await idle.locator('.error').count(), 0)
  await compose.fill('')
  await openPanel('配置')
  await idle.getByText('剩余 99%').waitFor()
  refreshUsage()
  await idle.getByText('剩余 98%').waitFor()
  await idle.getByLabel('刷新额度').click()
  await idle.getByText('剩余 97%').waitFor()
  await hidePanel('配置')
  await idle.clock.fastForward(30 * 60000)
  await openPanel('模型与推理强度')
  await idle.getByRole('button', { name: /^切换模型/ }).click()
  await idle.locator('.model-row').waitFor()
  assert.equal(counts.models, 2)
  await idle.locator('.model-row').click()
  await idle.getByRole('dialog').waitFor({ state: 'hidden' })
  assert.match(await idle.locator('.model-trigger').innerText(), /model.*low/is)
  resting.latest = 'original'
  resting.sandbox = 'workspaceWrite'
  const contextDraft = idle.getByLabel('消息', { exact: true })
  await contextDraft.fill('还没写完')
  await toggle(false)
  await openPanel('配置')
  await idle.getByText('剩余 200K / 500K tokens').waitFor()
  const compactButton = idle.getByLabel('压缩上下文 /compact')
  await compactButton.click()
  const compactProgress = idle.getByRole('dialog').getByRole('status').filter({ hasText: '正在压缩上下文' })
  await compactProgress.waitFor()
  assert.ok(await compactButton.isDisabled())
  if (process.env.SHOTS)
    await idle.screenshot({ path: process.env.SHOTS + '/compact-settings.png' })
  await hidePanel('配置')
  await idle.locator('.working').getByText(/正在压缩上下文/).waitFor()
  assert.equal(await contextDraft.inputValue(), '还没写完')
  Object.assign(resting, { latest: 'compacted', state: 'active', turn: 'compacted', compact: 'running' })
  await idle.clock.fastForward(3100)
  await openPanel('配置')
  await compactProgress.waitFor()
  assert.ok(await compactButton.isDisabled())
  releaseCompact()
  await idle.getByText('剩余 495K / 500K tokens').waitFor()
  await idle.getByRole('status').filter({ hasText: '上下文已压缩' }).waitFor()
  await compactProgress.waitFor({ state: 'hidden' })
  await idle.getByText('已用 1%').waitFor()
  assert.equal(compactions, 1)
  await hidePanel('配置')
  assert.equal(await contextDraft.inputValue(), '还没写完')
  await idle.locator('.working').waitFor({ state: 'hidden' })
  delete resting.compact
  // A successful send can still be followed by a failed model request.
  const idleSend = idle.getByLabel('发送', { exact: true })
  let attempt = 0
  await idle.route('**/api/send', (r) => {
    attempt++
    if (attempt === 1) {
      Object.assign(resting, { latest: 'failed', state: 'failed', replyError: 'Codex 额度已用完。' })
      return r.fulfill({ json: { id: targetId, turn: resting.latest } })
    }
    if (attempt === 2) {
      failNextRead = true
      return r.abort('connectionfailed')
    }
    return r.fulfill({ status: 401, contentType: 'text/html', body: '<p>Sign in</p>' })
  })
  await idleSend.click()
  await idle.getByRole('alert').filter({ hasText: '额度已用完' }).waitFor()
  if (process.env.SHOTS)
    await idle.screenshot({ path: process.env.SHOTS + '/quota.png' })
  Object.assign(resting, { latest: 'quiet', turn: 'quiet', state: 'active', replyError: undefined,
    networkChecking: true, networkHint: '模型服务无法访问，正在连接 Astrill VPN…' })
  await toggle(false)
  await idle.getByRole('status').filter({ hasText: '正在连接 Astrill VPN' }).waitFor()
  Object.assign(resting, { state: 'failed', turn: undefined, networkHint: undefined,
    replyError: 'AI 回复失败。正在检查主机到模型服务的连接…' })
  await toggle(false)
  await idle.getByRole('alert').filter({ hasText: '正在检查主机' }).waitFor()
  Object.assign(resting, { networkChecking: false,
    replyError: 'AI 回复失败。Astrill VPN 已连接，主机已能访问模型服务。消息未自动重发。' })
  await idle.clock.fastForward(3500)
  await idle.getByRole('alert').filter({ hasText: '未自动重发' }).waitFor()
  assert.equal(attempt, 1)
  Object.assign(resting, { latest: 'new', turn: 'new', state: 'active', replyError: undefined, autoCompacting: true })
  await toggle(false)
  await idle.locator('.working').getByText(/正在压缩上下文/).waitFor()
  await idle.getByRole('alert').waitFor({ state: 'hidden' })
  Object.assign(resting, { state: 'completed', turn: undefined, autoCompacting: undefined })
  await toggle(false)
  await idle.locator('.working').waitFor({ state: 'hidden' })
  await compose.fill('断线时保留')
  await idleSend.click()
  await idle.getByText(/agentbox.*VPN/).waitFor()
  await idle.getByText(/发送结果未确认/).waitFor()
  assert.equal(await compose.inputValue(), '断线时保留')
  await idle.getByRole('button', { name: '重试', exact: true }).click()
  await idleSend.click()
  await idle.getByText(/重新登录/).waitFor()
  assert.equal(await idle.locator('.user').count(), 0)
  await idle.close()
  console.log('Idle, list, background, foreground, project, model and usage cache OK')
  const real = await browser.newPage({
    viewport: { width: 360, height: 780 },
    isMobile: true,
    permissions: ['clipboard-write', 'clipboard-read'],
  })
  real.setDefaultTimeout(7000)
  await real.clock.install()
  const thread = {
    id: '11111111-1111-4111-a111-111111111111',
    state: 'active',
    project: 'project',
    title: '断线恢复',
    model: 'gpt-6.2-sol',
    effort: 'low',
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
  let canSideChat = false
  let agentReads = 0
  let kimiExited = false
  let details = 0
  const pages = []
  let onReconnect
  let live,
    posts = 0,
    next = ''
  real.on('pageerror', (e) => errors.push(e.message))
  await real.routeWebSocket('**/api/live/*', (socket) => {
    live = socket
    onReconnect?.(socket)
  })
  let finishHistory
  const historyGate = new Promise((resolve) => {
    finishHistory = resolve
  })
  await real.route('**/api/**', async (r) => {
    if (r.request().method() !== 'GET') posts++
    const url = new URL(r.request().url())
    if (offline) return r.abort('internetdisconnected')
    if (url.pathname === '/api/models') return r.fulfill({ json: [
      { id: 'gpt-6.2-sol', name: 'GPT-6.2-Sol', efforts: ['low', 'high'], defaultEffort: 'low' },
      { id: 'gpt-6.3-astra', name: 'GPT-6.3-Astra', efforts: ['low', 'medium', 'high', 'xhigh'], defaultEffort: 'high' },
    ] })
    if (url.pathname === '/api/threads') return r.fulfill({ json: { threads: [thread] } })
    if (url.pathname.endsWith('/agent')) {
      const task = url.searchParams.get('task')
      if (task === 'report/one') {
        assert.equal(url.searchParams.get('turn'), 'turn')
        return r.fulfill({ json: {
          name: 'Flash', input: '检查报告', output: '报告已完成', status: 'completed',
        } })
      }
      if (task === 'batch/1/pair') {
        assert.equal(url.searchParams.get('turn'), 'turn')
        return r.fulfill({ json: {
          name: 'DeepSeek', input: '检查样式', output: '样式通过', status: 'completed',
        } })
      }
      if (task === 'proc/3-123/c') {
        if (kimiExited) return r.fulfill({ status: 404, json: { detail: '进程已结束或无法读取' } })
        return r.fulfill({ json: {
          name: 'k3.2-flash',
          info: 'Kimi Code',
          input: 'Kimi 会话输入',
          output: 'Kimi 会话输出',
          status: 'inProgress',
          kimiSession: true,
          lastUsage: { input: 12345, output: 678 },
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
        ? { projects: ['project'], writable: true, canSideChat, scope: 'test' }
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
  const chip = tasks.getByText('侧栏提问')
  const side = real.getByRole('dialog', { name: '侧栏提问' })
  const questions = []
  const sentChoices = []
  let socketSide
  const sideSettings = { model: 'gpt-6.3-astra', effort: 'medium' }
  const progressAt = await real.evaluate(() => new Date(2026, 0, 2, 8, 32).getTime())
  let sideSnapshot = {
    settings: sideSettings, running: true,
    replies: [{ id: 'a', text: '断线期间的进度', phase: 'commentary', completedAtMs: progressAt }],
  }
  await real.routeWebSocket('**/api/live/side/*', (socket) => {
    socketSide = socket
    const resume = new URL(socket.url()).searchParams.get('session')
    if (resume) assert.equal(resume, 'session-key')
    if (resume && !sideSnapshot) {
      socket.send(JSON.stringify({ error: '临时侧问已过期。' }))
      return
    }
    socket.send(JSON.stringify({
      ready: true, session: 'session-key', sequence: questions.length,
      ...(resume ? sideSnapshot : {}),
    }))
    let selected
    socket.onMessage((text) => {
      if (!text) return socket.send(JSON.stringify({ done: true, error: '侧问已停止。' }))
      if (text.startsWith('@')) {
        selected = JSON.parse(text.slice(1))
        return
      }
      questions.push(text)
      sentChoices.push(selected)
      if (selected || questions.length === 1) socket.send(JSON.stringify({ settings: selected || sideSettings }))
      selected = undefined
      socket.send(JSON.stringify({ id: 'a', delta: '正在分析' }))
    })
  })
  assert.equal(await chip.count(), 0)
  await real.getByRole('button', { name: '添加', exact: true }).click()
  await real.getByRole('button', { name: '侧栏提问' }).click()
  const sideModel = side.getByRole('button', { name: '侧栏模型与推理强度' })
  assert.equal(await side.locator('.composer').getByText('主对话', { exact: true }).count(), 0)
  assert.match(await sideModel.innerText(), /GPT-6.2-Sol.*medium/is)
  if (process.env.SHOTS) await real.screenshot({ path: process.env.SHOTS + '/side-picker.png' })
  await side.getByLabel('侧栏消息').fill('解释一下')
  assert.ok(await side.getByLabel('发送侧问').isDisabled())
  canSideChat = true
  await side.getByLabel('发送侧问').click({ timeout: 10000 })
  await side.getByText('正在分析').waitFor()
  assert.match(await sideModel.innerText(), /GPT-6.3-Astra.*medium/is)
  assert.equal(await chip.count(), 0)
  await side.getByLabel('折叠侧栏').click()
  await chip.getByLabel('正在回复').waitFor()
  await commands.waitFor()
  await agents.waitFor()
  const sideAnswer = '**独立回复**\n\n```js\nconst n = 1\n```'
  socketSide.send(JSON.stringify({
    id: 'a', text: sideAnswer, phase: 'final_answer', completedAtMs: progressAt - 4 * 60_000,
  }))
  socketSide.send(JSON.stringify({ done: true }))
  await chip.getByLabel('有新回复').waitFor()
  await chip.click()
  await side.locator('strong').getByText('独立回复').waitFor()
  assert.equal(await side.locator('time').innerText(), '08:28')
  await side.getByLabel('复制回复').click()
  await side.getByLabel('已复制回复').waitFor()
  assert.equal(await real.evaluate(() => navigator.clipboard.readText()), sideAnswer)
  await side.locator('button[data-copy]').click()
  await side.getByText('已复制', { exact: true }).waitFor()
  assert.equal(await real.evaluate(() => navigator.clipboard.readText()), 'const n = 1\n')
  await side.getByLabel('返回主对话').click()
  await chip.click()
  await side.getByLabel('侧栏消息').fill('追问')
  const sideEffort = real.getByRole('dialog', { name: '推理强度' })
  await sideModel.click()
  await sideEffort.getByRole('button', { name: /^medium$/i, pressed: true }).waitFor()
  if (process.env.SHOTS) await real.screenshot({ path: process.env.SHOTS + '/side-efforts.png' })
  await sideEffort.getByRole('button', { name: /^xhigh$/i }).click()
  await sideEffort.waitFor({ state: 'hidden' })
  assert.equal(await side.getByLabel('侧栏消息').inputValue(), '追问')
  await side.getByLabel('发送侧问').click()
  await side.getByText('正在分析').waitFor()
  const xhigh = { model: 'gpt-6.3-astra', effort: 'xhigh' }
  assert.deepEqual(sentChoices, [undefined, xhigh])
  const sideQueue = side.getByLabel('查看排队消息')
  for (const text of ['问题一', '问题二', '删除我']) {
    if (text === '问题二') {
      await sideModel.click()
      await sideEffort.getByText('切换模型').click()
      await real.getByRole('button', { name: 'GPT-6.2-Sol' }).click()
      await real.getByLabel('搜索模型').waitFor({ state: 'hidden' })
      assert.match(await sideModel.innerText(), /GPT-6.2-Sol.*low/is)
    }
    await side.getByLabel('侧栏消息').fill(text)
    await side.getByRole('button', { name: '排队', exact: true }).click()
  }
  const sideInput = side.getByLabel('侧栏消息')
  await sideInput.fill('下一条侧问草稿')
  await sideQueue.click()
  const queuePanel = real.getByRole('dialog', { name: '排队消息' })
  await queuePanel.getByText('上移').nth(1).click()
  await queuePanel.getByText('修改').first().click()
  await queuePanel.waitFor({ state: 'hidden' })
  assert.equal(await sideInput.inputValue(), '问题二')
  assert.ok(await sideInput.evaluate(el => el === document.activeElement))
  await sideInput.fill('问题二修改')
  if (process.env.SHOTS) await real.screenshot({ path: process.env.SHOTS + '/side-edit.png' })
  await side.getByText('保存修改').click()
  await sideQueue.getByText('问题二修改').waitFor()
  assert.equal(await sideInput.inputValue(), '下一条侧问草稿')
  await sideInput.fill('')
  await sideQueue.click()
  await queuePanel.waitFor()
  if (process.env.SHOTS) await real.screenshot({ path: process.env.SHOTS + '/side-manage.png' })
  real.once('dialog', (d) => d.accept())
  await queuePanel.getByText('删除', { exact: true }).last().click()
  await queuePanel.getByText('删除我').waitFor({ state: 'hidden' })
  await real.goBack()
  await sideQueue.getByText('问题二修改').waitFor()
  assert.deepEqual(questions, ['=解释一下', '=追问'])
  await socketSide.close({ code: 1012 })
  await side.getByText('断线期间的进度').waitFor()
  assert.match(await sideModel.innerText(), /GPT-6.2-Sol.*low/is)
  // A recent final answer already gave the reader a time reference.
  assert.deepEqual(await side.locator('time').allInnerTexts(), ['08:28'])
  assert.equal(await side.getByText('正在分析').count(), 0)
  assert.deepEqual(questions, ['=解释一下', '=追问'])
  await side.getByLabel('折叠侧栏').click()
  socketSide.send(JSON.stringify({ id: 'a', text: '恢复后的结果' }))
  socketSide.send(JSON.stringify({ done: true }))
  await chip.click()
  await side.getByText('正在分析').waitFor()
  assert.deepEqual(questions, ['=解释一下', '=追问', '=问题二修改'])
  assert.deepEqual(sentChoices[2], { model: 'gpt-6.2-sol', effort: 'low' })
  assert.equal(await side.getByText('恢复后的结果').count(), 1)
  if (process.env.SHOTS) await real.screenshot({ path: process.env.SHOTS + '/side-queue.png' })
  await side.getByLabel('停止侧问').click()
  await side.getByText('侧问已停止。').waitFor()
  assert.equal(questions.length, 3)
  await side.getByText('继续发送排队消息').click()
  await side.locator('.chat-row').getByText('问题一', { exact: true }).waitFor()
  await side.getByText('正在分析').nth(1).waitFor()
  assert.equal(questions.at(-1), '=问题一')
  assert.deepEqual(sentChoices[3], xhigh)
  await side.getByLabel('侧栏消息').fill('下一问')
  await side.getByRole('button', { name: '排队', exact: true }).click()
  // Reconnecting may drain the queue while an edit is still open.
  await sideInput.fill('保留侧问草稿')
  await sideQueue.click()
  await queuePanel.getByText('修改').click()
  await queuePanel.waitFor({ state: 'hidden' })
  await sideInput.fill('尚未保存的修改')
  sideSnapshot = { running: false, replies: [{
    id: 'a', text: '离线时已答完', phase: 'commentary', completedAtMs: progressAt + 30 * 60_000,
  }] }
  await socketSide.close({ code: 1012 })
  await side.getByText('离线时已答完').waitFor()
  assert.deepEqual(await side.locator('time').allInnerTexts(), ['08:28', '09:02'])
  await side.getByText('正在分析').nth(1).waitFor()
  assert.deepEqual(questions.slice(3), ['=问题一', '=下一问'])
  await side.getByText(/原消息已变化或出队/).waitFor()
  assert.equal(await sideInput.inputValue(), '尚未保存的修改')
  assert.ok(await side.getByText('保存修改').isDisabled())
  await side.getByRole('button', { name: '取消', exact: true }).click()
  assert.equal(await sideInput.inputValue(), '保留侧问草稿')
  await side.getByLabel('侧栏消息').fill('保留问题')
  await side.getByRole('button', { name: '排队', exact: true }).click()
  await side.getByLabel('侧栏消息').fill('保留草稿')
  sideSnapshot = null
  await socketSide.close({ code: 1012 })
  await side.getByText(/临时侧问已过期/).waitFor()
  assert.equal(await side.getByLabel('侧栏消息').inputValue(), '保留草稿')
  assert.equal(questions.length, 5)
  await side.getByText('继续发送排队消息').click()
  await side.getByText('正在分析').nth(2).waitFor()
  assert.equal(questions.at(-1), '=保留问题')
  await side.getByLabel('关闭侧栏').click()
  await side.waitFor({ state: 'hidden' })
  assert.match(await real.getByLabel('模型与推理强度', { exact: true }).innerText(), /GPT-6.2-Sol.*low/is)
  await real.getByRole('button', { name: '添加', exact: true }).click()
  await real.getByRole('button', { name: '侧栏提问' }).click()
  assert.match(await sideModel.innerText(), /medium/i)
  await side.getByLabel('关闭侧栏').click()
  await side.waitFor({ state: 'hidden' })
  assert.equal(await chip.count(), 0)
  assert.equal(await real.locator('.feed').getByText('独立回复').count(), 0)
  // Desktop turns may expose only the task list until a command finishes.
  const agentLines = real.locator('.feed .tool-line[aria-haspopup="dialog"]')
  const cliLine = agentLines.filter({ hasText: 'DeepSeek-Flash' })
  await cliLine.getByText('进行中').waitFor()
  assert.ok(await cliLine.evaluate(row => {
    const title = row.querySelector('.summary').getBoundingClientRect()
    const arrow = row.querySelector('svg:last-child').getBoundingClientRect()
    const status = row.querySelector('small').getBoundingClientRect()
    return Math.abs(arrow.left - title.right - parseFloat(getComputedStyle(row).columnGap)) < 1 &&
      arrow.right <= status.left
  }))
  await agentLines.filter({ hasText: 'gpt-6' }).getByText('进行中').waitFor()
  assert.equal(await agentLines.count(), 2)
  // A later reply must stay below the running agents, both live and after sync.
  const progress = {
    id: 'initial/progress', role: 'assistant', phase: 'commentary',
    text: '继续检查', completedAtMs: progressAt,
  }
  live.send(JSON.stringify(progress))
  await real.getByText(progress.text).waitFor()
  const progressRow = real.locator('article').filter({ hasText: progress.text })
  assert.equal(await progressRow.locator('time').innerText(), '08:32')
  assert.equal(await progressRow.getByLabel('复制回复').count(), 0)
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
  assert.equal(await progressRow.locator('time').innerText(), '08:32')
  if (process.env.SHOTS) await real.screenshot({ path: process.env.SHOTS + '/progress-time.png' })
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
  const panel = tasks.locator('section')
  const fourRows = await panel.boundingBox()
  await commands.click()
  assert.ok(Math.abs((await panel.boundingBox()).height - fourRows.height) < 1)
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
  assert.ok((await panel.boundingBox()).height < fourRows.height)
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
  thread.tasks = [
    { id: 'proc/3-123/c', name: 'k3.2-flash', info: 'Kimi Code', parentId: 'proc/2-123/c' },
    { id: 'proc/1-123/c', name: 'DeepSeek' },
    { id: 'proc/2-123/c', name: 'Kimi Code', parentId: 'proc/1-123/c' },
  ].map(task => ({ ...task, terminalId: 'c', agent: true }))
  await real.clock.fastForward(3100)
  await tasks.getByRole('button', { name: /Bash/ }).waitFor({ state: 'hidden' })
  const nested = tasks.getByRole('button', { name: /子Agent.*3/ })
  const chatLayout = () => real.evaluate(() => [
    document.querySelector('footer').offsetHeight,
    document.querySelector('.feed').scrollTop,
  ])
  const collapsedLayout = await chatLayout()
  await nested.click()
  assert.deepEqual(await tasks.locator('.entry strong').allInnerTexts(),
    ['DeepSeek', 'Kimi Code', 'k3.2-flash'])
  const agentOffsets = await tasks.locator('.entry strong').evaluateAll(nodes =>
    nodes.map(node => node.getBoundingClientRect().left))
  assert.ok(agentOffsets[0] < agentOffsets[1] && agentOffsets[1] < agentOffsets[2])
  await tasks.locator('.entry').last().click()
  await agentPage.getByText('k3.2-flash').waitFor()
  const kimiDetail = await agentPage.innerText()
  assert.match(kimiDetail, /Kimi Code/)
  assert.match(kimiDetail, /运行中/)
  assert.match(kimiDetail, /Kimi 会话输入/)
  assert.match(kimiDetail, /Kimi 会话输出/)
  assert.match(kimiDetail, /最近一次调用.*输入\s*12,?345.*输出\s*678\s*tokens/)
  const kimiWorking = agentPage.getByRole('status')
  assert.equal(await kimiWorking.innerText(), '工作中')
  assert.equal(await kimiWorking.evaluate(el => el.getAnimations().length), 0)
  kimiExited = true
  await real.clock.fastForward(3100)
  await agentPage.getByText('已结束', { exact: true }).waitFor()
  assert.equal(await kimiWorking.count(), 0)
  await agentPage.getByText('Kimi 会话输出').waitFor()
  await agentPage.getByLabel('关闭子Agent 详情').click()
  await agentPage.waitFor({ state: 'hidden' })
  thread.tasks.push(...Array.from({ length: 6 }, (_, i) => ({
    ...thread.tasks[0], id: 'proc/' + (4 + i) + '-123/c',
  })))
  await real.clock.fastForward(3100)
  await tasks.getByRole('button', { name: /子Agent.*9/ }).waitFor()
  assert.deepEqual(await chatLayout(), collapsedLayout)
  assert.equal(await panel.evaluate(el => {
    const bottom = el.getBoundingClientRect().bottom
    return [...el.children].filter(row => row.getBoundingClientRect().bottom <= bottom).length
  }), 5)
  await panel.locator('.entry').last().scrollIntoViewIfNeeded()
  assert.ok(await panel.evaluate(el => el.scrollTop > 0))
  await tasks.getByLabel('收起任务详情').click()
  assert.deepEqual(await chatLayout(), collapsedLayout)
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
  const compactPreview = {
    id: 'turn/compact', role: 'activity', text: '压缩上下文',
    compacting: true, status: 'inProgress',
  }
  live.send(JSON.stringify(compactPreview))
  await real.locator('.working').getByText(/正在压缩上下文/).waitFor()
  assert.ok(await real.getByLabel('停止', { exact: true }).isEnabled())
  if (process.env.SHOTS)
    await real.screenshot({ path: process.env.SHOTS + '/compacting.png' })
  live.send(JSON.stringify({ ...compactPreview, compacting: false, status: 'completed' }))
  await real.locator('.working').getByText(/运行中/).waitFor()
  // Recover when the socket misses the completion but polling still works.
  live.send(JSON.stringify({ ...compactPreview, id: 'turn/compact2' }))
  await real.locator('.working').getByText(/正在压缩上下文/).waitFor()
  await real.clock.fastForward(3000)
  await real.locator('.working').getByText(/运行中/).waitFor()
  live.send(JSON.stringify({
    cursor: 'first', item: { id: 'turn/m', role: 'assistant', text: '部分' },
  }))
  await real.getByText('部分', { exact: true }).waitFor()
  const resumedSocket = new Promise((resolve) => {
    onReconnect = resolve
  })
  await real.evaluate(() => {
    Object.defineProperty(document, 'hidden', { value: true, configurable: true })
    document.dispatchEvent(new Event('visibilitychange'))
    delete document.hidden
    document.dispatchEvent(new Event('visibilitychange'))
  })
  assert.equal(new URL((await resumedSocket).url()).searchParams.get('since'), 'first')
  live.send(JSON.stringify({ base: 'first', cursor: 'second', append: '回复' }))
  await real.getByText('部分回复', { exact: true }).waitFor()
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
      completedAtMs: await real.evaluate(() => new Date(2026, 0, 2, 9, 5).getTime()),
      agentReports: ['one', 'two'].map(id => ({
        id: 'turn/report/' + id, role: 'activity', text: '任务 ' + id,
        agentId: 'report/' + id, status: 'completed',
      })),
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
  const completedReply = real.locator('article').filter({ hasText: '完整回复' })
  await completedReply.getByLabel('复制回复').waitFor()
  assert.equal(await completedReply.locator('time').innerText(), '09:05')
  await real.locator('.working').getByText(/正在回复 · 1 分/).waitFor()
  assert.equal(await real.getByText('完整回复').count(), 1)
  assert.equal(await real.getByText('迟到的旧回复').count(), 0)
  thread.state = 'completed'
  await real.clock.fastForward(3000)
  await real.locator('.chat-bar').getByText('已完成').waitFor()
  assert.equal(await real.locator('.working').count(), 0)
  assert.deepEqual(await real.locator('.markdown').allInnerTexts(), ['继续检查', '完整回复'])
  await real.getByText('子Agent · 2 项任务').click()
  await real.getByText('任务 one', { exact: false }).click()
  await agentPage.getByText('报告已完成').waitFor()
  await agentPage.getByLabel('关闭子Agent 详情').click()
  await agentPage.waitFor({ state: 'hidden' })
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
  // Compare the same row before and after paging, including when virtualized.
  const anchorY = (scroll = false) => feed.evaluate((el, move) => {
    if (move) el.scrollTop = 180
    return document.getElementById('message-past-1/7').getBoundingClientRect().top
  }, scroll)
  const offset = await anchorY(true)
  await real.getByText('记录 3-44', { exact: true }).waitFor()
  const after = await anchorY()
  assert.ok(Math.abs(after - offset) <= 1, `reading position moved from ${offset} to ${after} on prepend`)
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
  let sends = 0, reads = 0, indexed = false, firstRequest = ''
  let releaseFirstSend
  const firstSendAck = new Promise((resolve) => { releaseFirstSend = resolve })
  await fresh.routeWebSocket('**/api/live/*', () => {})
  await fresh.route('**/api/**', async (r) => {
    const path = new URL(r.request().url()).pathname
    if (path === '/api/config')
      return r.fulfill({ json: { projects: ['project', 'other'], writable: true, scope: 'fresh', canSetPermissions: true } })
    if (path === '/api/threads') return r.fulfill({ json: { threads: [prior] } })
    if (path === '/api/send') {
      const body = r.request().postDataJSON()
      sends++
      if (sends === 1) {
        firstRequest = body.request
        await firstSendAck
      }
      return r.fulfill({ json: { id: created.id, turn: 'first' } })
    }
    if (path.endsWith(created.id)) {
      if (++reads === 1) return r.fulfill({ status: 503 })
      if (!indexed) return r.fulfill({ status: 404, json: { detail: '当前账号下找不到该会话' } })
      return r.fulfill({ json: { thread: created, items: [{ id: 'first/u', clientId: firstRequest, role: 'user', text: '第一条消息' }] } })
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
  const firstPreview = fresh.locator('.feed .user').filter({ hasText: '第一条消息' })
  await firstPreview.waitFor()
  assert.equal(await fresh.getByLabel('消息', { exact: true }).inputValue(), '')
  const firstPayload = (await firstSend).postDataJSON()
  assert.deepEqual(firstPayload.choice, { model: prior.model, effort: prior.effort })
  assert.equal(firstPayload.project, 'other')
  assert.equal(firstPayload.sandbox, prior.sandbox)
  assert.equal(firstPayload.approval, prior.approval)
  releaseFirstSend()
  // A transient gateway error and a lagging account list can follow a
  // successful send. Keep showing the same message until the next poll.
  const syncingNew = fresh.getByRole('status').filter({ hasText: '同步新会话' })
  const connectionAlert = fresh.locator('main > [role="alert"]')
  await syncingNew.or(connectionAlert).first().waitFor()
  assert.equal(await connectionAlert.count(), 0)
  assert.equal(await firstPreview.count(), 1)
  indexed = true
  await fresh.locator('.chat-bar').getByText(created.title, { exact: true }).waitFor()
  await syncingNew.waitFor({ state: 'hidden' })
  assert.equal(sends, 1)
  assert.equal(await firstPreview.count(), 1)
  assert.equal(new URL(fresh.url()).hash, '#/' + created.id)
  assert.equal(await fresh.evaluate(() => localStorage.getItem('last.fresh')), created.id)
  await fresh.getByLabel('切换会话', { exact: true }).click()
  await fresh.getByText('新建', { exact: true }).click()
  await fresh.getByLabel('本机权限 · 完全访问', { exact: true }).waitFor()
  const freshInput = fresh.getByLabel('消息', { exact: true })
  await freshInput.fill('沿用完全访问')
  const inheritedSend = fresh.waitForRequest('**/api/send')
  await fresh.getByLabel('发送', { exact: true }).click()
  const inherited = (await inheritedSend).postDataJSON()
  assert.equal(inherited.sandbox, created.sandbox)
  assert.equal(inherited.approval, created.approval)
  await fresh.locator('.chat-bar').getByText(created.title, { exact: true }).waitFor()
  assert.equal(sends, 2)
  await fresh.getByLabel('切换会话', { exact: true }).click()
  await fresh.getByText('新建', { exact: true }).click()
  await freshInput.waitFor()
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
    if (step === 'append') {
      assert.equal(r.request().headers()['x-page-append'], '1')
      assert.equal(version, 'two')
      return r.fulfill({
        json: {
          thread: { ...known, state: 'active' }, base: 'two', version: 'three',
          patch: [0, { index: 1, append: '，补齐了😀' }],
        },
      })
    }
    assert.equal(version, step === 'denied' ? 'three' : 'two')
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
  step = 'append'
  await cached.clock.fastForward(3000)
  await cached.getByText('更新后的回复，补齐了😀', { exact: true }).waitFor()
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
  const root = new URL('/', cached.url()).href
  await cached.close()
  const phone = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true })
  phone.setDefaultTimeout(6000)
  phone.on('pageerror', (e) => errors.push(e.message))
  await phone.routeWebSocket('**/api/live/*', () => {})
  const phoneOther = { ...other, state: 'completed', latest: 'older', unreadRevision: 'r1' }
  const readMarks = [], sent = []
  let releasePhoneSend
  const phoneSendAck = new Promise((resolve) => { releasePhoneSend = resolve })
  let identityKey = 'phone'
  await phone.route('**/api/**', async (r) => {
    const u = new URL(r.request().url())
    if (u.pathname === '/api/config') return r.fulfill({ json: {
      projects: ['project', 'other'], writable: true, scope: identityKey,
    } })
    if (u.pathname === '/api/threads') {
      const full = u.searchParams.get('fullText')
      return r.fulfill({ json: { threads: full
        ? [{ ...phoneOther, snippet: '正文里才有的望远镜' }] : [known, phoneOther] } })
    }
    if (u.pathname === '/api/read-state') {
      readMarks.push(r.request().postDataJSON())
      return r.fulfill({ json: { marked: true } })
    }
    if (u.pathname === '/api/send') {
      sent.push(r.request().postDataJSON().text)
      await phoneSendAck
      return r.fulfill({ json: { id: known.id, turn: 'latest' } })
    }
    if (u.pathname.endsWith(phoneOther.id)) {
      const older = u.searchParams.get('cursor')
      return r.fulfill({ json: { thread: phoneOther, items: older
        ? [{ ...answer, id: 'older/old', text: '找到了望远镜原文' }] : [answer],
        next: older ? '' : 'previous' } })
    }
    return r.fulfill({ json: { thread: { ...known, latest: 'recent' }, items: [answer] } })
  })
  const editor = phone.getByLabel('消息', { exact: true })
  const phoneList = phone.getByLabel('切换会话', { exact: true })
  const phoneUrl = root + '#/' + known.id
  await phone.goto(phoneUrl)
  await editor.fill('未发的文字😀')
  await phone.reload()
  await phone.getByText('旧的回复').waitFor()
  assert.equal(await editor.inputValue(), '未发的文字😀')
  await phoneList.click()
  await phone.getByLabel('未读', { exact: true }).waitFor()
  await phone.getByRole('searchbox').fill('望远镜')
  await phone.getByText('跨会话全文搜索').click()
  const marked = phone.waitForResponse((r) => r.url().endsWith('/api/read-state'))
  await phone.locator('.snippet').getByText('望远镜', { exact: true }).click()
  await phone.getByText('找到了望远镜原文').waitFor()
  await marked
  assert.deepEqual(readMarks, [{ id: phoneOther.id, revision: 'r1' }])
  await phoneList.click()
  await phone.getByRole('searchbox').fill('')
  await phone.locator('.row').filter({ hasText: known.title }).waitFor()
  assert.equal(await phone.getByLabel('未读', { exact: true }).count(), 0)
  await phone.locator('.row').filter({ hasText: known.title }).click()
  await phone.getByLabel('发送', { exact: true }).click()
  await phone.locator('.feed .user').filter({ hasText: '未发的文字😀' }).waitFor()
  assert.equal(await editor.inputValue(), '')
  releasePhoneSend()
  await phone.waitForFunction(() => {
    const field = document.querySelector('.composer textarea')
    return field && !field.readOnly && !field.value
  })
  assert.deepEqual(sent, ['未发的文字😀'])
  await phone.reload()
  await phone.getByText('旧的回复').waitFor()
  assert.equal(await editor.inputValue(), '')
  await editor.fill('身份隔离')
  identityKey = 'changed'
  await phone.reload()
  await phone.getByText('旧的回复').waitFor()
  assert.equal(await editor.inputValue(), '')
  await phoneList.click()
  await phone.getByText('新建', { exact: true }).click()
  await editor.fill('新建草稿')
  await phone.reload()
  await phone.getByLabel('工作目录', { exact: true }).waitFor()
  assert.equal(await editor.inputValue(), '新建草稿')
  await phone.close()
  console.log('Native receipts, scoped drafts and cross-thread search OK')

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
  const restarting = await context.newPage()
  restarting.setDefaultTimeout(5000)
  let configAttempts = 0
  await restarting.route('**/api/config', (r) => ++configAttempts === 1
    ? r.abort('connectionreset')
    : r.fulfill({ json: { projects: ['sample'], scope: 'restart', writable: true } }))
  await restarting.routeWebSocket('**/api/live/*', () => {})
  await restarting.route('**/api/threads/**', (r) =>
    r.fulfill({ json: { thread: known, items: [answer] } }))
  await restarting.goto(root + '#/' + known.id)
  await restarting.getByText('旧的回复').waitFor()
  assert.equal(configAttempts, 2)
  await restarting.close()
  await context.close()
  console.log('Parallel startup, retry and config denial OK')
  // A minimal local RFB handshake exercises noVNC without touching a real desktop.
  const desktop = await browser.newPage({
    viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true,
  })
  desktop.setDefaultTimeout(6000)
  desktop.on('pageerror', (e) => errors.push(e.message))
  await desktop.route('**/api/config', (route) => route.fulfill({
    json: { projects: ['test'], writable: true, canDesktop: true, scope: 'desktop' },
  }))
  const events = []
  await desktop.routeWebSocket('**/api/live/desktop', (ws) => {
    const handshake = [
      Buffer.from([1, 1]), Buffer.alloc(4),
      // 1600 × 1000, 32-bit true color, no name.
      Buffer.from([6, 64, 3, 232, 32, 24, 0, 1, 0, 255, 0, 255, 0, 255, 16, 8, 0, 0, 0, 0, 0, 0, 0, 0]),
    ]
    ws.onMessage((message) => {
      if (handshake.length) ws.send(handshake.shift())
      else if (typeof message === 'string') {
        events.push(message)
        ws.send('typed')
      } else if ([4, 5].includes(message[0])) events.push(message)
    })
    ws.send(Buffer.from('RFB 003.008\n'))
  })
  await desktop.goto(root + '#/new')
  // noVNC checks only the immediate prototype. Playwright adds an empty
  // subclass to its mock socket, so use the mock itself on this test page.
  await desktop.evaluate(() => {
    if (!Object.hasOwn(WebSocket.prototype, 'send'))
      window.WebSocket = Object.getPrototypeOf(WebSocket)
    // Opening a desktop must work even when the mobile decoder probe hangs.
    window.VideoDecoder = class {
      static isConfigSupported() { return new Promise(() => {}) }
    }
  })
  const mainDraft = desktop.getByLabel('消息', { exact: true })
  await mainDraft.fill('保留主对话草稿')
  await desktop.getByLabel('添加', { exact: true }).tap()
  const addMenu = desktop.getByRole('dialog', { name: '添加', exact: true })
  const backToMenu = addMenu.getByRole('button', { name: '返回菜单' })
  await backToMenu.waitFor()
  const fileOption = await addMenu.getByText('添加文件').boundingBox()
  const sideOption = await addMenu.getByText('侧栏提问').boundingBox()
  assert.ok((await addMenu.getByText('远程桌面').boundingBox()).y < sideOption.y)
  assert.ok(sideOption.y < fileOption.y)
  assert.ok((await backToMenu.boundingBox()).y >= fileOption.y + fileOption.height)
  await backToMenu.tap()
  await addMenu.waitFor({ state: 'hidden' })
  assert.equal(await mainDraft.inputValue(), '保留主对话草稿')
  await desktop.getByLabel('添加', { exact: true }).tap()
  await desktop.getByRole('button', { name: '远程桌面' }).tap()
  const remote = desktop.getByRole('dialog', { name: '远程桌面' })
  const field = remote.getByLabel('桌面键盘输入')
  const showKeys = remote.getByLabel('打开键盘')
  const hideKeys = remote.getByLabel('收起键盘')
  await field.waitFor()
  assert.equal(await remote.getByLabel('平移').count(), 0)
  const enterFull = remote.getByLabel('进入全屏')
  const exitFull = remote.getByLabel('退出全屏')
  const canvas = remote.locator('canvas')
  await desktop.setViewportSize({ width: 844, height: 390 })
  await enterFull.tap()
  await exitFull.waitFor()
  await settle(desktop)
  assert.ok(await remote.evaluate(dialog => {
    const target = document.fullscreenElement
    return target !== dialog && dialog.contains(target) && target.contains(dialog.querySelector('canvas'))
  }))
  assert.equal(await remote.locator('header').isVisible(), false)
  await desktop.waitForFunction(() =>
    Math.abs(document.querySelector('dialog canvas').getBoundingClientRect().height - innerHeight) < 1)
  await exitFull.tap()
  await enterFull.waitFor()
  assert.ok(await desktop.evaluate(() => !document.fullscreenElement))
  await desktop.setViewportSize({ width: 390, height: 844 })
  await enterFull.tap()
  await exitFull.waitFor()
  await settle(desktop)
  const desktopTouch = await desktop.context().newCDPSession(desktop)
  const gestureDesktop = async (...points) => {
    for (const [i, [center, r]] of points.entries()) {
      await desktopTouch.send('Input.dispatchTouchEvent', {
        type: i ? 'touchMove' : 'touchStart',
        touchPoints: [center - r, center + r].map((x, id) => ({ x, y: 398, id })),
      })
    }
    // Pause with both fingers down so noVNC can finish classifying the gesture.
    await desktop.waitForTimeout(100)
    await desktopTouch.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
    await settle(desktop)
  }
  const fit = await canvas.boundingBox()
  await gestureDesktop([155, 40], [155, 60], [155, 90], [155, 120])
  const enlarged = await canvas.boundingBox()
  assert.ok(enlarged.width > fit.width * 2.9)
  await gestureDesktop([155, 50], [175, 50], [205, 50])
  const shifted = await canvas.boundingBox()
  assert.ok(Math.abs(shifted.x - enlarged.x - 50) < 2)
  assert.equal(await desktop.evaluate(() => visualViewport.scale), 1)
  assert.deepEqual(events, [])
  await desktop.touchscreen.tap(205, 398)
  await showKeys.tap()
  assert.ok(await field.evaluate(el => el === document.activeElement))
  await desktopTouch.send('Input.imeSetComposition', { text: 'zhuo', selectionStart: 4, selectionEnd: 4 })
  await settle(desktop)
  assert.ok(events.every(msg => msg[0] === 5))
  await desktopTouch.send('Input.insertText', { text: '桌面文字' })
  await desktop.keyboard.type('a')
  await desktop.keyboard.press('Backspace')
  await desktop.keyboard.press('Enter')
  await settle(desktop)
  const click = events.find((msg) => msg[0] === 5 && msg[1] === 1)
  assert.ok(Math.abs(click.readUInt16BE(2) - 155 * 1600 / fit.width) < 5)
  assert.deepEqual(events.filter(msg => typeof msg === 'string'), ['桌面文字'])
  const downKeys = () => events.filter(msg => msg[0] === 4 && msg[1] === 1).map(msg => msg.readUInt32BE(4))
  assert.deepEqual(downKeys(), [97, 0xff08, 0xff0d])
  assert.ok(await field.evaluate(el => el === document.activeElement))
  await hideKeys.tap()
  await showKeys.waitFor()
  await gestureDesktop([195, 120], [195, 90], [195, 60], [195, 30])
  assert.ok(Math.abs((await canvas.boundingBox()).width - fit.width) < 1)
  // Only a touch followed by a blinking text caret should request the keyboard.
  await desktop.touchscreen.tap(195, fit.y + fit.height / 2)
  await canvas.evaluate(async el => {
    const ctx = el.getContext('2d')
    await new Promise(resolve => setTimeout(resolve, 350))
    ctx.fillStyle = 'white'
    ctx.fillRect(100, 490, 2, 20)
  })
  await desktop.waitForFunction(() => document.activeElement === document.querySelector('dialog textarea'))
  await desktop.setViewportSize({ width: 390, height: 420 })
  await hideKeys.waitFor()
  // Some mobile keyboards edit the textarea without a usable keydown.
  await field.evaluate(el => {
    el.value = ''
    el.dispatchEvent(new InputEvent('input', { inputType: 'deleteContentBackward' }))
  })
  await settle(desktop)
  assert.deepEqual(downKeys(), [97, 0xff08, 0xff0d, 0xff08])
  // Mouse capture must not leave an invisible overlay intercepting chat taps.
  await canvas.click()
  await desktop.goBack()
  await remote.waitFor({ state: 'hidden' })
  await desktop.waitForFunction(() => !document.fullscreenElement)
  assert.equal(await mainDraft.inputValue(), '保留主对话草稿')
  await desktop.getByLabel('添加', { exact: true }).tap()
  await desktop.getByRole('button', { name: '远程桌面' }).waitFor()
  await desktop.close()
  console.log('Remote desktop fullscreen, pinch, two-finger pan, pointer alignment, text and return OK')

  const files = await browser.newPage({
    permissions: ['clipboard-write', 'clipboard-read'],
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
  const replyWithFiles = '这是蓝底的终端图标。[阅读原稿](docs/原稿.md#正文) · [试听](demo.wav)'
  const docs = ['原稿.md', '阅读版.html', '报告.pdf', '压缩包.zip', 'demo.wav'].map(name => ({ name, image: false }))
  const printed = await browser.newPage()
  await printed.setContent('<p>first page</p><p style="break-before:page">last page</p>')
  const pdf = await printed.pdf()
  await printed.close()
  const contents = [
    '文本说明',
    '# 原稿标题',
    '<style>h1{color:navy}</style><a href="#end">结尾</a>' +
      '<img src="data:image/png;base64,' + icon.toString('base64') + '">' +
      '<img src="https://example.invalid/test.png"><img src="data:image/svg+xml;base64,AAAA">' +
      '<h1 style="margin-top:120vh" id="end">末章</h1><script>document.body.innerHTML=""</script>',
    pdf,
    Buffer.from([0, 255]),
    // 16 silent samples of 8-bit PCM in a WAV container.
    Buffer.from('UklGRjQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YRAAAACAgICAgICAgICAgICAgICA', 'base64'),
  ]
  const photos = [1, 2, 3, 4].map((i) => ({
    image: true,
    name: 'Screenshot_2026-12-20_13-51-47_Android_' + i + '.png',
  }))
  const uploads = []
  const submissions = []
  let missingImage = false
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
    if (pathname.endsWith('/media') && missingImage && searchParams.get('item') === 'tool')
      return r.fulfill({ status: 404, json: { detail: '原图已移除' } })
    if (pathname.endsWith('/media') && searchParams.get('item') === answer.id && !searchParams.has('download')) {
      const body = contents[Number(searchParams.get('index')) - 1]
      if (body) return r.fulfill({ body, headers: { 'Content-Disposition': 'attachment' } })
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
            text: replyWithFiles,
            attachmentLinks: { [encodeURI('docs/原稿.md#正文')]: 2, 'demo.wav': 6 },
            attachmentVersion: 'test-version',
            attachments: [pic, note, ...docs],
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
  const touch = await files.context().newCDPSession(files)
  const fingers = (type, ...points) => touch.send('Input.dispatchTouchEvent', {
    type,
    touchPoints: points.map(([x, y], id) => ({ x, y, id })),
  })
  const pinch = async () => {
    // Start either side of the narrow portrait image, inside the preview.
    await fingers('touchStart', [155, 370], [235, 370])
    for (const gap of [60, 80, 100, 120])
      await fingers('touchMove', [195 - gap, 370], [195 + gap, 370])
    await fingers('touchEnd')
    await settle(files)
    assert.equal(await files.evaluate(() => visualViewport.scale), 1)
  }
  await pinch()
  await gallery.getByLabel('预览 ' + photos[1].name).click()
  const original = files.locator('dialog[open] img')
  await original.evaluate((img) => img.decode())
  const full = await original.boundingBox()
  assert.ok(Math.abs(full.height / full.width - 10) < 0.05)
  await pinch()
  const zoomed = await original.boundingBox()
  assert.ok(zoomed.height > full.height)
  await fingers('touchStart', [195, 370])
  await fingers('touchMove', [195, 270])
  await fingers('touchEnd')
  assert.ok((await original.boundingBox()).y < zoomed.y)
  await touch.detach()
  await files.getByLabel('关闭预览').tap()
  await gallery.evaluate((el) => {
    el.scrollLeft = el.scrollWidth
  })
  await gallery.getByLabel('预览 ' + photos[3].name).click()
  await files.locator('dialog[open]').getByText(photos[3].name).waitFor()
  await files.getByLabel('关闭预览').click()
  for (const photo of photos)
    await files.getByLabel('移除 ' + photo.name).click()
  await files.locator('.tool-line').click()
  const toolCard = files.locator('.tool-detail')
  assert.equal(await toolCard.getByLabel('下载 图标.png').count(), 0)
  const addImage = toolCard.getByRole('button', { name: '添加到对话 图标.png', exact: true })
  await files.locator('.tool-detail').getByLabel('预览 图标.png').click()
  await files.waitForFunction(
    () => document.querySelector('dialog[open] img')?.naturalWidth === 192,
  )
  await files.getByLabel('关闭预览').click()
  const fileDialog = files.locator('dialog[open]')
  missingImage = true
  await files.locator('.tool-detail').getByLabel('预览 图标.png').click()
  await fileDialog.getByRole('alert').filter({ hasText: '原图已移除' }).waitFor()
  await files.getByLabel('关闭预览').click()
  await addImage.tap()
  await files.getByRole('alert').filter({ hasText: '原图已移除' }).waitFor()
  assert.equal(await files.locator('.picked').count(), 0)
  missingImage = false
  const unsolicited = []
  files.on('download', d => unsolicited.push(d))
  await files.getByLabel('预览 说明.txt').click()
  await fileDialog.getByText('文本说明').waitFor()
  await files.getByLabel('关闭预览').click()
  assert.equal(await files.locator('.attachments').getByText('原稿.md').count(), 0)
  const inlineDownload = files.locator('.reply-body').getByLabel('下载 原稿.md')
  const downloadParams = new URL(await inlineDownload.getAttribute('href'), files.url()).searchParams
  assert.equal(downloadParams.get('version'), 'test-version')
  assert.equal(downloadParams.get('index'), '2')
  assert.equal(downloadParams.get('download'), 'true')
  await files.getByLabel('复制回复', { exact: true }).click()
  await files.getByLabel('已复制回复').waitFor()
  assert.equal(await files.evaluate(() => navigator.clipboard.readText()), replyWithFiles)
  await files.getByText('试听.wav', { exact: true }).click()
  await files.waitForFunction(
    () => document.querySelector('dialog[open] audio')?.duration > 0,
  )
  await files.getByLabel('关闭预览').click()
  await files.getByText('阅读原稿.md', { exact: true }).click()
  await fileDialog.getByRole('heading', { name: '原稿标题' }).waitFor()
  await files.keyboard.press('Escape')
  await files.getByLabel('预览 阅读版.html').click()
  const reader = fileDialog.frameLocator('iframe')
  await reader.locator('img').evaluate(image => image.decode())
  await reader.getByText('结尾').click()
  await reader.getByText('末章').waitFor()
  assert.ok(await reader.locator('body').evaluate(el => el.ownerDocument.scrollingElement.scrollTop > 0))
  await files.getByLabel('关闭预览').click()
  await files.getByLabel('预览 报告.pdf').click()
  await fileDialog.getByLabel('第 1 页').waitFor()
  await fileDialog.getByLabel('下一页').click()
  await fileDialog.getByLabel('第 2 页').waitFor()
  await files.getByLabel('关闭预览').click()
  await files.getByLabel('预览 压缩包.zip').click()
  await fileDialog.getByRole('alert').waitFor()
  await files.getByLabel('关闭预览').click()
  assert.equal(unsolicited.length, 0)
  const inlineSaving = files.waitForEvent('download')
  await inlineDownload.click()
  assert.equal((await inlineSaving).suggestedFilename(), '原稿.md')
  const saving = files.waitForEvent('download')
  await files.getByLabel('下载 说明.txt').click()
  const download = await saving
  assert.equal(download.suggestedFilename(), note.name)
  assert.equal(readFileSync(await download.path(), 'utf8'), '测试')
  const sendFiles = files.getByLabel('发送', { exact: true })
  assert.ok(await sendFiles.isDisabled())
  await files.locator('input[type=file]').setInputFiles([
    { name: note.name, mimeType: 'text/plain', buffer: Buffer.from('测试') },
    { name: '临时.txt', mimeType: 'text/plain', buffer: Buffer.from('x') },
  ])
  await files.getByLabel('移除 临时.txt').click()
  const fileDraft = files.getByLabel('消息', { exact: true })
  await fileDraft.fill('保留这段文字')
  await addImage.tap()
  await files.locator('.picked img').evaluate(img => img.decode())
  assert.equal(await files.getByRole('alert').filter({ hasText: '原图已移除' }).count(), 0)
  assert.equal(await fileDraft.inputValue(), '保留这段文字')
  assert.equal(uploads.length + submissions.length, 0)
  assert.ok(await toolCard.getByLabel('已添加到对话 图标.png').isDisabled())
  await files.getByLabel('移除 图标.png').tap()
  await addImage.tap()
  await files.getByLabel('移除 图标.png').waitFor()
  await fileDraft.fill('')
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
  await files.waitForFunction(() => !document.querySelector('.composer textarea').readOnly)
  await files.locator('.picked').waitFor({ state: 'hidden' })
  assert.deepEqual(uploads, [
    [note.name, Buffer.from('测试')],
    [pic.name, icon],
  ])
  assert.equal(submissions.length, 2)
  assert.equal(submissions[1].text, '')
  assert.deepEqual(submissions[1].attachments, ['file1', 'file2'])
  assert.deepEqual(errors, [])
  console.log(
    'Attachment-only send, retry, removal, image and document preview, explicit download OK',
  )
} finally {
  await browser.close()
  server.close()
}
