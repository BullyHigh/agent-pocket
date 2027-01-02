<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { ArrowLeft, ChevronDown, MessageSquare, X } from 'lucide-vue-next'
import type { ApiError, Client, ModelChoice, Thread } from './api'
import { useSideChat, type SidePanel } from './sideChat'
import { useCodeCopy } from './clipboard'
import { progressTimes } from './progressTimes'
import Attachments from './Attachments.vue'
import ReplyMeta from './ReplyMeta.vue'
import ChatComposer from './ChatComposer.vue'
import ModelSheet from './ModelSheet.vue'
import QueuePreview from './QueuePreview.vue'
import QueueSheet from './QueueSheet.vue'
import { useQueueEditor } from './queueEditor'

const props = defineProps<{
  thread: string
  parent?: Thread
  panel?: SidePanel
  loadModels: Client['models']
  available: boolean
  active: boolean
  online: boolean
  font: number
}>()
const emit = defineEmits<{
  status: [value: 'idle' | 'running' | 'unread']
  back: []
  close: []
  panel: [value: SidePanel]
  closeModel: []
  denied: [error: ApiError]
}>()
const dialog = ref<HTMLDialogElement>()
const feed = ref<HTMLElement>()
const warning = ref('')
const copyCode = useCodeCopy(warning)
const {
  messages, model, choice, draft, running, stopping, reconnecting, error,
  queue, paused, changeQueue, resumeQueue, submit, stop,
} = useSideChat(props)
const queueThread = computed(() => ({ id: props.thread, queue: queue.value }))
const { composerText, editor, beginEdit } = useQueueEditor(draft, {
  thread: queueThread,
  change: changeQueue,
})
function applyChoice(value: ModelChoice) {
  choice.value = value
  emit('closeModel')
}
const timedProgress = computed(() => progressTimes(messages.value))
let follow = true

function scroll() {
  const el = feed.value
  if (el && props.panel) follow = el.scrollHeight - el.scrollTop - el.clientHeight < 50
}
function bottom() {
  const el = feed.value
  if (el && props.panel && follow) el.scrollTop = el.scrollHeight
}
watch([dialog, () => !!props.panel], ([el, open]) => {
  if (open) {
    el?.showModal()
    if (messages.value.length && !running.value) emit('status', 'idle')
    bottom()
  } else el?.close()
}, { flush: 'post' })
watch(running, (busy) => {
  emit('status', busy ? 'running' : props.panel ? 'idle' : 'unread')
})
watch([() => messages.value.at(-1)?.text, () => messages.value.length, running, error, queue], bottom, { flush: 'post' })
function send() {
  warning.value = ''
  follow = true
  submit()
  nextTick(bottom)
}
</script>

<template>
  <dialog ref="dialog" class="side" aria-label="侧栏提问" @cancel.prevent="emit('back')">
    <header>
      <button class="icon" aria-label="返回主对话" title="返回主对话" @click="emit('back')">
        <ArrowLeft />
      </button>
      <h2>侧栏提问</h2>
      <small v-if="active">主对话运行中</small>
      <button class="icon fold" aria-label="折叠侧栏" title="折叠侧栏" @click="emit('back')">
        <ChevronDown />
      </button>
      <button class="icon" aria-label="关闭侧栏" title="关闭并清空侧问" @click="emit('close')">
        <X />
      </button>
    </header>
    <section ref="feed" :style="{ fontSize: font + 'px' }" @scroll.passive="scroll" @click="copyCode">
      <div v-if="!messages.length" class="empty">
        <MessageSquare />
        <strong>关于主对话，想问点什么？</strong>
        <span>侧问会参考主对话，回答只显示在这里。</span>
        <span>折叠后可以继续，关闭后清空。</span>
      </div>
      <div v-for="(m, i) in messages" :key="i" class="chat-row">
        <div v-if="m.role === 'user'" class="user">{{ m.text }}</div>
        <Attachments v-else :message="m" :thread="thread" reply>
          <ReplyMeta
            v-if="m.text.trim() && (m.completedAtMs || !running || i < messages.length - 1)"
            :copy-text="m.text"
            :timestamp="m.phase === 'final_answer' || timedProgress.has(m.id) ? m.completedAtMs : undefined"
            @warning="warning = $event"
          />
        </Attachments>
      </div>
      <small v-if="reconnecting" role="status">{{ online ? '正在恢复侧问连接…' : '等待联网后恢复侧问…' }}</small>
      <small v-else-if="running" role="status">{{ stopping ? '正在停止…' : '正在回复…' }}</small>
      <p v-if="error" role="alert">{{ error }}</p>
    </section>
    <aside v-if="warning" class="error" role="alert">
      {{ warning }}<button aria-label="关闭提示" @click="warning = ''"><X /></button>
    </aside>
    <small v-if="!available" class="waiting" role="status">
      正在等待侧问服务就绪。可以先写问题，就绪后点发送。
    </small>
    <QueuePreview v-if="!editor" :queue="queue" @click="emit('panel', 'side-queue')" />
    <button
      v-if="!editor && paused && queue.count"
      class="resume"
      :disabled="running || !online || !available"
      @click="resumeQueue"
    >继续发送排队消息</button>
    <ChatComposer
      side
      :edit="editor"
      :active="running"
      :model="model?.model"
      :effort="model?.effort"
      :model-disabled="!online"
      :has-input="!!draft.trim()"
      :can-send="available && online"
      :can-queue="available"
      :can-stop="!stopping"
      @model="emit('panel', 'side-model')"
      @submit="send"
      @stop="stop"
    >
      <textarea
        v-model="composerText"
        :readonly="editor?.saving"
        rows="1"
        autofocus
        maxlength="100000"
        aria-label="侧栏消息"
        :placeholder="editor ? '修改排队消息…' : running ? '输入下一条侧问，排队发送…' : online ? '输入侧栏问题…' : '等待连接…'"
        @focus="bottom"
      ></textarea>
    </ChatComposer>
    <ModelSheet
      v-if="panel === 'side-model' || panel === 'side-model-list'"
      :choosing-model="panel === 'side-model-list'"
      :load="loadModels"
      :model="model?.model"
      :effort="model?.effort"
      @models="emit('panel', 'side-model-list')"
      @back="emit('back')"
      @close="emit('closeModel')"
      @denied="emit('denied', $event)"
      @apply="applyChoice"
    />
    <QueueSheet
      v-if="panel === 'side-queue' && !editor"
      :thread="queueThread"
      :change="changeQueue"
      :disabled="false"
      hide-steer
      @edit="beginEdit"
      @close="emit('back')"
    />
  </dialog>
</template>

<style scoped>
.side {
  margin: auto;
  width: min(100%, 760px);
  max-width: 100%;
  height: 100dvh;
  max-height: 100dvh;
  padding: env(safe-area-inset-top) 0 env(safe-area-inset-bottom);
  border: 0;
  color: inherit;
}
.side[open] {
  display: flex;
  flex-direction: column;
}
.side::backdrop {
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
  margin: 0 5px 6px;
}
.composer :deep(.model-trigger:enabled) {
  min-height: 33px;
  pointer-events: auto;
}
.resume {
  color: var(--accent);
  min-height: 34px;
}
p {
  color: #a33127;
}
</style>
