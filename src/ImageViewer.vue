<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'

defineProps<{ src: string; alt: string }>()
const emit = defineEmits<{ load: []; error: []; close: [] }>()
const image = ref<HTMLImageElement>()
const view = ref({ x: 0, y: 0, scale: 1 })

function gesture(touches: TouchList) {
  const [a, b = a] = touches
  return {
    x: (a.clientX + b.clientX) / 2,
    y: (a.clientY + b.clientY) / 2,
    distance: Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY),
  }
}

let move: ((touches: TouchList) => void) | undefined
// Rebase when a finger lands or lifts so a pinch can continue as a drag.
function begin(event: TouchEvent) {
  move = undefined
  const { touches } = event
  if (!image.value || !touches.length || touches.length > 2) return
  const start = gesture(touches)
  const initial = view.value
  const frame = (event.currentTarget as HTMLElement).getBoundingClientRect()
  const { width, height } = image.value
  const cx = frame.left + frame.width / 2
  const cy = frame.top + frame.height / 2
  move = (points) => {
    const now = gesture(points)
    const factor = start.distance ? now.distance / start.distance : 1
    const scale = Math.max(1, Math.min(5, initial.scale * factor))
    const ratio = scale / initial.scale
    // Keep the same point under the fingers until an image edge reaches the frame.
    const x = now.x - cx - (start.x - cx - initial.x) * ratio
    const y = now.y - cy - (start.y - cy - initial.y) * ratio
    const dx = Math.max(0, (width * scale - frame.width) / 2)
    const dy = Math.max(0, (height * scale - frame.height) / 2)
    view.value = {
      x: Math.max(-dx, Math.min(dx, x)),
      y: Math.max(-dy, Math.min(dy, y)),
      scale,
    }
  }
}

function reset() {
  move = undefined
  view.value = { x: 0, y: 0, scale: 1 }
}
onMounted(() => window.addEventListener('resize', reset))
onBeforeUnmount(() => window.removeEventListener('resize', reset))
</script>

<template>
  <div
    class="viewer"
    @click.self="emit('close')"
    @touchstart="begin"
    @touchmove.prevent="move?.($event.touches)"
    @touchend="begin"
    @touchcancel="begin"
  >
    <img
      ref="image"
      :src="src"
      :alt="alt"
      :style="{ transform: `translate(${view.x}px, ${view.y}px) scale(${view.scale})` }"
      @load="emit('load')"
      @error="emit('error')"
    />
  </div>
</template>

<style scoped>
.viewer {
  display: flex;
  justify-content: center;
  align-items: center;
  width: 100%;
  height: 100%;
  overflow: clip;
  touch-action: none;
  user-select: none;
}
img {
  width: auto;
  height: auto;
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
}
</style>
