import { ref, shallowRef, computed } from 'vue'
import {
  getRoom,
  getMessages,
  postMessage,
  signAttachments,
  errorText,
  errorStatus,
  retryAfterMs,
} from '../api/chatApi'
import { identity } from './useChatIdentity'

// 每进一个房间一个实例：历史分页、长轮询增量、断线退避、乐观发送。
// 协议见设计文档 4.4：游标 = seq，消息按 id 合并去重，重连就是同一个请求。

const PAGE = 50
const KEEP = 500 // 内存里最多留这么多条（用户在底部时才丢最旧的）
const BACKOFF = [1, 2, 4, 8, 16, 30]

export function tokenKey(slug) {
  return `chat.token.${slug}`
}
export function readToken(slug) {
  try {
    const v = JSON.parse(localStorage.getItem(tokenKey(slug)) || 'null')
    // 不在本地判过期：客户端时钟可能不准，一律交给服务端判（过期回 401）。
    if (v?.token) return v.token
  } catch {
    /* 忽略 */
  }
  return memTokens.get(slug) || ''
}
// localStorage 不可用时令牌只放内存，关页即失
const memTokens = new Map()
export function saveToken(slug, token, expiresAt) {
  memTokens.set(slug, token)
  try {
    localStorage.setItem(
      tokenKey(slug),
      JSON.stringify({ token, expires_at: expiresAt, room: slug }),
    )
    return true
  } catch {
    return false
  }
}
export function dropToken(slug) {
  memTokens.delete(slug)
  try {
    localStorage.removeItem(tokenKey(slug))
  } catch {
    /* 忽略 */
  }
}

const isCancel = (e) => e?.code === 'ERR_CANCELED' || e?.name === 'CanceledError'
const jitter = (s) => s * 1000 * (0.7 + Math.random() * 0.6)

export function useChatRoom(slug, hooks = {}) {
  const byId = new Map()
  const list = shallowRef([]) // 服务端消息，按 id 升序
  const pending = ref([]) // 本地未确认：{client_id, body, nick, created_at, state:'sending'|'failed', error}
  const room = ref(null)
  const status = ref('connecting') // connecting | live | retrying | gated | error
  const gated = ref(false)
  const hadToken = ref(false)
  const loaded = ref(false)
  const moreBefore = ref(false)
  const loadingOlder = ref(false)
  const gapBeforeId = ref(0) // >0：该 id 之前有一段没加载的消息
  const retryAt = ref(0)
  const errorLine = ref('')
  const pinned = { value: true } // 视图告诉我用户是否在底部；决定能否丢最旧的

  let cursor = 0
  let running = false
  let abort = null
  let wakeFn = null
  let hiddenSince = 0
  let roomTimer = 0
  let generation = 0

  const messages = computed(() => list.value)

  function rebuild() {
    list.value = [...byId.values()].sort((a, b) => a.id - b.id)
  }
  function merge(items) {
    const top = list.value.length ? list.value[list.value.length - 1].id : 0
    let appended = 0
    const incoming = []
    let own = false
    for (const m of items) {
      // 被删除的消息以 {id, seq, gone} 到达，直接移除，不展示也不计入未读。
      if (m.gone) {
        byId.delete(m.id)
        continue
      }
      if (!byId.has(m.id) && m.id > top) {
        appended++
        const isOwn = m.kind === 'msg' && !!m.tag && m.tag === identity.tags[slug]
        if (isOwn) own = true
        else if (!m.deleted) incoming.push(m)
      }
      byId.set(m.id, m)
    }
    if (byId.size > KEEP && pinned.value) {
      const drop = [...byId.keys()].sort((a, b) => a - b).slice(0, byId.size - KEEP)
      drop.forEach((k) => byId.delete(k))
      moreBefore.value = true
    }
    rebuild()
    return { appended, incoming, own }
  }
  function clear() {
    byId.clear()
    list.value = []
    gapBeforeId.value = 0
  }
  function mergeRoom(r) {
    if (r) room.value = { ...(room.value || {}), ...r }
  }

  function sleep(ms) {
    return new Promise((resolve) => {
      const t = setTimeout(done, ms)
      function done() {
        clearTimeout(t)
        wakeFn = null
        resolve()
      }
      wakeFn = done
    })
  }
  function wake() {
    if (wakeFn) wakeFn()
  }

  function toGate() {
    // 令牌已被服务端拒绝：删掉，门禁据 hadToken 提示「可能已更换或被请出」
    hadToken.value = hadToken.value || !!readToken(slug)
    dropToken(slug)
    gated.value = true
    status.value = 'gated'
    running = false
    abort?.abort()
  }

  async function initial() {
    const token = readToken(slug)
    const r = await getMessages(slug, { limit: PAGE }, { token, signal: abort?.signal })
    clear()
    merge(r.items)
    cursor = r.cursor
    moreBefore.value = r.more_before
    mergeRoom(r.room)
    loaded.value = true
    status.value = 'live'
    errorLine.value = ''
    retryAt.value = 0
  }

  async function refreshRoom() {
    try {
      mergeRoom(await getRoom(slug, { token: readToken(slug) }))
    } catch (e) {
      if (errorStatus(e) === 401) toGate()
    }
  }

  async function loop() {
    let attempt = 0
    const mine = generation
    while (running && mine === generation) {
      abort = new AbortController()
      try {
        if (!loaded.value) {
          await refreshRoom()
          if (!running) return
          await initial()
        }
        const hiddenLong = document.hidden && Date.now() - hiddenSince > 60000
        const wait = hiddenLong ? 0 : 25
        const r = await getMessages(
          slug,
          { after: cursor, wait },
          { token: readToken(slug), signal: abort.signal },
        )
        if (!running || mine !== generation) return
        mergeRoom(r.room)
        if (r.reset) {
          loaded.value = false
          continue
        }
        const firstShown = r.items.find((m) => !m.gone)
        if (r.gap && firstShown) {
          gapBeforeId.value = firstShown.id
        }
        const { appended, incoming, own } = merge(r.items)
        const idle = !r.items.length && r.cursor === cursor
        cursor = r.cursor
        status.value = 'live'
        errorLine.value = ''
        retryAt.value = 0
        attempt = 0
        if (appended && hooks.onAppend) {
          hooks.onAppend({ appended, incoming, own, gap: Boolean(r.gap) })
        }
        if (r.more) continue
        let delay = 0
        if (!r.waited && wait > 0) delay = r.retry_ms || (idle ? 3000 : 0)
        else if (r.items.length) delay = 1000
        else if (wait === 0) delay = 30000
        if (delay) await sleep(delay)
      } catch (e) {
        if (!running || mine !== generation || isCancel(e)) return
        if (errorStatus(e) === 401) return toGate()
        const ra = retryAfterMs(e)
        const ms = ra || jitter(BACKOFF[Math.min(attempt, BACKOFF.length - 1)])
        attempt++
        status.value = 'retrying'
        errorLine.value =
          errorStatus(e) === 429
            ? '请求过于频繁，稍后自动恢复'
            : errorStatus(e) >= 500
              ? '服务器出错了'
              : '连接中断'
        retryAt.value = Date.now() + ms
        await sleep(ms)
      }
    }
  }

  function start() {
    if (running) return
    running = true
    hadToken.value = !!readToken(slug)
    generation++
    status.value = 'connecting'
    gated.value = false
    loop()
    roomTimer = setInterval(() => {
      if (document.hidden || status.value !== 'live') return
      refreshRoom()
      resignExpiring()
    }, 60000)
    document.addEventListener('visibilitychange', onVisible)
    window.addEventListener('online', wake)
    window.addEventListener('storage', onStorage)
  }
  function stop() {
    running = false
    generation++
    abort?.abort()
    wake()
    clearInterval(roomTimer)
    clearTimeout(resignTimer)
    document.removeEventListener('visibilitychange', onVisible)
    window.removeEventListener('online', wake)
    window.removeEventListener('storage', onStorage)
  }
  // 另一个标签页拿到了本房令牌：门禁中的本页直接重启
  function onStorage(e) {
    if (e.key === tokenKey(slug) && e.newValue && gated.value) restart()
  }
  function onVisible() {
    if (document.hidden) hiddenSince = Date.now()
    else {
      wake()
      resignExpiring()
    }
  }
  // 门禁通过（P2 的 join 之后）或手动「立即重试」
  function restart() {
    stop()
    loaded.value = false
    start()
  }
  function retryNow() {
    retryAt.value = 0
    wake()
  }

  async function loadOlder(beforeId) {
    if (loadingOlder.value) return 0
    const id = beforeId || (list.value.length ? list.value[0].id : 0)
    if (!id) return 0
    loadingOlder.value = true
    try {
      const r = await getMessages(slug, { before: id, limit: PAGE }, { token: readToken(slug) })
      // 补缺口时取缺口前已有的最新一条消息 id，而不是全列表最旧一条
      let prevTop = 0
      if (beforeId) {
        for (const m of list.value) {
          if (m.id < beforeId) prevTop = m.id
          else break
        }
      }
      merge(r.items)
      if (gapBeforeId.value && beforeId) {
        const lowest = r.items.length
          ? r.items.reduce((min, m) => Math.min(min, m.id), Infinity)
          : 0
        // 补到了缺口之前已有的最新一条，或没有更早的了：缺口合上
        gapBeforeId.value = r.more_before && lowest > prevTop ? lowest : 0
      } else {
        moreBefore.value = r.more_before
      }
      return r.items.length
    } catch (e) {
      if (errorStatus(e) === 401) {
        toGate()
        return 0
      }
      errorLine.value = errorText(e)
      return 0
    } finally {
      loadingOlder.value = false
    }
  }

  // 乐观发送。返回 {ok} 或 {ok:false, error, status, retryAfter, restore}。
  // restore = 被服务端拒绝（慢速、封禁、锁房、不合规）：正文应回到输入框，不留失败气泡。
  // attachments：[{id, ...本地预览用字段}]，只把 id 发给服务端，其余仅用于乐观气泡
  async function send(body, nick, clientId, attachments = []) {
    const cid = clientId || crypto.randomUUID()
    let item = pending.value.find((p) => p.client_id === cid)
    if (!item) {
      item = {
        client_id: cid,
        body,
        nick,
        attachments,
        created_at: Math.floor(Date.now() / 1000),
        state: 'sending',
        error: '',
      }
      pending.value = [...pending.value, item]
    } else {
      item.state = 'sending'
      pending.value = [...pending.value]
    }
    try {
      const r = await postMessage(
        slug,
        {
          nick,
          body,
          client_id: cid,
          ...(attachments.length ? { attachments: attachments.map((a) => a.id) } : {}),
        },
        { key: identity.key, token: readToken(slug) },
      )
      pending.value = pending.value.filter((p) => p.client_id !== cid)
      identity.setTag(slug, r.message.tag)
      merge([r.message])
      if (r.cursor > cursor) cursor = r.cursor
      return { ok: true }
    } catch (e) {
      const st = errorStatus(e)
      const text = errorText(e)
      if (st >= 400 && st < 500) {
        pending.value = pending.value.filter((p) => p.client_id !== cid)
        if (st === 401) toGate()
        if (st === 423 && room.value) room.value = { ...room.value, state: 'locked' }
        return {
          ok: false,
          restore: true,
          status: st,
          error: text,
          retryAfter: Math.ceil(retryAfterMs(e) / 1000),
        }
      }
      // 网络错误与 5xx：留下失败气泡，重试沿用同一个 client_id，服务端去重
      item.state = 'failed'
      item.error = text
      pending.value = [...pending.value]
      return { ok: false, status: st, error: text }
    }
  }
  function discard(cid) {
    pending.value = pending.value.filter((p) => p.client_id !== cid)
  }

  // ---- 附件签名换新（设计稿 5.4 / 5.5）----
  // 消息里的 URL 一两个小时过期。到期前、<img> 出错或标签页久隐后回来时，
  // 把相关 id 批量交给换签端点，结果按 id 写回消息。同一 id 60 秒内只换一次，防出错循环。
  const resignedAt = new Map()
  const resignQueue = new Set()
  let resignTimer = 0
  function applySigned(rows) {
    const byAtt = new Map(rows.filter((r) => r && r.id != null).map((r) => [r.id, r]))
    if (!byAtt.size) return
    let changed = false
    for (const [id, m] of byId) {
      if (!m.attachments?.some((a) => byAtt.has(a.id))) continue
      byId.set(id, { ...m, attachments: m.attachments.map((a) => byAtt.get(a.id) || a) })
      changed = true
    }
    if (changed) rebuild()
  }
  async function resign(ids) {
    const t = Date.now()
    const want = [...new Set(ids)].filter((id) => t - (resignedAt.get(id) || 0) > 60000)
    for (let i = 0; i < want.length; i += 100) {
      const part = want.slice(i, i + 100)
      part.forEach((id) => resignedAt.set(id, t))
      try {
        applySigned(await signAttachments(slug, part, { token: readToken(slug) }))
      } catch (e) {
        if (errorStatus(e) === 401) toGate()
      }
    }
  }
  function resignSoon(id) {
    resignQueue.add(id)
    clearTimeout(resignTimer)
    resignTimer = setTimeout(() => {
      const ids = [...resignQueue]
      resignQueue.clear()
      resign(ids)
    }, 300)
  }
  // 快过期（2 分钟内）的附件一并换新
  function resignExpiring() {
    const edge = Date.now() / 1000 + 120
    const ids = []
    for (const m of list.value)
      for (const a of m.attachments || [])
        if (!a.removed && a.urls_expire_at && a.urls_expire_at < edge) ids.push(a.id)
    if (ids.length) resign(ids)
  }

  return {
    messages,
    pending,
    room,
    status,
    gated,
    hadToken,
    loaded,
    moreBefore,
    loadingOlder,
    gapBeforeId,
    retryAt,
    errorLine,
    pinned,
    start,
    stop,
    restart,
    retryNow,
    loadOlder,
    send,
    discard,
    resignSoon,
  }
}
