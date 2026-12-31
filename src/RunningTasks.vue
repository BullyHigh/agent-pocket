<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  ChevronDown,
  ChevronRight,
  CornerDownRight,
  MessageSquare,
  Terminal,
} from 'lucide-vue-next'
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
// Both tabs share the same space so switching never moves the list.
const visibleRows = computed(() =>
  Math.min(5, Math.max(0, ...groups.value.map(group => group.entries.length))),
)
const expanded = ref<boolean>()
const selected = computed(() =>
  groups.value.find((g) => g.agent === expanded.value),
)
watch(selected, (group) => {
  if (!group) expanded.value = undefined
})

type TaskRow = { task: RunningTask; depth: number }

// Nested sub-agents point at their parent task. Missing parents stay at the
// top level, and a cycle is cut where traversal first revisits a task.
function taskRows(entries: RunningTask[]): TaskRow[] {
  const ids = new Set(entries.map(task => task.id))
  const children = new Map<string, RunningTask[]>()
  const roots: RunningTask[] = []
  for (const task of entries) {
    const parentId = task.parentId
    if (parentId && ids.has(parentId)) {
      const group = children.get(parentId)
      if (group) group.push(task)
      else children.set(parentId, [task])
    } else roots.push(task)
  }
  const rows: TaskRow[] = []
  const seen = new Set<string>()
  const walk = (task: RunningTask, depth: number) => {
    if (seen.has(task.id)) return
    seen.add(task.id)
    rows.push({ task, depth })
    for (const child of children.get(task.id) ?? []) walk(child, depth + 1)
  }
  for (const task of roots) walk(task, 0)
  for (const task of entries) if (!seen.has(task.id)) walk(task, 0)
  return rows
}

const rows = computed<TaskRow[]>(() => {
  const group = selected.value
  if (!group) return []
  return group.agent
    ? taskRows(group.entries)
    : group.entries.map((task) => ({ task, depth: 0 }))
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
  <div v-if="groups.length || side" class="tasks">
    <div class="controls">
      <button
        v-for="group in groups"
        :key="group.label"
        :aria-expanded="expanded === group.agent"
        :aria-label="expanded === group.agent ? group.label + ' ' + group.entries.length + '，收起任务详情' : undefined"
        @click="expanded = expanded === group.agent ? undefined : group.agent"
      >
        <component :is="expanded === group.agent ? ChevronDown : group.icon" :size="15" />
        {{ group.label }}
        <i aria-hidden="true"></i>{{ group.entries.length }}
      </button>
      <button v-if="side" aria-haspopup="dialog" @click="emit('side')">
        <MessageSquare :size="15" />侧栏提问
        <i v-if="side === 'running'" role="img" aria-label="正在回复"></i>
        <i v-if="side === 'unread'" role="img" aria-label="有新回复" class="unread"></i>
      </button>
    </div>
    <div
      v-if="selected"
      :key="selected.label"
      class="task-panel"
      :style="{ '--rows': visibleRows }"
    >
      <section :aria-label="selected.label + '运行列表'">
        <component
          :is="task.agent ? 'button' : 'div'"
          v-for="{ task, depth } in rows"
          :key="task.id"
          class="entry"
          :data-depth="depth ? Math.min(depth, 3) : undefined"
          @click="task.agent && emit('agent', task.id, task.reportTurn)"
        >
          <span class="identity">
            <CornerDownRight
              v-if="depth"
              class="branch"
              :size="13"
              aria-hidden="true"
            />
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
  </div>
</template>
<style scoped>
.tasks {
  --task-gap: 4px;
  position: relative;
  margin: 0 6px var(--task-gap);
  pointer-events: none;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
  text-align: left;
}
.controls {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.controls button,
.task-panel {
  pointer-events: auto;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: white;
  box-shadow: 0 1px 4px #17396412;
}
.controls button {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  min-height: 30px;
  padding: 2px 9px;
}
.controls svg,
.controls button[aria-expanded='true'] {
  color: var(--accent);
}
.controls button[aria-expanded='true'] {
  background: var(--selected);
  border-color: #c8d9ee;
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
.task-panel {
  --row-height: 52px;
  position: absolute;
  bottom: calc(100% + var(--task-gap));
  left: 0;
  width: min(100%, 600px);
  height: calc(var(--rows) * var(--row-height) + 2px);
  max-height: calc(100dvh - var(--footer-height) - env(safe-area-inset-top) - 12px);
  /* Clip the native scrollbar inside the rounded border. */
  overflow: hidden;
  border-color: #c8d9ee;
  box-shadow: 0 1px 8px #1739641a;
}
section {
  height: 100%;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 0 10px;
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
  height: var(--row-height);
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
.entry[data-depth='1'] {
  padding-left: 16px;
}
.entry[data-depth='2'] {
  padding-left: 28px;
}
.entry[data-depth='3'] {
  padding-left: 40px;
}
.branch {
  flex: none;
  align-self: center;
  color: var(--muted);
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
