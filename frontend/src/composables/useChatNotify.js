import { reactive, ref, computed, onBeforeUnmount } from 'vue'
import { BASE_TITLE } from '../utils/title'

// 聊天室网页消息提醒：提示音（Web Audio 合成）、桌面通知（Notification API）、
// 离开窗口时的标题未读数与动态红点 favicon，以及跨标签页去重。
const PREFS_KEY = 'chat.notify'
const DEDUPE_KEY = 'chat.notify.last'
const CHIME_COOLDOWN_MS = 2500
const DEDUPE_WINDOW_MS = 5000
const ICON_URL = `${import.meta.env.BASE_URL}favicon.png`

function loadPrefs() {
  try {
    const raw = JSON.parse(localStorage.getItem(PREFS_KEY) || 'null')
    if (raw && typeof raw === 'object') {
      return {
        sound: typeof raw.sound === 'boolean' ? raw.sound : true,
        desktop: typeof raw.desktop === 'boolean' ? raw.desktop : false,
      }
    }
  } catch {
    /* 忽略存储读取异常 */
  }
  return { sound: true, desktop: false }
}

function formatMessagePreview(m) {
  const raw = (m.body || '').trim().replace(/\s+/g, ' ')
  if (raw) {
    const chars = [...raw]
    return chars.length > 80 ? chars.slice(0, 80).join('') + '…' : raw
  }
  if (m.attachments?.length) {
    return m.attachments.every((a) => a.kind === 'image') ? '[图片]' : '[文件]'
  }
  return '新消息'
}

export function useChatNotify() {
  const supported = typeof window !== 'undefined' && 'Notification' in window
  const readPermission = () => (supported ? window.Notification.permission : 'unsupported')

  const prefs = reactive(loadPrefs())
  const permission = ref(readPermission())
  const desktopActive = computed(() => supported && prefs.desktop && permission.value === 'granted')
  const anyEnabled = computed(() => prefs.sound || desktopActive.value)

  const windowFocused = ref(
    typeof document !== 'undefined' ? (document.hasFocus?.() ?? !document.hidden) : true,
  )
  const awayUnread = ref(0)

  let baseTitle = typeof document !== 'undefined' && document.title ? document.title : BASE_TITLE
  let lastAppliedTitle = ''
  let activeNotification = null
  let audioCtx = null
  let lastChimeAt = 0

  let iconSnapshots = []
  let badgeDataUrl = ''
  let badgeLoading = false
  let wantBadge = false
  let unmounted = false

  function savePrefs() {
    try {
      localStorage.setItem(
        PREFS_KEY,
        JSON.stringify({ sound: prefs.sound, desktop: prefs.desktop }),
      )
    } catch {
      /* 忽略存储写入异常 */
    }
  }

  function syncPermission() {
    permission.value = readPermission()
  }

  function isAway() {
    return typeof document !== 'undefined' && (document.hidden || !windowFocused.value)
  }

  function applyTitle() {
    if (typeof document === 'undefined' || unmounted) return
    const next = awayUnread.value > 0 ? `(${awayUnread.value}) ${baseTitle}` : baseTitle
    document.title = next
    lastAppliedTitle = next
  }

  function setBaseTitle(t) {
    if (unmounted) return
    baseTitle = t ? `${t} · ${BASE_TITLE}` : BASE_TITLE
    applyTitle()
  }

  // ---- 动态未读红点 favicon ----
  function snapshotIcons() {
    if (typeof document === 'undefined' || iconSnapshots.length) return
    const links = [...document.querySelectorAll('link[rel="icon"]')]
    if (!links.length) {
      const link = document.createElement('link')
      link.rel = 'icon'
      link.href = ICON_URL
      document.head.appendChild(link)
      links.push(link)
    }
    iconSnapshots = links.map((el) => ({
      el,
      href: el.getAttribute('href') || ICON_URL,
      type: el.getAttribute('type'),
    }))
  }

  function setIconHref(href, type) {
    for (const snap of iconSnapshots) {
      snap.el.setAttribute('href', href)
      if (type) snap.el.setAttribute('type', type)
      else snap.el.removeAttribute('type')
    }
  }

  function restoreIcons() {
    for (const snap of iconSnapshots) {
      snap.el.setAttribute('href', snap.href)
      if (snap.type) snap.el.setAttribute('type', snap.type)
      else snap.el.removeAttribute('type')
    }
  }

  function drawBadgeCanvas(img) {
    const canvas = document.createElement('canvas')
    canvas.width = 32
    canvas.height = 32
    const ctx = canvas.getContext('2d')
    if (!ctx) return ''
    if (img) ctx.drawImage(img, 0, 0, 32, 32)
    // 右上角绘制白色细环与红色圆点
    ctx.beginPath()
    ctx.arc(24, 8, 7.5, 0, Math.PI * 2)
    ctx.fillStyle = '#ffffff'
    ctx.fill()
    ctx.beginPath()
    ctx.arc(24, 8, 5.5, 0, Math.PI * 2)
    ctx.fillStyle = '#ef4444'
    ctx.fill()
    return canvas.toDataURL('image/png')
  }

  function ensureBadgeIcon() {
    if (badgeDataUrl || badgeLoading || typeof document === 'undefined') return
    badgeLoading = true
    try {
      const pngSnap = iconSnapshots.find((s) => /\.png(\?|$)/i.test(s.href))
      const src = pngSnap?.href || iconSnapshots[0]?.href || ICON_URL
      const img = new Image()
      img.crossOrigin = 'anonymous'
      img.onload = () => {
        badgeLoading = false
        try {
          badgeDataUrl = drawBadgeCanvas(img)
        } catch {
          try {
            badgeDataUrl = drawBadgeCanvas(null)
          } catch {
            badgeDataUrl = ''
          }
        }
        if (badgeDataUrl && wantBadge && !unmounted) {
          setIconHref(badgeDataUrl, 'image/png')
        }
      }
      img.onerror = () => {
        badgeLoading = false
        try {
          badgeDataUrl = drawBadgeCanvas(null)
        } catch {
          badgeDataUrl = ''
        }
        if (badgeDataUrl && wantBadge && !unmounted) {
          setIconHref(badgeDataUrl, 'image/png')
        }
      }
      img.src = src
    } catch {
      badgeLoading = false
    }
  }

  function applyFavicon(showBadge) {
    wantBadge = showBadge
    try {
      snapshotIcons()
      if (!showBadge) {
        restoreIcons()
        return
      }
      if (badgeDataUrl) {
        setIconHref(badgeDataUrl, 'image/png')
      } else {
        ensureBadgeIcon()
      }
    } catch {
      /* 忽略图标更新异常 */
    }
  }

  // ---- Web Audio 双音提示音 ----
  function ensureAudioCtx() {
    if (audioCtx) return audioCtx
    const Ctx = typeof window !== 'undefined' && (window.AudioContext || window.webkitAudioContext)
    if (!Ctx) return null
    try {
      audioCtx = new Ctx()
    } catch {
      return null
    }
    return audioCtx
  }

  function unlockAudio() {
    const ctx = ensureAudioCtx()
    if (ctx && ctx.state === 'suspended') {
      ctx.resume().catch(() => {})
    }
  }

  function playChime(force = false) {
    const nowMs = Date.now()
    if (!force && nowMs - lastChimeAt < CHIME_COOLDOWN_MS) return false
    const ctx = ensureAudioCtx()
    if (!ctx) return false
    lastChimeAt = nowMs
    const run = () => {
      try {
        const t = ctx.currentTime
        const notes = [
          { freq: 660, start: 0, dur: 0.13, type: 'sine' },
          { freq: 880, start: 0.1, dur: 0.16, type: 'triangle' },
        ]
        for (const n of notes) {
          const osc = ctx.createOscillator()
          const gain = ctx.createGain()
          osc.type = n.type
          osc.frequency.setValueAtTime(n.freq, t + n.start)
          gain.gain.setValueAtTime(0.0001, t + n.start)
          gain.gain.exponentialRampToValueAtTime(0.12, t + n.start + 0.015)
          gain.gain.exponentialRampToValueAtTime(0.0001, t + n.start + n.dur)
          osc.connect(gain)
          gain.connect(ctx.destination)
          osc.start(t + n.start)
          osc.stop(t + n.start + n.dur + 0.02)
        }
      } catch {
        /* 忽略音频播放异常 */
      }
    }
    if (ctx.state === 'suspended') {
      ctx
        .resume()
        .then(run)
        .catch(() => {})
    } else {
      run()
    }
    return true
  }

  // ---- 桌面通知与跨标签页去重 ----
  function closeActiveNotification() {
    if (!activeNotification) return
    try {
      activeNotification.close()
    } catch {
      /* 忽略关闭异常 */
    }
    activeNotification = null
  }

  function claimCrossTab(slug, maxId) {
    if (!maxId) return true
    const nowMs = Date.now()
    try {
      const prev = JSON.parse(localStorage.getItem(DEDUPE_KEY) || 'null')
      if (
        prev &&
        prev.slug === slug &&
        Number(prev.id) >= maxId &&
        nowMs - Number(prev.ts) < DEDUPE_WINDOW_MS
      ) {
        return false
      }
      localStorage.setItem(DEDUPE_KEY, JSON.stringify({ slug, id: maxId, ts: nowMs }))
    } catch {
      /* 忽略存储异常 */
    }
    return true
  }

  function showDesktopNotification({ slug, room, incoming, gap }) {
    if (!supported || permission.value !== 'granted') return
    const isPassword = room?.kind === 'password'
    let title
    let body
    if (isPassword) {
      // 密码房通知脱敏：绝不暴露发言者昵称或消息正文
      title = room?.name || '密码房'
      body = gap || incoming.length > 1 ? '收到多条新消息' : '收到新消息'
    } else {
      title = room?.name || '聊天室'
      if (gap) {
        body = '收到多条新消息'
      } else if (incoming.length > 1) {
        body = `收到 ${incoming.length} 条新消息`
      } else {
        const m = incoming[0]
        const sender = m.kind === 'admin' ? '站长' : m.nick || '匿名'
        body = `${sender}: ${formatMessagePreview(m)}`
      }
    }

    closeActiveNotification()
    try {
      const n = new window.Notification(title, {
        body,
        icon: ICON_URL,
        tag: `dawnop-chat-${slug}`,
        renotify: true,
      })
      activeNotification = n
      n.onclick = () => {
        window.focus()
        n.close()
      }
      n.onclose = () => {
        if (activeNotification === n) activeNotification = null
      }
    } catch {
      /* 忽略通知构造异常 */
    }
  }

  // ---- 公开控制方法 ----
  function setSound(val) {
    prefs.sound = Boolean(val)
    savePrefs()
    if (prefs.sound) {
      unlockAudio()
      playChime(true)
    }
  }

  async function setDesktop(val) {
    if (!val) {
      prefs.desktop = false
      savePrefs()
      return { ok: true }
    }
    syncPermission()
    if (!supported) {
      prefs.desktop = false
      savePrefs()
      return { ok: false, reason: 'unsupported' }
    }
    if (permission.value === 'denied') {
      prefs.desktop = false
      savePrefs()
      return { ok: false, reason: 'denied' }
    }
    if (permission.value === 'default') {
      let res
      try {
        res = await window.Notification.requestPermission()
      } catch {
        res = readPermission()
      }
      permission.value = res || readPermission()
      prefs.desktop = permission.value === 'granted'
      savePrefs()
      return prefs.desktop ? { ok: true } : { ok: false, reason: permission.value }
    }
    prefs.desktop = true
    savePrefs()
    return { ok: true }
  }

  function notifyMessages({ slug, room, incoming, gap }) {
    if (!incoming?.length) return
    const away = isAway()
    if (away) {
      awayUnread.value += incoming.length
      applyTitle()
      applyFavicon(true)
    }
    const maxId = incoming.reduce((acc, m) => Math.max(acc, Number(m.id) || 0), 0)
    const wantSound = prefs.sound
    const wantDesktop = desktopActive.value && away
    if ((wantSound || wantDesktop) && claimCrossTab(slug, maxId)) {
      if (wantSound) playChime(false)
      if (wantDesktop) showDesktopNotification({ slug, room, incoming, gap })
    }
  }

  function sendTest(room) {
    if (!prefs.sound && !desktopActive.value) {
      return { ok: false, reason: 'none-enabled' }
    }
    if (prefs.sound) {
      unlockAudio()
      playChime(true)
    }
    if (desktopActive.value) {
      try {
        const n = new window.Notification(room?.name || '聊天室', {
          body: '这是一条测试提醒',
          icon: ICON_URL,
          tag: 'dawnop-chat-test',
        })
        n.onclick = () => {
          window.focus()
          n.close()
        }
      } catch {
        /* 忽略测试通知构造异常 */
      }
    }
    return { ok: true }
  }

  function resetRoom() {
    awayUnread.value = 0
    applyTitle()
    applyFavicon(false)
    closeActiveNotification()
  }

  // ---- 生命周期与窗口焦点监听 ----
  function clearAwayIfActive() {
    if (typeof document !== 'undefined' && !document.hidden && windowFocused.value) {
      if (awayUnread.value > 0 || wantBadge || activeNotification) {
        awayUnread.value = 0
        applyTitle()
        applyFavicon(false)
        closeActiveNotification()
      }
    }
  }

  function onFocus() {
    windowFocused.value = true
    syncPermission()
    clearAwayIfActive()
  }

  function onBlur() {
    windowFocused.value = false
  }

  function onVisibilityChange() {
    syncPermission()
    if (typeof document !== 'undefined' && !document.hidden && document.hasFocus?.()) {
      windowFocused.value = true
    }
    clearAwayIfActive()
  }

  function onStorage(e) {
    if (e.key === PREFS_KEY) {
      const next = loadPrefs()
      prefs.sound = next.sound
      prefs.desktop = next.desktop
    }
  }

  if (typeof window !== 'undefined') {
    snapshotIcons()
    window.addEventListener('focus', onFocus)
    window.addEventListener('blur', onBlur)
    window.addEventListener('storage', onStorage)
    window.addEventListener('pointerdown', unlockAudio, { passive: true, capture: true })
    window.addEventListener('keydown', unlockAudio, { passive: true, capture: true })
    document.addEventListener('visibilitychange', onVisibilityChange)
  }

  onBeforeUnmount(() => {
    // 路由离开时 router.afterEach 可能已经写入目标页标题：仅当当前标题仍带本房未读前缀时才剥离，
    // 避免覆盖新路由的 document.title。
    if (
      typeof document !== 'undefined' &&
      awayUnread.value > 0 &&
      lastAppliedTitle &&
      document.title === lastAppliedTitle
    ) {
      document.title = baseTitle
    }
    unmounted = true
    awayUnread.value = 0
    applyFavicon(false)
    closeActiveNotification()
    if (typeof window !== 'undefined') {
      window.removeEventListener('focus', onFocus)
      window.removeEventListener('blur', onBlur)
      window.removeEventListener('storage', onStorage)
      window.removeEventListener('pointerdown', unlockAudio, { capture: true })
      window.removeEventListener('keydown', unlockAudio, { capture: true })
      document.removeEventListener('visibilitychange', onVisibilityChange)
    }
    if (audioCtx) {
      audioCtx.close?.().catch(() => {})
      audioCtx = null
    }
  })

  return {
    prefs,
    supported,
    permission,
    desktopActive,
    anyEnabled,
    awayUnread,
    setSound,
    setDesktop,
    setBaseTitle,
    notifyMessages,
    sendTest,
    resetRoom,
  }
}
