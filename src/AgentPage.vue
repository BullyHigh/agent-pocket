<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { X } from 'lucide-vue-next'
import { AgentIcon } from './AgentIcon'
import { ApiError, type AgentDetail, type Client } from './api'
import { renderMarkdown } from './markdown'

const props = defineProps<{
  thread: string
  task: string
  turn: string
  load: Client['agent']
  font: number
}>()
const emit = defineEmits<{ close: []; denied: [error: ApiError] }>()
const dialog = ref<HTMLDialogElement>()
const detail = ref<AgentDetail>()
const error = ref('')
const running = computed(() => detail.value?.status === 'inProgress')
const status = computed(() => {
  if (running.value) return '运行中'
  if (detail.value?.status === 'completed') return '已完成'
  if (detail.value?.status === 'failed') return '失败'
  return '已结束'
})
const counts = new Intl.NumberFormat('en-US')
let timer = 0
let closed = false
let loading = false
let misses = 0
async function refresh() {
  if (closed || document.hidden || loading) return
  clearTimeout(timer)
  loading = true
  error.value = ''
  try {
    const data = await props.load(props.thread, props.task, props.turn)
    if (closed) return
    detail.value = data
    misses = 0
    if (running.value) timer = window.setTimeout(refresh, 3000)
  } catch (e) {
    if (closed) return
    if (e instanceof ApiError && [401, 403].includes(e.code)) {
      emit('denied', e)
      return
    }
    if (props.task.startsWith('proc/') && e instanceof ApiError && e.code === 404 && detail.value) {
      detail.value = { ...detail.value, status: 'unknown' }
      return
    }
    // A terminal can disappear just before its command enters the transcript.
    if (e instanceof ApiError && e.code === 404 && ++misses <= 2) {
      timer = window.setTimeout(refresh, 1000)
      return
    }
    error.value = e instanceof ApiError ? e.message : '暂时无法读取子 Agent 记录'
  } finally {
    loading = false
  }
}
function onVisibility() {
  if (!detail.value || running.value) void refresh()
}
onMounted(() => {
  dialog.value?.showModal()
  document.addEventListener('visibilitychange', onVisibility)
  void refresh()
})
onBeforeUnmount(() => {
  closed = true
  clearTimeout(timer)
  document.removeEventListener('visibilitychange', onVisibility)
})
</script>

<template>
  <dialog ref="dialog" aria-label="子Agent 详情" @cancel.prevent="emit('close')">
    <header>
      <AgentIcon />
      <h2>子Agent 详情</h2>
      <span v-if="detail" :class="{ active: running }">{{ status }}</span>
      <button class="icon" aria-label="关闭子Agent 详情" autofocus @click="emit('close')">
        <X />
      </button>
    </header>
    <div class="body" :style="{ fontSize: font + 'px' }">
      <p v-if="error" role="alert">{{ error }} <button @click="refresh">重试</button></p>
      <template v-if="detail">
        <strong>{{ detail.name }}</strong>
        <b v-if="detail.effort" class="agent-effort"> · {{ detail.effort }}</b>
        <span v-if="detail.info" class="source"> · {{ detail.info }}</span>
        <p v-if="detail.lastUsage">
          最近一次调用 · 输入 {{ counts.format(detail.lastUsage.input) }} · 输出 {{ counts.format(detail.lastUsage.output) }} tokens
        </p>
        <h3>输入</h3>
        <div class="prompt">{{ detail.input || '没有记录输入文本' }}</div>
        <h3>输出</h3>
        <div
          v-if="detail.output"
          v-memo="[detail.output]"
          class="markdown"
          v-html="renderMarkdown(detail.output)"
        ></div>
        <p v-else-if="task.startsWith('proc/') && !detail.kimiSession">仅跟踪运行进程，无法读取单独的输出。</p>
        <p v-else-if="detail.batch">{{ running ? '并行任务运行中，等待汇总…' : '未能单独获取这项任务的输出' }}</p>
        <p v-else-if="!running">没有记录可显示的输出</p>
        <p v-else-if="!detail.kimiSession">运行中，等待输出…</p>
        <div v-if="detail.kimiSession && running && !error" class="working" role="status">工作中</div>
      </template>
      <p v-else-if="!error">正在读取子 Agent 记录…</p>
    </div>
  </dialog>
</template>

<style scoped>
dialog {
  position: fixed;
  inset: 0;
  margin: auto;
  color: inherit;
  background: white;
  border: 0;
  padding: env(safe-area-inset-top) 0 env(safe-area-inset-bottom);
  width: min(100%, 760px);
  max-width: 100%;
  height: 100dvh;
  max-height: 100dvh;
}
dialog[open] {
  display: flex;
  flex-direction: column;
}
dialog::backdrop {
  background: #151a1f60;
}
header {
  flex: none;
  border-bottom: 1px solid var(--line);
  padding: 1px 6px 1px 14px;
}
h2 {
  margin: 0 auto 0 0;
  font-size: 16px;
}
span, p {
  color: var(--muted);
  font-size: 13px;
}
.source {
  display: inline-block;
  max-width: 100%;
  margin-left: 4px;
}
.active, p button {
  color: var(--accent);
}
.body {
  overflow-y: auto;
  overscroll-behavior: contain;
  overflow-wrap: anywhere;
  padding: 14px 14px 32px;
}
h3 {
  margin: 18px 0 6px;
  font-size: 13px;
  color: var(--muted);
}
.prompt {
  padding: 10px 12px;
  border-radius: 12px;
  white-space: pre-wrap;
  background: var(--selected);
}
.markdown + .working {
  margin-top: 8px;
}
p {
  margin: 6px 0;
}
</style>
