import MarkdownIt from 'markdown-it'
import hljs from 'highlight.js/lib/core'
import bash from 'highlight.js/lib/languages/bash'
import c from 'highlight.js/lib/languages/c'
import cpp from 'highlight.js/lib/languages/cpp'
import csharp from 'highlight.js/lib/languages/csharp'
import css from 'highlight.js/lib/languages/css'
import diff from 'highlight.js/lib/languages/diff'
import dockerfile from 'highlight.js/lib/languages/dockerfile'
import go from 'highlight.js/lib/languages/go'
import ini from 'highlight.js/lib/languages/ini'
import java from 'highlight.js/lib/languages/java'
import javascript from 'highlight.js/lib/languages/javascript'
import json from 'highlight.js/lib/languages/json'
import kotlin from 'highlight.js/lib/languages/kotlin'
import markdown from 'highlight.js/lib/languages/markdown'
import powershell from 'highlight.js/lib/languages/powershell'
import python from 'highlight.js/lib/languages/python'
import rust from 'highlight.js/lib/languages/rust'
import sql from 'highlight.js/lib/languages/sql'
import typescript from 'highlight.js/lib/languages/typescript'
import xml from 'highlight.js/lib/languages/xml'
import yaml from 'highlight.js/lib/languages/yaml'

const languages = {
  bash,
  c,
  cpp,
  csharp,
  css,
  diff,
  dockerfile,
  go,
  ini,
  java,
  javascript,
  json,
  kotlin,
  markdown,
  powershell,
  python,
  rust,
  sql,
  typescript,
  xml,
  yaml,
}

for (const [name, language] of Object.entries(languages)) {
  hljs.registerLanguage(name, language)
}

const md = new MarkdownIt({
  html: false,
  breaks: false,
  linkify: false,
  typographer: false,
})

// Match markdown-it-py's destination extension for old, unquoted filenames.
// The server maps normalized hrefs to file indexes. Never navigate a local URL.
const parseDestination = md.helpers.parseLinkDestination
Object.assign(md.helpers, {
  parseLinkDestination(text: string, start: number, end: number) {
    const result = parseDestination(text, start, end)
    if (
      result.ok && result.pos < end &&
      text[result.pos] === ' ' && text[start] !== '<'
    ) {
      const raw = text.slice(start, end).match(/^[^()\n<>"']*(?:\([^()\n]*\)[^()\n<>"']*)*\.[\w-]+(?=\))/)?.[0]
      if (raw && start + raw.length > result.pos)
        return { ok: true, str: md.utils.unescapeAll(raw), pos: start + raw.length }
    }
    return result
  },
})
const web = /^https?:\/\//i
const validate = md.validateLink
md.validateLink = url => validate(url) || /^file:\//i.test(url)

function fileLabel(label: string, name: string): string {
  const ext = name.match(/.+\.([a-z0-9]+)$/i)?.[1]
  if (!ext) return label
  const suffix = '.' + ext
  const title = label.trimEnd()
  if (title.toLowerCase().endsWith(suffix.toLowerCase())) return title
  // A descriptive title may already end in “ PDF” or “（PDF）”.
  const format = new RegExp(`(?:\\s+${ext}|\\s*[（(]${ext}[）)])$`, 'i')
  return title.replace(format, '') + suffix
}

md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
  const token = tokens[idx]
  const href = token.attrGet('href') || ''
  if (web.test(href)) {
    token.attrSet('target', '_blank')
    token.attrSet('rel', 'noopener noreferrer')
    return self.renderToken(tokens, idx, options)
  }
  const index = env.links?.get(href)
  const item = env.files?.[index]
  if (item && !item.image) {
    // Keep Markdown formatting and let the renderer escape the label as usual.
    let label
    for (
      let i = idx + 1;
      i < tokens.length && tokens[i].type !== 'link_close';
      i++
    ) {
      const part = tokens[i]
      if (
        (part.type === 'text' || part.type === 'code_inline') &&
        part.content.trim()
      ) {
        label = part
      }
    }
    if (label) label.content = fileLabel(label.content, item.name)
    env.linked.add(index)
    env.linkEnd = downloadLink(item)
    token.attrSet('href', item.download)
    token.attrSet('data-attachment', String(index))
    const fallback = label ? '' : md.utils.escapeHtml(item.name)
    return '<span class="inline-file">' + self.renderToken(tokens, idx, options) + fallback
  }
  env.linkEnd = '</span>' + (index === null ? denied : '')
  return '<span>'
}

const denied = '<span class="file-denied">（超出文件访问范围）</span>'

md.renderer.rules.link_close = (_tokens, _idx, _options, env) => {
  const closing = env.linkEnd || '</a>'
  delete env.linkEnd
  return closing
}

interface ReplyFile {
  name: string
  download: string
  image?: boolean
}

function downloadLink(file: ReplyFile) {
  const name = md.utils.escapeHtml(file.name)
  const url = md.utils.escapeHtml(file.download)
  return `</a><a class="file-download" href="${url}" download="${name}" aria-label="下载 ${name}">
    <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      stroke-linecap="round" stroke-linejoin="round">
      <path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/>
    </svg>
  </a></span>`
}

// Remote Markdown images stay text. Local attachments use a scoped endpoint.
md.renderer.rules.image = (tokens, idx, _options, env) =>
  md.utils.escapeHtml(tokens[idx].content) +
  (env.links?.get(tokens[idx].attrGet('src')) === null ? denied : '')

function renderCodeBlock(code: string, info: string): string {
  const language = info.trim().split(/\s+/)[0] ?? ''
  const highlighted = Boolean(language) && Boolean(hljs.getLanguage(language))
  let body: string
  if (highlighted) {
    try {
      body = hljs.highlight(code, { language, ignoreIllegals: true }).value
    } catch {
      body = md.utils.escapeHtml(code)
    }
  } else {
    body = md.utils.escapeHtml(code)
  }

  const langClass = highlighted
    ? ` language-${md.utils.escapeHtml(language)}`
    : ''

  return (
    '<div class="code-block">' +
    '<button type="button" data-copy>复制</button>' +
    `<pre><code class="hljs${langClass}">${body}</code></pre>` +
    '</div>\n'
  )
}

md.renderer.rules.fence = (tokens, idx) => {
  const token = tokens[idx]
  const info = md.utils.unescapeAll(token.info ?? '').trim()
  return renderCodeBlock(token.content, info)
}

md.renderer.rules.code_block = (tokens, idx) =>
  renderCodeBlock(tokens[idx].content, '')

export function renderMarkdown(text: string): string {
  return md.render(text)
}

// Only suppress cards for real links, never for examples inside code blocks.
export function renderReply(
  text: string,
  files: ReplyFile[],
  destinations: Record<string, number | null> = {},
) {
  const linked = new Set<number>()
  const links = new Map(Object.entries(destinations))
  const html = md.render(text, { files, linked, links })
  return { html, linked }
}

// Keep the search index and clipboard verbatim. Only the short list preview
// needs to omit formatting, especially table rules and link destinations.
export function previewText(text: string): string {
  return md
    .parse(text.slice(0, 512), {})
    .filter(
      (token) =>
        token.type === 'inline' ||
        token.type === 'fence' ||
        token.type === 'code_block',
    )
    .map(
      (token) =>
        token.children
          ?.map((part) =>
            part.type === 'softbreak' || part.type === 'hardbreak'
              ? ' '
              : part.content,
          )
          .join('') ?? token.content,
    )
    .join(' ')
}
