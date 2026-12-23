export interface Config {
  projects: string[]
  canBrowse?: boolean
  unregistered?: Record<string, string>
  writable: boolean
  canSetPermissions?: boolean
  hasCliIcon?: boolean
  scope: string
}
export interface Directory {
  path: string
  directories: string[]
  project: string | null
}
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
  terminalId?: string
  id: string
  name: string
  agent: boolean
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
  state: string
  model?: string
  effort?: string
  turn?: string
  turnStartedAt?: number | null
  latest?: string
  compact?: CompactStatus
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
  uploaded?: { target: string; id: string }
}
export interface Attachment {
  name: string
  image: boolean
  previewUrl?: string
}
export interface Message {
  clientId?: string
  id: string
  role: 'user' | 'assistant' | 'activity'
  text: string
  detail?: string
  hasCommand?: boolean
  agentId?: string
  task?: RunningTask
  batch?: RunningTask[]
  attachments?: Attachment[]
  phase?: string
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
  patch: (number | Message)[]
}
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
  usage(): Promise<UsageReport>
  resetQuota(): Promise<{ outcome: ResetOutcome }>
  config(): Promise<Config>
  openProject(path: string, name?: string): Promise<{ name: string }>
  browse(path?: string): Promise<Directory>
  models(): Promise<ModelOption[]>
  list(
    search: string,
    project: string,
    cursor: string,
  ): Promise<{ threads: Thread[]; next?: string }>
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
async function request(path: string, body?: object, version?: string) {
  const r = await fetch('/api/' + path, {
    method: body ? 'POST' : 'GET',
    body: body instanceof File ? body : body ? JSON.stringify(body) : undefined,
    redirect: 'error',
    cache: 'no-store',
    headers: {
      'Content-Type':
        body instanceof File ? 'application/octet-stream' : 'application/json',
      ...(version ? { 'X-Page-Version': version } : {}),
    },
    signal: AbortSignal.timeout(body instanceof File ? 180000 : 30000),
  })
  if (r.ok) return r
  // A proxy can deny access with an HTML error page. Keep the status code
  // so the UI still drops private snapshots.
  const data = await r.json().catch(() => ({}))
  throw new ApiError(
    typeof data.detail === 'string' ? data.detail : '请求失败，请核对会话状态',
    data.thread,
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
  if (
    thread.id !== id ||
    data.base !== base.version ||
    patch.some((x) => typeof x === 'number' && !base.items[x])
  )
    return get(path)
  const items = patch.map((x) => (typeof x === 'number' ? base.items[x] : x))
  return { thread, version, next, items }
}
// A lost response may follow a successful redemption. Keep the same key
// for a manually confirmed retry, even if Settings has been reopened.
let resetRequest: string | undefined
const real: Client = {
  context: (id) => get('threads/' + encodeURIComponent(id) + '/context'),
  compact: (id, turn) => get('compact', { id, turn }),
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
  config: () => get('config'),
  openProject: (path, name) => get('projects', { path, name }),
  browse: (path) => get('directories', { path }),
  models: () => get('models'),
  list: (search, project, cursor) =>
    get('threads?' + new URLSearchParams({ search, project, cursor })),
  read: readPage,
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
          throw new ApiError('附件上传失败，消息尚未发送。请检查网络后重试。')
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
    let closed = false,
      ws: WebSocket,
      retry: number
    function connect() {
      if (document.hidden) {
        document.addEventListener('visibilitychange', connect, { once: true })
        return
      }
      const url = new URL('/api/live/' + encodeURIComponent(id), location.href)
      url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
      ws = new WebSocket(url)
      ws.onmessage = (e) => update(JSON.parse(e.data))
      ws.onclose = () => {
        if (!closed) retry = window.setTimeout(connect, 3500)
      }
    }
    connect()
    return () => {
      closed = true
      clearTimeout(retry)
      document.removeEventListener('visibilitychange', connect)
      ws?.close()
    }
  },
}
export async function client(): Promise<Client> {
  return demo ? (await import('./preview')).preview : real
}
