<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowUp, ArrowDown } from 'lucide-vue-next'
import BottomSheet from './BottomSheet.vue'
import {
  ApiError,
  type Client,
  type QueueAction,
  type QueueItem,
  type Thread,
} from './api'

const props = defineProps<{
  thread: Thread
  change: Client['changeQueue']
  refresh: () => Promise<void>
  disabled: boolean
}>()
const emit = defineEmits<{ close: []; denied: [error: ApiError] }>()
const items = computed(() => props.thread.queue?.items || [])
const editing = ref<QueueItem>()
const draft = ref('')
const busy = ref(false)
const error = ref('')
const failed = ref<QueueItem>()
const stale = computed(() => {
  const original = editing.value
  return (
    original &&
    !items.value.some(
      (m) => m.id === original.id && m.version === original.version,
    )
  )
})
function edit(m: QueueItem) {
  editing.value = m
  draft.value = m.text
  error.value = ''
}
async function apply(
  m: QueueItem,
  action: QueueAction['action'],
  neighbor?: string,
) {
  if (busy.value || props.disabled) return
  if (action === 'cancel' && !confirm('删除这条排队消息？')) return
  const request: QueueAction = {
    id: props.thread.id,
    item: m.id,
    version: m.version,
    action,
    neighbor,
    turn: props.thread.turn,
    text: action === 'edit' ? draft.value : undefined,
  }
  error.value = ''
  failed.value = undefined
  busy.value = true
  try {
    await props.change(request)
    editing.value = undefined
    await props.refresh()
    if (props.thread.queue?.count === 0) emit('close')
  } catch (e) {
    if (e instanceof ApiError && [401, 403].includes(e.code))
      return emit('denied', e)
    error.value =
      e instanceof ApiError
        ? e.message
        : '操作结果未确认，请核对队列和会话记录。'
    if (action === 'steer') failed.value = m
    await props.refresh()
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <BottomSheet title="排队消息" @close="emit('close')">
    <section>
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="failed && !items.some((m) => m.id === failed?.id)" class="body">
        {{ failed.text }} {{ failed.files.join('、') }}
      </p>
      <template v-if="editing">
        <textarea
          v-model="draft"
          :readonly="busy"
          aria-label="修改排队消息"
          rows="4"
          maxlength="100000"
        />
        <small v-if="editing.files.length"
          >保留附件 · {{ editing.files.join('、') }}</small
        >
        <p v-if="!thread.queue" role="alert">暂时无法核对原消息，请稍候。</p>
        <p v-else-if="stale && !busy" role="alert">
          原消息已变化或出队，请复制需要保留的文字。
        </p>
        <nav>
          <button :disabled="busy" @click="editing = undefined">返回</button>
          <button
            class="primary"
            :disabled="
              busy ||
              disabled ||
              stale ||
              (!draft.trim() && !editing.files.length)
            "
            @click="apply(editing, 'edit')"
          >
            保存修改
          </button>
        </nav>
      </template>
      <template v-else>
        <p v-if="!thread.queue">暂时无法读取队列</p>
        <p v-else-if="!items.length && !error">没有排队消息</p>
        <div v-for="(m, i) in items" :key="m.id" class="entry">
          <div class="body">
            <small>{{ i + 1 }}.</small>{{ m.text }}
          </div>
          <small v-if="m.files.length">{{ m.files.join('、') }}</small>
          <nav class="actions">
            <button
              class="delete"
              :disabled="busy || disabled"
              @click="apply(m, 'cancel')"
            >
              删除
            </button>
            <div class="order">
              <button
                :disabled="busy || disabled || i === 0"
                @click="apply(m, 'up', items[i - 1]?.id)"
              >
                <ArrowUp aria-hidden="true" />上移
              </button>
              <button
                :disabled="busy || disabled || i === items.length - 1"
                @click="apply(m, 'down', items[i + 1]?.id)"
              >
                <ArrowDown aria-hidden="true" />下移
              </button>
            </div>
            <button :disabled="busy || disabled" @click="edit(m)">修改</button>
            <button
              class="primary"
              :disabled="busy || disabled || !thread.turn"
              @click="apply(m, 'steer')"
            >
              改为插入
            </button>
          </nav>
        </div>
      </template>
    </section>
  </BottomSheet>
</template>
<style scoped>
section {
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 0 2px max(6px, env(safe-area-inset-bottom));
  overflow-wrap: anywhere;
}
.entry {
  border-bottom: 1px solid var(--line);
  padding: 6px 0;
}
.entry:last-child {
  border-bottom: none;
}
.body {
  white-space: pre-wrap;
  user-select: text;
}
small {
  color: var(--muted);
  margin-right: 6px;
}
p {
  margin: 6px 0;
}
[role='alert'] {
  color: #a03f23;
}
nav {
  display: flex;
  gap: 8px;
  justify-content: flex-end;
  margin-top: 5px;
}
button {
  min-height: 34px;
  padding: 0 10px;
  color: var(--accent);
  font-size: 13px;
}
nav > button:first-child {
  margin-right: auto;
  color: var(--muted);
}
.actions {
  align-items: center;
  gap: clamp(3px, 1.5vw, 8px);
  white-space: nowrap;
}
.actions .delete {
  color: #9b3038;
}
.order {
  display: flex;
  align-items: center;
  background: #eff4fb;
  border-radius: 7px;
}
.order::before {
  content: '';
  width: 1px;
  height: 14px;
  background: #cedaeb;
}
.order button {
  display: flex;
  gap: 2px;
  align-items: center;
  justify-content: center;
  padding: 0 8px;
}
.order button:first-child {
  order: -1;
}
.order svg {
  width: 14px;
  height: 14px;
}
@media (max-width: 359px) {
  .order svg {
    display: none;
  }
  .actions button {
    padding: 0 7px;
  }
}
button.primary {
  color: white;
}
textarea {
  width: 100%;
  display: block;
  padding: 6px;
  border: 1px solid var(--line);
  border-radius: 8px;
  min-height: 88px;
  field-sizing: content;
  max-height: 45dvh;
}
</style>
