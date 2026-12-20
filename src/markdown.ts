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

// Only allow explicit http(s) links; everything else stays plain text.
md.validateLink = (url: string): boolean => /^https?:\/\//i.test(url.trim())

md.renderer.rules.link_open = (tokens, idx, options, _env, self) => {
  const token = tokens[idx]
  token.attrSet('target', '_blank')
  token.attrSet('rel', 'noopener noreferrer')
  return self.renderToken(tokens, idx, options)
}

// Remote Markdown images stay text. Local attachments use a scoped endpoint.
md.renderer.rules.image = (tokens, idx) =>
  md.utils.escapeHtml(tokens[idx].content)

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
