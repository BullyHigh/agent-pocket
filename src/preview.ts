import { ApiError, defaultChoice } from './api'
import type { Message, Thread, Client, Submit } from './api'
const projects = ['weather-app', 'notebook', 'photo-tools']
const demoFolders: Record<string, string[]> = {
  '~': ['projects', '文档'],
  '~/projects': [...projects, '示例'],
  '~/projects/示例': ['笔记本'],
}
const projectPaths = new Map(projects.map(name => ['~/projects/' + name, name]))
function directoryOptions() {
  return {
    projects: [...projects],
    projectPaths: Object.fromEntries(Array.from(projectPaths, ([path, name]) => [name, path])),
    projectIds: Object.fromEntries(projects.map(name => [name, name])),
    availableDirectories: (demoFolders['~/projects'] || [])
      .map(name => '~/projects/' + name).filter(path => !projectPaths.has(path)),
  }
}
const rows = [
  [
    '优化城市搜索体验',
    '在城市搜索框里加上最近使用的城市。',
    '已经加入最近搜索记录，最多保留 **5 个城市**。点击记录即可切换地点。',
  ],
  [
    '整理每周笔记',
    '按周一到周日整理笔记，保留标签。',
    '已按周归档，保留了标签和原始链接。',
  ],
  [
    '批量导出照片',
    '导出时保留原来的拍摄日期。',
    '已增加日期检查，原始文件保持不变。',
  ],
  [
    '小时天气卡片',
    '给小时预报加上降水概率。',
    '每小时的温度下方都会显示降水概率。',
  ],
  [
    '支持 Markdown 预览',
    '如何在本机启动预览？',
    '运行以下命令，然后打开终端里显示的网址。\n\n```bash\nnpm run dev\n```',
  ],
  [
    '相册按月份分组',
    '按照日期分组，没日期的单独放。',
    '已添加月份分组和未分类相册。',
  ],
  [
    '修复天气预警重复通知',
    '同一条预警只提醒一次。',
    '已按预警编号去重，等级变化时会再次提醒。',
  ],
  [
    '从旧手机导入笔记',
    '遇到重名笔记怎么处理？',
    '保留两份，在导入的标题后加日期。',
  ],
  ['清理重复缩略图', '先统计，不删除。', '发现 36 张重复缩略图，约占 12 MB。'],
  [
    '降雨提醒增加静音时段',
    '夜间只显示通知。',
    '已将静音时间设为晚上十点到早上七点。',
  ],
  [
    '给周报模板添加待办汇总',
    '把未完成的任务汇总到末尾。',
    '周报末尾已添加待办列表。',
  ],
  [
    '保留原图的定位信息',
    '导出的时候定位会丢吗？',
    '目前默认移除定位，可以在导出时选择保留。',
  ],
  [
    '离线时显示最后一次成功更新的天气和时间',
    '不要用空白页。',
    '现在会保留上次的预报并标出更新时间。',
  ],
  ['搜索结果按修改时间排序', '最近修改的放前面。', '已按修改时间降序排列。'],
  [
    '检查横屏照片的方向',
    '导出后照片被旋转了。',
    '已修复方向标签重复应用的问题。',
  ],
]
const now = () => Math.floor(Date.now() / 1000)
const threads: Thread[] = rows.map(([title], n) => ({
  id: String(n),
  title,
  project: projects[n % 3],
  state: 'completed',
  latest: 'demo-' + n,
  updated: now() - ([120, 2100, 5600][n] ?? (n - 2) * 86400),
  ...defaultChoice,
}))
const messages: Record<string, Message[]> = {}
for (const [n, [, question, answer]] of rows.entries())
  messages[n] = [
    { id: 'q', role: 'user', text: question },
    {
      id: 'a',
      role: 'activity',
      text: '查看项目文件',
      status: 'completed',
      detail: ['CitySearch.vue', 'notes.ts', 'export.ts'][n % projects.length],
    },
    {
      id: 'r', role: 'assistant', phase: 'final_answer', text: answer,
      completedAtMs: (threads[n].updated - (n === 0 ? 900 : 0)) * 1000,
    },
  ]
// A longer example for trying out navigation, search and mixed content on a phone.
messages[0].push(
  {
    id: 'q2',
    role: 'user',
    text: '重复选择同一座城市时，把它移到最前面。再加一个清空入口。',
  },
  {
    id: 'p2',
    role: 'assistant',
    phase: 'commentary',
    text: '查到重复的原因了。现在按名称保存，同一座城市的中英文名会占两条记录。我会改用城市编号。',
  },
  {
    id: 'c2',
    role: 'activity',
    text: '修改文件',
    status: 'completed',
    detail: 'RecentCities.vue, history.ts',
  },
  {
    id: 'r2',
    role: 'assistant',
    phase: 'final_answer',
    completedAtMs: (threads[0].updated - 600) * 1000,
    text: '已按城市编号去重。点「清空」只会清除最近搜索，不影响收藏。',
  },
  {
    id: 'q3',
    role: 'user',
    text: '搜到同名地点怎么区分？',
  },
  {
    id: 'r3',
    role: 'assistant',
    phase: 'final_answer',
    completedAtMs: (threads[0].updated - 300) * 1000,
    text: '搜索结果会附上所属地区。比如搜「长乐」时，会显示区县和上级城市，选择后按各自的编号保存。',
  },
  { id: 'q4', role: 'user', text: '再跑一下搜索相关的测试，把结果列给我。' },
  {
    id: 'check',
    role: 'activity',
    text: '查看项目文件',
    detail: 'RecentCities.vue',
    status: 'completed',
  },
  {
    id: 'c4',
    role: 'activity',
    text: '执行命令',
    status: 'completed',
    detail: 'npm',
    hasCommand: true,
  },
  {
    id: 'r4',
    role: 'assistant',
    phase: 'final_answer',
    completedAtMs: threads[0].updated * 1000,
    text: '**8 项测试全部通过**\n\n| 场景 | 通过 |\n| --- | --- |\n| 去重和排序 | 4 |\n| 数量上限 | 2 |\n| 清空与收藏 | 2 |\n\n可以单独运行城市搜索测试。\n\n```bash\nnpm test -- city-search\n```',
  },
)
const listeners = new Map<string, (m: Message | null) => void>()
const queued = new Map<string, Submit[]>()
function updateQueue(thread: Thread, queue: Submit[]) {
  thread.queue = {
    count: queue.length,
    items: queue.map((p) => ({
      id: p.request,
      version: p.text,
      text: p.text,
      files: p.files?.map((f) => f.file.name) || [],
    })),
  }
}
const copy = <T>(x: T) => structuredClone(x)
let cardAvailable = true
const compacted = new Set<string>()
function finishQueuedCompact(thread: Thread) {
  if (!thread.compactRequest) return
  compacted.add(thread.id)
  delete thread.compactRequest
  thread.compact = 'completed'
}
export const preview: Client = {
  async context(id) {
    return { used: compacted.has(id) ? 12920 : 103360, limit: 258400 }
  },
  async compact(id) {
    const thread = threads.find((t) => t.id === id)
    if (thread?.turn) {
      thread.compactRequest ??= crypto.randomUUID()
      thread.compact = 'queued'
      return { status: 'queued' }
    }
    await new Promise(resolve => setTimeout(resolve, 1000))
    compacted.add(id)
    return { status: 'completed' }
  },
  async cancelCompact(id, request) {
    const thread = threads.find((t) => t.id === id)
    if (thread?.compactRequest !== request) throw new ApiError('该压缩请求已不在排队中。', undefined, 409)
    delete thread.compactRequest
    delete thread.compact
  },
  async resetQuota() {
    if (!cardAvailable) return { outcome: 'noCredit' }
    cardAvailable = false
    return { outcome: 'reset' }
  },
  async usage() {
    return {
      windows: [
        {
          name: 'Codex · 演示',
          minutes: 300,
          used: cardAvailable ? 24 : 0,
          resets: now() + 7200,
        },
        {
          name: 'Codex · 演示',
          minutes: 10080,
          used: cardAvailable ? 41 : 0,
          resets: now() + 259200,
        },
      ],
      resetCredits: cardAvailable
        ? { count: 1, expirations: [now() + 604800] }
        : undefined,
    }
  },
  async connectApprovals() {
    throw new ApiError('演示会话没有审批请求')
  },
  async respond() {
    throw new ApiError('演示会话没有审批请求')
  },
  async agent() {
    throw new ApiError('演示会话没有子 Agent 记录')
  },
  async command() {
    return {
      command: 'npm test -- city-search',
      output: '8 tests passed\n0 failed',
      exitCode: 0,
      durationMs: 426,
    }
  },
  async models() {
    return ['6.3-Astra', '6.2-Astra', '6.2-Sol', '6.1-Terra', '6-Luna'].map(
      (name) => ({
        id: 'gpt-' + name.toLowerCase(),
        name: 'GPT-' + name,
        efforts: ['low', 'medium', 'high', 'xhigh', 'max'],
        defaultEffort: 'medium',
      }),
    )
  },
  async config() {
    return { ...directoryOptions(), writable: true, scope: 'demo', canBrowse: true, canSetPermissions: true }
  },
  async browse(path = demoFolders['~'].includes('projects') ? '~/projects' : '~') {
    const project = projectPaths.get(path) ?? null
    return { path, directories: demoFolders[path] || [], project,
      trash: path === '~' ? undefined : { path, projectId: project, identity: path } }
  },
  async removeProject({ path, projectId }) {
    if (projectPaths.get(path) !== projectId) throw new ApiError('项目已变化，请刷新。')
    projects.splice(projects.indexOf(projectId), 1)
    projectPaths.delete(path)
    return directoryOptions()
  },
  async trash({ path }) {
    if ([...projectPaths.keys()].some(p => p.startsWith(path + '/')))
      throw new ApiError('目录内还有其他 Codex 项目，请先单独处理。')
    const project = projectPaths.get(path)
    if (project) projects.splice(projects.indexOf(project), 1)
    projectPaths.delete(path)
    const i = path.lastIndexOf('/')
    const parent = path.slice(0, i)
    demoFolders[parent] = demoFolders[parent].filter((name) => name !== path.slice(i + 1))
    delete demoFolders[path]
    return directoryOptions()
  },
  async openProject(path, folder) {
    if (folder) {
      const names = demoFolders[path] ??= []
      if (names.includes(folder)) throw new ApiError('同名目录或文件已存在，请换个名称。', undefined, 409)
      names.push(folder)
      path += '/' + folder
    }
    const existing = projectPaths.get(path)
    if (existing) return { name: existing }
    const base = path.slice(path.lastIndexOf('/') + 1)
    let name = base
    for (let i = 2; projects.includes(name); i++) name = base + ' (' + i + ')'
    projectPaths.set(path, name)
    projects.push(name)
    return { name }
  },
  async list(search, project, _cursor, fullText) {
    if (fullText && search) {
      const results: Thread[] = []
      for (const thread of threads) {
        if (project && thread.project !== project) continue
        const match = messages[thread.id]?.slice().reverse().find((m) =>
          m.role !== 'activity' && m.text.toLowerCase().includes(search.toLowerCase()))
        if (match) results.push({ ...thread, snippet: match.text })
      }
      return { threads: copy(results) }
    }
    return {
      threads: copy(
        threads.filter(
          (t) =>
            (!project || t.project === project) && t.title.includes(search),
        ),
      ),
    }
  },
  async read(id) {
    const thread = threads.find((t) => t.id === id)
    if (!thread) throw new ApiError('演示会话已重置', undefined, 404)
    return copy({ thread, items: messages[id] })
  },
  async send(p) {
    const attachments = p.files?.map(({ file, preview }) => ({
      name: file.name,
      image: !!preview,
      previewUrl: URL.createObjectURL(file),
    }))
    let t = threads.find((x) => x.id === p.id)
    if (p.mode !== 'start') {
      if (!t || !t.turn || t.turn !== p.turn) throw new ApiError('轮次已变化')
      if (p.mode === 'steer')
        messages[t.id].push({
          id: p.request,
          clientId: p.request,
          role: 'user',
          text: p.text,
          attachments,
        })
      else {
        const q = queued.get(t.id) || []
        q.push({ ...p, mode: 'start', turn: undefined })
        queued.set(t.id, q)
        updateQueue(t, q)
      }
      return { id: t.id, turn: t.turn }
    }
    if (!t) {
      t = {
        id: crypto.randomUUID(),
        project: p.project,
        title: p.title || p.text.trim().split(/\r?\n/, 1)[0].slice(0, 40),
        updated: now(),
        ...defaultChoice,
        state: 'active',
      }
      messages[t.id] = []
    } else threads.splice(threads.indexOf(t), 1)
    if (t.compact === 'completed') delete t.compact
    threads.unshift(t)
    const id = t.id,
      turn = crypto.randomUUID()
    Object.assign(t, p.choice, {
      turn,
      latest: turn,
      turnStartedAt: now(),
      state: 'active',
      updated: now(),
      sandbox: p.sandbox ?? t.sandbox ?? 'workspaceWrite',
      approval: p.approval ?? t.approval ?? 'onRequest',
    })
    messages[id].push({ id: turn, clientId: p.request, role: 'user', text: p.text, attachments })
    const msg: Message = { role: 'assistant', text: '', id: turn + 'reply' }
    const answer =
      '收到。这是一次 **模拟回复**，你可以试试停止生成、复制内容，或返回列表切换会话。\n\n消息只保留在当前页面，刷新后清空。'
    const timer = setInterval(() => {
      if (t.turn !== turn) {
        clearInterval(timer)
        return
      }
      msg.text = answer.slice(0, msg.text.length + 1)
      listeners.get(id)?.(copy(msg))
      if (msg.text === answer) {
        msg.phase = 'final_answer'
        msg.completedAtMs = Date.now()
        messages[id].push(msg)
        t.state = 'completed'
        delete t.turn
        delete t.turnStartedAt
        const q = queued.get(id)
        const next = q?.shift()
        if (next && q) {
          updateQueue(t, q)
          void preview.send(next)
        } else finishQueuedCompact(t)
        clearInterval(timer)
        listeners.get(id)?.(null)
      }
    }, 65)
    return { id, turn, sandbox: t.sandbox }
  },
  async changeQueue(p) {
    const t = threads.find((t) => t.id === p.id)
    const queue = queued.get(p.id) || []
    const i = queue.findIndex(
      (m) => m.request === p.item && m.text === p.version,
    )
    if (!t || i < 0 || t.turn !== p.turn) throw new ApiError('排队消息已变化')
    if (p.action === 'up' || p.action === 'down') {
      const j = i + (p.action === 'down' ? 1 : -1)
      if (!queue[j] || queue[j].request !== p.neighbor)
        throw new ApiError('排队顺序已变化，请核对后再移动。')
      const [message] = queue.splice(i, 1)
      queue.splice(j, 0, message)
    } else if (p.action === 'edit') queue[i].text = p.text || ''
    else {
      const [message] = queue.splice(i, 1)
      if (p.action === 'steer')
        await preview.send({ ...message, mode: 'steer', turn: p.turn })
    }
    updateQueue(t, queue)
  },
  async stop(id, turn) {
    const t = threads.find((t) => t.id === id)
    if (t && t.turn === turn) {
      t.state = 'interrupted'
      delete t.turn
      delete t.turnStartedAt
      finishQueuedCompact(t)
    }
  },
  listen(id, listener) {
    listeners.set(id, listener)
    return () => listeners.delete(id)
  },
}
