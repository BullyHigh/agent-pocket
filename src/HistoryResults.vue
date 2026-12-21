<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Check, ChevronDown, ChevronUp, Copy } from 'lucide-vue-next'
import type { Message } from './api'
import { previewText } from './markdown'

const props = defineProps<{
  thread: string
  query: string
  messages: Message[]
  more: boolean
  loading: boolean
  error: string
}>()
const emit = defineEmits<{
  select: [id: string]
  earlier: []
}>()
const previewLimit = 3
const expanded = ref(false)
const scope = ref('all')
function toggle() {
  expanded.value = !expanded.value
  scope.value = expanded.value && !props.query ? 'user' : 'all'
}
const copied = ref('')
const copyError = ref(false)
const labels = [
  ['user', '发出的消息'],
  ['assistant', 'Codex 回复'],
  ['all', '全部'],
]
const matches = computed(() => {
  if (!expanded.value && !props.query) return []
  const keyword = props.query.toLowerCase()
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
    let index = keyword ? text.toLowerCase().indexOf(keyword) : 0
    if (index < 0) {
      text = filenames
      index = text.toLowerCase().indexOf(keyword)
      if (index < 0) continue
    } else if (m.role === 'assistant') {
      // Keep raw matches that fall outside the preview or inside a link URL.
      const preview = previewText(message)
      const offset = preview.toLowerCase().indexOf(keyword)
      if (offset >= 0) {
        text = preview
        index = offset
      }
    }
    const start = Math.max(0, index - 18)
    const end = index + keyword.length
    found.push({
      id: m.id,
      text: message,
      label: m.role === 'user' ? '发出' : 'Codex',
      before: (start ? '…' : '') + text.slice(start, index),
      match: text.slice(index, end),
      after: text.slice(end, end + 112) + (text.length > end + 112 ? '…' : ''),
    })
    if (!expanded.value && found.length > previewLimit) break
  }
  return found
})
const shown = computed(() =>
  expanded.value ? matches.value : matches.value.slice(0, previewLimit),
)
const hasMore = computed(() =>
  matches.value.length > previewLimit || props.more,
)
// Follow the end of the message group, not the end of the thread list.
const end = ref<HTMLElement>()
const nearEnd = ref(false)
watch(end, (node, _, cleanup) => {
  nearEnd.value = false
  if (!node) return
  const observer = new IntersectionObserver(([entry]) => {
    nearEnd.value = entry.isIntersecting
  }, { root: node.closest('.list'), rootMargin: '140px 0px' })
  observer.observe(node)
  cleanup(() => observer.disconnect())
})
watch(
  [nearEnd, scope, () => props.query, () => props.loading],
  (_, __, cleanup) => {
    if (!nearEnd.value || props.loading) return
    const timer = window.setTimeout(() => {
      if (end.value && !document.hidden) emit('earlier')
    }, props.query ? 300 : 80)
    cleanup(() => clearTimeout(timer))
  },
  { flush: 'post' },
)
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
  <section class="history" aria-label="本次对话">
    <div class="history-bar">
      <button class="list-heading" :aria-expanded="expanded" @click="toggle">
        本次对话
        <small v-if="query && !expanded && shown.length && hasMore">查看更多</small>
        <ChevronUp v-if="expanded" /><ChevronDown v-else />
      </button>
      <button v-if="expanded" class="thread-copy" @click="copy('thread', thread)">
        <Check v-if="copied === 'thread'" /><Copy v-else />
        {{ copied === 'thread' ? '已复制' : '复制会话 ID' }}
      </button>
    </div>
    <nav v-if="expanded" aria-label="消息类型">
      <button
        v-for="[value, name] of labels"
        :key="value"
        :aria-pressed="scope === value"
        @click="scope = value"
      >
        {{ name }}
      </button>
    </nav>
    <div v-if="copyError" class="error">复制受限，请回到原文长按选择。</div>
    <template v-if="query || expanded">
      <div v-for="m of shown" :key="m.id" class="result">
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
      <p v-if="error" class="note">{{ error }}</p>
      <p v-else-if="more && (expanded || shown.length < previewLimit)" ref="end" class="note">
        正在查找更早的消息…
      </p>
      <p v-else-if="!shown.length" class="note">没有匹配项</p>
    </template>
  </section>
</template>

<style scoped>
.history {
  border-bottom: 1px solid var(--line);
}
.history-bar,
.list-heading,
.thread-copy {
  display: flex;
  gap: 5px;
  align-items: center;
}
.list-heading {
  flex: 1;
  min-height: 36px;
}
.list-heading small {
  margin-left: auto;
  font-weight: 400;
}
.thread-copy {
  color: var(--accent);
  font-size: 13px;
  min-height: 36px;
}
nav {
  display: flex;
  gap: 4px;
  margin: 0 4px 4px;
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
.note,
small {
  color: var(--muted);
  font-size: 12px;
}
.note {
  margin: 0 6px 8px;
}
.result {
  border-top: 1px solid #edf0f4;
  display: flex;
  align-items: center;
  gap: 4px;
}
.jump {
  flex: 1;
  display: flex;
  gap: 6px;
  align-items: baseline;
  padding: 6px;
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
