import { computed, onBeforeUnmount, ref, watch } from 'vue'
import {
  ApiError, demo, type Message, type ModelChoice, type QueueAction, type QueueItem, type Thread,
} from './api'

export type SidePanel = 'side' | 'side-queue' | 'side-model' | 'side-model-list'
type SideQueueItem = QueueItem & { choice?: ModelChoice }
interface SideProps {
  thread: string
  parent?: Thread
  online: boolean
  available: boolean
}
type Settings = Pick<Thread, 'model' | 'effort'>
type SideReply = Pick<Message, 'id' | 'text' | 'phase' | 'completedAtMs'>
interface SideFrame extends Partial<SideReply> {
  ready?: boolean
  session?: string
  sequence?: number
  settings?: Settings
  running?: boolean
  replies?: SideReply[]
  error?: string
  done?: boolean
  delta?: string
}

function sendQuestion(ws: WebSocket, text: string, choice?: ModelChoice) {
  if (choice) ws.send('@' + JSON.stringify(choice))
  // Split on code points so even four-byte UTF-8 fits the gateway's 2 KiB limit.
  const chars = Array.from(text)
  for (let i = 0; i < chars.length; i += 500) {
    const prefix = i + 500 < chars.length ? '+' : '='
    ws.send(prefix + chars.slice(i, i + 500).join(''))
  }
}

export function useSideChat(props: SideProps) {
  const messages = ref<Message[]>([])
  const settings = ref<Settings>()
  const choice = ref<ModelChoice>()
  const defaults = computed(() => ({ model: props.parent?.model, effort: 'medium' }))
  const model = computed(() => choice.value ?? settings.value ?? defaults.value)
  const draft = ref('')
  const running = ref(false)
  const stopping = ref(false)
  const reconnecting = ref(false)
  const error = ref('')
  const items = ref<SideQueueItem[]>([])
  const queue = computed(() => ({ count: items.value.length, items: items.value }))
  const paused = ref(false)
  let nextId = 0
  let socket: WebSocket | undefined
  let session = ''
  let sequence = 0
  let ready = false
  let retryDelay = 1000
  let timer = 0
  let pending = ''
  let questionChoice: ModelChoice | undefined
  let question = 0

  async function changeQueue(action: QueueAction) {
    const list = items.value
    const i = list.findIndex(m => m.id === action.item && m.version === action.version)
    if (i < 0) throw new ApiError('消息已出队，请核对侧问记录。')
    if (action.action === 'cancel') list.splice(i, 1)
    else if (action.action === 'edit') {
      list[i] = { ...list[i], version: String(++nextId), text: action.text!.trim() }
    } else if (action.action === 'up' || action.action === 'down') {
      const j = i + (action.action === 'up' ? -1 : 1)
      if (!list[j] || list[j].id !== action.neighbor) throw new ApiError('排队顺序已变化。')
      ;[list[i], list[j]] = [list[j], list[i]]
    }
    if (!list.length) paused.value = false
  }
  function queued(text: string, selected?: ModelChoice): SideQueueItem {
    return { id: String(++nextId), version: '1', text, files: [], choice: selected }
  }
  function drain() {
    if (running.value || paused.value || !props.online || !props.available) return
    const next = items.value.shift()
    if (next) start(next.text, next.choice)
  }
  function resumeQueue() {
    paused.value = false
    drain()
  }
  function finish(reason = '') {
    if ((reason || stopping.value) && items.value.length) paused.value = true
    running.value = stopping.value = false
    error.value = reason
    drain()
  }
  function start(text: string, selected?: ModelChoice) {
    error.value = ''
    question = messages.value.length
    questionChoice = selected
    messages.value.push({ role: 'user', text, id: String(question) })
    running.value = true
    if (demo) {
      settings.value = selected ?? settings.value ?? defaults.value
      timer = window.setTimeout(() => {
        receive({
          text: '这是模拟侧问回复。你可以继续追问，主对话仍会照常进行。',
          phase: 'final_answer', completedAtMs: Date.now(),
        })
        finish()
      }, 800)
      return
    }
    pending = text
    if (ready && socket?.readyState === WebSocket.OPEN) flush(socket)
    else if (!socket) connect()
  }
  function submit() {
    const text = draft.value.trim()
    if (!text || !props.available || (!props.online && !running.value)) return
    draft.value = ''
    if (running.value) {
      // A later selection must not change an earlier queued question, even
      // when the user reorders the queue.
      const selected = model.value
      items.value.push(queued(text, selected?.model && selected.effort
        ? { model: selected.model, effort: selected.effort } : undefined))
    } else start(text, choice.value)
  }
  function flush(ws: WebSocket) {
    if (!pending) return
    sendQuestion(ws, pending, questionChoice)
    sequence++
    pending = ''
  }
  function disconnect(code: number) {
    clearTimeout(timer)
    ready = false
    if (!socket) return
    socket.onmessage = socket.onclose = null
    socket.close(code)
    socket = undefined
  }
  function restoreUnsent() {
    const [unsent] = messages.value.splice(question)
    if (!draft.value && !items.value.length) draft.value = unsent.text
    else items.value.unshift(queued(unsent.text, questionChoice))
    pending = ''
  }
  function lost(reason: string) {
    disconnect(1000)
    session = ''
    sequence = 0
    reconnecting.value = false
    settings.value = undefined
    // Only a question still waiting for the handshake is known to be unsent.
    if (pending) restoreUnsent()
    else if (running.value) reason += ' 本轮结果未确认，未自动重发。'
    finish(reason + ' 再次提问将从主对话重新开始。')
  }
  function receive(frame: SideFrame) {
    if (frame.settings) {
      settings.value = frame.settings
      return
    }
    if (frame.done) return finish(frame.error)
    if (frame.error) return lost(frame.error)
    const id = question + '/' + (frame.id || 'reply')
    if (messages.value.at(-1)?.id !== id)
      messages.value.push({ role: 'assistant', id, text: '' })
    const reply = messages.value.at(-1)!
    reply.text = frame.text ?? reply.text + (frame.delta || '')
    if (frame.phase) reply.phase = frame.phase
    if (frame.completedAtMs) reply.completedAtMs = frame.completedAtMs
  }
  function connected(ws: WebSocket, frame: SideFrame) {
    if (ready || ws.readyState !== WebSocket.OPEN) return
    clearTimeout(timer)
    ready = true
    retryDelay = 1000
    reconnecting.value = false
    if (session && session !== frame.session) return lost('未能恢复上次侧问。')
    session = frame.session || ''
    if (frame.settings) settings.value = frame.settings
    if (pending) return flush(ws)
    if (!running.value) return
    if (frame.sequence !== sequence) {
      // The old socket closed before the last complete question reached it.
      sequence = frame.sequence ?? 0
      restoreUnsent()
      return finish('上一条侧问未送达，已保留。')
    }
    messages.value.splice(question + 1)
    for (const reply of frame.replies || []) receive(reply)
    if (!frame.running) finish(frame.error)
    else if (stopping.value) ws.send('')
  }
  function connect() {
    clearTimeout(timer)
    const url = new URL('/api/live/side/' + encodeURIComponent(props.thread), location.href)
    url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
    if (session) url.searchParams.set('session', session)
    const ws = socket = new WebSocket(url)
    ready = false
    timer = window.setTimeout(() => ws.close(), 15000)
    ws.onmessage = (event) => {
      const frame: SideFrame = JSON.parse(event.data)
      // On the public listener open precedes device authentication.
      if (frame.ready) connected(ws, frame)
      else receive(frame)
    }
    ws.onclose = () => {
      clearTimeout(timer)
      socket = undefined
      ready = false
      if (!session) return lost('侧问连接已断开。')
      reconnecting.value = true
      if (props.online && !document.hidden) {
        timer = window.setTimeout(connect, retryDelay)
        retryDelay = Math.min(10000, retryDelay * 2)
      }
    }
  }
  function wake() {
    if (document.hidden || !props.online) return
    if (session && !socket) connect()
    drain()
  }
  watch([() => props.online, () => props.available], () => {
    // A change of network can leave the old socket apparently open.
    if (!props.online && session) {
      disconnect(4001)
      reconnecting.value = true
    } else wake()
  })
  document.addEventListener('visibilitychange', wake)

  function stop() {
    if (demo || pending) {
      if (demo) clearTimeout(timer)
      if (pending) restoreUnsent()
      if (!demo && !session) disconnect(1000)
      finish('侧问已停止。')
    } else {
      stopping.value = true
      if (ready && socket?.readyState === WebSocket.OPEN) socket.send('')
      else wake()
    }
  }
  onBeforeUnmount(() => {
    document.removeEventListener('visibilitychange', wake)
    disconnect(1000)
  })
  return {
    messages, model, choice, draft, running, stopping, reconnecting, error,
    queue, paused, changeQueue, resumeQueue, submit, stop,
  }
}
