<script setup lang="ts">
import { ref, computed, nextTick, onMounted, onBeforeUnmount, watch } from 'vue'
import {
  Plus,
  Check,
  Search,
  SquareTerminal,
  ChevronDown,
  ChevronUp,
  Folder,
  ArrowDown,
  RefreshCw,
  SlidersHorizontal,
  ShieldCheck,
  ShieldAlert,
  ShieldQuestion,
  Shield,
  Paperclip,
  MessageSquarePlus,
  Monitor,
  Clock3,
  CircleAlert,
  X,
} from 'lucide-vue-next'
import BottomSheet from './BottomSheet.vue'
import PocketLogo from './PocketLogo.vue'
import ProjectSheet from './ProjectSheet.vue'
import ModelSheet from './ModelSheet.vue'
import HistoryResults from './HistoryResults.vue'
import QueueSheet from './QueueSheet.vue'
import QueuePreview from './QueuePreview.vue'
import { useQueueEditor } from './queueEditor'
import ChatComposer from './ChatComposer.vue'
import ReplyMeta from './ReplyMeta.vue'
import { progressTimes } from './progressTimes'
import { useCodeCopy } from './clipboard'
import RunningTasks from './RunningTasks.vue'
import RemoteDesktop from './RemoteDesktop.vue'
import SideChat from './SideChat.vue'
import type { SidePanel } from './sideChat'
import ApprovalSheet from './ApprovalSheet.vue'
import QuestionCard, { type Answer } from './QuestionCard.vue'
import { answeredForms, answerText, encodeReply } from './questionReplies'
import AgentPage from './AgentPage.vue'
import SyncStatus from './SyncStatus.vue'
import ActivityGroup from './ActivityGroup.vue'
import Attachments, { type ImageDraft } from './Attachments.vue'
import SettingsSheet from './SettingsSheet.vue'
import PermissionSheet from './PermissionSheet.vue'
import { presetName } from './permissions'
import {
  defaultChoice,
  sandboxLabels,
  approvalLabels,
  type PermissionChoice,
  type ModelChoice,
  client,
  demo,
  isImage,
  readImage,
  ApiError,
  type Client,
  type Config,
  type Thread,
  type ProjectTarget,
  type TrashTarget,
  type Message,
  type RunningTask,
  type Page,
  type QueueAction,
  type SendMode,
  type Picked,
} from './api'
import { cacheFor } from './cache'
import { useDrafts } from './drafts'
import { useOutgoing } from './outgoing'
import { pinReadingPosition, useScrollback } from './scrollback'
let api: Client,
  closeLive = () => {},
  generation = 0,
  listVersion = 0,
  readVersion = 0
const usage = cacheFor(() => api.usage(), 5 * 60_000)
const models = cacheFor(() => api.models(), 30 * 60_000)
async function resetQuota() {
  usage.clear()
  try {
    return await api.resetQuota()
  } finally {
    usage.clear()
  }
}
let listCheckedAt = 0
let configCheckAt = 0
const config = ref<Config>({ projects: [], writable: false, scope: '' })
const iconFailed = ref(false)
const id = ref(''),
  current = ref<Thread>(),
  rows = ref<Thread[]>([]),
  items = ref<Message[]>([]),
  live = ref<Message>()
const query = ref(''),
  project = ref(''),
  next = ref(''),
  older = ref(''),
  chosen = ref('')
const error = ref(''),
  warning = ref(''),
  online = ref(false),
  busy = ref(false),
  loading = ref(true)
const feed = ref<HTMLElement>(),
  footer = ref<HTMLElement>(),
  footerHeight = ref(0),
  list = ref<HTMLElement>(),
  input = ref<HTMLTextAreaElement>()
const { heights, row: vRow, clear: clearRows } = useScrollback(feed)
const { drafts, restore: restoreDrafts, storageError } = useDrafts(chosen, busy)
const detached = ref(false)
const fullText = ref(false)
const findMessage = ref('')
const seen = ref<Record<string, string>>({})
// Rows unmount outside the scroll buffer. Keep answers with the other drafts.
const questionDrafts = ref<Record<string, Answer[]>>({})
const questionResults = ref(new Map<string, 'answered' | 'skipped'>())
const answered = computed(() => answeredForms(items.value, current.value?.inserts))
type Panel =
  | 'add' | SidePanel | 'desktop'
  | 'threads' | 'model' | 'model-list' | 'settings' | 'queue' | 'directory' | 'projects' | 'agent' | 'approval' | 'permissions'
const sheet = ref<Panel>()
function isSidePanel(panel?: Panel): panel is SidePanel {
  return panel === 'side' || panel === 'side-queue' || panel === 'side-model' || panel === 'side-model-list'
}
const sidePanel = computed(() => isSidePanel(sheet.value) ? sheet.value : undefined)
const canSideChat = computed(() => demo || !!config.value.canSideChat)
const waitingForSide = computed(() =>
  !canSideChat.value && !!current.value && (sheet.value === 'add' || !!sidePanel.value),
)
const sideChats = ref<Record<string, 'draft' | 'idle' | 'running' | 'unread'>>({})
const sideChip = computed(() => {
  const status = sideChats.value[id.value]
  return sidePanel.value || status === 'draft' ? undefined : status
})
function showSideChat() {
  sideChats.value[id.value] ??= 'draft'
  if (sheet.value !== 'add') return showSheet('side')
  replaceAdd('side')
}
function replaceAdd(panel: 'side' | 'desktop') {
  history.replaceState({ panel }, '', location.href)
  sheet.value = panel
}
function closeSideChat() {
  delete sideChats.value[id.value]
  history.replaceState({}, '', location.href)
  closeSheet()
}
function savedPanel() {
  const panel = history.state?.panel
  if (isSidePanel(panel) && !sideChats.value[route()]) return
  return panel
}
const savedFont = Number(localStorage.getItem('chat.font'))
const font = ref([13, 14, 16, 18].includes(savedFont) ? savedFont : 14)
const expand = ref(localStorage.getItem('chat.expand') === 'true')
watch(font, (v) => localStorage.setItem('chat.font', String(v)))
watch(expand, (v) => localStorage.setItem('chat.expand', String(v)))
const hasUpdates = ref(false)
const pending = ref<Page>()
const outgoing = useOutgoing(id)
const { waiting } = outgoing
async function changeQueue(action: QueueAction) {
  const item = current.value?.queue?.items.find((m) => m.id === action.item)
  if (action.action !== 'steer' || !item || !action.turn)
    return api.changeQueue(action)
  const clientId = item.clientId || item.id
  const entry = outgoing.add({
    mode: 'steer',
    thread: action.id,
    turn: action.turn,
    clientId,
    text: item.text,
    files: item.files,
  })
  nextTick(bottom)
  try {
    await api.changeQueue(action)
    entry.sending = false
  } catch (e) {
    outgoing.dismiss(action.id, clientId)
    throw e
  }
}
// Only exact server pages can be bases, never merged scrollback or live text.
const snapshots = new Map<string, Page>()
function remember(page: Page) {
  if (!page.version) return
  snapshots.delete(page.thread.id)
  snapshots.set(page.thread.id, page)
  if (snapshots.size > 8) snapshots.delete(snapshots.keys().next().value!)
}
const choices = ref<Record<string, ModelChoice>>({})
const newModel = ref<ModelChoice>()
const newPermissions = ref<PermissionChoice>({})
const newOverrides = ref<PermissionChoice>({})
const choice = computed(() => choices.value[id.value])
const configured = computed(() =>
  newChat.value ? newModel.value ?? defaultChoice : current.value,
)
let jumpTo = ''
const selectedAgent = ref<{ task: string; turn: string }>()
function showAgent(task: string, turn = current.value?.turn || current.value?.latest || '') {
  selectedAgent.value = { task, turn }
  history.pushState({ panel: 'agent', agent: { task, turn } }, '', location.href)
  sheet.value = 'agent'
}
const joining = ref(false)
async function review() {
  const t = current.value
  if (!t?.turn || joining.value) return
  const g = generation
  warning.value = ''
  if (!t.approvals?.length) {
    joining.value = true
    try {
      await api.connectApprovals(t.id, t.turn)
    } catch (e) {
      if (g !== generation) return
      if (denied(e)) return problem(e)
      warning.value = e instanceof ApiError ? e.message : '未能读取请求，请重试'
    } finally {
      joining.value = false
    }
    if (g !== generation) return
    await sync()
    if (g !== generation || sheet.value || !current.value?.approvals?.length) return
    warning.value = ''
  }
  showSheet('approval')
}
function showSheet(panel: Panel) {
  history.pushState({ panel }, '', location.href)
  sheet.value = panel
}
function closeSheet(message = '') {
  jumpTo = message
  history.back()
}
function chooseDirectory(name: string) {
  if (sheet.value === 'projects') project.value = name
  else chosen.value = name
  closeSheet()
}
async function openProject(path: string, name?: string) {
  const scope = config.value.scope
  const result = await api.openProject(path, name)
  if (config.value.scope === scope) {
    const { projects } = config.value
    const unregistered = { ...config.value.unregistered }
    delete unregistered[result.name]
    config.value = {
      ...config.value,
      projects: projects.includes(result.name) ? projects : [...projects, result.name],
      projectPaths: config.value.projectPaths && !projects.includes(result.name)
        ? { ...config.value.projectPaths, [result.name]: name ? path + '/' + name : path }
        : config.value.projectPaths,
      unregistered,
    }
  }
  return result
}
function updateProjects(options: Config) {
  const previous = config.value
  const changed = (name: string) => name && (!options.projects.includes(name) ||
    previous.projectPaths?.[name] !== options.projectPaths?.[name])
  config.value = options
  if (changed(project.value)) project.value = ''
  if (changed(chosen.value)) chosen.value = ''
}
async function removeProject(target: ProjectTarget) {
  const scope = config.value.scope
  const options = await api.removeProject(target)
  if (scope === config.value.scope) updateProjects({ ...config.value, ...options })
  return options
}
async function trashDirectory(target: TrashTarget) {
  const scope = config.value.scope
  const result = await api.trash(target)
  const { warning: notice, ...options } = result
  if (scope === config.value.scope) updateProjects({ ...config.value, ...options })
  return result
}
function closeModelSheet() {
  // Back visits the effort menu. A selection or dismissal returns to chat.
  history.go(sheet.value === 'model-list' || sheet.value === 'side-model-list' ? -2 : -1)
}
function applyChoice(value: ModelChoice) {
  choices.value[id.value] = value
  closeModelSheet()
}
async function locate(message: string) {
  const el = document.getElementById('message-' + message)
  if (!el || !feed.value) return
  heights.delete(el.id)
  await nextTick()
  if (!el.isConnected || !feed.value) return
  feed.value.scrollTop +=
    el.getBoundingClientRect().top - feed.value.getBoundingClientRect().top - 14
  scroll()
  el.animate(
    [{ outline: '2px solid #77a6ea' }, { outline: '2px solid transparent' }],
    { duration: 1700 },
  )
}
const draft = computed({
  get: () => drafts.value[id.value] || '',
  set: (v) => {
    drafts.value[id.value] = v
  },
})
const queueDisabled = computed(() => busy.value || loading.value || !online.value || !!pending.value)
const { composerText, editor, beginEdit } = useQueueEditor(draft, {
  thread: current,
  change: changeQueue,
  disabled: queueDisabled,
  refresh: sync,
  denied: problem,
})
watch(() => !!editor.value, () => resize(), { flush: 'post' })
const picker = ref<HTMLInputElement>()
const pickedRow = ref<HTMLElement>()
const fileDrafts = ref<Record<string, Picked[]>>({})
const files = computed(() => fileDrafts.value[id.value] || [])
const hasInput = computed(() => !!draft.value.trim() || files.value.length > 0)
const pendingImages = ref(new Set<string>())
const imageDraft = computed<ImageDraft | undefined>(() => {
  if (!config.value.writable) return
  return {
    add: addImage,
    selected: new Set(files.value.flatMap(f => f.source ? [f.source] : [])),
    pending: pendingImages.value,
    disabled: busy.value || !!editor.value,
  }
})
function canPick(count: number) {
  if (files.value.length + pendingImages.value.size + count > 8) {
    warning.value = '每次最多发送 8 个附件'
    return false
  }
  return true
}
let imageError: { src: string; message: string } | undefined
function resetImageRequests() {
  pendingImages.value.clear()
  imageError = undefined
}
async function addImage(src: string, name: string) {
  const target = imageDraft.value
  if (!target || target.disabled || target.selected.has(src) || target.pending.has(src) || !canPick(1)) return
  if (imageError?.src === src && warning.value === imageError.message) warning.value = ''
  const g = generation
  pendingImages.value.add(src)
  let file: File
  try {
    file = await readImage(src, name)
  } catch (e) {
    if (g !== generation) return
    if (e instanceof ApiError && e.code === 401) return problem(e)
    warning.value = e instanceof ApiError ? e.message : '添加图片失败，请检查网络后重试。'
    imageError = { src, message: warning.value }
    return
  } finally {
    if (g === generation) pendingImages.value.delete(src)
  }
  if (g !== generation || !config.value.writable) return
  pick([file], src)
  await nextTick()
  if (pickedRow.value) pickedRow.value.scrollLeft = pickedRow.value.scrollWidth
}
function pick(list: FileList | File[] | null, source?: string) {
  if (!list?.length || (busy.value && !source) || !canPick(list.length)) return
  if (Array.from(list).some((file) => file.size > 25 * 1024 * 1024)) {
    warning.value = '单个附件不能超过 25 MiB'
    return
  }
  const target = (fileDrafts.value[id.value] ||= [])
  for (const file of Array.from(list)) {
    const preview = isImage(file) ? URL.createObjectURL(file) : undefined
    target.push({ file, preview, source })
  }
}
function selectedFiles() {
  if (!picker.value) return
  pick(picker.value.files)
  picker.value.value = ''
}
function paste(e: ClipboardEvent) {
  if (!editor.value && e.clipboardData?.files.length) {
    e.preventDefault()
    pick(e.clipboardData.files)
  }
}
function releaseFiles(target: string) {
  for (const f of fileDrafts.value[target] || [])
    if (f.preview) URL.revokeObjectURL(f.preview)
  delete fileDrafts.value[target]
}
function removeFile(i: number) {
  const [f] = files.value.splice(i, 1)
  if (f.preview) URL.revokeObjectURL(f.preview)
}
const newChat = computed(() => id.value === 'new')
const welcome = computed(() => newChat.value && !waiting.value.length)
const active = computed(
  () =>
    current.value?.state === 'active' || current.value?.state === 'attention',
)
const compactingThreads = ref(new Map<string, 'sending' | 'queued' | 'running'>())
const compactStatus = computed(() => {
  const local = compactingThreads.value.get(id.value)
  const remote = current.value?.compact
  return remote === 'queued' || remote === 'running' ? remote : local ?? remote
})
const compacting = computed(() =>
  compactStatus.value === 'sending' || compactStatus.value === 'running',
)
// Automatic compaction belongs to the active turn. Keep its stop control
// available, independently of any manual request queued for later.
const autoCompacting = computed(() => {
  const thread = current.value
  if (!active.value || !thread?.turn) return false
  if (live.value?.id.startsWith(thread.turn + '/')) return !!live.value.compacting
  return !!thread.autoCompacting
})
const showCompaction = computed(() => autoCompacting.value || compactStatus.value === 'running')
const canCompact = computed(() =>
  config.value.writable && online.value && compactStatus.value !== 'queued' && !busy.value &&
  !loading.value && !compacting.value && !autoCompacting.value && !!current.value?.latest,
)
const cancellingCompacts = ref(new Set<string>())
const cancelFailed = ref('')
const canCancelCompact = computed(() => {
  const request = current.value?.compactRequest
  return config.value.writable && online.value && !loading.value && compactStatus.value === 'queued' &&
    !!request && !cancellingCompacts.value.has(request)
})
const cancelNotice = computed(() => {
  const request = current.value?.compactRequest
  if (!request) return ''
  if (cancellingCompacts.value.has(request)) return '正在取消排队压缩…'
  return request === cancelFailed.value ? '未能确认取消结果，请刷新后重试。' : ''
})
async function cancelCompact() {
  const target = id.value
  const request = current.value?.compactRequest
  if (!canCancelCompact.value || !request) return
  cancellingCompacts.value.add(request)
  cancelFailed.value = ''
  try {
    await api.cancelCompact(target, request)
  } catch (e) {
    if (target !== id.value) return
    if (denied(e)) return problem(e)
    cancelFailed.value = request
  } finally {
    if (target === id.value) await sync()
    cancellingCompacts.value.delete(request)
  }
}
async function compact(target: string, turn: string) {
  if (!canCompact.value || target !== id.value || current.value?.latest !== turn)
    throw new ApiError('会话已更新，请核对后重试。')
  // For an idle thread /compact returns only after compaction finishes.
  // Keep the initial intent stable even if polling sees the new turn first.
  compactingThreads.value.set(target, active.value ? 'sending' : 'running')
  try {
    const result = await api.compact(target, turn)
    if (result.status === 'queued' || result.status === 'running')
      compactingThreads.value.set(target, result.status)
    return result
  } finally {
    if (id.value === target) await sync()
    compactingThreads.value.delete(target)
  }
}
// The server sends growing snapshots. A delayed frame may belong to an older turn.
const visible = computed(() => {
  const partial = live.value
  // Show an ongoing compaction once, in the status line. The finished item
  // joins the normal activity history.
  if (!partial || partial.compacting || !active.value || pending.value) return items.value
  if (
    !demo &&
    current.value?.turn &&
    !partial.id.startsWith(current.value.turn + '/')
  )
    return items.value
  const index = items.value.findIndex((item) => item.id === partial.id)
  if (index < 0) return [...items.value, partial]
  const saved = items.value[index]
  if (partial.role === 'activity') {
    if (saved.attachments || (saved.status && saved.status !== 'inProgress'))
      return items.value
    return items.value.map((item) => (item.id === partial.id ? partial : item))
  }
  // A page can already contain the full text when the completion event arrives.
  if (partial.completedAtMs && !saved.completedAtMs && partial.text === saved.text) {
    const completed = {
      ...saved,
      phase: partial.phase ?? saved.phase,
      completedAtMs: partial.completedAtMs,
    }
    return items.value.map(item => item.id === partial.id ? completed : item)
  }
  if (
    saved.questions ||
    saved.attachments ||
    (!partial.questions && saved.text.length >= partial.text.length)
  )
    return items.value
  return items.value.map((item) => (item.id === partial.id ? partial : item))
})
// The terminal list also includes long-lived commands outside the latest page.
// Count an in-flight command only once when it appears in both feeds.
const runningTasks = computed(() => {
  const thread = current.value
  if (!thread || !online.value || loading.value) return []
  const tasks = new Map((thread.tasks || []).map((task) => [task.id, task]))
  if (!thread.turn || !active.value) return [...tasks.values()]
  const wrappers = new Set(thread.tasks?.map((task) => task.terminalId))
  const prefix = thread.turn + '/'
  const latest = snapshots.get(thread.id)?.items ?? items.value
  const commands = new Map(
    latest.filter((m) => m.hasCommand).map((m) => [m.id, m]),
  )
  const event = live.value
  if (
    event?.hasCommand &&
    (!commands.has(event.id) || commands.get(event.id)?.status === 'inProgress')
  )
    commands.set(event.id, event)
  for (const m of commands.values()) {
    if (m.status !== 'inProgress' || !m.id.startsWith(prefix)) continue
    const key = m.id.slice(prefix.length)
    if (wrappers.has(key)) continue
    if (m.batch) {
      tasks.delete(key)
      for (const entry of m.batch)
        tasks.set(entry.id, { ...entry, ...tasks.get(entry.id) })
      continue
    }
    const terminal = tasks.get(key)
    if (m.task) {
      // A live item may have a start timestamp absent from the terminal list.
      const task = m.task.agent && !terminal?.agent ? m.task : terminal || m.task
      tasks.set(key, { ...m.task, ...task, id: key })
    } else if (!terminal) {
      tasks.set(key, { id: key, name: m.detail || '终端', agent: false })
    }
  }
  return [...tasks.values()]
})
const threadAccess = ref<PermissionChoice>({})
const access = computed({
  get: () => newChat.value ? newOverrides.value : threadAccess.value,
  set(value: PermissionChoice) {
    if (!newChat.value) threadAccess.value = value
    else newOverrides.value = value
  },
})
const canSetPermissions = computed(() => config.value.writable && config.value.canSetPermissions)
const nextAccess = computed(() => presetName(access.value.sandbox, access.value.approval) || [
  access.value.sandbox && sandboxLabels[access.value.sandbox],
  access.value.approval && approvalLabels[access.value.approval],
].filter(Boolean).join(' · '))
// Snapshot the source before open() clears it. Display-only sandbox hints
// (including lastSandbox from an earlier turn) must never grant permissions.
function inheritSettings(source?: Thread) {
  delete choices.value.new
  newOverrides.value = {}
  newModel.value = choice.value ?? (source?.model || source?.effort
    ? { model: source.model || defaultChoice.model, effort: source.effort || defaultChoice.effort }
    : undefined)
  const sandbox = threadAccess.value.sandbox ?? source?.sandbox
  const approval = threadAccess.value.approval ?? source?.approval
  newPermissions.value = canSetPermissions.value ? {
    sandbox: sandbox && Object.hasOwn(sandboxLabels, sandbox)
      ? sandbox as PermissionChoice['sandbox'] : undefined,
    approval: approval === 'auto' || approval === 'manual' || approval === 'never'
      ? approval : undefined,
  } : {}
}
// Only the last opened thread's display mode is kept across app restarts.
// Never send the hint back to Codex or apply it to another thread.
const lastMode = ref('')
const sentMode = ref('')
function modeKey() {
  return 'sandbox.' + config.value.scope
}
function cacheMode(mode?: string) {
  if (!mode || !Object.hasOwn(sandboxLabels, mode) || mode === lastMode.value) return
  lastMode.value = mode
  try {
    if (!demo) localStorage.setItem(modeKey(), id.value + '/' + mode)
  } catch {
    // A full browser store must not turn a successful send into a failure.
  }
}
function previousMode(target: string) {
  if (demo || !config.value.scope) return ''
  const [thread, mode] = (localStorage.getItem(modeKey()) || '').split('/')
  return thread === target && Object.hasOwn(sandboxLabels, mode) ? mode : ''
}
const confirmedMode = computed(() => {
  if (newChat.value) return newPermissions.value.sandbox ?? 'workspaceWrite'
  if (sentMode.value) return sentMode.value
  return loading.value ? '' : current.value?.sandbox || ''
})
const permission = computed(() => access.value.sandbox || confirmedMode.value || lastMode.value)
const scopeLabel = computed(() => {
  const labels: Record<string, string> = sandboxLabels
  if (confirmedMode.value) return labels[confirmedMode.value]
  if (lastMode.value) return '上次 · ' + labels[lastMode.value]
  return loading.value ? '正在核对权限' : '发送时核实权限'
})
// A send response only confirms the sandbox. Wait for the new turn before
// combining it with a reviewer, which may have changed since the last turn.
const confirmedApproval = computed(() => newChat.value ? newPermissions.value.approval ?? 'onRequest'
  : !sentMode.value && !loading.value ? current.value?.approval : undefined)
const currentPreset = computed(() => presetName(confirmedMode.value, confirmedApproval.value))
const approvalLabel = computed(() => confirmedApproval.value
  ? approvalLabels[confirmedApproval.value] : '沿用会话')
const currentAccess = computed(() => {
  if (currentPreset.value) return currentPreset.value
  if (confirmedMode.value && confirmedApproval.value)
    return scopeLabel.value + ' · ' + approvalLabel.value
  return scopeLabel.value
})
const permissionLabel = computed(() => nextAccess.value
  ? '下次 · ' + nextAccess.value : currentAccess.value)
const canFollow = computed(
  () =>
    !loading.value &&
    !!current.value?.turn &&
    !busy.value &&
    !compacting.value &&
    online.value &&
    !pending.value,
)
const states: Record<string, string> = {
  active: '运行中',
  attention: '等待处理',
  idle: '空闲',
  failed: '失败',
  interrupted: '已停止',
  completed: '已完成',
}
function turnOf(id: string) {
  return id.slice(0, id.indexOf('/') + 1)
}
// Use stored messages, never streaming deltas. For older transcripts without
// phases, only the last item of a finished turn can be the answer.
const finalReplies = computed(() => {
  const replies = new Set<string>()
  const messages = items.value
  let answer: Message | undefined
  for (let i = 0; i < messages.length; i++) {
    const m = messages[i]
    const turn = turnOf(m.id)
    const next = messages[i + 1]
    const end = !next || (turn ? turn !== turnOf(next.id) : next.role === 'user')
    if (m.role === 'assistant' && !m.questions && m.text.trim() &&
        (m.phase === 'final_answer' || (!m.phase && end && !answer)))
      answer = m
    if (!end) continue
    const running = active.value && (turn && current.value?.turn
      ? turn === current.value.turn + '/' : !next)
    if (answer && !running) replies.add(answer.id)
    answer = undefined
  }
  return replies
})
const timedProgress = computed(() => progressTimes(visible.value, finalReplies.value))
// Only the thread's task list can precede the corresponding history or live
// item. Keep the first observed turn and preceding stored item across polls.
type PendingAgent = { id: string; after: string; task: RunningTask }
const pendingAgents = computed<Map<string, PendingAgent>>((previous) => {
  const agents = new Map<string, PendingAgent>()
  const thread = current.value
  if (!thread || loading.value) return agents
  if (pending.value) return previous ?? agents
  for (const task of thread.tasks ?? []) {
    if (!task.agent || task.parentId || task.terminalId || task.reportTurn) continue
    const prior = previous?.get(task.id)
    if (prior) agents.set(task.id, { ...prior, task })
    else if (thread.turn && active.value)
      agents.set(task.id, {
        id: thread.turn + '/' + task.id,
        after: items.value.at(-1)?.id ?? '',
        task,
      })
  }
  return agents
})
const blocks = computed(() => {
  const rows: (Message & { calls?: Message[] })[] = []
  const missing = new Map(pendingAgents.value)
  if (!online.value || pending.value || !active.value) missing.clear()
  if (missing.size) {
    for (const m of visible.value) {
      // Built-in agents use a separate item ID for each lifecycle event.
      if (m.agentId) missing.delete(m.agentId)
      if (m.hasCommand) missing.delete(m.id.slice(turnOf(m.id).length))
      for (const entry of m.batch ?? []) missing.delete(entry.id)
      if (!missing.size) break
    }
  }
  const byAnchor = new Map<string, PendingAgent[]>()
  for (const agent of missing.values()) {
    const group = byAnchor.get(agent.after) ?? []
    group.push(agent)
    byAnchor.set(agent.after, group)
  }
  function agentRow(id: string, task: RunningTask, status: Message['status']) {
    const batch = /^batch\/(\d+)\//.exec(task.id)
    const call: Message = {
      id,
      role: 'activity',
      text: '子Agent',
      agentId: task.id,
      detail: batch ? task.name + ' · ' + (Number(batch[1]) + 1) : task.name,
      status,
    }
    rows.push({ ...call, calls: [call] })
  }
  function placeholders(anchor: string) {
    for (const { id, task } of byAnchor.get(anchor) ?? []) agentRow(id, task, 'inProgress')
  }
  placeholders('')
  for (const m of visible.value) {
    if (m.batch) {
      // Retain the original item ID for history merging and the turn prefix
      // for detail requests. Only split the rows at display time.
      for (const entry of m.batch) {
        const id = turnOf(m.id) + entry.id
        agentRow(id, entry, m.status)
      }
    } else {
      const previous = rows.at(-1)
      if (m.role !== 'activity') rows.push(m)
      else if (
        previous?.calls &&
        !previous.agentId &&
        !m.agentId &&
        turnOf(previous.id) === turnOf(m.id)
      )
        previous.calls.push(m)
      else rows.push({ ...m, calls: [m] })
    }
    placeholders(m.id)
  }
  return rows
})
function when(t: number) {
  const dt = new Date(t * 1000)
  return dt.toDateString() === new Date().toDateString()
    ? dt.toTimeString().slice(0, 5)
    : dt.getMonth() + 1 + '月' + dt.getDate() + '日'
}
function denied(e: unknown) {
  return e instanceof ApiError && [401, 403].includes(e.code)
}
function connectionError(e: unknown) {
  if (!navigator.onLine) return '连接中断，设备已离线。请检查网络和 VPN。'
  if (e instanceof DOMException && e.name === 'TimeoutError')
    return '连接 agentbox 超时，请检查网络、VPN 和主机状态。'
  return '连接中断，无法连接 agentbox。请检查网络、VPN 和主机状态。'
}
function problem(e: unknown) {
  online.value = false
  syncedAt.value = 0
  error.value = e instanceof ApiError ? e.message : connectionError(e)
  if (e instanceof ApiError && [401, 403, 404].includes(e.code)) {
    questionDrafts.value = {}
    questionResults.value.clear()
    readVersion++
    listVersion++
    outgoing.clear(denied(e) ? undefined : id.value)
    snapshots.clear()
    resetHistory()
    paging.value = loading.value = false
    closeLive()
    pending.value = undefined
    live.value = undefined
    current.value = undefined
    rows.value = []
    next.value = ''
    listY = 0
    listPaged = false
    localStorage.removeItem(key())
    localStorage.removeItem(modeKey())
    lastMode.value = sentMode.value = ''
    access.value = {}
    if (denied(e)) {
      sideChats.value = {}
      restoreDrafts('', [])
      Object.keys(fileDrafts.value).forEach(releaseFiles)
      seen.value = {}
      query.value = project.value = findMessage.value = ''
      fullText.value = false
      choices.value = {}
      newModel.value = undefined
      newPermissions.value = newOverrides.value = {}
      models.clear()
      usage.clear()
      // Leave the URL intact so a successful retry also reopens the socket.
      generation++
      resetImageRequests()
      indexing.value = undefined
      clearTimeout(search)
      history.replaceState({}, '', location.href)
      sheet.value = undefined
      id.value = ''
      warning.value = ''
      config.value = { projects: [], writable: false, scope: '' }
    }
    if (e.code === 404 && id.value) {
      delete sideChats.value[id.value]
      const stale = id.value
      history.replaceState({}, '', '#/')
      open('')
      void initialChat(stale).catch(problem)
    }
  }
}
function ok() {
  online.value = true
  error.value = ''
}
function key() {
  return 'last.' + config.value.scope
}
function merge(a: Message[], b: Message[]) {
  return [...new Map([...a, ...b].map((m) => [m.id, m])).values()]
}
let listPaged = false
const searchCurrent = computed(() =>
  current.value && (!project.value || project.value === current.value.project),
)
const listLoading = ref(false)
const listError = ref('')
async function loadList(more = false) {
  listLoading.value = true
  listError.value = ''
  const v = ++listVersion
  listing = v
  listCheckedAt = Date.now()
  try {
    const page = await api.list(
      query.value.trim(),
      project.value,
      more ? next.value : '',
      fullText.value && !!query.value.trim(),
    )
    if (v !== listVersion || sheet.value !== 'threads') return
    listPaged = more
    rows.value = more
      ? [
          ...new Map(
            [...rows.value, ...page.threads].map((t) => [t.id, t]),
          ).values(),
        ]
      : page.threads
    next.value = page.next || ''
    ok()
  } catch (e) {
    if (v === listVersion && sheet.value === 'threads') {
      listError.value = e instanceof ApiError ? e.message : connectionError(e)
      if (denied(e)) problem(e)
    }
  } finally {
    if (v === listing) listing = 0
    if (v === listVersion) listLoading.value = false
  }
}
// Each cursor reads the page immediately before its saved message ID.
// Map order goes from the newest boundary to the oldest.
const cursors = new Map<string, string>()
let releaseTimer = 0
function resetHistory(page?: Page) {
  clearTimeout(releaseTimer)
  releaseTimer = 0
  cursors.clear()
  older.value = page?.next || ''
  items.value = page?.items || []
}
function releaseHistory() {
  releaseTimer = 0
  if (
    sheet.value ||
    paging.value ||
    detached.value ||
    pending.value ||
    !online.value ||
    !feed.value ||
    !cursors.size
  )
    return
  // Cut only at a known page boundary outside the two-screen buffer.
  const limit =
    feed.value.getBoundingClientRect().top - 2 * feed.value.clientHeight
  let cut = -1
  for (const [cursor, first] of cursors) {
    if (cut < 0) {
      const start = document.getElementById('message-' + first)
      if (!start || start.getBoundingClientRect().top > limit) continue
      cut = items.value.findIndex((m) => m.id === first)
      if (cut <= 0) return
      older.value = cursor
    }
    cursors.delete(cursor)
  }
  if (cut > 0) {
    const restore = pinReadingPosition(feed.value)
    items.value = items.value.slice(cut)
    nextTick(restore)
  }
}
function bottom() {
  if (pending.value) {
    resetHistory(pending.value)
    pending.value = undefined
    nextTick(bottom)
    return
  }
  if (feed.value) {
    feed.value.scrollTop = feed.value.scrollHeight
  }
  detached.value = false
  hasUpdates.value = false
}
function bottomGap(node: HTMLElement) {
  return node.scrollHeight - node.clientHeight - node.scrollTop
}
function scroll() {
  const node = feed.value
  if (!node) return
  // While composing, even a short scroll up is a deliberate reading position.
  const tolerance = document.activeElement === input.value ? 1 : 65
  detached.value = bottomGap(node) > tolerance
  if (!detached.value && !pending.value) hasUpdates.value = false
  if (detached.value || pending.value) {
    clearTimeout(releaseTimer)
    releaseTimer = 0
  } else if (!releaseTimer && cursors.size > 3) {
    releaseTimer = window.setTimeout(releaseHistory, 30000)
  }
  checkEarlier()
}
function checkEarlier() {
  const node = feed.value
  if (
    !node ||
    sheet.value ||
    document.hidden ||
    !online.value ||
    !older.value ||
    loading.value ||
    fetching.value
  )
    return
  if (
    node.scrollHeight <= node.clientHeight + 65 ||
    (detached.value && node.scrollTop <= node.clientHeight * 0.65)
  )
    void sync(true)
}
const syncedAt = ref(0)
const paging = ref(false)
const fetching = ref(0)
// Only acknowledge the exact revision rendered at the end of this thread.
const unread = computed(() => {
  const t = current.value
  if (!t?.unreadRevision || !config.value.writable || !online.value ||
      sheet.value || loading.value || detached.value || pending.value ||
      findMessage.value || !syncedAt.value || seen.value[t.id] === t.unreadRevision) return
  return t.unreadRevision
})
watch([unread, syncedAt], async ([revision]) => {
  if (!revision || document.hidden || !api.markRead) return
  const target = id.value, scope = config.value.scope
  try {
    const { marked } = await api.markRead(target, revision)
    if (marked && scope === config.value.scope) seen.value[target] = revision
  } catch (e) {
    if (scope === config.value.scope && denied(e)) problem(e)
  }
}, { flush: 'post' })

let refreshAfterPaging = false
const indexing = ref<{ id: string; delays: number[] }>()
const pendingIndex = computed(() => indexing.value?.id === id.value ? indexing.value : undefined)
// Retry a transient read once. Never retry a submission or an access denial.
async function wakeRead<T>(
  first: Promise<T>,
  retry: () => Promise<T>,
  current = () => true,
  retryGateway = false,
) {
  try {
    return await first
  } catch (e) {
    const gateway = retryGateway && e instanceof ApiError && [502, 503, 504].includes(e.code)
    if (!(e instanceof TypeError || gateway) || !navigator.onLine || document.hidden || !current()) throw e
    await new Promise((resolve) => setTimeout(resolve, 450))
    if (document.hidden || !navigator.onLine || !current()) throw e
    return retry()
  }
}
async function sync(more = false, firstRead?: Promise<Page>, checkPermission = false, reconnect = false) {
  if (paging.value) {
    if (!more) refreshAfterPaging = true
    return
  }
  if (
    (more && (fetching.value || loading.value || !older.value)) ||
    !id.value ||
    newChat.value
  )
    return
  const v = ++readVersion,
    g = generation
  fetching.value = v
  if (more) paging.value = true
  try {
    const base = more ? undefined : snapshots.get(id.value)
    const cursor = more ? older.value : ''
    const preview = live.value
    const read = () => api.read(id.value, cursor, base, checkPermission)
    const request = firstRead ?? read()
    const created = !!pendingIndex.value
    const p = reconnect || firstRead || created
      ? await wakeRead(request, read, () => g === generation && v === readVersion, created)
      : await request
    if (g !== generation || v !== readVersion) return
    if (created) {
      indexing.value = undefined
      listen(id.value)
    }
    outgoing.reconcile(p, more)
    if (!more) {
      // An unchanged (204) response also confirms the current thread is fresh.
      syncedAt.value = Date.now()
      remember(p)
      // Repair a missed start or completion after reconnecting, but don't
      // discard a newer event that arrived while the read was in flight.
      if (live.value === preview && (preview?.compacting || p.thread.autoCompacting))
        live.value = undefined
      if (p !== base || !sentMode.value) {
        sentMode.value = ''
        cacheMode(p.thread.sandbox || p.thread.lastSandbox)
      }
      if (p === base && current.value) {
        ok()
        return
      }
    }
    const restore = more && feed.value && pinReadingPosition(feed.value)
    const first = !current.value
    if (more) {
      cursors.set(cursor, items.value[0]?.id || '')
      items.value = merge(p.items, items.value)
      older.value = p.next && !cursors.has(p.next) ? p.next : ''
    } else {
      if (
        !first &&
        detached.value &&
        p.items.length &&
        p.items.at(-1)?.id !== items.value.at(-1)?.id
      )
        hasUpdates.value = true
      if (first || !p.next || !items.value.length) {
        pending.value = undefined
        resetHistory(p)
      } else if (p.items.some((m) => items.value.some((x) => x.id === m.id))) {
        pending.value = undefined
        const start = items.value.findIndex((x) => x.id === p.items[0]?.id)
        items.value =
          start < 0
            ? merge(items.value, p.items)
            : [...items.value.slice(0, start), ...p.items]
      } else if (detached.value || sheet.value || pending.value) {
        // The latest page no longer overlaps our reading position. Keep the
        // two pages separate so we never imply that the gap is empty.
        pending.value = p
        hasUpdates.value = true
      } else {
        resetHistory(p)
      }
      if (
        p.thread.state === 'failed' &&
        (current.value?.state !== 'failed' || current.value.latest !== p.thread.latest)
      ) usage.clear()
      current.value = p.thread
      if (
        !active.value ||
        (live.value &&
          !demo &&
          p.thread.turn &&
          !live.value.id.startsWith(p.thread.turn + '/'))
      )
        live.value = undefined
    }
    ok()
    loading.value = false
    await nextTick()
    if (g !== generation) return
    if (more) {
      if (restore) restore()
      scroll()
    } else if (first || canAutoFollow()) bottom()
  } catch (e) {
    if (g !== generation || v !== readVersion) return
    // turn/start can finish before Codex lists the new thread for this account.
    // After the quick retries, leave it to the regular poll. The server
    // answered, so keep other chats online while this one is being indexed.
    if (pendingIndex.value && e instanceof ApiError && e.code === 404) {
      if (navigator.onLine) ok()
      const delay = pendingIndex.value.delays.shift()
      if (delay !== undefined) {
        await new Promise((resolve) => setTimeout(resolve, delay))
        if (g === generation && v === readVersion) void sync()
      }
    } else if (e instanceof TypeError && document.hidden && current.value) lost()
    else problem(e)
  } finally {
    if (v === fetching.value) fetching.value = 0
    if (g === generation && v === readVersion) {
      paging.value = false
      loading.value = false
      if (refreshAfterPaging) {
        refreshAfterPaging = false
        void sync()
      } else requestAnimationFrame(checkEarlier)
    }
  }
}
let listY = 0,
  listing = 0
function excerpt(text: string) {
  const term = query.value.trim()
  const index = text.toLowerCase().indexOf(term.toLowerCase())
  if (index < 0) return { before: text }
  const end = index + term.length
  return {
    before: (index > 24 ? '…' : '') + text.slice(Math.max(0, index - 24), index),
    match: text.slice(index, end),
    after: text.slice(end),
  }
}
function openHit(thread: Thread) {
  go(thread.id)
  if (fullText.value && query.value.trim()) findMessage.value = query.value.trim()
}
// Search hits point to conversations. Walk the regular, authorized history
// pages to the newest matching message without replacing the live head.
watch([findMessage, loading, fetching, sheet, online], async () => {
  if (!findMessage.value || loading.value || fetching.value || sheet.value || !online.value) return
  const term = findMessage.value.toLowerCase()
  let match: Message | undefined
  for (let i = items.value.length - 1; i >= 0; i--) {
    const m = items.value[i]
    if (m.role !== 'activity' && m.text.toLowerCase().includes(term)) {
      match = m
      break
    }
  }
  if (!match && older.value) return void sync(true)
  findMessage.value = ''
  if (match) await locate(match.id)
  else warning.value = '未在当前消息中找到原文'
}, { flush: 'post' })
function go(target: string) {
  if (target === id.value) return closeSheet()
  history.replaceState({}, '', '#/' + target)
  open(target)
  if (target === 'new') nextTick(() => input.value?.focus())
}
// A new front end can arrive while the previous server finishes active turns.
watch(waitingForSide, (waiting) => {
  if (!waiting) return
  configCheckAt = 0
  void refreshProjects()
})
watch(sheet, (panel, previous) => {
  if (panel === 'permissions' && !canSetPermissions.value) {
    // A tab can outlive a backend upgrade. Retry now instead of waiting for
    // the normal five-minute refresh or opening unrelated settings.
    configCheckAt = 0
    void refreshProjects()
  }
  if (!panel) nextTick(checkEarlier)
  if (previous === 'threads') {
    listY = list.value?.scrollTop || 0
    clearTimeout(search)
    listVersion++
  }
  if ((panel === 'settings' || panel === 'permissions') && current.value?.latest && !confirmedMode.value && !fetching.value)
    void sync(false, undefined, true)
  if (panel === 'directory' || panel === 'threads' || panel === 'projects')
    void refreshProjects(!!config.value.canBrowse)
  if (panel === 'threads') {
    if (!rows.value.length || !listY) void loadList()
    nextTick(() => {
      if (list.value) list.value.scrollTop = listY
    })
  }
})
function route() {
  const t = location.hash.slice(2)
  if (t === 'new' && config.value.writable) return t
  if (demo && /^\d+$/.test(t)) return t
  return /^[a-f0-9-]{36}$/i.test(t) ? t : ''
}
function listen(target: string) {
  const g = generation
  closeLive = api.listen(target, (msg) => {
    if (g !== generation) return
    if (!msg) {
      if (!document.hidden) void sync()
      return
    }
    if (!live.value && !active.value && !document.hidden && !fetching.value)
      void sync()
    live.value = msg
    if (canAutoFollow()) nextTick(bottom)
    else hasUpdates.value = true
  })
}
function open(target: string, options: {
  firstRead?: Promise<Page>
  sandbox?: string
  previous?: Thread
} = {}) {
  const { firstRead, sandbox = '', previous } = options
  if (target === 'new' && !drafts.value.new && !fileDrafts.value.new?.length)
    inheritSettings(previous ?? (loading.value ? undefined : current.value))
  // Keep deltas during review, but never restore approval buttons on a return visit.
  if (current.value?.approvals?.length) snapshots.delete(current.value.id)
  const previousProject = current.value?.configuredProject === false ||
    !config.value.projects.includes(current.value?.project ?? '')
    ? ''
    : current.value?.project
  closeLive()
  generation++
  resetImageRequests()
  sheet.value = savedPanel()
  selectedAgent.value = history.state?.agent
  jumpTo = ''
  findMessage.value = ''
  paging.value = false
  refreshAfterPaging = false
  warning.value = ''
  clearRows()
  resetHistory()
  syncedAt.value = 0
  current.value = live.value = undefined
  detached.value = false
  hasUpdates.value = false
  pending.value = undefined
  id.value = target
  threadAccess.value = {}
  lastMode.value = previousMode(target)
  sentMode.value = sandbox
  cacheMode(sandbox)
  loading.value = true
  if (!target) {
    loading.value = false
  } else if (newChat.value) {
    if (!hasInput.value)
      chosen.value =
        project.value || previousProject || config.value.projects[0] || ''
    loading.value = false
  } else {
    if (!demo) localStorage.setItem(key(), target)
    const cached = snapshots.get(target)
    if (cached && online.value) {
      resetHistory(cached)
      current.value = cached.thread
      cacheMode(cached.thread.sandbox || cached.thread.lastSandbox)
      nextTick(bottom)
    }
    if (!pendingIndex.value) listen(target)
    void sync(false, firstRead, !cached?.thread.sandbox)
  }
  nextTick(resize)
}
function openCreated(target: string, sandbox?: string) {
  indexing.value = { id: target, delays: [100, 300, 900] }
  history.replaceState({}, '', '#/' + target)
  open(target, { sandbox })
}
function draftAnswer(answers: string[]) {
  const text = answerText(answers)
  composerText.value = composerText.value ? composerText.value + '\n' + text : text
  nextTick(() => {
    resize()
    input.value?.focus()
  })
}
function answerQuestion(message: Message, answers: string[] | null) {
  if (!message.questions || busy.value || !current.value || pending.value) return
  const key = id.value + '/' + message.id
  if (questionResults.value.has(key) || answered.value.has(message.id)) return
  void submit(active.value ? 'steer' : 'start', {
    key,
    text: encodeReply(message.id, message.questions, answers),
    preview: answerText(answers),
    skipped: answers === null,
  })
}
async function submit(mode: SendMode = 'start', reply?: { key: string; text: string; preview: string; skipped: boolean }) {
  if (
    !config.value.writable ||
    compacting.value ||
    busy.value ||
    loading.value ||
    !online.value ||
    (!reply && (!hasInput.value || pendingImages.value.size)) ||
    (mode === 'start' ? active.value : !canFollow.value) ||
    (!newChat.value && !current.value)
  )
    return
  if (newChat.value && !chosen.value) return showSheet('directory')
  const permissions = newChat.value ? {
    sandbox: access.value.sandbox ?? newPermissions.value.sandbox,
    approval: access.value.approval ?? newPermissions.value.approval,
  } : access.value
  if (mode === 'start' && (permissions.sandbox || permissions.approval) && !canSetPermissions.value) {
    warning.value = '权限设置暂不可用，消息未发送。请点盾牌重新核对。'
    return
  }
  const model = choice.value ?? (newChat.value ? newModel.value : undefined)
  const origin = id.value,
    g = generation
  const text = reply?.text ?? draft.value
  busy.value = true
  warning.value = ''
  const request = crypto.randomUUID()
  const selected = reply ? [] : files.value
  const entry = outgoing.add({
    thread: origin,
    mode,
    turn: mode === 'start' ? undefined : current.value?.turn,
    clientId: request,
    text: reply?.preview ?? text,
    files: selected.map(({ file }) => file.name),
  })
  if (!reply) {
    delete drafts.value[origin]
    delete fileDrafts.value[origin]
  }
  nextTick(() => {
    if (g !== generation) return
    resize()
    bottom()
  })
  try {
    const r = await api.send({
      files: selected,
      mode,
      turn: entry.turn,
      id: newChat.value ? undefined : origin,
      project: newChat.value ? chosen.value : current.value!.project,
      title:
        newChat.value && !text.trim()
          ? selected[0].file.name.slice(0, 80)
          : '',
      text,
      request,
      choice: mode === 'start' ? model : undefined,
      ...(mode === 'start' && canSetPermissions.value ? permissions : {}),
    })
    entry.thread = r.id
    entry.turn = r.turn
    entry.sending = false
    if (mode === 'start') delete choices.value[origin]
    if (reply) {
      questionResults.value.set(reply.key, reply.skipped ? 'skipped' : 'answered')
      if (reply.skipped) delete questionDrafts.value[reply.key]
    } else {
      for (const f of selected) if (f.preview) URL.revokeObjectURL(f.preview)
      if (origin === 'new' && g === generation) chosen.value = ''
    }
    if (g !== generation) return
    if (mode === 'start') access.value = {}
    if (newChat.value) {
      openCreated(r.id, r.sandbox)
    } else {
      if (mode === 'start') {
        sentMode.value = r.sandbox || ''
        cacheMode(r.sandbox)
        bottom()
      }
      await sync()
    }
  } catch (e) {
    outgoing.dismiss(origin, request)
    if (!reply && config.value.scope) {
      drafts.value[origin] = text
      fileDrafts.value[origin] = selected
    }
    if (g !== generation) return
    if (denied(e)) return problem(e)
    if (e instanceof ApiError && e.thread && newChat.value) {
      if (model) choices.value[e.thread] = model
      delete choices.value.new
      drafts.value[e.thread] = text
      if (fileDrafts.value.new) {
        fileDrafts.value[e.thread] = fileDrafts.value.new
        delete fileDrafts.value.new
      }
      delete drafts.value.new
      chosen.value = ''
      openCreated(e.thread)
    }
    if (!(e instanceof ApiError)) problem(e)
    warning.value = e instanceof ApiError
      ? e.message
      : '发送时连接中断，发送结果未确认。请先核对会话记录，避免重复发送。'
    void sync()
  } finally {
    busy.value = false
    nextTick(resize)
  }
}
async function stop() {
  const g = generation,
    turn = current.value?.turn
  if (
    !config.value.writable ||
    !turn ||
    loading.value ||
    busy.value ||
    pending.value ||
    !confirm('停止当前轮次？已完成的修改会保留。')
  )
    return
  busy.value = true
  try {
    await api.stop(id.value, turn)
    if (g === generation) {
      live.value = undefined
      await sync()
    }
  } catch (e) {
    if (g !== generation) return
    if (denied(e)) return problem(e)
    warning.value = '停止状态未确认，请刷新查看。'
  } finally {
    busy.value = false
  }
}
// Queue, attachments and task cards can change the footer independently.
// Only follow them if the reader was at the end before the padding changed.
const footerObserver = new ResizeObserver(([entry]) => {
  const height = entry.borderBoxSize[0].blockSize
  if (height === footerHeight.value) return
  const node = feed.value
  const pinned = node && bottomGap(node) <= 1
  footerHeight.value = height
  if (pinned) nextTick(followLatest)
})
function canAutoFollow() {
  // Keep an inline answer in view while the agent continues working.
  return !detached.value && !pending.value && !document.activeElement?.matches('.questions textarea')
}
function followLatest() {
  const node = feed.value
  if (node && canAutoFollow() && bottomGap(node) > 1)
    node.scrollTop = node.scrollHeight
}
// A local /compact adds a row before the next thread sync.
watch(showCompaction, (show) => {
  if (show) followLatest()
}, { flush: 'post' })
// With interactive-widget=resizes-content the keyboard shrinks the window.
// Android Back can dismiss it without blurring the field.
const keyboardOpen = ref(false)
const keyboardFeedHeight = ref<number>()
let fullHeight = window.innerHeight
let viewportWidth = window.innerWidth
function viewportChanged() {
  const { innerWidth, innerHeight } = window
  const editing = document.activeElement?.matches(
    'textarea, input[type="search"], input[type="text"]',
  )
  if (innerWidth !== viewportWidth || (!editing && !keyboardOpen.value)) {
    viewportWidth = innerWidth
    fullHeight = innerHeight
  }
  fullHeight = Math.max(fullHeight, innerHeight)
  // Ignore the smaller changes caused by Chrome's address bar.
  keyboardOpen.value =
    navigator.maxTouchPoints > 0 && fullHeight - innerHeight > 120
  const node = feed.value
  const previous = keyboardFeedHeight.value
  if (!keyboardOpen.value || !node || document.activeElement !== input.value) {
    keyboardFeedHeight.value = undefined
  } else if (previous !== undefined) {
    // During typing, keep messages still when the candidate strip toggles.
    const available = innerHeight - node.offsetTop
    if (available < previous || available - previous > 64)
      keyboardFeedHeight.value = available
  }
  // Measure only after the keyboard layout has been applied.
  if (!nativeSizing) nextTick(resize)
  nextTick(followLatest)
}
const nativeSizing = CSS.supports('field-sizing', 'content')
function resize(event?: Event) {
  const el = input.value
  if (!el) return
  // Chrome can briefly report a shorter viewport while opening the keyboard.
  // Start tracking candidate strip changes only on the first edit after opening.
  if (!el.value) keyboardFeedHeight.value = undefined
  else if (event?.type === 'input' && keyboardOpen.value && !newChat.value)
    keyboardFeedHeight.value ??= feed.value?.clientHeight
  if (!newChat.value && event instanceof InputEvent && event.isComposing) {
    // scrollHeight includes the tentative text and is at least the current
    // inner height. Grow on wrap, then wait for commit or cancel to shrink.
    el.style.height = el.scrollHeight + 'px'
    return
  }
  if (nativeSizing) {
    el.style.removeProperty('height')
    return
  }
  // Older engines need a measurement. Never collapse the focused textarea
  // around its caret, even briefly during composition or deletion.
  const measure = el.cloneNode(false) as HTMLTextAreaElement
  measure.style.cssText = `position:absolute;visibility:hidden;height:0;width:${el.clientWidth}px`
  measure.value = el.value
  el.after(measure)
  const height = measure.scrollHeight
  measure.remove()
  el.style.height = height + 'px'
}
const copyCode = useCodeCopy(warning)
let refresh = 0,
  search = 0
watch([query, project, fullText], () => {
  if (!query.value.trim()) fullText.value = false
  listVersion++
  rows.value = []
  next.value = ''
  listError.value = ''
  listLoading.value = true
  listY = 0
  if (list.value) list.value.scrollTop = 0
  listPaged = false
  clearTimeout(search)
  if (sheet.value === 'threads')
    search = window.setTimeout(() => loadList(), 240)
})
let projectRequest = 0
const projectError = ref('')
const syncingProjects = ref(false)
async function refreshProjects(force = false) {
  if (document.hidden || !config.value.scope || syncingProjects.value) return
  if (!force && Date.now() < configCheckAt) return
  if (force) {
    projectError.value = ''
    syncingProjects.value = true
  }
  const request = ++projectRequest
  const previous = config.value
  configCheckAt = Date.now() + 5 * 60_000
  try {
    const updated = await api.config(force)
    if (request !== projectRequest || previous !== config.value) return
    if (updated.scope !== previous.scope) {
      problem(new ApiError('登录身份已更改，请重新连接', undefined, 403))
      return
    }
    updateProjects(updated)
    if (!updated.writable) sideChats.value = {}
  } catch (e) {
    if (request !== projectRequest || previous !== config.value) return
    configCheckAt = Date.now() + 30_000
    if (denied(e)) problem(e)
    else if (force) projectError.value = '同步失败，显示上次的项目列表。'
  } finally {
    if (force) syncingProjects.value = false
    if (waitingForSide.value) configCheckAt = Date.now() + 3000
  }
}
function resume(event?: Event) {
  if (document.hidden || busy.value) return
  if (!config.value.scope) return void init()
  void refreshProjects()
  if (
    sheet.value === 'threads' &&
    (event || Date.now() - listCheckedAt >= 30_000) &&
    !listing &&
    !listPaged &&
    (!list.value?.scrollTop || !online.value)
  )
    void loadList()
  if (!id.value || newChat.value) {
    if (!online.value) void init()
  } else if (
    (!fetching.value || event || paging.value) &&
    (event ||
      !online.value ||
      pendingIndex.value ||
      active.value ||
      current.value?.networkChecking ||
      live.value ||
      waiting.value.length ||
      compacting.value ||
      current.value?.compact ||
      current.value?.queue?.count ||
      current.value?.tasks?.length ||
      Date.now() - syncedAt.value >= 30_000)
  )
    void sync(false, undefined, false, event?.type === 'visibilitychange' || event?.type === 'online')
}
async function initialChat(stale = '') {
  const g = generation
  const page = await api.list('', '', '')
  if (g !== generation) return
  const target =
    page.threads.find((t) => t.id !== stale)?.id ||
    (config.value.writable ? 'new' : '')
  ok()
  history.replaceState({}, '', '#/' + target)
  open(target)
}
// The thread endpoint authorizes each read independently. Do not display the
// result until config confirms the current identity's last thread.
function startupTarget() {
  if (demo || id.value) return ''
  if (location.hash) return route()
  const keys = Object.keys(localStorage).filter((k) => k.startsWith('last.'))
  return keys.length === 1 ? localStorage.getItem(keys[0]) : ''
}
let initializing = false
async function init() {
  if (initializing) return
  initializing = true
  try {
    api = await client()
    const target = startupTarget()
    const configRequest = wakeRead(api.config(), () => api.config())
    const firstRead =
      target && /^[a-f0-9-]{36}$/i.test(target) ? api.read(target) : undefined
    // A rejected early read may be discarded if config fails or the target changes.
    firstRead?.catch(() => {})
    config.value = await configRequest
    if (!demo && config.value.writable)
      restoreDrafts(config.value.scope, config.value.projects)
    configCheckAt = Date.now() + 5 * 60_000
    ok()
    if (!id.value) {
      const start =
        route() || (!location.hash && !demo && localStorage.getItem(key()))
      if (start) {
        // A reload on #/new has no source thread in memory. Recheck the
        // previous thread under the current identity instead of trusting hints.
        let previous: Thread | undefined
        if (start === 'new' && !demo) {
          const last = localStorage.getItem(key())
          if (last && /^[a-f0-9-]{36}$/i.test(last)) {
            try {
              previous = (await api.read(last)).thread
            } catch (e) {
              if (denied(e)) throw e
            }
            if (route() !== start || id.value) return
          }
        }
        history.replaceState(history.state, '', '#/' + start)
        open(start, { firstRead: start === target ? firstRead : undefined, previous })
      } else await initialChat()
    }
  } catch (e) {
    problem(e)
    loading.value = false
  } finally {
    initializing = false
  }
}
function pop() {
  if (!config.value.scope) return
  const target = route()
  if (id.value === target) {
    sheet.value = savedPanel()
    selectedAgent.value = history.state?.agent
    if (jumpTo) {
      const message = jumpTo
      jumpTo = ''
      nextTick(() => locate(message))
    }
    return
  }
  open(target)
}
function lost() {
  if (demo) return
  // Recheck on return instead of painting an obsolete network banner.
  if (document.hidden && current.value) {
    online.value = false
    syncedAt.value = 0
  } else problem(new Error('offline'))
}
onMounted(async () => {
  footerObserver.observe(footer.value!, { box: 'border-box' })
  window.addEventListener('resize', viewportChanged)
  await init()
  refresh = window.setInterval(resume, 3000)
  window.addEventListener('popstate', pop)
  window.addEventListener('online', resume)
  window.addEventListener('offline', lost)
  document.addEventListener('visibilitychange', resume)
})
onBeforeUnmount(() => {
  generation++
  footerObserver.disconnect()
  clearTimeout(releaseTimer)
  Object.keys(fileDrafts.value).forEach(releaseFiles)
  closeLive()
  clearInterval(refresh)
  window.removeEventListener('popstate', pop)
  window.removeEventListener('resize', viewportChanged)
  window.removeEventListener('online', resume)
  window.removeEventListener('offline', lost)
  document.removeEventListener('visibilitychange', resume)
})
</script>
<template>
  <main :style="{ '--footer-height': footerHeight + 'px' }">
    <aside v-if="demo" class="banner">
      模拟数据 · 不调用 Codex，刷新后清空
    </aside>
    <aside v-if="error" class="error" role="alert">
      {{ error }} <button @click="resume">重试</button>
    </aside>
    <BottomSheet
      v-if="sheet === 'threads'"
      class="threads"
      title="切换会话"
      return-label="返回对话"
      @close="closeSheet()"
    >
      <template #actions>
        <button class="icon" title="刷新" aria-label="刷新" @click="refreshProjects(!!config.canBrowse); loadList()">
          <RefreshCw :size="18" />
        </button>
        <button v-if="config.canBrowse" class="manage-projects" aria-label="管理项目"
          :disabled="!online" @click="showSheet('projects')">项目</button>
        <button
          class="primary"
          @click="go('new')"
          :disabled="!config.writable || !online"
        >
          <Plus />{{
            drafts.new || fileDrafts.new?.length ? '继续新建' : '新建'
          }}
        </button>
      </template>
      <div class="filters">
        <label
          ><Search /><input
            v-model="query"
            placeholder="搜索会话或消息"
            type="search"
            aria-label="搜索会话或消息"
        /></label>
        <label class="projects"
          ><Folder /><span class="project-name">{{
            project || '全部项目'
          }}</span
          ><ChevronDown /><select aria-label="项目筛选" v-model="project">
            <option value="">全部项目</option>
            <option v-for="p in config.projects" :key="p">{{ p }}</option>
          </select></label
        >
      </div>
      <section class="list" ref="list">
        <p class="hint" v-if="!config.writable && online">当前为只读模式</p>
        <nav v-if="query.trim()" class="search-mode" aria-label="搜索范围">
          <button :aria-pressed="!fullText" @click="fullText = false">{{ searchCurrent ? '标题与当前消息' : '会话标题' }}</button>
          <button :aria-pressed="fullText" @click="fullText = true">跨会话全文搜索</button>
        </nav>
        <HistoryResults
          v-if="current && searchCurrent && !fullText"
          :key="current.id"
          :thread="current.id"
          :query="query.trim()"
          :messages="visible"
          :loading="!!fetching || loading"
          :more="!!older"
          :error="error"
          @select="closeSheet"
          @earlier="sync(true)"
        />
        <h3 v-if="searchCurrent && query.trim() && !fullText" class="list-heading">会话标题</h3>
        <p class="hint" v-if="listError">{{ listError }}</p>
        <p class="hint" v-else-if="listLoading && !rows.length">
          正在读取会话…
        </p>
        <p class="hint" v-else-if="!rows.length && !error">
          {{ next ? '本页没有匹配项，可继续加载' : query.trim() ? '没有匹配的会话' : '这里还没有会话' }}
        </p>
        <button
          v-for="t in rows"
          class="row"
          :aria-current="t.id === id"
          :key="t.id"
          @click="openHit(t)"
        >
          <div>
            <i v-if="t.unreadRevision && seen[t.id] !== t.unreadRevision"
              class="unread-dot" role="img" aria-label="未读"></i>
            <strong>{{ t.title }}</strong>
          </div>
          <div>
            <span class="project-name">{{ t.project }}</span>
            <small v-if="drafts[t.id] || fileDrafts[t.id]?.length" class="draft"
              >草稿</small
            >
            <small
              v-if="
                t.state === 'active' ||
                t.state === 'attention' ||
                t.state === 'failed'
              "
              >{{ states[t.state] }}</small
            >
          </div>
          <time>{{ when(t.updated) }}</time>
          <span class="snippet" v-if="t.snippet">
            <template v-for="part in [excerpt(t.snippet)]" :key="t.id">{{ part.before }}<mark v-if="part.match">{{ part.match }}</mark>{{ part.after }}</template>
          </span>
        </button>
        <button v-if="next" class="more" @click="loadList(true)">
          加载更多会话
        </button>
      </section>
    </BottomSheet>
    <ProjectSheet
      v-if="(sheet === 'directory' && newChat) || sheet === 'projects'"
      :managing="sheet === 'projects'"
      :options="config"
      :syncing="syncingProjects"
      :sync-error="projectError"
      :remove-project="config.projectIds && online ? removeProject : undefined"
      :trash="config.projectPaths && online ? trashDirectory : undefined"
      :chosen="sheet === 'projects' ? project : chosen"
      :open-project="config.canBrowse && online ? openProject : undefined"
      :browse="config.canBrowse && online ? api.browse : undefined"
      @refresh="refreshProjects(true)"
      @select="chooseDirectory"
      @denied="problem"
      @close="closeSheet()"
    />
    <ModelSheet
      v-if="sheet === 'model' || sheet === 'model-list'"
      :choosing-model="sheet === 'model-list'"
      :load="models.get"
      :model="configured?.model"
      :effort="configured?.effort"
      :override="choice"
      @models="showSheet('model-list')"
      @back="closeSheet()"
      @close="closeModelSheet"
      @denied="problem"
      @apply="applyChoice"
    />
    <PermissionSheet
      v-if="sheet === 'permissions' && config.writable"
      :permission="scopeLabel"
      :approval="approvalLabel"
      :current-preset="currentPreset"
      :new-chat="newChat"
      :summary="newChat ? '默认 · ' + currentAccess : confirmedMode ? '当前 · ' + currentAccess : currentAccess"
      :choice="access"
      :available="!!canSetPermissions"
      :disabled="busy || loading || !online || (!newChat && !current)"
      @change="access = $event"
      @close="closeSheet()"
    />
    <SettingsSheet
      v-if="sheet === 'settings'"
      :key="id"
      :thread="current"
      :context="api.context"
      :compact="config.writable ? compact : undefined"
      :can-compact="canCompact"
      :can-cancel-compact="canCancelCompact"
      :cancel-notice="cancelNotice"
      @cancel-compact="cancelCompact"
      :compacting="compacting || autoCompacting"
      :compact-status="autoCompacting && compactStatus !== 'queued' ? 'running' : compactStatus"
      :load="usage.get"
      :cached="usage.peek()"
      :reset-quota="config.writable ? resetQuota : undefined"
      :permission="permissionLabel"
      :can-set-permissions="config.writable"
      @permissions="showSheet('permissions')"
      v-model:font="font"
      v-model:expand="expand"
      @denied="problem"
      @close="closeSheet()"
    />
    <section
      :key="id"
      v-show="!welcome"
      ref="feed"
      class="feed"
      :style="{
        fontSize: font + 'px',
        maxHeight: keyboardFeedHeight ? keyboardFeedHeight + 'px' : undefined,
      }"
      @scroll.passive="scroll"
      @click="copyCode"
    >
      <div v-if="paging && !sheet" class="reading" role="status">
        正在加载更早消息…
      </div>
      <p class="hint" v-if="loading && !current && !waiting.length">正在读取消息…</p>
      <p class="hint" v-else-if="!id && online">暂无会话，点击底部切换项目</p>
      <div
        v-for="m in blocks"
        :key="m.id"
        v-row
        class="chat-row"
        :class="{ 'tool-row': m.calls }"
        :id="'message-' + m.id"
        :style="
          heights.has('message-' + m.id)
            ? { height: heights.get('message-' + m.id) + 'px' }
            : undefined
        "
      >
        <template v-if="!heights.has('message-' + m.id)">
          <div v-if="m.role === 'user'" class="user">
            <span v-if="m.text" v-text="m.text"></span>
            <Attachments
              v-if="m.attachments?.length"
              :message="m"
              :thread="id"
              :image-draft="imageDraft"
            />
          </div>
          <ActivityGroup
            v-else-if="m.calls"
            :calls="m.calls"
            :expand="expand"
            :thread="id"
            :image-draft="imageDraft"
            :load="api.command"
            @agent="showAgent"
            @denied="problem"
          />
          <article v-else>
            <QuestionCard
              v-if="m.questions?.length"
              :key="id + '/' + m.id"
              v-model="questionDrafts[id + '/' + m.id]"
              :questions="m.questions"
              :mode="config.writable ? (active ? 'steer' : 'start') : undefined"
              :earlier="turnOf(m.id) !== (current?.turn || current?.latest) + '/'"
              :result="answered.get(m.id) ?? questionResults.get(id + '/' + m.id)"
              :recorded="answered.has(m.id)"
              :disabled="!config.writable || busy || editor?.saving || loading || !online || compacting || !!pending"
              @draft="draftAnswer"
              @answer="answerQuestion(m, $event)"
            />
            <Attachments :message="m" :thread="id" :reply="!m.questions?.length" :image-draft="imageDraft">
              <ReplyMeta
                v-if="finalReplies.has(m.id) || timedProgress.has(m.id)"
                :timestamp="m.completedAtMs"
                :copy-text="finalReplies.has(m.id) ? m.text : undefined"
                @warning="warning = $event"
              />
            </Attachments>
            <ActivityGroup
              v-if="m.agentReports?.length"
              :calls="m.agentReports"
              :expand="false"
              :thread="id"
              :load="api.command"
              @agent="showAgent"
              @denied="problem"
            />
          </article>
        </template>
      </div>
      <div v-for="m in waiting" :key="m.clientId" class="chat-row outgoing"
        :class="{ inserting: m.mode === 'steer' }">
        <div class="user">
          <span v-if="m.text" v-text="m.text"></span>
          <small v-if="m.files.length">
            <Paperclip :size="13" />{{ m.files.join('、') }}
          </small>
        </div>
        <small v-if="m.sending" role="status" aria-label="等待送达">
          <Clock3 :size="14" />{{ m.mode === 'queue' ? '正在排队' : '发送中' }}
        </small>
        <small v-else-if="m.mode !== 'steer'" role="status">
          <Check :size="14" />{{ m.mode === 'queue' ? '已排队' : '已送达' }}
        </small>
        <small role="status" v-else-if="!current || current.turn === m.turn">
          <Clock3 :size="13" />等待插入
        </small>
        <small role="status" v-else>
          本轮已结束，插入未确认
          <button @click="outgoing.dismiss(m.thread, m.clientId)">收起</button>
        </small>
      </div>
      <small v-if="pendingIndex && !loading && online" class="compact-hint" role="status">
        正在同步新会话…
        <button :disabled="!!fetching" @click="sync()">立即重试</button>
      </small>
      <aside v-if="current?.state === 'failed' && !loading && !busy" class="error reply-error" role="alert">
        <CircleAlert />
        {{ current.replyError || 'AI 回复失败，请稍后重试。' }}
      </aside>
      <aside v-if="current?.networkHint && !loading && !busy" class="network-hint" role="status">
        {{ current.networkHint }}
      </aside>
      <div v-if="active || showCompaction" class="working">
        <SyncStatus
          v-if="active"
          :attention="current?.state === 'attention'"
          :compacting="showCompaction"
          :started-at="current?.turnStartedAt"
          :synced-at="syncedAt"
          :replying="live?.role === 'assistant'"
          :online="online"
        />
        <span v-else>正在压缩上下文…</span>
      </div>
      <small v-if="compactStatus === 'sending' || compactStatus === 'queued'" class="compact-hint" role="status">
        <Clock3 v-if="compactStatus === 'sending'" :size="13" aria-label="等待送达" />
        <Check v-else-if="!cancelNotice" :size="13" />
        {{ compactStatus === 'queued' ? cancelNotice || '已排队压缩' : '正在提交压缩' }}
        <button
          v-if="compactStatus === 'queued'"
          aria-label="取消排队压缩"
          :disabled="!canCancelCompact"
          @click="cancelCompact"
        >取消</button>
      </small>
    </section>
    <ApprovalSheet
      v-if="sheet === 'approval' && current && config.writable"
      :key="id"
      :thread="current"
      :respond="api.respond"
      :disabled="loading || !online"
      @denied="problem"
      @refresh="sync()"
      @close="closeSheet()"
    />
    <AgentPage
      v-if="sheet === 'agent' && selectedAgent && current"
      :key="id + '/' + selectedAgent.task"
      :thread="id"
      :task="selectedAgent.task"
      :turn="selectedAgent.turn"
      :load="api.agent"
      :font="font"
      @close="closeSheet()"
      @denied="problem"
      @click="copyCode"
    />
    <QueueSheet
      v-if="sheet === 'queue' && current && config.writable && !editor"
      :thread="current"
      :disabled="queueDisabled"
      :change="changeQueue"
      :refresh="sync"
      @edit="beginEdit"
      @denied="problem"
      @close="closeSheet()"
    />
    <BottomSheet
      v-if="sheet === 'add' && config.writable"
      title="添加"
      return-label="返回菜单"
      @close="closeSheet()"
    >
      <div class="add-options">
        <button v-if="config.canDesktop" @click="replaceAdd('desktop')">
          <Monitor />远程桌面
        </button>
        <button :disabled="!current || newChat" @click="showSideChat">
          <MessageSquarePlus color="var(--accent)" />侧栏提问
          <small v-if="newChat">发送首条消息后可用</small>
          <small v-else-if="!canSideChat">等待服务就绪，可先写问题</small>
          <small v-else-if="sideChip">继续侧问</small>
        </button>
        <button @click="picker?.click(); closeSheet()">
          <Paperclip />添加文件
        </button>
      </div>
    </BottomSheet>
    <RemoteDesktop v-if="sheet === 'desktop' && config.canDesktop" @close="closeSheet()" />
    <SideChat
      v-for="(_, parent) in sideChats"
      :key="parent"
      :thread="parent"
      :panel="parent === id ? sidePanel : undefined"
      :parent="current?.id === parent ? current : undefined"
      :load-models="models.get"
      @panel="showSheet"
      @close-model="closeModelSheet"
      @denied="problem"
      :available="canSideChat"
      :active="active"
      :online="online"
      :font="font"
      @status="sideChats[parent] = $event"
      @back="closeSheet()"
      @close="closeSideChat"
    />
    <footer ref="footer" :class="{ 'keyboard-open': keyboardOpen, welcome }">
      <PocketLogo v-if="welcome" />
      <button
        class="down icon"
        :class="{ updated: hasUpdates }"
        aria-label="回到最新"
        v-if="(detached || pending) && !newChat"
        @click="bottom"
        :disabled="paging"
      >
        <ArrowDown /><span v-if="hasUpdates">{{
          pending ? '有新消息 · 回到最新' : '有新消息'
        }}</span>
      </button>
      <aside v-if="warning" class="error" role="alert">
        {{ warning
        }}<button aria-label="关闭提示" @click="warning = ''"><X /></button>
      </aside>
      <button
        v-if="config.writable && current?.state === 'attention' && current.turn"
        class="queued review"
        :disabled="joining || loading || !online"
        @click="review"
      >
        <ShieldAlert />
        {{ joining ? '正在读取请求…' : current.approvals?.[0]?.questions ? '等待回复' : '待审批' }}
        <template v-if="(current.approvals?.length || 0) > 1">{{ current.approvals?.length }} 项</template>
        <span>{{ current.approvals?.[0]?.title || '查看待处理请求' }}</span>
        <ChevronUp />
      </button>
      <RunningTasks
        :key="id"
        :tasks="runningTasks"
        :synced-at="syncedAt"
        :side="sideChip"
        @side="showSideChat"
        @agent="showAgent"
      />
      <QueuePreview v-if="!editor" :queue="current?.queue" @click="showSheet('queue')" />
      <button
        v-if="current?.queue === null && active"
        class="queued"
        @click="sync()"
      >
        队列暂时不可用 · 点此重试
      </button>
      <div v-if="config.writable && !editor && files.length" ref="pickedRow" class="picked">
        <div v-for="(f, i) in files" :key="i">
          <img v-if="f.preview" :src="f.preview" alt="" />
          <span :title="f.file.name">{{ f.file.name }}</span>
          <button
            :disabled="busy"
            :aria-label="'移除 ' + f.file.name"
            @click="removeFile(i)"
          >
            <X />
          </button>
        </div>
      </div>
      <button
        v-if="welcome"
        class="directory-trigger"
        :disabled="busy"
        aria-label="工作目录"
        aria-describedby="directory-value"
        aria-haspopup="dialog"
        :aria-expanded="sheet === 'directory'"
        @click="showSheet('directory')"
      >
        <Folder /><span id="directory-value">{{ chosen || '选择项目' }}</span
        ><ChevronDown />
      </button>
      <small v-if="storageError">本机存储不可用，草稿暂时只保留在当前页面</small>
      <button class="search-progress" v-if="findMessage" @click="findMessage = ''">正在定位消息 · 取消</button>
      <ChatComposer
        v-if="config.writable && id"
        :edit="editor"
        :active="active"
        :has-input="hasInput"
        :can-send="!pendingImages.size && !loading && !busy && !compacting && online && (newChat || !!current)"
        :can-stop="canFollow"
        :can-queue="canFollow && current?.queue !== null"
        :model="choice?.model || configured?.model"
        :effort="choice?.effort || configured?.effort"
        :model-disabled="busy || !online || (!newChat && !current)"
        @model="showSheet('model')"
        @submit="submit"
        @stop="stop"
      >
        <input
          v-if="!editor"
          type="file"
          ref="picker"
          hidden
          multiple
          @change="selectedFiles"
        />
        <button
          v-if="!editor"
          class="attach"
          aria-label="添加"
          aria-haspopup="dialog"
          :aria-expanded="sheet === 'add'"
          :disabled="busy"
          @click="showSheet('add')"
        >
          <Plus />
        </button>
        <textarea
          @paste="paste"
          rows="1"
          @focus="scroll"
          @blur="keyboardFeedHeight = undefined"
          @compositionend="resize"
          @input="resize"
          ref="input"
          :readonly="busy || editor?.saving"
          :maxlength="editor ? 100000 : undefined"
          aria-label="消息"
          :placeholder="
            editor ? '修改排队消息…' : active ? '输入消息，排队或插入本轮…' : newChat ? '想做点什么？' : '给 Codex 发消息…'
          "
          v-model="composerText"
        ></textarea>
        <template #tools>
          <img
            v-if="config.hasCliIcon && !iconFailed"
            class="cli-mark"
            :src="'/api/cli-icon'"
            alt="Codex CLI"
            title="Codex CLI"
            @error="iconFailed = true"
          />
          <SquareTerminal v-else class="cli-mark" role="img" aria-label="Codex CLI" />
          <button
            class="permission"
            :class="[permission, { cached: !nextAccess && permission && !confirmedMode, staged: !!nextAccess }]"
            :aria-label="'本机权限 · ' + permissionLabel"
            :title="permissionLabel"
            aria-haspopup="dialog"
            @click="showSheet('permissions')"
          >
            <ShieldAlert v-if="permission === 'dangerFullAccess'" />
            <ShieldCheck v-else-if="permission === 'workspaceWrite'" />
            <Shield v-else-if="permission === 'readOnly'" />
            <ShieldQuestion v-else />
            <Clock3 v-if="!nextAccess && permission && !confirmedMode" :size="12" class="last-mode" />
          </button>
        </template>
      </ChatComposer>
      <small v-if="busy && !waiting.length && !loading">正在处理…</small>
      <small v-else-if="!config.writable && online">只读模式</small>
      <nav class="chat-bar" aria-label="会话导航">
        <button
          aria-label="切换会话"
          class="switcher"
          :disabled="!config.scope"
          @click="showSheet('threads')"
        >
          <span v-if="current" class="project-name">{{ current.project }}</span>
          <span v-if="current">/</span>
          <strong>{{
            newChat || pendingIndex
              ? '新建会话'
              : current?.title || (loading ? 'Agent Pocket' : '选择会话')
          }}</strong>
          <ChevronUp />
        </button>
        <button
          class="icon"
          aria-label="配置"
          :aria-describedby="current ? 'chat-status' : undefined"
          :disabled="!config.scope"
          @click="showSheet('settings')"
        >
          <small v-if="current" id="chat-status">{{
            loading ? '同步中' : showCompaction ? '压缩中' : states[current.state] || current.state
          }}</small>
          <SlidersHorizontal />
        </button>
      </nav>
    </footer>
  </main>
</template>
