<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ArrowLeft, ArrowDown, Lock } from '@element-plus/icons-vue'
import { useChatRoom } from '../../composables/useChatRoom'
import { identity } from '../../composables/useChatIdentity'
import { useIsMobile } from '../../composables/useIsMobile'
import { setTitle } from '../../utils/title'
import { dayKey, dayLabel } from '../../utils/chatText'
import ChatMessage from '../../components/chat/ChatMessage.vue'
import PasswordGate from '../../components/chat/PasswordGate.vue'

const route = useRoute()
const slug = String(route.params.slug)
const isMobile = useIsMobile()

const scroller = ref(null)
const draft = ref(sessionStorage.getItem(`chat.draft.${slug}`) || '')
const unread = ref(0)
const hiddenUnread = ref(0)
const atBottom = ref(true)
const sending = ref(false)
const composing = ref(false)
const banText = ref('')
const cooldownUntil = ref(0)
const now = ref(Date.now())
let ready = false
let baseTitle = ''

const chat = useChatRoom(slug, { onAppend })
const room = chat.room
const locked = computed(() => room.value?.state === 'locked')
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
function onAppend(n, own) {
  if (document.hidden) {
    hiddenUnread.value += n
    document.title = `(${hiddenUnread.value}) ${baseTitle}`
  }
  if (own || atBottom.value) nextTick(() => scrollBottom())
  else unread.value += n
}
function onVisible() {
  if (!document.hidden) {
    hiddenUnread.value = 0
    document.title = baseTitle
  }
}
function onViewport() {
  if (atBottom.value) scrollBottom()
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
watch(draft, (v) => sessionStorage.setItem(`chat.draft.${slug}`, v))
watch(
  () => room.value?.name,
  (n) => {
    if (n) {
      setTitle(`${n} · 聊天室`)
      baseTitle = document.title
    }
  },
)

// ---- 发送 ----
async function submit() {
  const text = draft.value.trim()
  if (!text || overLimit.value || sending.value || cooldown.value > 0 || locked.value) return
  let nick = identity.nick
  if (!nick) {
    nick = await identity.askNick()
    if (!nick) return
  }
  draft.value = ''
  banText.value = ''
  sending.value = true
  const done = chat.send(text, nick)
  await nextTick()
  scrollBottom()
  const r = await done
  sending.value = false
  if (r.ok) {
    const s = room.value?.slowmode_s || 0
    if (s > 0) cooldownUntil.value = Date.now() + s * 1000
    return
  }
  if (r.restore && !draft.value) draft.value = text
  toastFor(r)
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
  if (!p) return
  chat.send(p.body, p.nick, p.client_id).then((r) => {
    if (!r.ok) toastFor(r)
  })
}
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
  baseTitle = document.title
  chat.start()
  tick = setInterval(() => (now.value = Date.now()), 1000)
  document.addEventListener('visibilitychange', onVisible)
  window.visualViewport?.addEventListener('resize', onViewport)
})
onBeforeUnmount(() => {
  chat.stop()
  clearInterval(tick)
  document.removeEventListener('visibilitychange', onVisible)
  window.visualViewport?.removeEventListener('resize', onViewport)
  document.title = baseTitle
})
</script>

<template>
  <div class="room tool-panel">
    <header class="room-head">
      <RouterLink to="/chat" class="room-back" aria-label="返回房间列表"
        ><el-icon><ArrowLeft /></el-icon
      ></RouterLink>
      <div class="room-title">
        <h1>
          {{ room?.name || slug }}
          <span v-if="locked" class="room-chip"
            ><el-icon><Lock /></el-icon>已锁定</span
          >
        </h1>
        <p v-if="room?.topic">{{ room.topic }}</p>
      </div>
      <div v-if="!chat.gated.value" class="room-status" role="status">
        <span class="dot" :class="'dot-' + chat.status.value" aria-hidden="true"></span>
        <span>{{ statusText }}</span>
        <span v-if="online" class="room-online">{{ online }} 人在线</span>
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
              @discard="(m) => chat.discard(m.client_id)"
            />
          </template>
        </template>
      </div>

      <button v-if="unread > 0 && !atBottom" type="button" class="pill" @click="scrollBottom(true)">
        {{ unread }} 条新消息
        <el-icon><ArrowDown /></el-icon>
      </button>

      <footer class="composer">
        <p v-if="banText" class="composer-ban" role="alert">{{ banText }}</p>
        <div class="composer-row">
          <label class="sr-only" for="chat-input">消息内容</label>
          <el-input
            id="chat-input"
            v-model="draft"
            type="textarea"
            :autosize="{ minRows: 1, maxRows: 6 }"
            :disabled="locked"
            :placeholder="
              locked
                ? '房间已锁定，只能阅读'
                : isMobile
                  ? '说点什么…'
                  : '说点什么…  Enter 发送，Shift+Enter 换行'
            "
            resize="none"
            @keydown.enter="onEnter"
            @compositionstart="composing = true"
            @compositionend="composing = false"
          />
          <el-button
            type="primary"
            class="composer-send"
            :disabled="locked || !draft.trim() || overLimit || cooldown > 0"
            @click="submit"
          >
            {{ cooldown > 0 ? `${cooldown} 秒` : '发送' }}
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
  display: inline-flex;
  align-items: center;
  gap: 3px;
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
</style>
