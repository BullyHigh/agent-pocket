<script setup lang="ts">
import { computed, ref, watch, onBeforeUnmount } from 'vue'
import { Check, Copy, Search } from 'lucide-vue-next'
import type { Message } from './api'
import BottomSheet from './BottomSheet.vue'
import { previewText } from './markdown'

const props = defineProps<{
  thread: string
  messages: Message[]
  more: boolean
  loading: boolean
  error: string
}>()
const emit = defineEmits<{
  close: []
  select: [id: string]
  earlier: []
}>()
const results = ref<HTMLElement>()
const query = ref('')
const scope = ref('user')
const copied = ref('')
const copyError = ref(false)
const labels = [
  ['user', '发出的消息'],
  ['assistant', 'Codex 回复'],
  ['all', '全部'],
]
const matches = computed(() => {
  const keyword = query.value.trim().toLowerCase()
  const found = []
  for (let i = props.messages.length - 1; i >= 0; i--) {
    const m = props.messages[i]
    if (
      m.role === 'activity' ||
      (scope.value !== 'all' && m.role !== scope.value)
    )
      continue
    const filenames = m.attachments?.map((a) => a.name).join('、') || ''
    const message = m.text || filenames
    let text = message
    if (keyword && !message.toLowerCase().includes(keyword)) text = filenames
    if (!keyword && m.role === 'assistant') text = previewText(message)
    const index = keyword ? text.toLowerCase().indexOf(keyword) : 0
    if (index < 0) continue
    const start = Math.max(0, index - 32)
    const end = index + keyword.length
    found.push({
      id: m.id,
      text: message,
      label: m.role === 'user' ? '发出' : 'Codex',
      before: (start ? '…' : '') + text.slice(start, index),
      match: text.slice(index, end),
      after: text.slice(end, end + 112) + (text.length > end + 112 ? '…' : ''),
    })
  }
  return found
})
watch([scope, query], () => {
  if (results.value) results.value.scrollTop = 0
})
// Results run newest first. Fill a short list even when filtering hides
// the whole page, and stop as soon as the panel closes.
let timer = 0
function checkEnd() {
  const node = results.value
  if (!node || props.loading || props.error || !props.more || document.hidden)
    return
  if (node.scrollHeight - node.clientHeight - node.scrollTop < 140)
    emit('earlier')
}
watch(
  [
    results,
    scope,
    query,
    () => props.loading,
    () => props.more,
    () => props.error,
  ],
  () => {
    clearTimeout(timer)
    timer = window.setTimeout(checkEnd, query.value.trim() ? 300 : 80)
  },
  { flush: 'post' },
)
onBeforeUnmount(() => clearTimeout(timer))
async function copy(key: string, value: string) {
  try {
    await navigator.clipboard.writeText(value)
    copyError.value = false
    copied.value = key
    setTimeout(() => {
      if (copied.value === key) copied.value = ''
    }, 1600)
  } catch {
    copyError.value = true
  }
}
</script>

<template>
  <BottomSheet title="会话记录" class="history" @close="emit('close')">
    <template #actions>
      <button class="thread-copy" @click="copy('thread', thread)">
        <Check v-if="copied === 'thread'" /><Copy v-else />
        {{ copied === 'thread' ? '已复制' : '复制会话 ID' }}
      </button>
    </template>
    <label>
      <Search />
      <input
        v-model="query"
        type="search"
        aria-label="搜索消息内容"
        placeholder="搜索消息或附件名"
      />
    </label>
    <nav aria-label="消息类型">
      <button
        v-for="[value, name] of labels"
        :key="value"
        :aria-pressed="scope === value"
        @click="scope = value"
      >
        {{ name }}
      </button>
    </nav>
    <div v-if="error || copyError" class="error">
      {{ error || '复制受限，请回到原文长按选择。' }}
    </div>
    <section ref="results" @scroll.passive="checkEnd">
      <p class="note">
        {{
          matches.length
            ? matches.length + ' 条 · 最新在前，点击定位原文'
            : more
              ? '正在查找更早的消息…'
              : '已加载的消息中没有匹配项'
        }}
      </p>
      <div v-for="m of matches" :key="m.id" class="result">
        <button class="jump" @click="emit('select', m.id)">
          <small>{{ m.label }}</small>
          <span
            >{{ m.before }}<mark v-if="m.match">{{ m.match }}</mark
            >{{ m.after }}</span
          >
        </button>
        <button
          class="icon"
          aria-label="复制消息原文"
          @click="copy(m.id, m.text)"
        >
          <Check v-if="copied === m.id" /><Copy v-else />
        </button>
      </div>
      <p v-if="loading && matches.length" role="status" class="note">
        正在加载更早消息…
      </p>
    </section>
  </BottomSheet>
</template>

<style scoped>
.history {
  height: min(94dvh, 900px);
}
.thread-copy {
  color: var(--accent);
  margin-left: auto;
  display: flex;
  gap: 5px;
  align-items: center;
  font-size: 13px;
  min-height: 40px;
}
label {
  flex: none;
}
nav {
  display: flex;
  gap: 4px;
  margin: 5px 0 0;
  padding: 2px;
  background: #edf0f5;
  border-radius: 7px;
}
nav button {
  flex: auto;
  padding: 5px 2px;
  font-size: 13px;
  border-radius: 5px;
}
nav button[aria-pressed='true'] {
  background: white;
  color: var(--accent);
  box-shadow: 0 1px 3px #1423481a;
  font-weight: 600;
}
section {
  overflow-y: auto;
  overscroll-behavior: contain;
}
.note,
small {
  color: var(--muted);
  font-size: 12px;
}
.note {
  margin: 4px 0;
}
.result {
  border-bottom: 1px solid var(--line);
  display: flex;
  align-items: center;
  gap: 4px;
}
.jump {
  flex: 1;
  display: flex;
  gap: 6px;
  align-items: baseline;
  padding: 6px 0;
  text-align: left;
}
.jump small {
  flex: none;
  min-width: 34px;
}
.jump span {
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
  overflow-wrap: anywhere;
  line-height: 1.4;
  font-size: 14px;
}
mark {
  background: #cfe4ff;
  color: inherit;
}
</style>
