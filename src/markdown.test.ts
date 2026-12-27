import { describe, expect, it } from 'vitest'
import { renderMarkdown, renderReply, previewText } from './markdown'

it('shows text, table cells and code without markup in history', () => {
  expect(
    previewText(
      '**结果**\n\n|场景|通过|\n|---|---|\n|排序|2|\n\n```sh\nls\n```',
    ).trim(),
  ).toBe('结果 场景 通过 排序 2 ls')
})

function expectCopyButtonNextToPre(html: string) {
  expect(html).toMatch(
    /<div class="code-block"><button type="button" data-copy>复制<\/button><pre>/,
  )
}

describe('renderMarkdown', () => {
  it('escapes raw HTML instead of rendering it', () => {
    const html = renderMarkdown('<script>alert(1)</script>')
    expect(html).not.toContain('<script')
    expect(html).toContain('&lt;script&gt;')
  })

  it('disables images but keeps their alt text', () => {
    const html = renderMarkdown('![alt text](https://example.com/a.png)')
    expect(html).not.toContain('<img')
    expect(html).toContain('alt text')
  })

  it('opens http(s) links in a new tab without referrer', () => {
    const html = renderMarkdown('[example](https://example.com)')
    expect(html).toContain('href="https://example.com"')
    expect(html).toContain('target="_blank"')
    expect(html).toContain('rel="noopener noreferrer"')
  })

  it('rejects non-http(s) link protocols', () => {
    for (const url of [
      'javascript:alert(1)',
      'data:text/html,hi',
      'mailto:a@b.c',
      '/relative',
    ]) {
      const html = renderMarkdown(`[x](${url})`)
      expect(html).not.toContain('<a ')
    }
  })

  it('renders a highlighted code block with an adjacent copy button', () => {
    const html = renderMarkdown('```js\nconst a = 1\n```')
    expectCopyButtonNextToPre(html)
    expect(html).toContain('hljs')
    expect(html).toContain('language-js')
    expect(html).toContain('hljs-keyword')
  })

  it('adds a copy button to code blocks without a language', () => {
    const html = renderMarkdown('```\nplain code\n```')
    expectCopyButtonNextToPre(html)
    expect(html).toContain('plain code')
    expect(html).toContain('<code class="hljs">')
  })

  it('escapes code block content for unknown languages', () => {
    const html = renderMarkdown('```notalang\n<script>alert(1)</script>\n```')
    expect(html).not.toContain('<script')
    expect(html).toContain('&lt;script&gt;')
    expectCopyButtonNextToPre(html)
  })

  it('adds a copy button to indented code blocks', () => {
    const html = renderMarkdown('    const x = 1')
    expectCopyButtonNextToPre(html)
    expect(html).toContain('const x = 1')
  })

  it('leaves inline code without a copy button', () => {
    const html = renderMarkdown('use `<b>` here')
    expect(html).toContain('<code>&lt;b&gt;</code>')
    expect(html).not.toContain('data-copy')
  })
})

it('shows the actual file extension once on inline preview links', () => {
  const { html } = renderReply(
    '[人物与战役 PDF](/tmp/first.pdf) [剧本（PDF）](/tmp/first.pdf) ' +
      '[**候选场景复查记录**](notes.html) [README.md](README.md)',
    [
      { name: '永恒之刃-人物与战役.pdf', download: '/1' },
      { name: '三处候选复查.html', download: '/2' },
      { name: 'README.md', download: '/3' },
    ],
    { '/tmp/first.pdf': 0, 'notes.html': 1, 'README.md': 2 },
  )
  expect(html).toContain('>人物与战役.pdf</a>')
  expect(html).toContain('>剧本.pdf</a>')
  expect(html).toContain('<strong>候选场景复查记录.html</strong>')
  expect(html).toContain('>README.md</a>')
})

it('keeps the original file index and ignores references inside code', () => {
  const files = [
    { name: '例子.txt', download: '/first' },
    { name: 'a"b.md', download: '/second?index=1&download=true' },
  ]
  const { html, linked } = renderReply(
    '`[例子](/tmp/first.pdf)` **[阅读](notes.html)** [原稿](notes.html)',
    files,
    { '/tmp/first.pdf': 0, 'notes.html': 1 },
  )
  expect([...linked]).toEqual([1])
  expect(html.match(/download="a&quot;b.md"/g)).toHaveLength(2)
  expect(html).toContain('href="/second?index=1&amp;download=true"')
})

it('only binds actual destinations authorized on this message', () => {
  const { html, linked } = renderReply(
    '[`交接.md`](docs/交接.md#L2) [样本](/tmp/a (1).wav) [禁用](outside.txt) ' +
      '[伪造](#attachment-1) [未映射](file:///tmp/other.md)\n\n' +
      '~~~\n[示例](inside.md)\n~~~',
    [
      { name: '交接.md', download: '/safe/1' },
      { name: 'a (1).wav', download: '/safe/2' },
      { name: 'inside.md', download: '/safe/3' },
    ],
    {
      [encodeURI('docs/交接.md#L2')]: 0,
      '/tmp/a%20(1).wav': 1,
      'outside.txt': null,
      'inside.md': 2,
    },
  )
  expect([...linked]).toEqual([0, 1])
  expect(html).toContain('<code>交接.md</code>')
  expect(html).toContain('超出文件访问范围')
  expect(html).not.toMatch(/href="(?:file:|#attachment|outside)/)
  expect(html.match(/data-attachment=/g)).toHaveLength(2)
})
