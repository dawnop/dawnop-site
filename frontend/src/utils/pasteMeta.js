// 剪贴板的格式/语言/期限常量、行高亮、行锚点解析，以及本机保存的「我的」删除凭据。
import hljs from '../hljs.js'

export const FORMATS = [
  { value: 'markdown', label: 'Markdown' },
  { value: 'code', label: '代码' },
  { value: 'text', label: '纯文本' },
]
export const FORMAT_LABEL = Object.fromEntries(FORMATS.map((f) => [f.value, f.label]))

// 与后端 repo_paste.LANGUAGES、frontend/src/hljs.js 注册的语言保持一致。
export const LANGUAGES = [
  ['bash', 'Bash', 'sh'],
  ['c', 'C', 'c'],
  ['cpp', 'C++', 'cpp'],
  ['csharp', 'C#', 'cs'],
  ['css', 'CSS', 'css'],
  ['go', 'Go', 'go'],
  ['java', 'Java', 'java'],
  ['javascript', 'JavaScript', 'js'],
  ['json', 'JSON', 'json'],
  ['llvm', 'LLVM / PTX', 'll'],
  ['markdown', 'Markdown', 'md'],
  ['python', 'Python', 'py'],
  ['rust', 'Rust', 'rs'],
  ['sql', 'SQL', 'sql'],
  ['typescript', 'TypeScript', 'ts'],
  ['xml', 'HTML / XML', 'xml'],
  ['yaml', 'YAML', 'yml'],
].map(([value, label, ext]) => ({ value, label, ext }))
const LANG = Object.fromEntries(LANGUAGES.map((l) => [l.value, l]))

// 过期选项（秒）；0 表示永久，仅管理员开放时可选。
export const EXPIRES = [
  { value: 3600, label: '1 小时' },
  { value: 86400, label: '1 天' },
  { value: 604800, label: '7 天' },
  { value: 2592000, label: '30 天' },
  { value: 0, label: '永久' },
]

export function formatTag(p) {
  if (p.format === 'code') return p.language ? LANG[p.language]?.label || p.language : '代码'
  return FORMAT_LABEL[p.format] || p.format
}

export function fileExtension(p) {
  if (p.format === 'code') return LANG[p.language]?.ext || 'txt'
  return p.format === 'markdown' ? 'md' : 'txt'
}
export function mimeType(p) {
  return p.format === 'markdown' ? 'text/markdown;charset=utf-8' : 'text/plain;charset=utf-8'
}

// 剩余时间：永久 / 已到期 / 「剩余 3 天 4 小时」
export function fmtRemaining(expiresAt, nowMs = Date.now()) {
  if (!expiresAt) return '永久'
  const s = Math.floor(expiresAt - nowMs / 1000)
  if (s <= 0) return '已到期'
  const d = Math.floor(s / 86400),
    h = Math.floor((s % 86400) / 3600),
    m = Math.floor((s % 3600) / 60)
  if (d) return h ? `剩余 ${d} 天 ${h} 小时` : `剩余 ${d} 天`
  if (h) return m ? `剩余 ${h} 小时 ${m} 分` : `剩余 ${h} 小时`
  return `剩余 ${Math.max(1, m)} 分钟`
}

const escapeHtml = (s) =>
  s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')

// 整段高亮后按行切开；跨行的 token（块注释等）在每行末尾补 </span>、下一行开头重开。
export function highlightLines(code, language) {
  const html =
    language && hljs.getLanguage(language)
      ? hljs.highlight(code, { language, ignoreIllegals: true }).value
      : escapeHtml(code)
  const rows = html.split('\n')
  if (rows.length > 1 && rows[rows.length - 1] === '') rows.pop()
  const open = []
  return rows.map((row) => {
    const line = open.join('') + row
    for (const m of row.matchAll(/<span[^>]*>|<\/span>/g)) {
      if (m[0] === '</span>') open.pop()
      else open.push(m[0])
    }
    return line + '</span>'.repeat(open.length)
  })
}

// `#L12` 或 `#L3-L8` -> [3, 8]；其它返回 null。
export function parseLineHash(hash) {
  const m = /^#L(\d{1,7})(?:-L?(\d{1,7}))?$/.exec(hash || '')
  if (!m) return null
  const a = Number(m[1]),
    b = m[2] ? Number(m[2]) : a
  return a < 1 || b < 1 ? null : [Math.min(a, b), Math.max(a, b)]
}
export const lineHash = (a, b) => (a === b ? `#L${a}` : `#L${a}-L${b}`)

// 解锁令牌只放 sessionStorage：同一标签页刷新仍可读，关掉标签页即失效；
// 不进 URL（会被历史、Referer、日志记下），也不进 localStorage（会跨会话留存）。
const UNLOCK_PREFIX = 'dawnop.paste.unlock.'
export function unlockFor(id, nowMs = Date.now()) {
  try {
    const v = JSON.parse(sessionStorage.getItem(UNLOCK_PREFIX + id) || 'null')
    if (v && typeof v.token === 'string' && v.exp * 1000 > nowMs) return v.token
    sessionStorage.removeItem(UNLOCK_PREFIX + id)
  } catch {
    /* 存储不可用或内容损坏：当作未解锁 */
  }
  return ''
}
export function saveUnlock(id, token, exp) {
  try {
    sessionStorage.setItem(UNLOCK_PREFIX + id, JSON.stringify({ token, exp }))
  } catch {
    /* 隐私模式等：本次页面内仍可读，刷新后需重新输入 */
  }
}
export function clearUnlock(id) {
  try {
    sessionStorage.removeItem(UNLOCK_PREFIX + id)
  } catch {
    /* 同上 */
  }
}

// 本机保存的创建凭据：{id, token, title, created_at}。删除令牌只在创建时返回一次。
const KEY = 'dawnop.paste.mine'
function readMine() {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) || '[]')
    return Array.isArray(v) ? v.filter((x) => x && typeof x.id === 'string') : []
  } catch {
    return []
  }
}
function writeMine(list) {
  try {
    localStorage.setItem(KEY, JSON.stringify(list.slice(0, 200)))
  } catch {
    /* 隐私模式等：无法保存时静默，页面上已展示过令牌 */
  }
}
export const getMine = () => readMine()
export const tokenFor = (id) => readMine().find((x) => x.id === id)?.token || ''
export function addMine(entry) {
  writeMine([entry, ...readMine().filter((x) => x.id !== entry.id)])
}
export function removeMine(id) {
  writeMine(readMine().filter((x) => x.id !== id))
}
