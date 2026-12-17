// 聊天正文只当纯文本：这里把它切成 {text} / {href,text} 片段，模板用插值渲染，
// 绝不 v-html。只认 http/https 链接，其余（javascript:、data: 等）一律保持纯文本。

// 只取 ASCII 的 URL 字符：全角标点与汉字不会被吞进链接
const URL_RE = /https?:\/\/[A-Za-z0-9\-._~:/?#[\]@!$&()*+,;=%]+/gi
// 句尾标点不算链接的一部分
const TRAIL = /[.,;:!?)\]}，。；：！？、）】》]+$/

export function splitBody(body) {
  const text = String(body)
  const parts = []
  let last = 0
  for (const m of text.matchAll(URL_RE)) {
    let url = m[0]
    const trail = url.match(TRAIL)
    if (trail) url = url.slice(0, -trail[0].length)
    let ok
    try {
      const u = new URL(url)
      ok = (u.protocol === 'http:' || u.protocol === 'https:') && !!u.hostname
    } catch {
      ok = false
    }
    if (!ok || m.index < last) continue
    if (m.index > last) parts.push({ text: text.slice(last, m.index) })
    parts.push({ href: url, text: url })
    last = m.index + url.length
  }
  if (last < text.length) parts.push({ text: text.slice(last) })
  return parts
}

const pad = (n) => String(n).padStart(2, '0')
export const hhmm = (s) => {
  const d = new Date(s * 1000)
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`
}
export function dayKey(s) {
  const d = new Date(s * 1000)
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}
export function dayLabel(s) {
  const now = Date.now() / 1000
  if (dayKey(s) === dayKey(now)) return '今天'
  if (dayKey(s) === dayKey(now - 86400)) return '昨天'
  const d = new Date(s * 1000)
  return `${d.getMonth() + 1}月${d.getDate()}日`
}
// 今天显示 14:05，更早显示 12-15 14:05
export function msgTime(s) {
  const d = new Date(s * 1000)
  return dayKey(s) === dayKey(Date.now() / 1000)
    ? hhmm(s)
    : `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${hhmm(s)}`
}
export const fullTime = (s) => new Date(s * 1000).toLocaleString('zh-CN', { hour12: false })
export function ago(s) {
  if (!s) return ''
  const sec = Math.max(0, Math.floor(Date.now() / 1000) - s)
  if (sec < 60) return '刚刚'
  if (sec < 3600) return `${Math.floor(sec / 60)} 分钟前`
  if (sec < 86400) return `${Math.floor(sec / 3600)} 小时前`
  return `${Math.floor(sec / 86400)} 天前`
}
