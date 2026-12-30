<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { ArrowLeft, ArrowUp, ChevronDown, MessageSquare, Square, X } from 'lucide-vue-next'
import { demo } from './api'
import { renderMarkdown } from './markdown'

const props = defineProps<{
  thread: string
  open: boolean
  available: boolean
  active: boolean
  online: boolean
  font: number
}>()
const emit = defineEmits<{
  status: [value: 'idle' | 'running' | 'unread']
  collapse: []
  close: []
}>()
const dialog = ref<HTMLDialogElement>()
const feed = ref<HTMLElement>()
const draft = ref('')
const messages = ref<{ user?: boolean; id?: string; text: string }[]>([])
const running = ref(false)
const stopping = ref(false)
const error = ref('')
let socket: WebSocket | undefined
let ready = false
let timer = 0
let follow = true

function scroll() {
  const el = feed.value
  if (el && props.open) follow = el.scrollHeight - el.scrollTop - el.clientHeight < 50
}
function bottom() {
  const el = feed.value
  if (el && props.open && follow) el.scrollTop = el.scrollHeight
}
watch([dialog, () => props.open], ([el, open]) => {
  if (open) {
    el?.showModal()
    if (messages.value.length && !running.value) emit('status', 'idle')
    bottom()
  } else el?.close()
}, { flush: 'post' })

function finish(reason = '') {
  running.value = stopping.value = false
  error.value = reason
  emit('status', props.open ? 'idle' : 'unread')
  nextTick(bottom)
}
function receive(frame: { id?: string; text?: string; delta?: string; done?: boolean; error?: string }) {
  if (frame.done || frame.error) return finish(frame.error)
  const last = messages.value.at(-1)
  if (last && !last.user && last.id === frame.id)
    last.text = frame.text ?? last.text + (frame.delta || '')
  else messages.value.push({ id: frame.id, text: frame.text ?? frame.delta ?? '' })
  nextTick(bottom)
}
function sendQuestion(ws: WebSocket, text: string) {
  // Split on code points so even four-byte UTF-8 fits the gateway's 2 KiB limit.
  const chars = Array.from(text)
  for (let i = 0; i < chars.length; i += 500) {
    const prefix = i + 500 < chars.length ? '+' : '='
    ws.send(prefix + chars.slice(i, i + 500).join(''))
  }
}
function send() {
  const text = draft.value.trim()
  if (!text || running.value || !props.online || !props.available) return
  follow = true
  draft.value = error.value = ''
  messages.value.push({ user: true, text })
  running.value = true
  emit('status', 'running')
  nextTick(bottom)
  if (demo) {
    timer = window.setTimeout(() => {
      receive({ text: '这是模拟侧问回复。你可以继续追问，主对话仍会照常进行。' })
      finish()
    }, 800)
    return
  }
  if (socket?.readyState === WebSocket.OPEN && ready) return sendQuestion(socket, text)
  const url = new URL('/api/live/side/' + encodeURIComponent(props.thread), location.href)
  url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
  const ws = socket = new WebSocket(url)
  ready = false
  ws.onmessage = (event) => {
    if (socket !== ws) return
    const frame = JSON.parse(event.data)
    // On the public listener the open event precedes device authentication.
    if (!frame.ready) return receive(frame)
    if (ready || ws.readyState !== WebSocket.OPEN) return
    ready = true
    sendQuestion(ws, text)
  }
  ws.onclose = () => {
    if (socket !== ws) return
    socket = undefined
    finish((error.value || '侧问连接已断开。') + ' 再次提问将从主对话重新开始。')
  }
}
function stop() {
  if (socket?.readyState === WebSocket.OPEN && ready) {
    stopping.value = true
    socket.send('')
  } else {
    clearTimeout(timer)
    socket?.close()
    socket = undefined
    finish('侧问已停止。')
  }
}
onBeforeUnmount(() => {
  clearTimeout(timer)
  if (socket) {
    socket.onmessage = socket.onclose = null
    socket.close()
  }
})
</script>

<template>
  <dialog ref="dialog" aria-label="侧栏提问" @cancel.prevent="emit('collapse')">
    <header>
      <button class="icon" aria-label="返回主对话" title="返回主对话" @click="emit('collapse')">
        <ArrowLeft />
      </button>
      <h2>侧栏提问</h2>
      <small v-if="active">主对话运行中</small>
      <button class="icon fold" aria-label="折叠侧栏" title="折叠侧栏" @click="emit('collapse')">
        <ChevronDown />
      </button>
      <button class="icon" aria-label="关闭侧栏" title="关闭并清空侧问" @click="emit('close')">
        <X />
      </button>
    </header>
    <section ref="feed" :style="{ fontSize: font + 'px' }" @scroll.passive="scroll">
      <div v-if="!messages.length" class="empty">
        <MessageSquare />
        <strong>关于主对话，想问点什么？</strong>
        <span>侧问会参考主对话，回答只显示在这里。</span>
        <span>折叠后可以继续，关闭后清空。</span>
      </div>
      <div v-for="(m, i) in messages" :key="i" class="chat-row">
        <div v-if="m.user" class="user">{{ m.text }}</div>
        <div v-else v-memo="[m.text]" class="markdown" v-html="renderMarkdown(m.text)"></div>
      </div>
      <small v-if="running" role="status">{{ stopping ? '正在停止…' : '正在回复…' }}</small>
      <p v-if="error" role="alert">{{ error }}</p>
    </section>
    <small v-if="!available" class="waiting" role="status">
      正在等待侧问服务就绪。可以先写问题，就绪后点发送。
    </small>
    <div class="composer">
      <textarea
        v-model="draft"
        rows="1"
        autofocus
        maxlength="100000"
        aria-label="侧栏消息"
        :placeholder="online ? '输入侧栏问题…' : '等待连接…'"
        @focus="bottom"
      ></textarea>
      <button v-if="running" class="icon send" aria-label="停止侧问" :disabled="stopping" @click="stop">
        <Square :size="15" fill="currentColor" />
      </button>
      <button v-else class="icon send" aria-label="发送侧问" :disabled="!available || !online || !draft.trim()" @click="send">
        <ArrowUp :size="22" />
      </button>
    </div>
  </dialog>
</template>

<style scoped>
dialog {
  margin: auto;
  width: min(100%, 760px);
  max-width: 100%;
  height: 100dvh;
  max-height: 100dvh;
  padding: env(safe-area-inset-top) 0 env(safe-area-inset-bottom);
  border: 0;
  color: inherit;
}
dialog[open] {
  display: flex;
  flex-direction: column;
}
dialog::backdrop {
  background: #151a1f60;
}
header {
  border-bottom: 1px solid var(--line);
  min-height: 40px;
  padding: 0 5px;
  gap: 2px;
}
h2 {
  font-size: 15px;
  margin: 0 6px 0 0;
}
.fold {
  margin-left: auto;
}
small, .empty {
  color: var(--muted);
  font-size: 13px;
}
section {
  flex: 1;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 6px 10px;
}
.empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 15dvh 0 8px;
}
.empty svg {
  color: var(--accent);
  width: 26px;
  height: 26px;
}
.empty strong {
  color: #1c2027;
  font-size: 16px;
  margin: 6px 0;
}
.waiting {
  padding: 4px 12px;
}
.composer {
  border: 1px solid #cfd6e0;
  margin: 4px 5px 6px;
  padding: 5px 6px 5px 10px;
}
.icon.send {
  grid-row: 1;
}
p {
  color: #a33127;
}
</style>
