// 匿名 Markdown 的可执行内容、文件类型与字节边界必须被拒绝。
import assert from 'node:assert/strict'
import {
  renderMarkdown,
  markdownBytes,
  validateMarkdown,
  importMarkdown,
} from '../src/utils/safeMarkdown.js'
const rendered = renderMarkdown(
  '<script>alert(1)</script>\n\n![追踪](https://tracker.invalid/a.png)\n\n```viz\nalert(2)\n```\n\n[危险](javascript:alert(3))\n\n[链接](https://example.com)',
)
assert(!rendered.includes('<script>'))
assert(!rendered.includes('<img'))
assert(!rendered.includes('href="javascript:'))
assert(rendered.includes('language-viz'))
assert(rendered.includes('noopener noreferrer nofollow'))
assert(rendered.includes('&lt;script&gt;'))
assert.equal(markdownBytes('你好😀'), 10)
assert.doesNotThrow(() => validateMarkdown('你好', 6))
assert.throws(() => validateMarkdown('你好a', 6))
assert.throws(() => validateMarkdown('a\x00b', 100))
assert.throws(() => validateMarkdown(' \n', 100))
const file = (name, bytes) => ({
  name,
  size: bytes.length,
  arrayBuffer: async () => Uint8Array.from(bytes).buffer,
})
assert.equal(await importMarkdown(file('你好.MD', Buffer.from('# 你好')), 100), '# 你好')
await assert.rejects(importMarkdown(file('note.txt', Buffer.from('正文')), 100), /只支持/)
await assert.rejects(importMarkdown(file('note.markdown', Buffer.from('正文')), 100), /只支持/)
await assert.rejects(importMarkdown(file('note.md', [255]), 100), /UTF-8/)
await assert.rejects(importMarkdown(file('note.md', Buffer.from('你好')), 5), /超过/)
// 列表摘要：code/text 原样，Markdown 不吞 snake_case 下划线与 2*3*4 的星号。
const { pasteExcerpt, pasteRowTitle } = await import('../src/utils/pasteExcerpt.js')
const codeItem = {
  format: 'code',
  title: '',
  id: 'x',
  summary: 'for _ in range(3):\n  print("<b>x</b>")  # a_b\n',
}
assert.equal(pasteExcerpt(codeItem), 'for _ in range(3):\n  print("<b>x</b>")  # a_b')
assert.equal(pasteRowTitle(codeItem), 'for _ in range(3):')
assert.equal(pasteExcerpt({ format: 'text', summary: 'a  b\n\n  c' }), 'a  b\n\n  c')
const md = pasteExcerpt(
  {
    format: 'markdown',
    summary:
      'snake_case_name and 2 * 3 * 4 and `code_x`\n\n# Head\n\n- item_one\n> quote_line\n[link_text](https://e.com)',
  },
  10,
)
assert(md.includes('snake_case_name and 2 * 3 * 4 and code_x'), md)
assert(md.includes('item_one') && md.includes('quote_line') && md.includes('link_text'), md)
assert(!md.includes('https://e.com') && !md.includes('#'), md)
assert.equal(
  pasteExcerpt({ format: 'markdown', summary: '**bold** & <b>x</b>' }),
  'bold & <b>x</b>',
)
console.log(
  'PASS: Markdown HTML/viz/image/link isolation, .md import, strict UTF-8 and byte boundaries',
)
