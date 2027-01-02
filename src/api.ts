import { displayReply, type QuestionReply } from './questionReplies'

export interface Config {
  projects: string[]
  projectPaths?: Record<string, string>
  projectIds?: Record<string, string>
  availableDirectories?: string[]
  canBrowse?: boolean
  unregistered?: Record<string, string>
  writable: boolean
  canSetPermissions?: boolean
  canSideChat?: boolean
  canDesktop?: boolean
  hasCliIcon?: boolean
  scope: string
}
export interface Directory {
  path: string
  directories: string[]
  project: string | null
  trash?: TrashTarget
}
export interface TrashTarget {
  path: string
  identity: string
  projectId: string | null
}
export type ProjectTarget = { path: string; projectId: string }
export type ProjectOptions = Pick<Config, 'projects' | 'projectPaths' | 'projectIds' | 'unregistered' | 'availableDirectories'>
export type TrashResult = ProjectOptions & { warning?: string }
export interface ModelOption {
  id: string
  name: string
  efforts: string[]
  defaultEffort: string
}
export interface ModelChoice {
  model: string
  effort: string
}
export const sandboxLabels = {
  readOnly: '只读',
  workspaceWrite: '工作区写入',
  dangerFullAccess: '全机访问',
}
export const approvalLabels = {
  manual: '手动审批',
  auto: '自动审核',
  never: '不请求审批',
  onRequest: '按需审批',
  custom: '自定义',
}
export interface PermissionChoice {
  sandbox?: keyof typeof sandboxLabels
  approval?: 'manual' | 'auto' | 'never'
}
export const defaultChoice = { model: 'gpt-6.3-astra', effort: 'high' }
export interface RunningTask {
  reportTurn?: string
  terminalId?: string
  id: string
  name: string
  agent: boolean
  parentId?: string
  info?: string
  effort?: string
  effortFromConfig?: boolean
  preview?: string
  startedAtMs?: number
}
export interface Approval {
  id: string
  title: string
  reason?: string
  environment?: string
  cwd?: string
  command?: string
  network?: string
  permissions?: string
  patch?: string
  root?: string
  server?: string
  note?: string
  redacted?: boolean
  decisions: string[]
  questions?: {
    id: string
    header: string
    question: string
    isSecret: boolean
    options?: { label: string; description: string }[]
  }[]
}
export interface Thread {
  approvals?: Approval[]
  id: string
  title: string
  project: string
  configuredProject?: boolean
  updated: number
  unreadRevision?: string
  snippet?: string
  state: string
  model?: string
  effort?: string
  turn?: string
  turnStartedAt?: number | null
  latest?: string
  replyError?: string
  networkHint?: string
  networkChecking?: boolean
  compact?: CompactStatus
  compactRequest?: string
  autoCompacting?: boolean
  tasks?: RunningTask[]
  inserts?: Insertion[]
  sandbox?: string
  approval?: keyof typeof approvalLabels
  lastSandbox?: string
  queue?: { count: number; items: QueueItem[] } | null
}
export interface Insertion {
  clientId: string
  text: string
  files: string[]
}
export interface QueueItem {
  clientId?: string
  id: string
  version: string
  text: string
  files: string[]
}
export interface QueueAction {
  id: string
  turn?: string
  item: string
  version: string
  action: 'edit' | 'cancel' | 'steer' | 'up' | 'down'
  neighbor?: string
  text?: string
}
export type ResetOutcome = 'reset' | 'nothingToReset' | 'noCredit' | 'alreadyRedeemed'
export interface UsageReport {
  windows: Usage[]
  resetCredits?: { count: number; expirations: (number | null)[] }
}
export interface Usage {
  name: string
  used: number
  minutes?: number
  resets?: number
}
export type SendMode = 'start' | 'steer' | 'queue'
export interface Picked {
  file: File
  preview?: string
  source?: string
  uploaded?: { target: string; id: string }
}
export interface Attachment {
  name: string
  image: boolean
  previewUrl?: string
}
export interface Question {
  title: string
  options: string[]
}
export interface Message {
  clientId?: string
  id: string
  role: 'user' | 'assistant' | 'activity'
  text: string
  detail?: string
  imageUnavailable?: boolean
  attachmentLinks?: Record<string, number | null>
  attachmentVersion?: string
  hasCommand?: boolean
  agentId?: string
  agentReports?: Message[]
  task?: RunningTask
  batch?: RunningTask[]
  attachments?: Attachment[]
  questions?: Question[]
  replies?: QuestionReply[]
  phase?: string
  completedAtMs?: number
  compacting?: boolean
  status?: 'inProgress' | 'completed' | 'failed' | 'declined'
}
export interface AgentDetail {
  batch?: boolean
  name: string
  info: string
  effort?: string | null
  effortFromConfig?: boolean
  status: string
  input: string
  output: string
  kimiSession?: boolean
  lastUsage?: { input: number; output: number }
}
export interface CommandDetail {
  command: string
  output: string
  exitCode?: number
  durationMs?: number
}
export interface Page {
  thread: Thread
  items: Message[]
  next?: string
  version?: string
}
type Patch = Omit<Page, 'items'> & {
  base: string
  patch: (number | Message | { index: number; append: string })[]
}
type LiveFrame =
  | { cursor: string; item: Message }
  | { cursor: string; base: string; append: string }
  | Message // Servers predating incremental previews
  | null
export interface Submit extends PermissionChoice {
  files?: Picked[]
  mode: SendMode
  turn?: string
  id?: string
  project: string
  title: string
  text: string
  request: string
  choice?: ModelChoice
}
export type ContextUsage = { used: number; limit: number }
export type CompactStatus = 'queued' | 'running' | 'completed' | 'failed' | 'unknown'
export interface Client {
  context(id: string): Promise<ContextUsage | null>
  compact(id: string, turn: string): Promise<{ status: CompactStatus }>
  cancelCompact(id: string, request: string): Promise<void>
  usage(): Promise<UsageReport>
  resetQuota(): Promise<{ outcome: ResetOutcome }>
  config(refreshProjects?: boolean): Promise<Config>
  openProject(path: string, name?: string): Promise<{ name: string }>
  removeProject(target: ProjectTarget): Promise<ProjectOptions>
  browse(path?: string): Promise<Directory>
  trash(target: TrashTarget): Promise<TrashResult>
  models(): Promise<ModelOption[]>
  list(
    search: string,
    project: string,
    cursor: string,
    fullText?: boolean,
  ): Promise<{ threads: Thread[]; next?: string }>
  markRead?(id: string, revision: string): Promise<{ marked: boolean }>
  read(id: string, cursor?: string, base?: Page, checkPermission?: boolean): Promise<Page>
  agent(id: string, task: string, turn: string): Promise<AgentDetail>
  command(id: string, item: string): Promise<CommandDetail>
  send(payload: Submit): Promise<{ id: string; turn: string; sandbox?: string }>
  changeQueue(payload: QueueAction): Promise<void>
  connectApprovals(id: string, turn: string): Promise<void>
  respond(id: string, turn: string, token: string, decision: string, answers: Record<string, string>): Promise<void>
  stop(id: string, turn: string): Promise<void>
  listen(id: string, update: (item: Message | null) => void): () => void
}
export class ApiError extends Error {
  constructor(
    message: string,
    public thread?: string,
    public code = 0,
  ) {
    super(message)
  }
}
export const demo = import.meta.env.MODE === 'demo'

export function isImage(file: Blob) {
  return /^image\/(png|jpeg|gif|webp)$/i.test(file.type)
}

// Read the versioned image shown in the conversation, including recorded
// tool images. The normal send path uploads the resulting file on demand.
export async function readImage(src: string, name: string) {
  const response = await fetch(src, {
    redirect: 'manual',
    signal: AbortSignal.timeout(30000),
  })
  await checkResponse(response, src)
  const blob = await response.blob()
  if (!isImage(blob))
    throw new ApiError('无法读取这张图片，请刷新会话后重试。')
  return new File([blob], name, { type: blob.type })
}

async function request(path: string, body?: object, version?: string) {
  const r = await fetch('/api/' + path, {
    method: body ? 'POST' : 'GET',
    body: body instanceof File ? body : body ? JSON.stringify(body) : undefined,
    redirect: 'manual',
    cache: 'no-store',
    headers: {
      'Content-Type':
        body instanceof File ? 'application/octet-stream' : 'application/json',
      ...(version ? { 'X-Page-Version': version, 'X-Page-Append': '1' } : {}),
    },
    signal: AbortSignal.timeout(body instanceof File ? 180000 : 30000),
  })
  return checkResponse(r, path)
}
async function checkResponse(r: Response, path: string) {
  // An access gateway can redirect to sign-in or serve a login page as HTTP 200.
  if (r.type === 'opaqueredirect' || (r.ok && r.headers.get('Content-Type')?.includes('text/html')))
    throw new ApiError('网页未登录或登录已过期，请刷新页面重新登录。', undefined, 401)
  if (r.ok) return r
  // A proxy can deny access with an HTML error page. Keep the status code
  // so the UI still drops private snapshots.
  const data = await r.json().catch(() => null)
  let detail = typeof data?.detail === 'string' ? data.detail : ''
  if (r.status === 401 || r.status === 403) {
    if (!detail || detail === '未授权') detail = '网页未授权，请刷新页面重新登录。'
  } else if (!detail && r.status === 429) {
    detail = '请求过于频繁，请稍后重试。'
  } else if (!detail && [502, 503, 504].includes(r.status)) {
    detail = '暂时无法连接 agentbox，请检查 VPN 和主机服务。'
    if (path === 'send') detail += '发送结果未确认，请先核对会话记录。'
  }
  throw new ApiError(
    detail || '请求失败，请核对会话状态',
    data?.thread,
    r.status,
  )
}
async function get<T>(path: string, body?: object): Promise<T> {
  return (await request(path, body)).json()
}
async function readPage(
  id: string,
  cursor = '',
  base?: Page,
  checkPermission = false,
): Promise<Page> {
  const query = new URLSearchParams({ cursor })
  if (checkPermission && base?.version) query.set('checkPermission', 'true')
  const path = 'threads/' + encodeURIComponent(id) + '?' + query
  if (cursor || !base?.version || base.thread.id !== id) return get(path)
  const r = await request(path, undefined, base.version)
  if (r.status === 204) return base
  const data: Page | Patch = await r.json()
  if ('items' in data) return data
  const { thread, version, next, patch } = data
  if (thread.id !== id || data.base !== base.version) return get(path)
  const items: Message[] = []
  for (const entry of patch) {
    if (typeof entry === 'number') {
      if (!base.items[entry]) return get(path)
      items.push(base.items[entry])
    } else if ('append' in entry) {
      const previous = base.items[entry.index]
      if (previous?.role !== 'assistant' || typeof entry.append !== 'string') return get(path)
      items.push({ ...previous, text: previous.text + entry.append })
    } else items.push(entry)
  }
  return { thread, version, next, items }
}
// A lost response may follow a successful redemption. Keep the same key
// for a manually confirmed retry, even if Settings has been reopened.
let resetRequest: string | undefined
const real: Client = {
  context: (id) => get('threads/' + encodeURIComponent(id) + '/context'),
  compact: (id, turn) => get('compact', { id, turn }),
  cancelCompact: (id, request) => get('compact/cancel', { id, request }),
  usage: () => get('usage?credits=true'),
  async resetQuota() {
    resetRequest ??= crypto.randomUUID()
    const result = await get<{ outcome: ResetOutcome }>('usage/reset', {
      request: resetRequest,
      confirmed: true,
    })
    resetRequest = undefined
    return result
  },
  config: (refresh) => get(refresh ? 'config?refreshProjects=true' : 'config'),
  openProject: (path, name) => get('projects', { path, name }),
  removeProject: (target) => get('projects/remove', { ...target, confirmed: true }),
  browse: (path) => get('directories', { path }),
  trash: (target) => get('directories/trash', { ...target, confirmed: true }),
  models: () => get('models'),
  list: (search, project, cursor, fullText) =>
    get('threads?' + new URLSearchParams({ search, project, cursor, ...(fullText ? { fullText: 'true' } : {}) })),
  markRead: (id, revision) => get('read-state', { id, revision }),
  async read(id, cursor, base, checkPermission) {
    const page = await readPage(id, cursor, base, checkPermission)
    if (page !== base) page.items = page.items.map(displayReply)
    return page
  },
  agent: (id, task, turn) =>
    get('threads/' + encodeURIComponent(id) + '/agent?' + new URLSearchParams({ task, turn })),
  command: (id, item) =>
    get(
      'threads/' +
        encodeURIComponent(id) +
        '/command?' +
        new URLSearchParams({ item }),
    ),
  async send({ files, ...payload }) {
    const attachments: string[] = []
    for (const picked of files || []) {
      const project = payload.project
      const target = payload.id ? 'thread/' + payload.id : 'project/' + project
      if (picked.uploaded?.target !== target) {
        try {
          const query = new URLSearchParams({ project, name: picked.file.name })
          if (payload.id) query.set('thread', payload.id)
          const { id } = await get<{ id: string }>(
            'uploads?' + query,
            picked.file,
          )
          picked.uploaded = { target, id }
        } catch (e) {
          if (e instanceof ApiError) throw e
          throw new ApiError('附件上传失败，消息尚未发送。请检查网络、VPN 和 agentbox 连接。')
        }
      }
      attachments.push(picked.uploaded.id)
    }
    return get<{ id: string; turn: string; sandbox?: string }>('send', {
      ...payload,
      attachments,
    })
  },
  changeQueue: (payload) => get('queue', payload),
  connectApprovals: (id, turn) => get('approvals/connect', { id, turn }),
  respond: (id, turn, token, decision, answers) =>
    get('approvals/respond', { id, turn, token, decision, answers }),
  stop: (id, turn) => get('stop', { id, turn }),
  listen(id, update) {
    let ws: WebSocket | undefined, retry: number, interrupted = false
    // Keep the cursor together with its exact preview, scoped to this subscription.
    let preview: { cursor: string; item: Message } | undefined
    function disconnect() {
      clearTimeout(retry)
      if (!ws) return
      ws.onopen = ws.onmessage = ws.onclose = null
      ws.close()
      ws = undefined
    }
    function connect() {
      if (document.hidden) return disconnect()
      if (ws) return
      clearTimeout(retry)
      const url = new URL('/api/live/' + encodeURIComponent(id), location.href)
      url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
      url.searchParams.set('delta', '1')
      if (preview) url.searchParams.set('since', preview.cursor)
      ws = new WebSocket(url)
      ws.onopen = () => {
        // A dropped socket can miss a whole turn before its first preview.
        if (interrupted && !preview) update(null)
        interrupted = false
      }
      ws.onmessage = (e) => {
        const frame: LiveFrame = JSON.parse(e.data)
        if (!frame || !('cursor' in frame)) {
          preview = undefined
          return update(frame)
        }
        if ('item' in frame) preview = frame
        else {
          if (!preview || frame.base !== preview.cursor) {
            // Never join text across a gap. Reopen without a cursor for a snapshot.
            preview = undefined
            disconnect()
            connect()
            return
          }
          if (!frame.append && frame.cursor === frame.base) return
          const item = preview.item
          preview = { cursor: frame.cursor, item: { ...item, text: item.text + frame.append } }
        }
        update(preview.item)
      }
      ws.onclose = () => {
        interrupted = true
        ws = undefined
        retry = window.setTimeout(connect, 3500)
      }
    }
    // This socket only streams previews. The task runs independently, and
    // App reads the latest page on return. Don't queue hidden DOM updates.
    document.addEventListener('visibilitychange', connect)
    connect()
    return () => {
      document.removeEventListener('visibilitychange', connect)
      disconnect()
    }
  },
}
export async function client(): Promise<Client> {
  return demo ? (await import('./preview')).preview : real
}
