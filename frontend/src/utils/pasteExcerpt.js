// 列表摘要：按格式取。code/text 原样保留（等宽、空白与换行不动）；
// Markdown 用 markdown-it 渲染后取纯文本，所以 snake_case 的下划线、2*3*4 的星号不会被误删。
import { renderMarkdown } from './safeMarkdown.js'

const ENTITIES = { '&lt;': '<', '&gt;': '>', '&quot;': '"', '&#39;': "'", '&amp;': '&' }

// 渲染结果里的 `<` 都已转义为 &lt;，所以 `<...>` 只可能是真标签。
export function htmlToText(html) {
  return html
    .replace(/<\/(p|h[1-6]|li|pre|blockquote|tr)>|<br\s*\/?>/g, '\n')
    .replace(/<[^>]+>/g, '')
    .replace(/&(?:lt|gt|quot|#39|amp);/g, (m) => ENTITIES[m])
    .replace(/\n{2,}/g, '\n')
    .trim()
}

export const isPlain = (item) => item.format === 'code' || item.format === 'text'

// 返回至多 `lines` 行的摘要文本。
export const LOCKED_EXCERPT = '设了访问密码，输入密码后才能查看正文'

export function pasteExcerpt(item, lines = 3) {
  // 公开列表拿不到带密码帖的摘要（服务端置空）；管理端拿得到，照常显示。
  if (item.has_password && !item.summary) return LOCKED_EXCERPT
  const text = isPlain(item)
    ? item.summary.replace(/^\s*\n/, '').replace(/\s+$/, '')
    : htmlToText(renderMarkdown(item.summary))
  return text.split('\n').slice(0, lines).join('\n')
}

// 无标题时的行标题：第一行非空文字。
export function pasteRowTitle(item) {
  if (item.title) return item.title
  if (item.has_password && !item.summary) return '加密的剪贴板'
  const first = pasteExcerpt(item, 6)
    .split('\n')
    .find((line) => line.trim())
  return first ? first.trim() : item.id
}
