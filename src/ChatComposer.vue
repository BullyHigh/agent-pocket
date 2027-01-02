<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowUp, ChevronDown, Square } from 'lucide-vue-next'
import type { SendMode } from './api'
import type { QueueEditor } from './queueEditor'

const props = defineProps<{
  side?: boolean
  edit?: QueueEditor
  active: boolean
  hasInput: boolean
  canSend: boolean
  canStop: boolean
  canQueue: boolean
  model?: string
  effort?: string
  modelDisabled?: boolean
}>()
const emit = defineEmits<{
  model: []
  submit: [mode: SendMode]
  stop: []
}>()
const line = ref<HTMLElement>()
watch(() => !!props.edit, (editing) => {
  if (!editing) return
  const input = line.value?.querySelector('textarea')
  input?.focus()
  input?.setSelectionRange(input.value.length, input.value.length)
}, { flush: 'post' })
const modelName = computed(() =>
  (props.model || '沿用会话模型')
    .replace(/^gpt-/, 'GPT-')
    .replace(
      /-(astra|terra|sol|luna)$/,
      (_, name: string) => '-' + name[0].toUpperCase() + name.slice(1),
    ),
)
</script>

<template>
  <div class="composer" :class="{ editing: edit }">
    <!-- Keep taps on the border away from the adjacent buttons. -->
    <div
      class="composer-pad"
      aria-hidden="true"
      @mousedown.prevent
      @click="line?.querySelector<HTMLTextAreaElement>('textarea:not([readonly])')?.focus()"
    ></div>
    <div ref="line" class="input-line"><slot /></div>
    <span v-if="edit" class="edit-label">修改排队消息</span>
    <div v-else class="cli-tools">
      <slot name="tools" />
      <button
        :aria-label="side ? '侧栏模型与推理强度' : '模型与推理强度'"
        aria-haspopup="dialog"
        class="model-trigger"
        :disabled="modelDisabled"
        @click="emit('model')"
      >
        <span>{{ modelName }}</span>
        <b v-if="effort || side">· {{ effort || '默认强度' }}</b>
        <ChevronDown v-if="side" :size="14" aria-hidden="true" />
      </button>
    </div>
    <div v-if="edit" class="running-actions">
      <button :disabled="edit.saving" @click="edit.cancel()">取消</button>
      <button :disabled="!edit.canSave" @click="edit.save()">
        {{ edit.saving ? '保存中…' : '保存修改' }}
      </button>
    </div>
    <div v-else-if="active" class="running-actions">
      <template v-if="hasInput">
        <button
          :disabled="!canSend || !canQueue"
          @click="emit('submit', 'queue')"
          title="本轮结束后发送"
        >排队</button>
        <button
          v-if="!side"
          :disabled="!canSend || !canStop"
          @click="emit('submit', 'steer')"
          title="插入当前轮"
        >插入</button>
      </template>
      <button
        class="icon send"
        :disabled="!canStop"
        :aria-label="side ? '停止侧问' : '停止'"
        @click="emit('stop')"
      >
        <Square :size="15" fill="currentColor" />
      </button>
    </div>
    <button
      v-else
      class="icon send"
      :disabled="!canSend || !hasInput"
      :aria-label="side ? '发送侧问' : '发送'"
      @click="emit('submit', 'start')"
    >
      <ArrowUp :size="22" />
    </button>
    <small v-if="edit?.files.length" class="edit-note">保留附件 · {{ edit.files.join('、') }}</small>
    <small v-if="edit?.warning" class="edit-note" role="alert">{{ edit.warning }}</small>
  </div>
</template>

<style scoped>
.editing :deep(textarea) {
  max-height: min(30dvh, 240px);
}
.edit-label, .edit-note {
  color: var(--muted);
  font-size: 13px;
  text-align: left;
}
.edit-note {
  position: relative;
  grid-column: 1 / -1;
  max-height: 12dvh;
  overflow: auto;
  overflow-wrap: anywhere;
  padding: 3px 0;
}
.edit-note[role="alert"] {
  color: #a03f23;
}
</style>
