<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  ArrowLeft,
  ArrowDown,
  Lock,
  Paperclip,
  Close,
  Document,
  Warning,
  RefreshRight,
  MoreFilled,
} from '@element-plus/icons-vue'
import { useChatRoom, readToken } from '../../composables/useChatRoom'
import { useChatAttachments } from '../../composables/useChatAttachments'
import { useChatNotify } from '../../composables/useChatNotify'
import { useChatDisplay } from '../../composables/useChatDisplay'
import { identity } from '../../composables/useChatIdentity'
import { useIsMobile } from '../../composables/useIsMobile'
import { dayKey, dayLabel } from '../../utils/chatText'
import {
  filesFromClipboard,
  filesFromDrop,
  shouldAttachPastedText,
  textToAttachmentFile,
} from '../../utils/chatAttach'
import { fmtBytes } from '../../utils/format'
import ChatMessage from '../../components/chat/ChatMessage.vue'
import ChatNotifyPopover from '../../components/chat/ChatNotifyPopover.vue'
import PasswordGate from '../../components/chat/PasswordGate.vue'

const route = useRoute()
const router = useRouter()
const slug = String(route.params.slug)
const isMobile = useIsMobile()
const display = useChatDisplay()
const ownTag = computed(() => identity.tags[slug] || '')

const scroller = ref(null)
const inputRef = ref(null)
const textareaScrollable = ref(false)
const draft = ref(sessionStorage.getItem(`chat.draft.${slug}`) || '')
const unread = ref(0)
const atBottom = ref(true)
const sending = ref(false)
const composing = ref(false)
const banText = ref('')
const cooldownUntil = ref(0)
const now = ref(Date.now())
let ready = false

const notify = useChatNotify()
const chat = useChatRoom(slug, { onAppend })
const room = chat.room
const att = useChatAttachments({
  slug,
  room: () => room.value,
  token: () => readToken(slug),
  onGate: () => chat.restart(),
})
const fileInput = ref(null)
const dragging = ref(false)
let dragDepth = 0
const locked = computed(() => room.value?.state === 'locked')
const narrowComposer = computed(() => isMobile.value || display.isCompact.value)
const composerPlaceholder = computed(() => {
  if (locked.value) return narrowComposer.value ? '房间已锁定' : '房间已锁定，只能阅读'
  return narrowComposer.value ? '说点什么…' : '说点什么…  Enter 发送，Shift+Enter 换行'
})
const maxChars = computed(() => room.value?.max_chars || 1000)
const len = computed(() => [...draft.value].length)
const overLimit = computed(() => len.value > maxChars.value)
const showCount = computed(() => len.value > maxChars.value * 0.8)
const cooldown = computed(() => Math.max(0, Math.ceil((cooldownUntil.value - now.value) / 1000)))
const retryIn = computed(() =>
  chat.retryAt.value ? Math.max(0, Math.ceil((chat.retryAt.value - now.value) / 1000)) : 0,
)

// ---- 渲染行：日期分隔、缺口标记、消息（连续同一人合并）----
const rows = computed(() => {
  const own = identity.tags[slug]
  const out = []
  let prev = null
  let prevDay = ''
  const all = [
    ...chat.messages.value,
    ...chat.pending.value.map((p) => ({
      id: 'p-' + p.client_id,
      kind: 'msg',
      nick: p.nick,
      tag: own || '',
      body: p.body,
      attachments: (p.attachments || []).map((a) => ({
        id: 'l' + a.uid,
        kind: a.kind,
        name: a.name,
        size: a.size,
        width: a.w,
        height: a.h,
        local: a.preview,
      })),
      created_at: p.created_at,
      deleted: false,
      state: p.state,
      client_id: p.client_id,
      pendingItem: true,
    })),
  ]
  for (const m of all) {
    const day = dayKey(m.created_at)
    let gapped = false
    if (chat.gapBeforeId.value && m.id === chat.gapBeforeId.value) {
      out.push({ type: 'gap', key: 'gap' })
      gapped = true
    }
    if (day !== prevDay) {
      out.push({ type: 'day', key: 'day-' + day, label: dayLabel(m.created_at) })
      prevDay = day
      gapped = true
    }
    const mine = m.pendingItem || (m.kind === 'msg' && !!m.tag && m.tag === own)
    const head =
      gapped ||
      !prev ||
      m.deleted ||
      prev.deleted ||
      prev.kind !== m.kind ||
      prev.tag !== m.tag ||
      prev.nick !== m.nick ||
      m.created_at - prev.created_at > 300
    out.push({ type: 'msg', key: m.id, m, mine, head })
    prev = m
  }
  return out
})
const empty = computed(() => chat.loaded.value && !rows.value.length)

// ---- 滚动 ----
function distance() {
  const el = scroller.value
  return el ? el.scrollHeight - el.scrollTop - el.clientHeight : 0
}
function scrollBottom(smooth = false) {
  const el = scroller.value
  if (!el) return
  el.scrollTo({ top: el.scrollHeight, behavior: smooth ? 'smooth' : 'auto' })
  unread.value = 0
  atBottom.value = true
  chat.pinned.value = true
}
async function anchored(fn) {
  const el = scroller.value
  const before = el ? el.scrollHeight : 0
  const n = await fn()
  await nextTick()
  if (el && n) el.scrollTop += el.scrollHeight - before
}
function loadOlder() {
  return anchored(() => chat.loadOlder())
}
function loadGap() {
  return anchored(() => chat.loadOlder(chat.gapBeforeId.value))
}
function onScroll() {
  atBottom.value = distance() < 120
  chat.pinned.value = atBottom.value
  if (atBottom.value) unread.value = 0
  // 翻到顶部自动补历史（也有按钮，键盘可用）
  if (ready && scroller.value.scrollTop < 80 && chat.moreBefore.value && !chat.loadingOlder.value) {
    loadOlder()
  }
}
function onAppend({ incoming, own, gap }) {
  if (incoming.length) {
    notify.notifyMessages({ slug, room: room.value, incoming, gap })
  }
  if (own || atBottom.value) nextTick(() => scrollBottom())
  else if (incoming.length) unread.value += incoming.length
}
function onToggleSound(val) {
  notify.setSound(val)
}
async function onToggleDesktop(val) {
  const r = await notify.setDesktop(val)
  if (!r.ok && r.reason === 'denied') {
    ElMessage.warning('通知权限已被浏览器拦截，请在站点设置中允许')
  }
}
function onTestNotify() {
  const r = notify.sendTest(room.value)
  if (!r.ok) ElMessage.info('请先开启提示音或桌面通知')
}
function onOpenPopup() {
  const r = display.openPopup(slug)
  if (!r.ok) ElMessage.warning('小窗被浏览器拦截，请允许弹窗或直接访问 ?mini=1')
}
function onCompactCommand(cmd) {
  if (cmd === 'nick') identity.askNick()
  else if (cmd === 'enter-room') display.openEnterRoom?.()
  else if (cmd === 'rooms') router.push(display.chatRoute())
  else if (cmd === 'exit-compact') display.setCompact(false)
}
function onViewport() {
  if (atBottom.value) scrollBottom()
  scheduleTextareaResize()
}

// 宽度或断点变化时通知 Element Plus 重算输入框高度，并按是否超出最大行数切换纵向滚动条
let textareaResizeRaf = 0
let textareaScrollRaf = 0
let textareaResizeObs = null
let lastTextareaWidth = -1

function syncTextareaScrollable() {
  const el = inputRef.value?.textarea
  if (!el) return
  const prev = el.style.overflowY
  el.style.overflowY = 'hidden'
  const overflowing = el.scrollHeight > el.clientHeight + 2
  el.style.overflowY = prev
  textareaScrollable.value = overflowing
}

function scheduleTextareaScrollable() {
  if (textareaScrollRaf) cancelAnimationFrame(textareaScrollRaf)
  textareaScrollRaf = requestAnimationFrame(() => {
    textareaScrollRaf = 0
    syncTextareaScrollable()
  })
}

function scheduleTextareaResize() {
  if (textareaResizeRaf) cancelAnimationFrame(textareaResizeRaf)
  textareaResizeRaf = requestAnimationFrame(() => {
    textareaResizeRaf = 0
    const comp = inputRef.value
    if (!comp?.textarea) return
    comp.resizeTextarea?.()
    nextTick(() => {
      nextTick(syncTextareaScrollable)
    })
  })
}

watch(
  () => chat.loaded.value,
  async (v) => {
    if (!v) return
    await nextTick()
    scrollBottom()
    ready = true
  },
)
watch(draft, (v) => {
  sessionStorage.setItem(`chat.draft.${slug}`, v)
  scheduleTextareaScrollable()
})
watch([isMobile, () => display.isCompact.value, locked], () => {
  nextTick(scheduleTextareaResize)
})
watch(
  () => inputRef.value?.$el,
  (el) => {
    textareaResizeObs?.disconnect()
    textareaResizeObs = null
    lastTextareaWidth = -1
    if (!el || typeof ResizeObserver === 'undefined') return
    textareaResizeObs = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect?.width ?? el.getBoundingClientRect().width
      if (lastTextareaWidth >= 0 && Math.abs(width - lastTextareaWidth) < 0.5) return
      lastTextareaWidth = width
      scheduleTextareaResize()
    })
    textareaResizeObs.observe(el)
  },
  { flush: 'post' },
)
watch(
  () => room.value?.name,
  (n) => {
    if (n && route.params.slug === slug) notify.setBaseTitle(`${n} · 聊天室`)
  },
  { immediate: true },
)
watch(
  () => route.params.slug,
  (nextSlug) => {
    // 离开当前房间路由时组件即将卸载，不再回写标题，避免覆盖目标页标题
    if (!nextSlug || nextSlug !== slug) return
    notify.resetRoom()
    notify.setBaseTitle(room.value?.name ? `${room.value.name} · 聊天室` : '聊天室')
  },
)

// ---- 发送 ----
// 记录仍在待发/失败气泡里的原始附件对象，供重试回退恢复与丢弃/卸载时释放 blob URL
const pendingAtts = new Map()
let viewUnmounted = false

function finishSend(cid, text, taken, r) {
  if (viewUnmounted) {
    pendingAtts.delete(cid)
    att.release(taken)
    return
  }
  if (r.ok) {
    pendingAtts.delete(cid)
    att.release(taken)
    const s = room.value?.slowmode_s || 0
    if (s > 0) cooldownUntil.value = Date.now() + s * 1000
    return
  }
  if (r.restore) {
    pendingAtts.delete(cid)
    if (!draft.value && text) draft.value = text
    if (taken.length) att.restore(taken)
  }
  toastFor(r)
}

async function submit() {
  const text = draft.value.trim()
  const hasAtt = att.items.length > 0
  if (
    (!text && !hasAtt) ||
    overLimit.value ||
    sending.value ||
    cooldown.value > 0 ||
    locked.value ||
    att.uploading.value ||
    att.hasError.value
  )
    return
  let nick = identity.nick
  if (!nick) {
    nick = await identity.askNick()
    if (!nick) return
  }
  draft.value = ''
  banText.value = ''
  sending.value = true
  const cid = crypto.randomUUID()
  const taken = att.take()
  if (taken.length) pendingAtts.set(cid, taken)
  const done = chat.send(
    text,
    nick,
    cid,
    taken.map((a) => ({
      id: a.id,
      uid: a.uid,
      kind: a.kind,
      name: a.name,
      size: a.size,
      w: a.w,
      h: a.h,
      preview: a.preview,
    })),
  )
  await nextTick()
  scrollBottom()
  const r = await done
  sending.value = false
  finishSend(cid, text, taken, r)
}
function toastFor(r) {
  const text = r.error || '发送失败'
  if (r.status === 429) {
    const m = /(\d+)\s*秒/.exec(text)
    const s = r.retryAfter || (m ? Number(m[1]) : 0)
    if (s > 0) cooldownUntil.value = Date.now() + s * 1000
    ElMessage.warning(text)
  } else if (r.status === 403) {
    banText.value = r.retryAfter ? `${text}（约 ${Math.ceil(r.retryAfter / 60)} 分钟后解除）` : text
  } else if (r.status === 423) {
    ElMessage.info('房间已锁定，只能阅读')
  } else if (r.status === 401) {
    /* 已切到门禁 */
  } else {
    ElMessage.error(text)
  }
}
function retry(m) {
  const p = chat.pending.value.find((x) => x.client_id === m.client_id)
  if (!p || p.state === 'sending') return
  const cid = p.client_id
  const body = p.body
  const taken = pendingAtts.get(cid) || []
  chat.send(body, p.nick, cid, p.attachments).then((r) => {
    finishSend(cid, body, taken, r)
  })
}
function discard(m) {
  const cid = m.client_id
  const taken = pendingAtts.get(cid)
  if (taken) {
    att.release(taken)
    pendingAtts.delete(cid)
  }
  chat.discard(cid)
}
function addFiles(files, pasted = false) {
  if (!files.length || locked.value) return
  for (const n of att.add(files, { pasted })) ElMessage.warning(n)
}
function onPaste(e) {
  const files = filesFromClipboard(e.clipboardData)
  if (files.length) {
    if (!att.enabled.value) return
    e.preventDefault()
    addFiles(files, true)
    return
  }
  // 仅在允许文件附件且房间未锁定时，将超长粘贴文本自动转为 .txt 附件
  if (att.mode.value === 2 && !locked.value) {
    const text = e.clipboardData?.getData('text/plain') || ''
    if (!shouldAttachPastedText(text, maxChars.value)) return
    const file = textToAttachmentFile(text)
    if (file.size > att.lim.value.maxFile) {
      e.preventDefault()
      ElMessage.warning(`粘贴文本超过附件上限（${fmtBytes(att.lim.value.maxFile)}）`)
      return
    }
    if (att.full.value) {
      ElMessage.warning(`附件已满（最多 ${att.lim.value.perMessage} 个），粘贴文本未转为附件`)
      return
    }
    e.preventDefault()
    const notes = att.add([file], { pasted: false })
    for (const n of notes) ElMessage.warning(n)
    if (!notes.length) ElMessage.info('粘贴内容过长，已转为文本附件')
  }
}
function onPick(e) {
  addFiles([...e.target.files])
  e.target.value = ''
}
function hasFiles(e) {
  return [...(e.dataTransfer?.types || [])].includes('Files')
}
function onDragEnter(e) {
  if (!hasFiles(e) || !att.enabled.value) return
  dragDepth++
  dragging.value = true
}
function onDragLeave() {
  if (dragging.value && --dragDepth <= 0) {
    dragDepth = 0
    dragging.value = false
  }
}
function onDrop(e) {
  dragDepth = 0
  dragging.value = false
  if (!hasFiles(e)) return
  const { files, folders } = filesFromDrop(e.dataTransfer)
  if (folders) ElMessage.warning('不支持文件夹，请选择文件')
  addFiles(files)
}
const canSend = computed(
  () =>
    !locked.value &&
    (!!draft.value.trim() || att.items.length > 0) &&
    !overLimit.value &&
    cooldown.value <= 0 &&
    !att.uploading.value &&
    !att.hasError.value,
)
function onEnter(e) {
  if (isMobile.value || e.shiftKey || e.isComposing || composing.value || e.keyCode === 229) return
  e.preventDefault()
  submit()
}

// ---- 状态条 ----
const statusText = computed(() => {
  if (chat.status.value === 'live') return '实时'
  if (chat.status.value === 'retrying')
    return retryIn.value ? `重连中，${retryIn.value} 秒后` : '重连中'
  return '连接中'
})
const online = computed(() => room.value?.online)

let tick = 0
onMounted(() => {
  chat.start()
  tick = setInterval(() => (now.value = Date.now()), 1000)
  window.visualViewport?.addEventListener('resize', onViewport)
})
onBeforeUnmount(() => {
  viewUnmounted = true
  chat.stop()
  att.clear()
  for (const taken of pendingAtts.values()) att.release(taken)
  pendingAtts.clear()
  clearInterval(tick)
  window.visualViewport?.removeEventListener('resize', onViewport)
  textareaResizeObs?.disconnect()
  textareaResizeObs = null
  if (textareaResizeRaf) cancelAnimationFrame(textareaResizeRaf)
  if (textareaScrollRaf) cancelAnimationFrame(textareaScrollRaf)
})
</script>

<template>
  <div
    class="room tool-panel"
    @dragenter="onDragEnter"
    @dragover.prevent
    @dragleave="onDragLeave"
    @drop.prevent="onDrop"
  >
    <header class="room-head">
      <RouterLink :to="display.chatRoute()" class="room-back" aria-label="返回房间列表"
        ><el-icon><ArrowLeft /></el-icon
      ></RouterLink>
      <div class="room-title">
        <h1>
          <span class="room-title-text">{{ room?.name || slug }}</span>
          <span v-if="locked" class="room-chip"
            ><el-icon><Lock /></el-icon>已锁定</span
          >
        </h1>
        <p v-if="room?.topic">{{ room.topic }}</p>
      </div>
      <div v-if="!chat.gated.value || display.isCompact.value" class="room-head-right">
        <template v-if="!chat.gated.value">
          <div class="room-status" role="status">
            <span class="dot" :class="'dot-' + chat.status.value" aria-hidden="true"></span>
            <span>{{ statusText }}</span>
            <span v-if="online" class="room-online">{{ online }} 人在线</span>
          </div>
          <ChatNotifyPopover
            :sound="notify.prefs.sound"
            :desktop="notify.desktopActive.value"
            :any-enabled="notify.anyEnabled.value"
            :supported="notify.supported"
            :permission="notify.permission.value"
            :room-kind="room?.kind || 'public'"
            @toggle-sound="onToggleSound"
            @toggle-desktop="onToggleDesktop"
            @test="onTestNotify"
          />
          <button
            v-if="!display.isCompact.value"
            type="button"
            class="room-icon-btn"
            aria-label="独立小窗打开"
            title="独立小窗打开"
            @click="onOpenPopup"
          >
            <svg
              width="16"
              height="16"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              stroke-width="1.5"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <path d="M6.5 3.5H3.5a1 1 0 0 0-1 1v8a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1v-3" />
              <path d="M9.5 2.5h4v4" />
              <path d="M13.5 2.5 7.5 8.5" />
            </svg>
          </button>
        </template>
        <el-dropdown
          v-if="display.isCompact.value"
          trigger="click"
          placement="bottom-end"
          @command="onCompactCommand"
        >
          <button type="button" class="room-icon-btn" aria-label="更多操作" title="更多操作">
            <el-icon><MoreFilled /></el-icon>
          </button>
          <template #dropdown>
            <el-dropdown-menu class="chat-compact-menu">
              <el-dropdown-item command="nick">
                <span class="compact-menu-nick">
                  <span class="compact-menu-nick-name">{{
                    identity.nick ? `修改昵称：${identity.nick}` : '设置昵称'
                  }}</span>
                  <span v-if="identity.nick && ownTag" class="compact-menu-tag">#{{ ownTag }}</span>
                </span>
              </el-dropdown-item>
              <el-dropdown-item command="enter-room">进入密码房</el-dropdown-item>
              <el-dropdown-item command="rooms">房间列表</el-dropdown-item>
              <el-dropdown-item v-if="!display.isStandalone.value" command="exit-compact" divided>
                显示完整顶栏
              </el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
    </header>

    <PasswordGate
      v-if="chat.gated.value"
      :slug="slug"
      :had-token="chat.hadToken.value"
      @joined="chat.restart()"
    />

    <template v-else>
      <div v-if="chat.status.value === 'retrying'" class="room-bar" role="alert">
        <span>{{ chat.errorLine.value || '连接中断' }}，{{ retryIn }} 秒后重试</span>
        <button type="button" @click="chat.retryNow()">立即重试</button>
      </div>

      <div
        ref="scroller"
        class="log"
        role="log"
        aria-live="polite"
        aria-relevant="additions"
        :aria-busy="chat.loadingOlder.value || !chat.loaded.value"
        tabindex="0"
        aria-label="消息"
        @scroll.passive="onScroll"
      >
        <div v-if="!chat.loaded.value" class="log-skel" aria-hidden="true">
          <el-skeleton animated>
            <template #template>
              <div v-for="i in 4" :key="i" class="skel-row">
                <el-skeleton-item variant="text" style="width: 18%; height: 12px" />
                <el-skeleton-item variant="text" :style="{ width: 30 + i * 11 + '%' }" />
              </div>
            </template>
          </el-skeleton>
        </div>
        <template v-else>
          <div v-if="chat.moreBefore.value" class="log-older">
            <button type="button" :disabled="chat.loadingOlder.value" @click="loadOlder">
              {{ chat.loadingOlder.value ? '加载中…' : '加载更早的消息' }}
            </button>
          </div>
          <p v-if="empty" class="log-empty">还没有消息，来说第一句吧</p>
          <template v-for="r in rows" :key="r.key">
            <div v-if="r.type === 'day'" class="day" role="separator">
              <span>{{ r.label }}</span>
            </div>
            <div v-else-if="r.type === 'gap'" class="log-older">
              <button type="button" :disabled="chat.loadingOlder.value" @click="loadGap">
                有未加载的消息，点击加载
              </button>
            </div>
            <ChatMessage
              v-else
              :msg="r.m"
              :own="r.mine"
              :head="r.head"
              :allow-links="room?.allow_links !== false"
              @retry="retry"
              @discard="discard"
              @att-broken="chat.resignSoon"
            />
          </template>
        </template>
      </div>

      <button v-if="unread > 0 && !atBottom" type="button" class="pill" @click="scrollBottom(true)">
        {{ unread }} 条新消息
        <el-icon><ArrowDown /></el-icon>
      </button>

      <div v-if="dragging" class="drop-mask" aria-hidden="true">
        <span>松开以添加{{ att.mode.value === 1 ? '图片' : '附件' }}</span>
      </div>

      <footer class="composer">
        <p v-if="banText" class="composer-ban" role="alert">{{ banText }}</p>
        <div v-if="att.items.length" class="tray" aria-label="待发送的附件">
          <div
            v-for="it in att.items"
            :key="it.uid"
            class="tray-item"
            :class="{ 'is-err': it.state === 'error', 'is-file': !it.preview }"
          >
            <img v-if="it.preview" :src="it.preview" :alt="it.name" class="tray-img" />
            <span v-else class="tray-file"
              ><el-icon><Document /></el-icon><i>{{ it.name }}</i></span
            >
            <div
              v-if="it.state === 'uploading'"
              class="tray-prog"
              role="progressbar"
              :aria-valuenow="Math.round(it.progress * 100)"
            >
              <span :style="{ width: it.progress * 100 + '%' }"></span>
            </div>
            <span v-if="it.state === 'uploading'" class="tray-stage">{{
              it.stage === '上传中' ? Math.round(it.progress * 100) + '%' : it.stage
            }}</span>
            <button
              v-if="it.state === 'error'"
              type="button"
              class="tray-err"
              :title="it.error"
              @click="att.retry(it)"
            >
              <el-icon><Warning /></el-icon><span>{{ it.error }}</span
              ><el-icon><RefreshRight /></el-icon>
            </button>
            <button
              type="button"
              class="tray-x"
              :aria-label="`移除 ${it.name}`"
              @click="att.remove(it)"
            >
              <el-icon><Close /></el-icon>
            </button>
            <span class="tray-size">{{ fmtBytes(it.size) }}</span>
          </div>
        </div>
        <p v-if="att.items.length" class="tray-note">文件名会被其他人看到</p>
        <div class="composer-row">
          <input
            ref="fileInput"
            type="file"
            multiple
            class="composer-file-input"
            tabindex="-1"
            aria-hidden="true"
            :accept="att.accept.value"
            @change="onPick"
          />
          <button
            v-if="att.enabled.value"
            type="button"
            class="composer-att"
            :disabled="locked || att.full.value"
            :aria-label="att.mode.value === 1 ? '添加图片' : '添加图片或文件'"
            :title="att.mode.value === 1 ? '添加图片' : '添加图片或文件'"
            @click="fileInput?.click()"
          >
            <el-icon><Paperclip /></el-icon>
          </button>
          <label class="sr-only" for="chat-input">消息内容</label>
          <el-input
            id="chat-input"
            ref="inputRef"
            v-model="draft"
            :class="{ 'is-scrollable': textareaScrollable }"
            type="textarea"
            :autosize="{ minRows: 1, maxRows: 6 }"
            :disabled="locked"
            :placeholder="composerPlaceholder"
            resize="none"
            @keydown.enter="onEnter"
            @paste="onPaste"
            @compositionstart="composing = true"
            @compositionend="composing = false"
          />
          <el-button type="primary" class="composer-send" :disabled="!canSend" @click="submit">
            {{ cooldown > 0 ? `${cooldown} 秒` : att.uploading.value ? '上传中' : '发送' }}
          </el-button>
        </div>
        <p v-if="showCount" class="composer-count" :class="{ over: overLimit }">
          {{ maxChars - len }}
        </p>
      </footer>
    </template>
  </div>
</template>

<style>
.room {
  position: relative;
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.room-head {
  flex: none;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 16px;
  border-bottom: 1px solid var(--border);
}
.room-back {
  flex: none;
  display: inline-flex;
  padding: 6px;
  margin-left: -6px;
  border-radius: 6px;
  color: var(--muted);
}
.room-back:hover {
  color: var(--accent);
  background: var(--accent-soft);
}
.room-title {
  flex: 1;
  min-width: 0;
}
.room-title h1 {
  margin: 0;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 16px;
  font-weight: 600;
  line-height: 1.4;
  min-width: 0;
}
.room-title-text {
  min-width: 0;
  overflow-wrap: anywhere;
}
.room-title p {
  margin: 1px 0 0;
  font-size: 12px;
  color: var(--muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.room-title .room-chip {
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: 3px;
}
.room-head-right {
  flex: none;
  display: flex;
  align-items: center;
  gap: 8px;
}
/* 与消息提醒按钮保持统一尺寸与悬停反馈 */
.room-icon-btn {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--muted);
  font-size: 16px;
  cursor: pointer;
}
.room-icon-btn:hover {
  color: var(--accent);
  background: var(--accent-soft);
}
.compact-menu-nick {
  display: inline-flex;
  align-items: baseline;
  gap: 4px;
  max-width: 220px;
}
.compact-menu-nick-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.compact-menu-tag {
  flex: none;
  color: var(--muted);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.chat-shell-compact .room-head {
  padding: 8px 10px;
  gap: 6px;
}
.chat-shell-compact .room-head-right {
  gap: 4px;
}
.chat-shell-compact .room-title h1 {
  font-size: 15px;
}
.chat-shell-compact .room-title-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.room-status {
  flex: none;
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--muted);
  white-space: nowrap;
}
.room-online {
  padding-left: 8px;
  border-left: 1px solid var(--border);
}
.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--border-strong);
}
.dot-live {
  background: var(--success);
}
.dot-retrying {
  background: var(--el-color-warning);
}
.room-bar {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 6px 16px;
  background: #fff7e6;
  color: #ad6800;
  font-size: 12px;
}
.room-bar button {
  padding: 0;
  border: 0;
  background: none;
  color: var(--accent);
  font: inherit;
  cursor: pointer;
}
.log {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 8px 16px 12px;
}
.log:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}
.log-skel {
  padding-top: 12px;
}
.skel-row {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 18px;
}
.log-older {
  display: flex;
  justify-content: center;
  padding: 6px 0 4px;
}
.log-older button {
  padding: 4px 14px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--container);
  color: var(--muted);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}
.log-older button:hover:not(:disabled) {
  color: var(--accent);
  border-color: var(--accent);
}
.log-empty {
  margin: 60px 0;
  text-align: center;
  font-size: 14px;
  color: var(--muted);
}
.day {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 16px 0 4px;
  font-size: 12px;
  color: var(--muted);
}
.day::before,
.day::after {
  content: '';
  flex: 1;
  height: 1px;
  background: var(--border);
}
.pill {
  position: absolute;
  left: 50%;
  bottom: 84px;
  transform: translateX(-50%);
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 6px 14px;
  border: 0;
  border-radius: 999px;
  background: var(--accent);
  color: #fff;
  font: inherit;
  font-size: 13px;
  box-shadow: 0 4px 14px rgba(22, 119, 255, 0.35);
  cursor: pointer;
}
.pill:hover {
  background: var(--accent-hover);
}
.composer {
  flex: none;
  padding: 10px 16px 12px;
  border-top: 1px solid var(--border);
  background: var(--container);
}
.composer-row {
  display: flex;
  align-items: flex-end;
  gap: 10px;
}
.composer-row .el-textarea {
  flex: 1;
  min-width: 0;
}
/* 未超出最大行数时隐藏纵向滚动条，避免缩放舍入导致空框或单行框出现多余滚动条 */
.composer-row .el-textarea__inner {
  overflow-y: hidden;
}
.composer-row .el-textarea.is-scrollable .el-textarea__inner {
  overflow-y: auto;
}
.chat-shell-compact .composer {
  padding: 8px 10px calc(10px + env(safe-area-inset-bottom));
}
.chat-shell-compact .composer-row {
  gap: 8px;
}
.composer-send {
  flex: none;
  min-width: 68px;
  height: 32px;
  font-variant-numeric: tabular-nums;
}
.composer-ban {
  margin: 0 0 8px;
  font-size: 13px;
  color: var(--danger);
}
.composer-count {
  margin: 4px 0 0;
  text-align: right;
  font-size: 12px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.composer-count.over {
  color: var(--danger);
}
.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
}

.composer-file-input {
  position: fixed;
  top: -9999px;
  left: -9999px;
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
}

.composer-att {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 32px;
  padding: 0;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--container);
  color: var(--muted);
  font-size: 17px;
  cursor: pointer;
}
.composer-att:hover:not(:disabled) {
  color: var(--accent);
  border-color: var(--accent);
}
.composer-att:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.tray {
  display: flex;
  gap: 8px;
  margin-bottom: 6px;
  overflow-x: auto;
  padding-top: 6px;
}
.tray-item {
  position: relative;
  flex: none;
  width: 84px;
  height: 84px;
  border: 1px solid var(--border);
  border-radius: 8px;
  overflow: hidden;
  background: var(--el-fill-color-light);
}
.tray-item.is-err {
  border-color: var(--danger);
}
.tray-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}
.tray-file {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 6px;
  font-size: 22px;
  color: var(--accent);
}
.tray-file i {
  font-style: normal;
  max-width: 100%;
  font-size: 11px;
  color: var(--fg);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tray-prog {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 4px;
  background: rgba(0, 0, 0, 0.18);
}
.tray-prog span {
  display: block;
  height: 100%;
  background: var(--accent);
  transition: width 0.15s;
}
.tray-stage,
.tray-size {
  position: absolute;
  left: 4px;
  bottom: 6px;
  padding: 0 5px;
  border-radius: 4px;
  background: rgba(0, 0, 0, 0.55);
  color: #fff;
  font-size: 10px;
  line-height: 16px;
  font-variant-numeric: tabular-nums;
}
.tray-item:has(.tray-stage) .tray-size,
.tray-item.is-err .tray-size {
  display: none;
}
.tray-err {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  padding: 4px;
  border: 0;
  background: rgba(255, 255, 255, 0.92);
  color: var(--danger);
  font: inherit;
  font-size: 11px;
  line-height: 1.3;
  cursor: pointer;
  overflow: hidden;
}
.tray-err span {
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.tray-x {
  position: absolute;
  top: 3px;
  right: 3px;
  z-index: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  /* 触控目标 28px，视觉小圆点 */
  width: 28px;
  height: 28px;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: transparent;
  color: #fff;
  cursor: pointer;
}
.tray-x::before {
  content: '';
  position: absolute;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: rgba(0, 0, 0, 0.6);
  z-index: -1;
}
.tray-note {
  margin: 0 0 6px;
  font-size: 12px;
  color: var(--muted);
}
.drop-mask {
  position: absolute;
  inset: 0;
  z-index: 20;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 2px dashed var(--accent);
  border-radius: inherit;
  background: color-mix(in srgb, var(--accent) 10%, var(--container) 88%);
  color: var(--accent);
  font-size: 15px;
  pointer-events: none;
}
@media (max-width: 760px) {
  /* 手机：整页铺满，去掉卡片的边框与圆角，输入框贴底 */
  .room {
    border: 0;
    border-radius: 0;
    box-shadow: none;
  }
  .room-head {
    padding: 8px 12px;
  }
  .room-online {
    display: none;
  }
  .log {
    padding: 6px 12px 10px;
  }
  .composer {
    padding: 8px 12px calc(10px + env(safe-area-inset-bottom));
  }
  .pill {
    bottom: 76px;
  }
}
@media (max-width: 480px) {
  .room-online {
    display: none;
  }
}
</style>
