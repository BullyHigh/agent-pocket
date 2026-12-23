<script setup lang="ts">
import { computed } from 'vue'
import { Check } from 'lucide-vue-next'
import type { Question } from './api'

const props = defineProps<{
  questions: Question[]
  mode?: 'steer' | 'start' | 'draft'
  disabled: boolean
  sent: boolean
}>()
const actions = { steer: '插入本轮', start: '发送回答', draft: '填入输入框' }
export type Answer = { text: string; custom: boolean }
const answers = defineModel<Answer[]>({ default: () => [] })
const emit = defineEmits<{ answer: [text: string] }>()
const ready = computed(() => props.questions.every((_, i) => answers.value[i]?.text.trim()))

function choose(index: number, text: string, custom = false) {
  const next = answers.value.slice()
  next[index] = { text, custom }
  answers.value = next
}
function submit() {
  if (!ready.value || props.disabled || props.sent) return
  const lines = props.questions.map((_, i) => answers.value[i].text.trim())
  emit('answer', lines.length === 1 ? lines[0] : lines.map((v, i) => `${i + 1}. ${v}`).join('\n'))
}
</script>

<template>
  <div class="questions">
    <fieldset v-for="(q, i) in questions" :key="i" :disabled="sent || disabled">
      <legend>{{ q.title }}</legend>
      <button
        v-for="(option, j) in q.options"
        :key="j"
        type="button"
        :aria-pressed="!answers[i]?.custom && answers[i]?.text === option"
        @click="choose(i, option)"
      >
        {{ option }}
        <Check v-if="!answers[i]?.custom && answers[i]?.text === option" aria-hidden="true" />
      </button>
      <textarea
        v-if="mode && (!sent || answers[i]?.custom)"
        rows="1"
        :aria-label="q.title"
        :placeholder="q.options.length ? '也可以自己填写' : '输入回答'"
        :value="answers[i]?.custom ? answers[i].text : ''"
        @input="choose(i, ($event.target as HTMLTextAreaElement).value, true)"
      ></textarea>
    </fieldset>
    <div v-if="mode" class="submit">
      <span v-if="sent" role="status">已提交回答</span>
      <button v-else class="primary" :disabled="disabled || !ready" @click="submit">
        {{ actions[mode] }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.questions {
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 10px;
  overflow-wrap: anywhere;
}
fieldset {
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}
fieldset + fieldset {
  margin-top: 14px;
}
legend {
  max-width: 100%;
  padding: 0;
  font-weight: 550;
  white-space: pre-wrap;
}
fieldset button,
textarea {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  width: 100%;
  min-height: 36px;
  margin-top: 6px;
  padding: 7px 10px;
  text-align: left;
  white-space: pre-wrap;
  background: #f5f7fa;
  border: 1px solid transparent;
  border-radius: 8px;
}
fieldset button:disabled {
  opacity: 1;
}
button[aria-pressed='true'] {
  background: var(--selected);
  border-color: #9dbdec;
  color: var(--accent);
}
svg {
  flex: none;
}
textarea {
  display: block;
  field-sizing: content;
  max-height: 8em;
  resize: none;
  border-color: var(--line);
  background: white;
}
textarea:focus {
  outline: 1px solid var(--accent);
}
.submit {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  margin-top: 8px;
  color: var(--muted);
  font-size: 13px;
}
</style>
