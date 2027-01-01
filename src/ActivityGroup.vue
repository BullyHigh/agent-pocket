<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ChevronRight, Terminal } from 'lucide-vue-next'
import { AgentIcon } from './AgentIcon'
import { ApiError, type Client, type CommandDetail, type Message } from './api'
import Attachments, { type ImageDraft } from './Attachments.vue'

const props = defineProps<{
  calls: Message[]
  thread: string
  load: Client['command']
  expand: boolean
  imageDraft?: ImageDraft
}>()
const emit = defineEmits<{ denied: [error: ApiError]; agent: [id: string, turn: string] }>()
const states = {
  inProgress: '进行中',
  failed: '失败',
  declined: '已拒绝',
  completed: '已完成',
}
const expanded = ref(props.expand)
watch(
  () => props.expand,
  (value) => {
    if (value) expanded.value = true
    else collapse()
  },
)
const opened = ref('')
const detail = ref<CommandDetail>()
const error = ref('')
const retry = ref(0)
const group = ref<HTMLElement>()
const grouped = computed(() => props.calls.length > 1)
const reports = computed(() => props.calls.every(m => m.agentId?.startsWith('report/')))
const collapsed = computed(() => grouped.value && !expanded.value)
const rows = computed(() =>
  collapsed.value ? [props.calls.at(-1)!] : props.calls,
)
const current = computed(() => props.calls.find((m) => m.id === opened.value))
function collapse() {
  expanded.value = false
  opened.value = ''
}
// Make space below a tapped row at the bottom of the phone screen.
watch(
  [expanded, opened, detail, error],
  () => {
    const node = group.value
    const feed = node?.closest('.feed')
    if (!node || !feed || !expanded.value) return
    const region = node.querySelector('.tool-detail') || node
    const row = region === node ? node : region.previousElementSibling
    if (!row) return
    const bounds = feed.getBoundingClientRect()
    const top = row.getBoundingClientRect().top
    const bottom =
      bounds.bottom - parseFloat(getComputedStyle(feed).scrollPaddingBottom)
    if (top < bounds.top || top >= bottom) return
    feed.scrollTop += Math.max(
      0,
      Math.min(
        top - bounds.top,
        region.getBoundingClientRect().bottom - bottom,
      ),
    )
  },
  { flush: 'post' },
)
function canOpen(call: Message) {
  return !!(collapsed.value || call.agentId || call.hasCommand || call.detail || call.imageUnavailable || call.attachments?.length)
}
function toggle(call: Message) {
  if (collapsed.value) {
    expanded.value = true
    return
  }
  if (call.agentId) {
    emit('agent', call.agentId, call.id.split('/')[0])
    return
  }
  opened.value = opened.value === call.id ? '' : call.id
  // Preserve an open command when more calls arrive in the same group.
  expanded.value = props.expand || grouped.value || !!opened.value
}
watch(
  [opened, () => current.value?.status, retry],
  async (_, _before, onCleanup) => {
    detail.value = undefined
    error.value = ''
    if (!current.value?.hasCommand) return
    let stale = false
    onCleanup(() => {
      stale = true
    })
    try {
      const data = await props.load(props.thread, opened.value)
      if (!stale) detail.value = data
    } catch (e) {
      if (stale) return
      if (e instanceof ApiError && [401, 403].includes(e.code))
        emit('denied', e)
      else error.value = '暂时无法读取这条命令'
    }
  },
)
</script>
<template>
  <div ref="group" class="tool-group">
    <button
      v-if="grouped && (expanded || reports)"
      class="tool-line"
      :aria-expanded="expanded"
      @click="expanded ? collapse() : expanded = true"
    >
      <template v-if="reports"><AgentIcon />子Agent · {{ calls.length }} 项任务</template>
      <template v-else><Terminal />工具调用 · {{ calls.length }} 条</template>
      <ChevronRight />
    </button>
    <div v-if="!reports || !collapsed" :class="{ children: grouped && expanded }">
      <template v-for="m in rows" :key="m.id">
        <button
          class="tool-line"
          :class="{ collapsed }"
          :disabled="!canOpen(m)"
          :aria-haspopup="m.agentId ? 'dialog' : undefined"
          :aria-expanded="m.agentId ? undefined : opened === m.id"
          @click="toggle(m)"
        >
          <AgentIcon v-if="m.agentId" /><Terminal v-else />{{ m.text }}
          <span v-if="m.detail" class="summary">{{ m.detail }}</span>
          <span v-if="collapsed">· 等 {{ calls.length }} 条</span>
          <small
            v-else-if="m.status && (reports || (!m.agentId && expanded) || m.status !== 'completed')"
            :class="m.status"
            >{{ states[m.status] }}</small
          >
          <ChevronRight v-if="canOpen(m)" />
        </button>
        <div class="tool-detail" v-if="opened === m.id">
          <Attachments
            v-if="m.attachments?.length"
            :message="m"
            :thread="thread"
            :image-draft="imageDraft"
          />
          <span v-else-if="m.imageUnavailable">没有匹配的看图记录，当前会话也无法读取原路径。任务结束后若仍看不到，请让 Agent 重新附图。</span>
          <pre v-else-if="!m.hasCommand">{{ m.detail }}</pre>
          <div v-else-if="error">
            {{ error }} <button @click="retry++">重试</button>
          </div>
          <template v-else-if="detail">
            <pre class="command">{{ detail.command || '未记录命令原文' }}</pre>
            <div class="result">
              输出
              <span v-if="detail.exitCode != null"
                >退出码 {{ detail.exitCode }}</span
              >
              <span v-if="detail.durationMs != null"
                >{{ detail.durationMs }} ms</span
              >
            </div>
            <pre v-if="detail.output">{{ detail.output }}</pre>
            <div v-else-if="m.status === 'inProgress'">
              运行中，结束后自动更新
            </div>
            <div v-else>没有记录输出</div>
          </template>
          <div v-else>正在读取命令…</div>
        </div>
      </template>
    </div>
  </div>
</template>
<style scoped>
.tool-group {
  color: var(--muted);
  font-size: 13px;
}
.tool-line {
  display: flex;
  align-items: center;
  gap: 5px;
  width: 100%;
  min-height: var(--tool-line-height, 27px);
  padding: 0;
  white-space: nowrap;
}
.tool-line:disabled {
  opacity: 1;
}
.tool-line .summary {
  flex: 1;
  text-align: left;
  overflow: hidden;
  text-overflow: ellipsis;
}
.tool-line.collapsed .summary,
.tool-line[aria-haspopup='dialog'] .summary {
  flex: 0 1 auto;
}
.tool-line[aria-haspopup='dialog'] small {
  order: 1;
  margin-inline-start: auto;
}
.tool-line svg {
  width: 14px;
  height: 14px;
}
.tool-line[aria-expanded='true'] svg:last-child {
  transform: rotate(90deg);
}
.tool-line small {
  font-weight: 400;
  font-size: 12px;
}
.inProgress,
.tool-detail button {
  color: var(--accent);
}
.failed,
.declined {
  color: #a03f23;
}
.children {
  --tool-line-height: 27px;
  line-height: 1.45;
  margin-left: 6px;
  padding-left: 9px;
  border-left: 1px solid var(--line);
}
.tool-detail {
  line-height: 1.45;
  background: #f4f6f9;
  border-radius: 6px;
  padding: 6px 8px;
  font-size: 12px;
  margin: 1px 0 4px;
}
pre {
  margin: 0;
  max-height: 36dvh;
  overflow: auto;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  color: #242b35;
  font: 12px/1.45 monospace;
}
.result {
  display: flex;
  gap: 10px;
  border-top: 1px solid var(--line);
  padding-top: 4px;
  margin: 5px 0 2px;
}
</style>
