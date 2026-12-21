import { ref, computed, inject, onBeforeUnmount, getCurrentInstance } from 'vue'
import { useRoute, useRouter } from 'vue-router'

// 聊天室显示模式上下文键：由 ChatLayout 统一提供，子视图与弹窗按需注入。
export const CHAT_DISPLAY_KEY = Symbol('chat-display')

const POPUP_NAME = 'dawnop-chat-popup'
const POPUP_FEATURES = 'popup=yes,width=420,height=680,resizable=yes,scrollbars=yes'

function firstQuery(v) {
  return Array.isArray(v) ? v[0] : v
}

function addMqlListener(mql, fn) {
  if (!mql) return
  if (mql.addEventListener) mql.addEventListener('change', fn)
  else if (mql.addListener) mql.addListener(fn)
}

function removeMqlListener(mql, fn) {
  if (!mql) return
  if (mql.removeEventListener) mql.removeEventListener('change', fn)
  else if (mql.removeListener) mql.removeListener(fn)
}

// 创建聊天室显示模式状态：识别 PWA 独立窗口、?mini=1 紧凑小窗以及一键弹出小窗。
export function createChatDisplay({ openEnterRoom = () => {} } = {}) {
  const route = useRoute()
  const router = useRouter()

  const mqlStandalone =
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia('(display-mode: standalone)')
      : null
  const mqlOverlay =
    typeof window !== 'undefined' && typeof window.matchMedia === 'function'
      ? window.matchMedia('(display-mode: window-controls-overlay)')
      : null

  const readStandalone = () =>
    Boolean(mqlStandalone?.matches || mqlOverlay?.matches || window?.navigator?.standalone === true)

  const isStandalone = ref(readStandalone())
  const onDisplayModeChange = () => {
    isStandalone.value = readStandalone()
  }

  addMqlListener(mqlStandalone, onDisplayModeChange)
  addMqlListener(mqlOverlay, onDisplayModeChange)

  if (getCurrentInstance()) {
    onBeforeUnmount(() => {
      removeMqlListener(mqlStandalone, onDisplayModeChange)
      removeMqlListener(mqlOverlay, onDisplayModeChange)
    })
  }

  const miniQuery = computed(() => {
    const mini = firstQuery(route.query.mini)
    const compact = firstQuery(route.query.compact)
    return mini === '1' || mini === 'true' || compact === '1'
  })

  const isCompact = computed(() => isStandalone.value || miniQuery.value)

  const isPopup =
    typeof window !== 'undefined' && Boolean(window.opener) && window.name === POPUP_NAME

  function chatRoute(slug) {
    const query = miniQuery.value ? { mini: '1' } : {}
    if (slug) return { name: 'chat-room', params: { slug }, query }
    return { name: 'chat', query }
  }

  function openPopup(slug) {
    const target = slug
      ? { name: 'chat-room', params: { slug }, query: { mini: '1' } }
      : { name: 'chat', query: { mini: '1' } }
    const href = router.resolve(target).href
    const win = window.open(href, POPUP_NAME, POPUP_FEATURES)
    if (!win) return { ok: false, reason: 'blocked' }
    win.focus?.()
    return { ok: true }
  }

  function setCompact(enabled) {
    if (!enabled && isStandalone.value) return
    const nextQuery = { ...route.query }
    if (enabled) {
      nextQuery.mini = '1'
      delete nextQuery.compact
    } else {
      delete nextQuery.mini
      delete nextQuery.compact
    }
    router.replace({
      name: route.name,
      params: route.params,
      query: nextQuery,
      hash: route.hash,
    })
  }

  return {
    isStandalone,
    miniQuery,
    isCompact,
    isPopup,
    chatRoute,
    openPopup,
    setCompact,
    openEnterRoom,
  }
}

// 消费 ChatLayout 提供的显示状态；若独立调用则退化为本地实例。
export function useChatDisplay() {
  return inject(CHAT_DISPLAY_KEY, null) || createChatDisplay()
}
