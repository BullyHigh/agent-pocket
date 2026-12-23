<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount, shallowRef, watch } from 'vue'
import { ChevronLeft, ChevronRight } from 'lucide-vue-next'
import type {
  PDFDocumentLoadingTask,
  PDFDocumentProxy,
  RenderTask,
} from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'

const props = defineProps<{ data: ArrayBuffer }>()
const pdf = shallowRef<PDFDocumentProxy>()
const canvas = ref<HTMLCanvasElement>()
const page = ref(1)
const ready = ref(false)
const error = ref('')
let loading: PDFDocumentLoadingTask | undefined
let closed = false

onMounted(async () => {
  try {
    const lib = await import('pdfjs-dist')
    if (closed) return
    lib.GlobalWorkerOptions.workerSrc = workerUrl
    loading = lib.getDocument({ data: props.data, useWasm: false })
    loading.onPassword = () => {
      error.value = '加密 PDF 暂不支持在线预览。'
    }
    pdf.value = await loading.promise
  } catch {
    if (!closed) error.value = '无法打开此 PDF 文件。'
  }
})
onBeforeUnmount(() => {
  closed = true
  void loading?.destroy()
})

// Render one page at a time so a long document fits in a phone's memory.
watch([pdf, page], async ([doc, number], _, cleanup) => {
  const target = canvas.value
  if (!doc || !target) return
  let stale = false
  let task: RenderTask | undefined
  cleanup(() => {
    stale = true
    task?.cancel()
  })
  ready.value = false
  error.value = ''
  try {
    const sheet = await doc.getPage(number)
    if (stale) return
    const { width, height } = sheet.getViewport({ scale: 1 })
    const scale = Math.min(1800 / width, 2800 / height)
    const viewport = sheet.getViewport({ scale })
    target.width = viewport.width
    target.height = viewport.height
    target.parentElement!.scrollTop = 0
    task = sheet.render({ canvas: target, viewport })
    await task.promise
    if (!stale) ready.value = true
    sheet.cleanup()
  } catch {
    if (!stale) error.value = '此页无法显示。'
  }
})
</script>
<template>
  <div class="pages">
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-else-if="!ready" role="status">正在打开第 {{ page }} 页…</p>
    <canvas
      v-show="ready"
      ref="canvas"
      :aria-label="'第 ' + page + ' 页'"
    ></canvas>
  </div>
  <div v-if="pdf" class="pager">
    <button aria-label="上一页" :disabled="page <= 1" @click="page--">
      <ChevronLeft />
    </button>
    <select
      aria-label="跳到页码"
      :value="page"
      @change="page = Number(($event.target as HTMLSelectElement).value)"
    >
      <option v-for="i in pdf.numPages" :key="i" :value="i">
        {{ i }} / {{ pdf.numPages }}
      </option>
    </select>
    <button
      aria-label="下一页"
      :disabled="page >= pdf.numPages"
      @click="page++"
    >
      <ChevronRight />
    </button>
  </div>
</template>
<style scoped>
.pages {
  background: #e8ebef;
  flex: 1;
  overflow: auto;
  overscroll-behavior: contain;
  text-align: center;
}
canvas {
  display: block;
  width: min(100%, 820px);
  height: auto;
  margin: auto;
  background: white;
}
.pager,
button {
  display: flex;
  align-items: center;
  justify-content: center;
}
.pager {
  gap: 16px;
}
button {
  color: var(--accent);
  width: 56px;
  height: 46px;
}
select {
  padding: 8px;
}
</style>
