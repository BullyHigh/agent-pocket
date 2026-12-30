<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ChevronDown, ChevronRight, MessageSquare, Terminal } from 'lucide-vue-next'
import { AgentIcon } from './AgentIcon'
import { useRunClock } from './runClock'
import type { RunningTask } from './api'

const props = defineProps<{
  tasks: RunningTask[]
  syncedAt: number
  side?: 'idle' | 'running' | 'unread'
}>()
const emit = defineEmits<{ agent: [id: string, turn?: string]; side: [] }>()
const groups = computed(() =>
  [
    { agent: false, label: 'Bash', icon: Terminal },
    { agent: true, label: '子Agent', icon: AgentIcon },
  ]
    .map((group) => ({
      ...group,
      entries: props.tasks.filter((t) => t.agent === group.agent),
    }))
    .filter((g) => g.entries.length),
)
const expanded = ref<boolean>()
const selected = computed(() =>
  groups.value.find((g) => g.agent === expanded.value),
)
watch(selected, (group) => {
  if (!group) expanded.value = undefined
})

// Background terminals don't always include a start time. Label the time
// observed on this page separately from actual execution time.
const firstSeen = new Map<string, number>()
watch(
  () => props.tasks,
  (tasks) => {
    const ids = new Set(tasks.map((task) => task.id))
    for (const id of firstSeen.keys()) if (!ids.has(id)) firstSeen.delete(id)
    for (const id of ids) if (!firstSeen.has(id)) firstSeen.set(id, Date.now())
  },
  { immediate: true },
)
const { now } = useRunClock(() => selected.value ? props.syncedAt : 0)
function duration(task: RunningTask) {
  const start = task.startedAtMs ?? firstSeen.get(task.id) ?? now.value
  const seconds = Math.max(0, Math.floor((now.value - start) / 1000))
  return Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0')
}
</script>
<template>
  <div v-if="groups.length || side" class="tasks" :class="{ card: selected }">
    <div class="controls">
      <button
        v-for="group in groups"
        :key="group.label"
        :aria-expanded="expanded === group.agent"
        @click="expanded = expanded === group.agent ? undefined : group.agent"
      >
        <component :is="group.icon" :size="15" />{{ group.label }}
        <i aria-hidden="true"></i>{{ group.entries.length }}
      </button>
      <button v-if="side" aria-haspopup="dialog" @click="emit('side')">
        <MessageSquare :size="15" />侧栏提问
        <i v-if="side === 'running'" role="img" aria-label="正在回复"></i>
        <i v-if="side === 'unread'" role="img" aria-label="有新回复" class="unread"></i>
      </button>
      <button
        v-if="selected"
        class="collapse"
        aria-label="收起任务详情"
        @click="expanded = undefined"
      >
        <ChevronDown :size="16" />
      </button>
    </div>
    <section
      v-if="selected"
      :key="selected.label"
      :aria-label="selected.label + '运行列表'"
    >
      <component
        :is="task.agent ? 'button' : 'div'"
        v-for="task in selected.entries"
        :key="task.id"
        class="entry"
        @click="task.agent && emit('agent', task.id, task.reportTurn)"
      >
        <span class="identity">
          <strong>{{ task.name }}</strong>
          <b
            v-if="task.effort"
            class="agent-effort"
            :title="task.effortFromConfig ? '配置的推理强度' : '推理强度'"
          >· {{ task.effort }}</b>
          <small v-if="task.info" class="source">· {{ task.info }}</small>
        </span>
        <small class="timer">
          {{ task.startedAtMs ? '运行' : '跟踪' }} {{ duration(task) }}
          <ChevronRight v-if="task.agent" />
        </small>
        <small v-if="task.preview || task.agent" class="preview">
          {{ task.agent ? '任务' : '命令' }} · {{ task.preview || '暂无描述' }}
        </small>
      </component>
    </section>
  </div>
</template>
<style scoped>
.tasks {
  margin: 0 6px 4px;
  width: fit-content;
  max-width: calc(100% - 12px);
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  text-align: left;
}
.controls {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.tasks:not(.card) button,
.card {
  border: 1px solid var(--line);
  border-radius: 14px;
  background: white;
  box-shadow: 0 1px 4px #17396412;
}
.card {
  width: min(360px, 100% - 12px);
  padding: 0 10px;
  border-color: #c8d9ee;
  box-shadow: 0 2px 8px #17396416;
}
.controls button {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  min-height: 30px;
  padding: 2px 9px;
}
.controls button:not(.collapse) svg {
  color: var(--accent);
}
.card .controls button {
  color: var(--muted);
  padding: 0 5px;
  min-height: 34px;
}
.card .controls button[aria-expanded='true'] {
  color: var(--accent);
  box-shadow: inset 0 -2px var(--accent);
}
.collapse {
  margin-left: auto;
  justify-content: center;
  width: 34px;
}
i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #3082ee;
}
@media (prefers-reduced-motion: no-preference) {
  i:not(.unread) {
    animation: breathe 2.2s ease-in-out infinite;
  }
}
@keyframes breathe {
  50% {
    opacity: 0.72;
    box-shadow: 0 0 0 2px #3082ee38;
  }
}
section {
  overflow-y: auto;
  overscroll-behavior: contain;
  max-height: clamp(56px, 18dvh, 132px);
  border-top: 1px solid var(--line);
}
.timer {
  display: flex;
  align-items: center;
  white-space: nowrap;
}
.timer svg {
  width: 14px;
  height: 14px;
}
button.entry:active {
  background: var(--selected);
}
.entry {
  width: 100%;
  text-align: left;
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 3px 8px;
  padding: 6px 2px;
  line-height: 1.4;
}
.entry + .entry {
  border-top: 1px solid var(--line);
}
.identity {
  display: flex;
  align-items: baseline;
  min-width: 0;
  gap: 4px;
}
.identity strong,
.identity .source,
.preview {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.identity .source {
  flex: 1 0 0;
}
.preview {
  grid-column: 1 / -1;
}
strong {
  font-weight: 600;
}
small {
  color: var(--muted);
  font-size: 12px;
}
</style>
