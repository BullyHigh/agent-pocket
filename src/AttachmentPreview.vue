<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref, shallowRef } from 'vue'
import { renderMarkdown } from './markdown'
import PdfReader from './PdfReader.vue'

const props = defineProps<{ name: string; src: string; image: boolean }>()
const emit = defineEmits<{ loaded: [] }>()
const photo = ref('')
const ext = props.name.split('.').pop()?.toLowerCase()
const error = ref('')
const large = ref(false)
const shown = ref(100_000)
const text = ref<string>()
const pdf = shallowRef<ArrayBuffer>()
const request = new AbortController()
onBeforeUnmount(() => {
  request.abort()
  if (photo.value) URL.revokeObjectURL(photo.value)
})

async function failure(response: Response) {
  if (response.status === 401 || response.status === 403)
    return '当前无法访问这个附件，请核对登录状态和会话权限。'
  if ([404, 409, 413].includes(response.status)) {
    const body = await response.json().catch(() => null)
    if (typeof body?.detail === 'string') return body.detail
  }
  return '暂时无法读取文件，请关闭后重试。'
}

async function staticPage(source: string) {
  // Keep local tables of contents and typography, with no active content,
  // remote links or resource loads in the sandboxed document.
  const { default: purifier } = await import('dompurify')
  const clean = purifier.sanitize(source, {
    WHOLE_DOCUMENT: true,
    RETURN_DOM: true,
    USE_PROFILES: { html: true },
    ALLOWED_URI_REGEXP: /^#/,
    FORBID_TAGS: [
      'form',
      'input',
      'button',
      'select',
      'textarea',
      'video',
      'audio',
      'source',
    ],
    FORBID_ATTR: ['download', 'target', 'srcset'],
  })
  if (!clean) throw new Error('Invalid HTML')
  for (const image of clean.querySelectorAll('img')) {
    if (
      !/^data:image\/(?:png|jpe?g|gif|webp);base64,/i.test(
        image.getAttribute('src') || '',
      )
    )
      image.remove()
  }
  // Bare fragments in srcdoc would resolve against the chat page.
  for (const a of clean.querySelectorAll('a[href^="#"]')) {
    a.setAttribute('href', 'about:srcdoc' + a.getAttribute('href'))
  }
  return `<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'"><style>img {max-width:100%;height:auto}</style>${clean.outerHTML}`
}

onMounted(async () => {
  try {
    const response = await fetch(props.src, { signal: request.signal, redirect: 'error' })
    if (!response.ok) {
      error.value = await failure(response)
      return
    }
    if (props.image) {
      const blob = await response.blob()
      if (!request.signal.aborted) photo.value = URL.createObjectURL(blob)
      return
    }
    const bytes = await response.arrayBuffer()
    if (ext === 'pdf') {
      pdf.value = bytes
      return
    }
    const source = new TextDecoder('utf-8', { fatal: true }).decode(bytes)
    if (source.includes('\0')) throw new Error('binary')
    // An illustrated report can have very little markup and several MiB of photos.
    const html = ext === 'html' || ext === 'htm'
    const limit = 2 * 1024 * 1024
    large.value =
      bytes.byteLength > limit &&
      (!html ||
        new TextEncoder().encode(
          source.replace(
            /data:image\/(?:png|jpe?g|gif|webp);base64,[a-z\d+/=]+/gi,
            '',
          ),
        ).length > limit)
    if (large.value) text.value = source
    else if (html) text.value = await staticPage(source)
    else if (ext === 'md' || ext === 'markdown')
      text.value = renderMarkdown(source)
    else text.value = source
  } catch {
    if (!request.signal.aborted)
      error.value = props.image
        ? '图片读取失败，请检查网络后重试。'
        : '无法预览此文件。需要原件时，请点右上角下载。'
  }
})
</script>

<template>
  <p v-if="error" role="alert">{{ error }}</p>
  <img
    v-else-if="photo"
    :src="photo"
    :alt="name"
    @load="emit('loaded')"
    @error="error = '浏览器无法显示这张图片，请检查图片格式或重新附图。'"
  />
  <PdfReader v-else-if="pdf" :data="pdf" />
  <p v-else-if="text === undefined" role="status">正在读取文件…</p>
  <p v-else-if="!text">文件为空</p>
  <div v-else-if="large" class="reader" tabindex="0">
    <pre>{{ text.slice(0, shown) }}</pre>
    <button v-if="shown < text.length" @click="shown += 100_000">
      继续阅读
    </button>
  </div>
  <iframe
    v-else-if="ext === 'html' || ext === 'htm'"
    sandbox=""
    :title="name"
    :srcdoc="text"
  />
  <div v-else class="reader" tabindex="0">
    <div
      v-if="ext === 'md' || ext === 'markdown'"
      class="markdown"
      v-html="text"
    ></div>
    <pre v-else>{{ text }}</pre>
  </div>
</template>

<style scoped>
img {
  width: auto;
  height: auto;
  max-width: 100%;
  max-height: calc(100dvh - 96px);
  object-fit: contain;
}
p[role] {
  color: inherit;
}
iframe,
.reader {
  width: 100%;
  flex: 1;
  min-height: 0;
  border: 0;
}
.reader {
  overflow: auto;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
  padding: 18px max(16px, (100% - 44rem) / 2) 48px;
}
.reader .markdown {
  line-height: 1.75;
}
.reader :deep(:is(h1, h2, h3)) {
  line-height: 1.35;
  margin: 1.5em 0 0.6em;
}
.reader :deep(h1) {
  font-size: 1.5em;
}
.reader :deep(h2) {
  font-size: 1.25em;
}
.reader :deep(p) {
  margin: 0.85em 0;
}
.reader :deep(blockquote) {
  padding-left: 1em;
  border-left: 3px solid var(--line);
  color: var(--muted);
}
button {
  color: var(--accent);
  padding: 12px;
}
pre {
  font:
    14px/1.65 ui-monospace,
    monospace;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  margin: 0;
}
p {
  padding: 24px;
  text-align: center;
  color: var(--muted);
}
</style>
