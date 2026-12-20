import { reactive } from 'vue'

// 匿名身份：成员密钥（43 位 base64url，只存本浏览器）与昵称。模块级单例。
// 密钥永不展示、不进 URL；服务端只存它的摘要，#标记由服务端按房间推出，
// 发消息的回包里拿到后记下来（用来认出自己的消息）。
const KEY = 'chat.key'
const NICK = 'chat.nick'
const TAGS = 'chat.tags'

function newKey() {
  const bytes = new Uint8Array(32)
  crypto.getRandomValues(bytes)
  let s = ''
  for (const b of bytes) s += String.fromCharCode(b)
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

function load() {
  let key = ''
  try {
    key = localStorage.getItem(KEY) || ''
    if (!/^[A-Za-z0-9_-]{43}$/.test(key)) {
      key = newKey()
      localStorage.setItem(KEY, key)
    }
    let tags = {}
    try {
      tags = JSON.parse(localStorage.getItem(TAGS) || '{}') || {}
    } catch {
      tags = {}
    }
    return { key, nick: localStorage.getItem(NICK) || '', tags }
  } catch {
    // 隐私模式等拿不到 localStorage：本次会话内有效即可
    return { key: key || newKey(), nick: '', tags: {} }
  }
}

export const identity = reactive({
  ...load(),
  dialogOpen: false,
  _resolve: null,
  // 弹昵称框；填完回昵称，取消回 null。首次发言没有昵称时由发送流程调用。
  askNick() {
    this.dialogOpen = true
    return new Promise((resolve) => {
      this._resolve = resolve
    })
  },
  finishNick(n) {
    this.dialogOpen = false
    const done = this._resolve
    this._resolve = null
    if (n) this.setNick(n)
    if (done) done(n || null)
  },
  setNick(n) {
    this.nick = n
    try {
      localStorage.setItem(NICK, n)
    } catch {
      /* 忽略 */
    }
  },
  setTag(slug, tag) {
    if (this.tags[slug] === tag) return
    this.tags[slug] = tag
    try {
      localStorage.setItem(TAGS, JSON.stringify(this.tags))
    } catch {
      /* 忽略 */
    }
  },
})

// 跨标签页同步昵称与房间标记：在另一个标签页发言后，本页立刻认出自己的消息。
if (typeof window !== 'undefined') {
  window.addEventListener('storage', (e) => {
    if (e.key === TAGS) {
      try {
        const next = JSON.parse(e.newValue || '{}') || {}
        if (next && typeof next === 'object') {
          for (const k of Object.keys(identity.tags)) {
            if (!(k in next)) delete identity.tags[k]
          }
          Object.assign(identity.tags, next)
        }
      } catch {
        /* 忽略 */
      }
    } else if (e.key === NICK) {
      identity.nick = e.newValue || ''
    }
  })
}
