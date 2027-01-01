<script setup lang="ts">
import { ref, computed, shallowRef } from 'vue'
import { Check, Download, FileText, LoaderCircle, MessageSquarePlus, X } from 'lucide-vue-next'
import AttachmentPreview from './AttachmentPreview.vue'
import { renderReply } from './markdown'
import type { Message } from './api'

export interface ImageDraft {
  add: (src: string, name: string) => void
  pending: ReadonlySet<string>
  selected: ReadonlySet<string>
  disabled: boolean
}

const props = defineProps<{
  thread: string
  message: Message
  reply?: boolean
  imageDraft?: ImageDraft
}>()
const dialog = ref<HTMLDialogElement>()
const failed = ref<Record<string, boolean>>({})
const files = computed(() =>
  (props.message.attachments || []).map((a, i) => {
    const query = new URLSearchParams({
      item: props.message.id,
      index: String(i),
    })
    if (props.message.attachmentVersion)
      query.set('version', props.message.attachmentVersion)
    const src =
      a.previewUrl ||
      '/api/threads/' + encodeURIComponent(props.thread) + '/media?' + query
    return {
      ...a,
      index: i,
      src,
      download: a.previewUrl || src + '&download=true',
    }
  }),
)
const body = computed(() =>
  props.reply
    ? renderReply(props.message.text, files.value, props.message.attachmentLinks)
    : undefined,
)
const cards = computed(() => {
  const linked = body.value?.linked
  return files.value.filter(file => !linked?.has(file.index)).map(file => ({
    ...file,
    added: props.imageDraft?.selected.has(file.src),
    adding: props.imageDraft?.pending.has(file.src),
  }))
})
function openAttachment(event: MouseEvent) {
  const link = (event.target as Element).closest<HTMLAnchorElement>(
    'a[data-attachment]',
  )
  if (!link) return
  event.preventDefault()
  show(Number(link.dataset.attachment))
}
// Keep the tapped file and its download address together across a page refresh.
const current = shallowRef<(typeof files.value)[number]>()
function show(i: number) {
  const file = files.value[i]
  if (!file) return
  current.value = file
  dialog.value?.showModal()
}
</script>
<template>
  <div v-if="body" class="reply-body">
    <div class="markdown" @click="openAttachment" v-html="body.html"></div>
    <slot />
  </div>
  <div v-if="cards.length" class="attachments">
    <div
      v-for="file in cards"
      :key="file.src"
      class="file"
      :class="{ picture: file.image }"
    >
      <button
        class="thumbnail"
        v-if="file.image"
        :aria-label="'预览 ' + file.name"
        @click="show(file.index)"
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
      <div class="caption">
        <button
          class="filename"
          :aria-label="(file.image ? '查看 ' : '预览 ') + file.name"
          @click="show(file.index)"
        >
          <FileText v-if="!file.image" /><span>{{ file.name }}</span>
        </button>
        <a
          v-if="!file.image"
          :href="file.download"
          :download="file.name"
          :aria-label="'下载 ' + file.name"
        >
          <Download />
        </a>
        <button
          v-else-if="imageDraft"
          class="add-image"
          :aria-label="(file.added ? '已添加到对话 ' : '添加到对话 ') + file.name"
          :aria-busy="file.adding"
          :disabled="imageDraft.disabled || file.adding || file.added"
          @click="imageDraft.add(file.src, file.name)"
        >
          <Check v-if="file.added" />
          <LoaderCircle v-else-if="file.adding" class="loading" />
          <MessageSquarePlus v-else />
        </button>
      </div>
    </div>
  </div>
  <dialog
    v-if="files.length || current"
    ref="dialog"
    :aria-label="current?.image ? '图片预览' : '文件预览'"
    :class="{ document: current && !current.image }"
    @close="current = undefined"
    @click.self="dialog?.close()"
  >
    <template v-if="current">
      <nav>
        <button aria-label="关闭预览" @click="dialog?.close()"><X /></button>
        <span>{{ current.name }}</span>
        <a
          :href="current.download"
          :download="current.name"
          :aria-label="current.image ? '下载原图' : '下载原文件'"
          ><Download
        /></a>
      </nav>
      <AttachmentPreview
        :key="current.src"
        :name="current.name"
        :src="current.src"
        :image="current.image"
        @close="dialog?.close()"
        @loaded="failed[current.src] = false"
      />
    </template>
  </dialog>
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
  width: clamp(136px, 40vw, 182px);
  --action-size: 34px;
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
.thumbnail {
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
.caption,
.filename,
.add-image,
a,
nav {
  display: flex;
  align-items: center;
  gap: 6px;
}
.caption {
  gap: 0;
}
.filename {
  flex: 1;
  padding: 6px 9px;
  text-align: left;
}
.caption a,
.add-image {
  flex: none;
  border-left: 1px solid var(--line);
  justify-content: center;
  width: var(--action-size, 40px);
  padding: 0;
}
.caption > * {
  min-height: var(--action-size, 40px);
  color: var(--accent);
  text-decoration: none;
}
.picture .filename {
  padding: 3px 7px;
}
.add-image:disabled {
  opacity: 0.7;
}
@media (prefers-reduced-motion: no-preference) {
  .loading {
    animation: rotate 1s linear infinite;
  }
  @keyframes rotate {
    to { transform: rotate(360deg); }
  }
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
  /* Reserve the toolbar height on both sides to keep the photo centered. */
  padding: calc(48px + env(safe-area-inset-top)) 0
    calc(48px + env(safe-area-inset-bottom));
  border: 0;
  background: #131720;
  color: #fff;
}
dialog[open] {
  display: flex;
  align-items: center;
  justify-content: center;
}
dialog.document {
  flex-direction: column;
  justify-content: flex-start;
  align-items: stretch;
  background: #fff;
  color: #1c2027;
  font-size: 16px;
  line-height: 1.6;
  white-space: normal;
  text-align: left;
  padding-block: env(safe-area-inset-top) env(safe-area-inset-bottom);
}
.document nav {
  position: static;
  flex: none;
  border-bottom: 1px solid var(--line);
}
.document nav :is(button, a) {
  color: var(--accent);
}
nav {
  position: absolute;
  top: env(safe-area-inset-top);
  width: 100%;
  font-size: 14px;
}
nav button,
nav a {
  display: flex;
  padding: 13px;
  color: white;
}
</style>
