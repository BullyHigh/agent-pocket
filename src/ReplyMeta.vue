<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { Check, Copy } from 'lucide-vue-next'
import { copyWarning } from './clipboard'

const props = defineProps<{ copyText?: string; timestamp?: number }>()
const emit = defineEmits<{ warning: [text: string] }>()
const copied = ref(false)
let timer = 0
async function copy() {
  if (!props.copyText) return
  try {
    await navigator.clipboard.writeText(props.copyText)
    clearTimeout(timer)
    copied.value = true
    timer = window.setTimeout(() => (copied.value = false), 1400)
  } catch {
    emit('warning', copyWarning)
  }
}
onBeforeUnmount(() => clearTimeout(timer))
</script>

<template>
  <div class="reply-meta">
    <time v-if="timestamp" :title="new Date(timestamp).toLocaleString()">
      {{ new Date(timestamp).toTimeString().slice(0, 5) }}
    </time>
    <button
      v-if="copyText"
      class="reply-copy"
      :aria-label="copied ? '已复制回复' : '复制回复'"
      title="复制完整回复"
      @click="copy"
    >
      <Check v-if="copied" />
      <Copy v-else />
    </button>
  </div>
</template>
