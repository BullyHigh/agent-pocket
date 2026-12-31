<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ChevronDown, X } from 'lucide-vue-next'

defineProps<{ title: string; returnLabel?: string }>()
const emit = defineEmits<{ close: [] }>()
const dialog = ref<HTMLDialogElement>()
let start = 0
function drag(e: PointerEvent) {
  start = e.clientY
  ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
}
onMounted(() => dialog.value?.showModal())
</script>
<template>
  <dialog
    ref="dialog"
    :aria-label="title"
    @cancel.prevent="emit('close')"
    @click.self="emit('close')"
  >
    <div class="panel" :class="{ 'with-return': returnLabel }">
      <div
        class="grip"
        @pointerdown="drag"
        @pointerup="
          (e) => {
            if (e.clientY - start > 36) emit('close')
          }
        "
      ></div>
      <header>
        <slot name="leading" />
        <h2>{{ title }}</h2>
        <slot name="actions" />
        <button
          class="icon"
          :aria-label="'关闭' + title"
          autofocus
          @click="emit('close')"
        >
          <X />
        </button>
      </header>
      <slot />
      <button v-if="returnLabel" class="return-to-chat" @click="emit('close')">
        {{ returnLabel }} <ChevronDown />
      </button>
    </div>
  </dialog>
</template>
<style scoped>
dialog {
  background: white;
  color: inherit;
  margin: auto auto 0;
  width: min(100%, 760px);
  max-width: 100%;
  max-height: 94dvh;
  border: 0;
  border-radius: 14px 14px 0 0;
  padding: 0;
}
dialog::backdrop {
  background: #151a1f60;
}
.panel {
  display: flex;
  flex-direction: column;
  height: 100%;
  max-height: 94dvh;
  padding: 0 10px env(safe-area-inset-bottom);
}
.panel.with-return {
  padding-bottom: 0;
}
.return-to-chat {
  margin-inline: -10px;
}
.grip {
  padding: 8px 0 4px;
  touch-action: none;
  cursor: grab;
}
.grip::before {
  content: '';
  display: block;
  border-radius: 4px;
  height: 4px;
  width: 36px;
  margin: auto;
  background: #cbd0d8;
}
header {
  padding: 0;
  min-height: 38px;
  margin-bottom: 4px;
}
h2 {
  font-size: 16px;
  margin: 0 auto 0 2px;
}
</style>
