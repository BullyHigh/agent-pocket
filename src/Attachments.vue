<script setup lang="ts">
import { ref, computed } from 'vue'
import { Download, FileText, X } from 'lucide-vue-next'
import type { Message } from './api'

const props = defineProps<{ thread: string; message: Message }>()
const dialog = ref<HTMLDialogElement>()
const selected = ref<number>()
const failed = ref<Record<string, boolean>>({})
const files = computed(() =>
  (props.message.attachments || []).map((a, i) => {
    const query = new URLSearchParams({
      item: props.message.id,
      index: String(i),
    })
    const src =
      a.previewUrl ||
      '/api/threads/' + encodeURIComponent(props.thread) + '/media?' + query
    return { ...a, src, download: a.previewUrl || src + '&download=true' }
  }),
)
const current = computed(() =>
  selected.value == null ? null : files.value[selected.value],
)
function show(i: number) {
  selected.value = i
  dialog.value?.showModal()
}
</script>
<template>
  <div class="attachments">
    <div
      v-for="(file, i) in files"
      :key="file.src"
      class="file"
      :class="{ picture: file.image }"
    >
      <button
        v-if="file.image"
        :aria-label="'预览 ' + file.name"
        @click="show(i)"
      >
        <span v-if="failed[file.src]" class="missing"
          >图片不可用，点此重试</span
        >
        <img
          v-else
          :src="file.src"
          :alt="file.name"
          loading="lazy"
          decoding="async"
          @error="failed[file.src] = true"
        />
      </button>
      <a
        :href="file.download"
        :download="file.name"
        :aria-label="'下载 ' + file.name"
      >
        <FileText v-if="!file.image" /><span>{{ file.name }}</span
        ><Download />
      </a>
    </div>
    <dialog
      ref="dialog"
      aria-label="图片预览"
      @close="selected = undefined"
      @click.self="dialog?.close()"
    >
      <template v-if="current">
        <nav>
          <button aria-label="关闭预览" @click="dialog?.close()"><X /></button>
          <span>{{ current.name }}</span>
          <a
            :href="current.download"
            :download="current.name"
            aria-label="下载原图"
            ><Download
          /></a>
        </nav>
        <img
          :src="current.src"
          :alt="current.name + ' · 图片不可用'"
          @load="failed[current.src] = false"
        />
      </template>
    </dialog>
  </div>
</template>
<style scoped>
.attachments {
  display: flex;
  align-items: flex-start;
  gap: 5px;
  flex-wrap: wrap;
  white-space: normal;
  margin: 3px 0;
  max-width: 100%;
  font-size: 12px;
}
.file {
  width: fit-content;
  max-width: 100%;
  border: 1px solid var(--line);
  border-radius: 8px;
  overflow: hidden;
  background: #f7f9fc;
}
.picture {
  width: min(40vw, 182px);
}
.attachments:has(.picture ~ .picture) {
  flex-wrap: nowrap;
  overflow-x: auto;
  overscroll-behavior-x: contain;
  scroll-snap-type: x proximity;
}
.attachments:has(.picture ~ .picture) .file {
  flex: none;
  scroll-snap-align: start;
}
.attachments:has(.picture ~ .picture) .picture {
  max-width: calc(48% - 3px);
}
.file button {
  padding: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: clamp(75px, 26vw, 124px);
  background: #edf1f7;
}
.file img {
  /* Keep the natural aspect ratio until the shorter side hits its floor. */
  flex: none;
  width: auto;
  min-width: 60%;
  min-height: 60%;
  max-width: 100%;
  max-height: 100%;
  object-fit: cover;
  object-position: center;
}
.missing {
  display: block;
  color: var(--muted);
  font-size: 12px;
  padding: 10px 2px;
}
a,
nav {
  display: flex;
  align-items: center;
  gap: 6px;
}
a {
  min-height: 31px;
  padding: 3px 7px;
  color: var(--accent);
  text-decoration: none;
}
span {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
dialog {
  width: 100%;
  height: 100dvh;
  max-width: none;
  max-height: none;
  padding: 0;
  border: 0;
  background: #131720;
  color: #fff;
}
dialog[open] {
  display: flex;
  align-items: center;
  justify-content: center;
}
dialog img {
  width: auto;
  height: auto;
  max-width: 100%;
  max-height: calc(100dvh - 96px);
  object-fit: contain;
}
nav {
  position: absolute;
  top: env(safe-area-inset-top);
  width: 100%;
  font-size: 14px;
}
nav button,
nav a {
  padding: 13px;
  color: white;
}
</style>
