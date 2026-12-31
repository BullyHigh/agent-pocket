<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { Keyboard, Maximize, Minimize, Minus, Plus, RefreshCw, X } from 'lucide-vue-next'
import type RFB from '@novnc/novnc'
import { watchCaret } from './desktopCaret'

const emit = defineEmits<{ close: [] }>()
const dialog = ref<HTMLDialogElement>()
const display = ref<HTMLDivElement>()
const viewport = ref<HTMLDivElement>()
const screen = ref<HTMLDivElement>()
const connected = ref(false)
const loadingViewer = ref(true)
const error = ref('')
const keyboard = ref<HTMLTextAreaElement>()
const keyboardOpen = ref(false)
const hint = ref('')
let hintTimer = 0
let stopWatching: (() => void) | undefined
const aspect = ref(1)
const levels = [1, 1.5, 2, 3, 4, 6, 8]
const scale = ref(1)
const fullscreen = ref(false)
let client: RFB | undefined
let socket: WebSocket | undefined
let timer = 0
let attempt = 0

function disconnect() {
  attempt++
  clearTimeout(timer)
  const old = client
  client = undefined
  old?.disconnect()
  socket?.close()
  socket = undefined
  stopWatching?.()
  caret = undefined
  clearTimeout(hintTimer)
  hint.value = ''
  keyboard.value?.blur()
  connected.value = false
  scale.value = 1
}

function startTimeout(message: string) {
  clearTimeout(timer)
  timer = window.setTimeout(() => {
    error.value = message
    disconnect()
  }, 15000)
}

async function connect() {
  const current = ++attempt
  error.value = ''
  loadingViewer.value = true
  startTimeout('桌面组件加载超时，请检查网络或刷新页面')
  try {
    const { default: Viewer } = await import('@novnc/novnc')
    // A timed-out import can finish after dismissal or a newer attempt.
    if (current !== attempt) return
    loadingViewer.value = false
    startTimeout('连接桌面超时，请重新连接')
    const url = new URL('/api/live/desktop', location.href)
    url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
    const ws = socket = new WebSocket(url)
    // Only binary frames belong to noVNC. Text acknowledges a paste without moving keyboard focus.
    ws.addEventListener('message', (event) => {
      if (typeof event.data !== 'string') return
      event.stopImmediatePropagation()
      if (ws === socket && event.data !== 'typed') showHint('未能粘贴，请检查桌面服务')
    })
    const viewer = client = new Viewer(screen.value!, ws)
    viewer.background = '#10151d'
    viewer.scaleViewport = true
    viewer.addEventListener('connect', () => {
      if (viewer !== client) return
      clearTimeout(timer)
      const canvas = screen.value!.querySelector('canvas')!
      aspect.value = canvas.width / canvas.height
      connected.value = true
      viewer.focus({ preventScroll: true })
    })
    viewer.addEventListener('disconnect', () => {
      if (client !== viewer) return
      client = undefined
      error.value = connected.value ? '桌面连接已断开' : '无法连接桌面，请检查授权和桌面服务'
      disconnect()
    })
  } catch {
    if (current !== attempt) return
    error.value = loadingViewer.value ? '无法加载桌面组件，请刷新后重试' : '无法打开桌面连接，请刷新后重试'
    disconnect()
  }
}

// The screen is resized, not transformed, so noVNC's pointer coordinates
// stay in sync with the local zoom. The outer box clips at the image edges.
function anchor(x: number, y: number) {
  const rect = screen.value!.getBoundingClientRect()
  return { u: (x - rect.left) / rect.width, v: (y - rect.top) / rect.height }
}
async function zoom(factor: number, point: ReturnType<typeof anchor>, x: number, y: number) {
  scale.value = Math.max(1, Math.min(8, factor))
  await nextTick()
  if (!screen.value || !viewport.value) return
  const rect = screen.value.getBoundingClientRect()
  viewport.value.scrollBy(rect.left + point.u * rect.width - x, rect.top + point.v * rect.height - y)
}
function step(direction: number) {
  const rect = viewport.value!.getBoundingClientRect()
  const x = rect.left + rect.width / 2, y = rect.top + rect.height / 2
  const factor = direction > 0 ? levels.find(n => n > scale.value) :
    direction < 0 ? levels.filter(n => n < scale.value).at(-1) : 1
  void zoom(factor ?? scale.value, anchor(x, y), x, y)
  client?.focus({ preventScroll: true })
}

function fingers([a, b]: TouchList) {
  return {
    x: (a.clientX + b.clientX) / 2,
    y: (a.clientY + b.clientY) / 2,
    distance: Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY),
  }
}
let pinch: ((now: ReturnType<typeof fingers>) => void) | undefined
let localGesture = false
function beginTouch(event: TouchEvent) {
  stopWatching?.()
  if (event.touches.length === 1) {
    pinch = undefined
    localGesture = false
  }
  if (!connected.value || event.touches.length !== 2) return
  const start = fingers(event.touches)
  const point = anchor(start.x, start.y)
  const initial = scale.value
  pinch = (now) => {
    const delta = Math.abs(now.distance - start.distance)
    if (!localGesture && delta < 5 &&
        (initial === 1 || Math.hypot(now.x - start.x, now.y - start.y) < 5)) return
    localGesture = true
    void zoom(initial * now.distance / Math.max(1, start.distance), point, now.x, now.y)
  }
}
function moveTouch(event: TouchEvent) {
  if (pinch && event.touches.length === 2) pinch(fingers(event.touches))
}
// Let noVNC track fingers through release, but swallow its synthetic pinch
// (Ctrl+wheel), right click or scroll when we have moved the local view.
function filterGesture(event: Event) {
  const detail = (event as CustomEvent).detail
  if (detail?.type === 'pinch' || localGesture) {
    event.stopPropagation()
  } else if (event.type === 'gesturestart' && detail?.type === 'onetap' &&
             event.target instanceof HTMLCanvasElement) {
    const canvas = event.target
    caret = anchor(detail.clientX, detail.clientY)
    stopWatching = watchCaret(canvas, detail.clientY, (position) => {
      stopWatching = undefined
      if (position) {
        caret = position
        if (document.activeElement === canvas) openKeyboard()
        else if (keyboardOpen.value) revealCaret()
      } else if (document.activeElement === keyboard.value) {
        client?.focus({ preventScroll: true })
      }
    })
  }
}

function syncFullscreen() {
  fullscreen.value = document.fullscreenElement === display.value
}
async function toggleFullscreen() {
  const target = display.value
  if (!target) return
  try {
    if (document.fullscreenElement === target) {
      await document.exitFullscreen()
    } else if (fullscreen.value) {
      fullscreen.value = false
    } else if (document.fullscreenEnabled) {
      await target.requestFullscreen({ navigationUI: 'hide' })
    } else {
      // Still give the desktop the whole visible page on browsers without native fullscreen.
      fullscreen.value = true
    }
  } catch {
    showHint('无法切换全屏，请检查浏览器设置')
  }
}

function showHint(message: string) {
  clearTimeout(hintTimer)
  hint.value = message
  hintTimer = window.setTimeout(() => { hint.value = '' }, 3000)
}

// A real, focusable textarea lets the phone's IME handle candidate selection.
// Leave one character behind the caret so even the first Backspace edits it.
const seed = '\u200b'
let composing = false
let commitTimer = 0
function resetInput() {
  const el = keyboard.value
  if (!el) return
  el.value = seed
  el.setSelectionRange(1, 1)
}
let caret: ReturnType<typeof anchor> | undefined
let heightBeforeFocus = 0
const visibleArea = window.visualViewport ?? window
function visibleHeight() {
  return window.visualViewport?.height ?? window.innerHeight
}
function revealCaret() {
  if (!caret || !viewport.value || !screen.value) return
  const view = viewport.value.getBoundingClientRect()
  const image = screen.value.getBoundingClientRect()
  const x = image.left + image.width * caret.u - view.left
  const y = image.top + image.height * caret.v - view.top
  viewport.value.scrollBy(
    x < 30 || x > view.width - 30 ? x - view.width / 3 : 0,
    y < 50 || y > view.height - 50 ? y - view.height / 2 : 0,
  )
}
function resizeKeyboard() {
  const el = dialog.value
  if (!el || document.activeElement !== keyboard.value) return
  const height = visibleHeight()
  if (heightBeforeFocus - height > 80) {
    keyboardOpen.value = true
    el.style.setProperty('--visible-height', height + 'px')
    revealCaret()
  } else if (el.style.getPropertyValue('--visible-height')) {
    // Android's Back button can hide the keyboard without blurring its input.
    client?.focus({ preventScroll: true })
  }
}
function openKeyboard(manual = false) {
  // Safari can focus a field asynchronously without opening the keyboard.
  // A tap on the icon must still focus it directly within the user gesture.
  keyboard.value?.blur()
  keyboardOpen.value = manual
  heightBeforeFocus = visibleHeight()
  resetInput()
  keyboard.value?.focus({ preventScroll: true })
}
function toggleKeyboard() {
  stopWatching?.()
  if (keyboardOpen.value) client?.focus({ preventScroll: true })
  else openKeyboard(true)
}
function setEditing(active: boolean) {
  // Avoid resizing the picture between touchstart and noVNC's click.
  if (client) client.focusOnClick = !active
  if (!active) {
    stopWatching?.()
    if (commitTimer) commit()
    composing = keyboardOpen.value = false
    dialog.value?.style.removeProperty('--visible-height')
    resetInput()
  }
}

const keys: Record<string, number> = {
  Escape: 0xff1b, Tab: 0xff09, Backspace: 0xff08, Delete: 0xffff, Enter: 0xff0d,
  ArrowLeft: 0xff51, ArrowUp: 0xff52, ArrowRight: 0xff53, ArrowDown: 0xff54,
}
function keyDown(event: KeyboardEvent) {
  if (composing || event.isComposing || event.keyCode === 229) return
  const symbol = keys[event.key]
  if (!symbol) return
  event.preventDefault()
  client?.sendKey(symbol, null)
}
function commit(event?: Event) {
  const el = keyboard.value
  if (!el || composing || (event as InputEvent | undefined)?.isComposing) return
  clearTimeout(commitTimer)
  commitTimer = 0
  stopWatching?.()
  const value = el.value
  const text = value.startsWith(seed) ? value.slice(1) : value
  resetInput()
  if (!client || !connected.value || socket?.readyState !== WebSocket.OPEN) return
  if (event && !value && (event as InputEvent).inputType?.startsWith('delete')) {
    client.sendKey(0xff08, null)
  } else if (text === '\n') {
    client.sendKey(0xff0d, null)
  } else if (Array.from(text).length > 500) {
    showHint('每次最多输入 500 个字符，请分段输入')
  } else if (/[^ -~]/.test(text)) {
    socket.send(text)
  } else {
    for (const char of text) client.sendKey(char.charCodeAt(0), null)
  }
}
function endComposition() {
  composing = false
  // Some IMEs dispatch the last input before compositionend, others after it.
  commitTimer = window.setTimeout(commit, 0)
}

onMounted(() => {
  visibleArea.addEventListener('resize', resizeKeyboard)
  dialog.value!.showModal()
  void connect()
})
onBeforeUnmount(() => {
  visibleArea.removeEventListener('resize', resizeKeyboard)
  disconnect()
})
</script>

<template>
  <dialog ref="dialog" aria-label="远程桌面" @cancel.prevent="fullscreen ? toggleFullscreen() : emit('close')">
    <header v-if="!fullscreen">
      <strong><i :class="{ online: connected }"></i>远程桌面</strong>
      <template v-if="connected">
        <button aria-label="缩小" :disabled="scale === 1" @click="step(-1)"><Minus /></button>
        <button aria-label="适应窗口" class="scale" @click="step(0)">
          {{ scale > 1 ? +scale.toFixed(1) + '×' : '适应' }}
        </button>
        <button aria-label="放大" :disabled="scale >= 8" @click="step(1)"><Plus /></button>
        <button
          :aria-label="keyboardOpen ? '收起键盘' : '打开键盘'" :aria-pressed="keyboardOpen"
          @pointerdown.prevent @click="toggleKeyboard"
        ><Keyboard /></button>
      </template>
      <button aria-label="进入全屏" @pointerdown.prevent @click="toggleFullscreen"><Maximize /></button>
      <button aria-label="关闭远程桌面" @click="emit('close')"><X /></button>
    </header>
    <div
      ref="display" class="display" :class="{ fullscreen }"
      @fullscreenchange="syncFullscreen"
    >
      <div
        ref="viewport" class="viewport"
        @touchstart.capture="beginTouch" @touchmove.capture.prevent="moveTouch"
        @gesturestart.capture="filterGesture" @gesturemove.capture="filterGesture"
      >
        <div ref="screen" class="screen" :style="{ '--ratio': aspect, '--zoom': scale }"></div>
        <div v-if="!connected" class="status" role="status">
          {{ error || (loadingViewer ? '正在加载桌面组件…' : '正在连接桌面…') }}
          <button v-if="error" @click="connect"><RefreshCw />重新连接</button>
        </div>
      </div>
      <textarea
        v-if="connected" ref="keyboard" class="keyboard-input" tabindex="-1"
        aria-label="桌面键盘输入" inputmode="text" autocomplete="off" autocorrect="off"
        autocapitalize="off" :spellcheck="false"
        @focus="setEditing(true)" @blur="setEditing(false)" @keydown="keyDown"
        @compositionstart="stopWatching?.(); composing = true" @compositionend="endComposition" @input="commit"
      ></textarea>
      <div v-if="hint" role="status" class="hint">{{ hint }}</div>
      <div v-if="fullscreen" class="floating">
        <button
          v-if="connected" :aria-label="keyboardOpen ? '收起键盘' : '打开键盘'" :aria-pressed="keyboardOpen"
          @pointerdown.prevent @click="toggleKeyboard"
        ><Keyboard /></button>
        <button aria-label="退出全屏" @pointerdown.prevent @click="toggleFullscreen"><Minimize /></button>
      </div>
    </div>
  </dialog>
</template>

<style scoped>
dialog {
  margin: 0;
  width: 100%;
  max-width: none;
  height: var(--visible-height, 100dvh);
  max-height: none;
  padding: env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left);
  border: 0;
  background: #1e2633;
  color: #f5f7fb;
  font: 14px/1.4 system-ui, sans-serif;
}
dialog[open] {
  display: flex;
  flex-direction: column;
}
header {
  padding: 5px 8px;
  gap: 4px;
  flex: none;
}
strong, button {
  display: flex;
  align-items: center;
  gap: 6px;
}
strong {
  margin: 0 auto 0 4px;
}
i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #919bab;
}
.online {
  background: #51d89b;
}
button {
  height: 36px;
  min-width: 36px;
  border-radius: 7px;
  padding: 0 8px;
  justify-content: center;
}
button:enabled:hover, .scale {
  background: #313d4f;
}
.scale {
  min-width: 46px;
}
button[aria-pressed="true"], .status button {
  background: #2864c7;
}
.display {
  flex: 1;
  min-height: 0;
  position: relative;
  background: #10151d;
}
.fullscreen {
  position: fixed;
  inset: 0;
}
.floating {
  position: absolute;
  top: calc(6px + env(safe-area-inset-top));
  right: calc(6px + env(safe-area-inset-right));
  display: flex;
  gap: 4px;
}
.floating button:not([aria-pressed="true"]) {
  background: #10151da6;
}
.viewport {
  position: absolute;
  inset: 0;
  max-height: var(--visible-height, 100%);
  container-type: size;
  display: flex;
  overflow: hidden;
  touch-action: none;
}
.screen {
  flex: none;
  min-height: 0;
  min-width: 0;
  margin: auto;
  width: calc(min(100cqw, 100cqh * var(--ratio)) * var(--zoom));
  aspect-ratio: var(--ratio);
}
.status {
  position: absolute;
  inset: 0;
  display: flex;
  gap: 12px;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  background: #10151d;
  color: #cfdaeb;
}
.keyboard-input {
  position: fixed;
  top: env(safe-area-inset-top);
  left: 50%;
  width: 1px;
  height: 1px;
  padding: 0;
  opacity: 0;
  pointer-events: none;
  font-size: 16px;
}
.hint {
  position: absolute;
  top: 6px;
  left: 50%;
  transform: translateX(-50%);
  width: max-content;
  max-width: 95%;
  font-size: 13px;
  padding: 4px 10px;
  background: #263246ed;
  border-radius: 6px;
  pointer-events: none;
}
.fullscreen .hint {
  top: calc(48px + env(safe-area-inset-top));
}
@media (max-width: 349px) {
  header { gap: 0; }
  header i { display: none; }
}
</style>
