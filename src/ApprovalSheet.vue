<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { ChevronRight } from 'lucide-vue-next'
import { ApiError, type Client, type Thread } from './api'
import BottomSheet from './BottomSheet.vue'

const props = defineProps<{
  thread: Thread
  respond: Client['respond']
  disabled: boolean
}>()
const emit = defineEmits<{
  close: []
  refresh: []
  denied: [error: ApiError]
}>()
const items = computed(() => props.thread.approvals || [])
const selected = ref(items.value.length === 1 ? items.value[0].id : '')
const item = computed(() => items.value.find((x) => x.id === selected.value))
const answers = ref<Record<string, string>>(Object.create(null))
const sending = ref(false)
const error = ref('')
const labels: Record<string, string> = {
  accept: '允许一次',
  acceptForSession: '本会话允许',
  turn: '本轮允许',
  session: '本会话允许',
  answer: '提交回答',
  decline: '拒绝',
  cancel: '拒绝并中止本轮',
}
const fields = [
  ['server', '工具服务'],
  ['network', '目标地址'],
  ['cwd', '工作目录'],
  ['command', '命令'],
  ['patch', '变更内容'],
  ['root', '请求本会话写入目录'],
  ['permissions', '所需权限'],
] as const
function select(id: string) {
  selected.value = id
  answers.value = Object.create(null)
  error.value = ''
}
let closed = false
onBeforeUnmount(() => {
  closed = true
})
async function decide(decision: string) {
  const prompt = item.value
  const { id, turn } = props.thread
  if (sending.value || props.disabled || !prompt || !turn) return
  sending.value = true
  error.value = ''
  try {
    await props.respond(
      id,
      turn,
      prompt.id,
      decision,
      decision === 'answer' ? answers.value : {},
    )
    if (!closed) emit('close')
  } catch (e) {
    sending.value = false
    if (closed) return
    if (e instanceof ApiError && [401, 403, 404].includes(e.code))
      emit('denied', e)
    else
      error.value =
        e instanceof ApiError ? e.message : '提交结果未确认，请核对最新状态。'
  } finally {
    if (!closed) emit('refresh')
  }
}
</script>
<template>
  <BottomSheet title="待处理请求" @close="emit('close')">
    <div class="body">
      <template v-if="item">
        <button
          v-if="items.length > 1"
          class="back"
          :disabled="sending"
          @click="select('')"
        >
          全部请求 · {{ items.length }}
        </button>
        <h3>
          {{ item.title
          }}<small v-if="item.environment"> · {{ item.environment }}</small>
        </h3>
        <p v-if="item.reason">{{ item.reason }}</p>
        <template v-for="[key, name] in fields" :key="key">
          <template v-if="item[key]">
            <h4>{{ name }}</h4>
            <pre>{{ item[key] }}</pre>
          </template>
        </template>
        <p class="notice" v-if="item.redacted">
          部分敏感内容或控制字符已隐藏，请核对后再决定。
        </p>
        <p class="notice" v-if="item.note">{{ item.note }}</p>
        <div v-for="q in item.questions" :key="q.id">
          <h4>{{ q.header }}</h4>
          <p>{{ q.question }}</p>
          <button
            v-for="o in q.options"
            :key="o.label"
            class="option"
            :aria-pressed="answers[q.id] === o.label"
            @click="answers[q.id] = o.label"
          >
            {{ o.label }}<small>{{ o.description }}</small>
          </button>
          <input
            :type="q.isSecret ? 'password' : 'text'"
            :aria-label="q.question"
            autocomplete="off"
            v-model="answers[q.id]"
            placeholder="输入回答"
          />
        </div>
      </template>
      <template v-else>
        <p v-if="selected || !items.length">
          这条请求已结束或已由其他客户端处理。
        </p>
        <button
          class="entry"
          v-for="entry in items"
          :key="entry.id"
          @click="select(entry.id)"
        >
          {{ entry.title
          }}<span>{{ entry.reason || entry.command || entry.network }}</span
          ><ChevronRight />
        </button>
      </template>
      <p v-if="disabled" role="status" class="notice">
        连接恢复并核对请求后才能提交。
      </p>
      <p class="notice" role="alert" v-if="error">{{ error }}</p>
    </div>
    <div v-if="item" class="actions">
      <button
        v-for="action in item.decisions"
        :key="action"
        :class="action"
        :disabled="
          disabled ||
          sending ||
          (action === 'answer' &&
            item.questions?.some((q) => !answers[q.id]?.trim()))
        "
        @click="decide(action)"
      >
        {{ action === 'decline' && item.questions ? '跳过' : labels[action] }}
      </button>
    </div>
  </BottomSheet>
</template>
<style scoped>
.body {
  overflow-y: auto;
  overflow-wrap: anywhere;
  padding: 0 4px 10px;
}
h3,
h4,
p {
  margin: 6px 0;
}
p {
  white-space: pre-wrap;
}
h4,
small {
  color: var(--muted);
  font-size: 13px;
  font-weight: 400;
}
pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  margin: 0 0 12px;
  padding: 9px;
  border-radius: 9px;
  background: #f3f6fa;
  font: 13px/1.5 monospace;
}
.entry,
.option,
input {
  display: block;
  width: 100%;
  border: 1px solid var(--line);
  border-radius: 10px;
  margin: 6px 0;
  padding: 9px;
  text-align: left;
}
.entry {
  display: flex;
  align-items: center;
  gap: 8px;
}
.entry span {
  flex: 1;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.option small {
  display: block;
}
.option[aria-pressed='true'],
.back {
  background: var(--selected);
  color: var(--accent);
}
.back {
  padding: 5px 10px;
  border-radius: 16px;
}
.actions {
  display: flex;
  flex-wrap: wrap;
  padding: 9px 0;
  gap: 6px;
  border-top: 1px solid var(--line);
}
.actions button {
  flex: 1 0 auto;
  border-radius: 10px;
  min-height: 40px;
  background: var(--selected);
  color: var(--accent);
  font-size: 13px;
}
.actions :is(.accept, .turn, .answer) {
  background: var(--accent);
  color: white;
}
.actions :is(.decline, .cancel),
.notice {
  color: #953d30;
}
.actions :is(.decline, .cancel) {
  background: #f5f6f8;
}
</style>
