<script setup>
import { ref, computed, watch, nextTick } from 'vue'
import {
  CopyDocument,
  Link,
  MoreFilled,
  Download,
  DocumentCopy,
  Warning,
  View,
  Delete,
  Lock,
  Key,
} from '@element-plus/icons-vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import MarkdownDocument from '../../components/MarkdownDocument.vue'
import PasteCode from '../../components/PasteCode.vue'
import { getPaste, deletePaste, unlockPaste, fetchRaw, errorText } from '../../api/pasteApi'
import { fmtDateTime, fmtBytes } from '../../utils/format'
import {
  formatTag,
  fileExtension,
  mimeType,
  fmtRemaining,
  parseLineHash,
  lineHash,
  tokenFor,
  removeMine,
  unlockFor,
  saveUnlock,
  clearUnlock,
} from '../../utils/pasteMeta'
import { setTitle } from '../../utils/title'
const route = useRoute(),
  router = useRouter()
const paste = ref(null),
  locked = ref(false),
  pwLocked = ref(false),
  unlocked = ref(false),
  password = ref(''),
  unlocking = ref(false),
  unlockError = ref(''),
  burned = ref(false),
  token = ref(''),
  loading = ref(false),
  opening = ref(false),
  error = ref(''),
  mode = ref('预览')
const origin = window.location.origin
let revision = 0
const range = computed(() => parseLineHash(route.hash))
const isMarkdown = computed(() => paste.value?.format === 'markdown')
const canDelete = computed(() => !!token.value && !!paste.value && !locked.value && !pwLocked.value)
async function load() {
  const ticket = ++revision
  loading.value = true
  paste.value = null
  locked.value = false
  pwLocked.value = false
  password.value = ''
  unlockError.value = ''
  burned.value = false
  error.value = ''
  mode.value = '预览'
  token.value = tokenFor(route.params.id)
  try {
    // 本机持有删除令牌即创建者：读取阅后即焚帖不会销毁它，带密码的帖也无需密码。
    const data = await getPaste(route.params.id, {
      token: token.value,
      unlock: unlockFor(route.params.id),
    })
    if (ticket !== revision) return
    paste.value = data
    pwLocked.value = !!data.locked_by_password
    unlocked.value = !pwLocked.value && !!unlockFor(route.params.id)
    locked.value = !!data.locked
    setTitle(data.title || '剪贴板')
    if (!locked.value && !pwLocked.value) reveal()
  } catch (e) {
    if (ticket === revision)
      error.value = e.response?.status === 404 ? '404 · 剪贴板不存在或已销毁' : errorText(e)
  } finally {
    if (ticket === revision) loading.value = false
  }
}
// 链接预览爬虫只会打开页面、不会点按钮，所以确认后才真正取走内容。
async function open() {
  if (opening.value) return
  opening.value = true
  try {
    const data = await getPaste(route.params.id, {
      confirm: true,
      token: token.value,
      unlock: unlockFor(route.params.id),
    })
    if (data.locked_by_password) {
      // 解锁令牌在此期间过期：回到密码输入，不销毁。
      paste.value = data
      pwLocked.value = true
      return
    }
    paste.value = data
    locked.value = false
    burned.value = data.burn_after_read && !token.value
    reveal()
  } catch (e) {
    paste.value = null
    error.value = e.response?.status === 404 ? '404 · 剪贴板不存在或已销毁' : errorText(e)
  } finally {
    opening.value = false
  }
}
// 用密码换解锁令牌，存 sessionStorage 后重新读取；阅后即焚的帖随后仍停在「打开并销毁」确认页。
async function unlock() {
  if (unlocking.value || !password.value) return
  unlocking.value = true
  unlockError.value = ''
  try {
    const id = route.params.id
    const r = await unlockPaste(id, password.value)
    saveUnlock(id, r.unlock_token, r.expires_at)
    password.value = ''
    await load()
  } catch (e) {
    const status = e.response?.status
    unlockError.value =
      status === 403
        ? '密码错误'
        : status === 429
          ? `尝试过于频繁，请 ${e.response.headers['retry-after'] || '稍后'} 秒后重试`
          : errorText(e)
  } finally {
    unlocking.value = false
  }
}
function lockAgain() {
  clearUnlock(route.params.id)
  load()
}
async function openRaw() {
  const p = paste.value
  try {
    const text = await fetchRaw(p.id, { token: token.value, unlock: unlockFor(p.id) })
    const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }))
    window.open(url, '_blank', 'noopener')
    setTimeout(() => URL.revokeObjectURL(url), 60000)
  } catch (e) {
    ElMessage.error(e.response?.status === 403 ? '解锁已过期，请刷新后重新输入密码' : errorText(e))
  }
}
async function reveal() {
  await nextTick()
  if (range.value)
    document.getElementById(`L${range.value[0]}`)?.scrollIntoView({ block: 'center' })
}
watch(() => route.params.id, load, { immediate: true })
function pick([a, b]) {
  router.replace({ hash: lineHash(a, b) })
}
async function copy(text) {
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('已复制')
  } catch {
    ElMessage.error('复制失败，请手动选择正文')
  }
}
function download() {
  const p = paste.value
  const url = URL.createObjectURL(new Blob([p.content], { type: mimeType(p) }))
  const link = document.createElement('a')
  link.href = url
  // eslint-disable-next-line no-control-regex -- 清理下载文件名。
  const base = (p.title || p.id).replace(/[\\/:*?"<>|\u0000-\u001f]/g, '_').slice(0, 120)
  link.download = `${base}.${fileExtension(p)}`
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
function fork() {
  const p = paste.value
  router.push({
    path: '/paste/new',
    state: {
      pasteDraft: { title: p.title, content: p.content, format: p.format, language: p.language },
    },
  })
}
async function remove() {
  try {
    await ElMessageBox.confirm('删除后无法恢复。', '删除这条剪贴板？', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await deletePaste(paste.value.id, token.value)
  } catch (e) {
    // 404：已被删除或已到期，本机记录同样应清掉。
    if (e.response?.status !== 404) {
      ElMessage.error(errorText(e))
      return
    }
  }
  removeMine(paste.value.id)
  ElMessage.success('已删除')
  router.push('/paste')
}
function action(command) {
  if (command === 'link') copy(`${origin}/paste/${paste.value.id}`)
  if (command === 'download') download()
  if (command === 'fork') fork()
  if (command === 'remove') remove()
  if (command === 'raw') openRaw()
}
</script>
<template>
  <section class="paste-detail">
    <div v-if="loading" class="detail-loading" aria-busy="true" aria-label="加载中">
      <el-skeleton :rows="8" animated />
    </div>
    <div v-else-if="error" class="paste-state tool-state tool-panel" role="alert">
      <el-icon><Warning /></el-icon>
      <h2>{{ error }}</h2>
      <RouterLink v-if="error.startsWith('404')" to="/paste">查看列表</RouterLink>
      <el-button v-else @click="load">重试</el-button>
    </div>
    <div v-else-if="paste && pwLocked" class="paste-state tool-state tool-panel burn-gate">
      <el-icon><Key /></el-icon>
      <h2>{{ paste.title || '这条剪贴板需要密码' }}</h2>
      <p>这条剪贴板设了访问密码，输入后才能查看正文。</p>
      <p class="paste-meta">
        {{ formatTag(paste) }} · {{ fmtBytes(paste.size_bytes) }} ·
        {{ fmtRemaining(paste.expires_at) }}
      </p>
      <form class="unlock-form" @submit.prevent="unlock">
        <el-input
          v-model="password"
          type="password"
          show-password
          autocomplete="off"
          maxlength="128"
          placeholder="访问密码"
          aria-label="访问密码"
          :disabled="unlocking"
        />
        <el-button type="primary" native-type="submit" :loading="unlocking" :disabled="!password"
          >解锁</el-button
        >
      </form>
      <p v-if="unlockError" class="unlock-error" role="alert">{{ unlockError }}</p>
    </div>
    <div v-else-if="paste && locked" class="paste-state tool-state tool-panel burn-gate">
      <el-icon><Lock /></el-icon>
      <h2>这是一条阅后即焚的剪贴板</h2>
      <p>
        打开后内容会立即销毁，只能看这一次，刷新或再次访问都将 404。{{
          paste.title ? `标题：${paste.title}。` : ''
        }}
      </p>
      <p class="paste-meta">
        {{ formatTag(paste) }} · {{ fmtBytes(paste.size_bytes) }} ·
        {{ fmtRemaining(paste.expires_at) }}
      </p>
      <el-button type="primary" :loading="opening" @click="open">打开并销毁</el-button>
    </div>
    <article v-else-if="paste" aria-label="剪贴板正文">
      <header class="detail-heading">
        <h1 v-if="paste.title" class="tool-heading">{{ paste.title }}</h1>
        <div class="detail-meta paste-meta">
          <span class="paste-tag">{{ formatTag(paste) }}</span>
          <span v-if="paste.visibility === 'unlisted'" class="paste-tag is-muted">仅链接</span>
          <span v-if="paste.burn_after_read" class="paste-tag is-warn">阅后即焚</span>
          <span v-if="paste.has_password" class="paste-tag is-muted">需密码</span>
          <time :datetime="new Date(paste.created_at * 1000).toISOString()">{{
            fmtDateTime(paste.created_at * 1000)
          }}</time>
          <span>{{ fmtBytes(paste.size_bytes) }}</span>
          <span :title="paste.expires_at ? fmtDateTime(paste.expires_at * 1000) : ''">{{
            fmtRemaining(paste.expires_at)
          }}</span>
        </div>
      </header>
      <p v-if="burned" class="burn-note" role="status">
        这条内容已被销毁，离开或刷新后无法再次查看。需要保留请现在复制或下载。
      </p>
      <p v-else-if="paste.burn_after_read && token" class="burn-note is-soft" role="status">
        你是创建者，在本机打开不会销毁；其他人首次打开后即销毁。
      </p>
      <div class="detail-document tool-panel">
        <div class="detail-toolbar">
          <div v-if="isMarkdown" class="paste-tabs" role="group" aria-label="阅读视图">
            <button
              v-for="tab in ['预览', '原文']"
              :key="tab"
              type="button"
              :aria-pressed="mode === tab"
              @click="mode = tab"
            >
              {{ tab }}
            </button>
          </div>
          <span v-else class="paste-meta">{{
            range
              ? `已选第 ${range[0]}${range[1] > range[0] ? ` 至 ${range[1]}` : ''} 行`
              : '点击行号可生成行链接'
          }}</span>
          <div class="detail-actions">
            <el-button
              text
              :icon="Link"
              class="detail-copy-link"
              @click="copy(`${origin}/paste/${paste.id}${route.hash}`)"
              >复制链接</el-button
            >
            <el-button text :icon="CopyDocument" @click="copy(paste.content)">复制全文</el-button>
            <el-button v-if="paste.has_password && unlocked" text :icon="Lock" @click="lockAgain"
              >重新上锁</el-button
            >
            <el-button
              v-if="canDelete"
              text
              type="danger"
              :icon="Delete"
              class="detail-delete"
              @click="remove"
              >删除</el-button
            >
            <el-dropdown trigger="click" @command="action">
              <el-button text :icon="MoreFilled" aria-label="更多操作" class="detail-more" />
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="link" :icon="Link">复制链接</el-dropdown-item>
                  <el-dropdown-item v-if="!paste.burn_after_read" command="raw" :icon="View"
                    >查看 raw</el-dropdown-item
                  >
                  <el-dropdown-item command="download" :icon="Download"
                    >下载 .{{ fileExtension(paste) }}</el-dropdown-item
                  >
                  <el-dropdown-item command="fork" :icon="DocumentCopy" divided
                    >以此为模板新建</el-dropdown-item
                  >
                  <el-dropdown-item v-if="canDelete" command="remove" :icon="Delete"
                    >删除</el-dropdown-item
                  >
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </div>
        </div>
        <div class="detail-body" :class="{ 'is-code': !isMarkdown || mode === '原文' }">
          <MarkdownDocument v-if="isMarkdown && mode === '预览'" :source="paste.content" />
          <PasteCode
            v-else
            :source="paste.content"
            :language="paste.format === 'code' ? paste.language || '' : ''"
            :range="range"
            @pick="pick"
          />
        </div>
      </div>
    </article>
  </section>
</template>
<style scoped>
.paste-detail {
  width: 100%;
}
.detail-heading {
  margin-bottom: var(--tool-heading-gap);
}
.detail-heading h1 {
  overflow-wrap: anywhere;
}
.detail-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 16px;
  margin-top: 8px;
}
.paste-tag {
  padding: 1px 8px;
  border-radius: 10px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 12px;
}
.paste-tag.is-muted {
  background: var(--el-fill-color);
  color: var(--muted);
}
.paste-tag.is-warn {
  background: var(--el-color-warning-light-9);
  color: var(--el-color-warning);
}
.burn-note {
  margin: 0 0 16px;
  padding: 10px 14px;
  border-radius: var(--el-border-radius-base);
  background: var(--el-color-warning-light-9);
  color: #ad6800;
  font-size: 13px;
  line-height: 1.7;
}
.burn-note.is-soft {
  background: var(--el-fill-color-light);
  color: var(--muted);
}
.burn-gate .el-icon {
  font-size: 30px;
}
.burn-gate p {
  margin: 10px 0;
  line-height: 1.8;
}
.burn-gate .el-button {
  margin-top: 8px;
}
.unlock-form {
  display: flex;
  justify-content: center;
  gap: 8px;
  max-width: 360px;
  margin: 12px auto 0;
}
.unlock-form .el-button {
  margin-top: 0;
}
.unlock-error {
  color: var(--el-color-danger);
  font-size: 13px;
}
.detail-document {
  overflow: hidden;
}
.detail-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px var(--tool-panel-padding);
  border-bottom: 1px solid var(--border);
}
.detail-actions {
  display: flex;
  align-items: center;
  gap: 4px;
}
.detail-actions .el-button + .el-button {
  margin-left: 0;
}
.detail-actions .el-button {
  padding: 8px 10px;
  font-size: 13px;
}
.detail-actions .detail-more {
  padding: 8px;
}
.detail-body {
  min-height: 320px;
  padding: var(--tool-panel-padding);
}
.detail-body.is-code {
  padding: 0;
}
.detail-body :deep(.markdown-document) {
  font-size: 15px;
  line-height: 1.9;
}
.detail-loading {
  padding: 24px 0;
}
@media (max-width: 600px) {
  .detail-heading {
    margin-bottom: 16px;
  }
  .detail-meta {
    gap: 6px 12px;
  }
  .detail-toolbar {
    padding: 6px 12px;
    gap: 8px;
  }
  .detail-toolbar > .paste-meta {
    display: none;
  }
  .detail-copy-link {
    display: none;
  }
  .detail-body {
    padding: 16px var(--tool-panel-padding) 24px;
  }
  .detail-body.is-code {
    padding: 0;
  }
  .detail-actions {
    gap: 0;
    margin-left: auto;
  }
  .detail-actions .el-button {
    padding: 8px 6px;
  }
}
@media (max-width: 380px) {
  .detail-toolbar {
    padding: 6px 8px;
  }
  .detail-body {
    padding: 14px var(--tool-panel-padding) 20px;
  }
  .paste-tabs button {
    min-width: 48px;
    padding-left: 10px;
    padding-right: 10px;
  }
}
</style>
