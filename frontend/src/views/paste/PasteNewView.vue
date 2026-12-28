<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { Upload, Document, ArrowRight, CopyDocument, CircleCheck } from '@element-plus/icons-vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import MarkdownDocument from '../../components/MarkdownDocument.vue'
import PasteCode from '../../components/PasteCode.vue'
import { createPaste, getConfig, errorText } from '../../api/pasteApi'
import { markdownBytes, validateMarkdown, importMarkdown } from '../../utils/safeMarkdown'
import { FORMATS, LANGUAGES, EXPIRES, addMine } from '../../utils/pasteMeta'
import { useUnsavedGuard } from '../../composables/useUnsavedGuard'
import { fmtBytes } from '../../utils/format'
const router = useRouter()
const media = window.matchMedia('(min-width: 960px)')
const wide = ref(media.matches)
const dragging = ref(false)
let dragDepth = 0
function resize() {
  wide.value = media.matches
  if (!wide.value && mode.value === '分栏') mode.value = '编辑'
}
onMounted(() => media.addEventListener('change', resize))
onBeforeUnmount(() => media.removeEventListener('change', resize))
// 「以此为模板新建」经 history.state 带来草稿；不含删除令牌。
const seed = window.history.state?.pasteDraft
const title = ref(seed?.title || ''),
  content = ref(seed?.content || ''),
  format = ref(seed?.format || 'markdown'),
  language = ref(seed?.language || ''),
  expires = ref(604800),
  unlisted = ref(false),
  burn = ref(false),
  password = ref(''),
  mode = ref(wide.value && (seed?.format || 'markdown') === 'markdown' ? '分栏' : '编辑')
const maxBytes = ref(262144),
  allowPermanent = ref(false),
  ready = ref(false),
  busy = ref(false),
  importing = ref(false),
  error = ref(''),
  fileInput = ref(null),
  input = ref(null),
  created = ref(null)
const size = computed(() => markdownBytes(content.value))
const lines = computed(() => content.value.split('\n').length)
const modes = computed(() => (wide.value ? ['编辑', '分栏', '预览'] : ['编辑', '预览']))
const expiryOptions = computed(() => EXPIRES.filter((o) => o.value || allowPermanent.value))
const origin = window.location.origin
const guard = useUnsavedGuard(() =>
  JSON.stringify([
    title.value,
    content.value,
    format.value,
    language.value,
    expires.value,
    unlisted.value,
    burn.value,
    password.value,
  ]),
)
watch(format, (f) => {
  if (f !== 'code') language.value = ''
})
async function config() {
  error.value = ''
  try {
    const c = await getConfig()
    maxBytes.value = c.max_bytes
    allowPermanent.value = !!c.allow_permanent
    ready.value = true
  } catch (e) {
    error.value = errorText(e)
  }
}
onMounted(config)
async function publish() {
  if (!ready.value || busy.value || importing.value) return
  error.value = ''
  try {
    validateMarkdown(content.value, maxBytes.value)
    if (Array.from(title.value).length > 120) throw new Error('标题最多 120 字')
    const pwLength = Array.from(password.value).length
    if (password.value && (pwLength < 6 || pwLength > 128))
      throw new Error('访问密码需 6 至 128 字')
    busy.value = true
    const paste = await createPaste({
      title: title.value,
      content: content.value,
      format: format.value,
      language: format.value === 'code' && language.value ? language.value : null,
      visibility: unlisted.value || burn.value ? 'unlisted' : 'public',
      burn_after_read: burn.value,
      expires_in: expires.value,
      ...(password.value ? { password: password.value } : {}),
    })
    addMine({
      id: paste.id,
      token: paste.delete_token,
      title: paste.title,
      created_at: paste.created_at,
    })
    guard.markSaved()
    created.value = paste
  } catch (e) {
    error.value = e.response ? errorText(e) : e.message
  } finally {
    busy.value = false
  }
}
async function copy(text) {
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('已复制')
  } catch {
    ElMessage.error('复制失败，请手动选择')
  }
}
function again() {
  created.value = null
  title.value = ''
  content.value = ''
  burn.value = false
  password.value = ''
  guard.takeSnapshot()
}
// Tab 插入缩进而不是跳出输入框；用 execCommand 保留撤销栈，失败时退回 setRangeText。
function indent(event) {
  const el = event.target
  if (event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return
  event.preventDefault()
  if (!document.execCommand('insertText', false, '  ')) {
    el.setRangeText('  ', el.selectionStart, el.selectionEnd, 'end')
    el.dispatchEvent(new Event('input', { bubbles: true }))
  }
}
async function importFile(file) {
  if (!file || busy.value || importing.value || !ready.value) return
  importing.value = true
  try {
    const source = await importMarkdown(file, maxBytes.value)
    // 覆盖草稿是明确动作，失败的导入不改变已有输入。
    if (content.value && content.value !== source) {
      await ElMessageBox.confirm('替换当前正文？', '导入 Markdown', {
        confirmButtonText: '替换',
        cancelButtonText: '取消',
      })
    }
    content.value = source
    format.value = 'markdown'
    if (!title.value) title.value = file.name.replace(/\.md$/i, '')
    error.value = ''
    mode.value = wide.value ? '分栏' : '编辑'
  } catch (e) {
    if (e instanceof Error) ElMessage.error(e.message)
  } finally {
    importing.value = false
    if (fileInput.value) fileInput.value.value = ''
  }
}
function dragEnter(event) {
  if (!event.dataTransfer.types.includes('Files')) return
  event.preventDefault()
  dragDepth++
  dragging.value = true
}
function dragLeave() {
  dragDepth = Math.max(0, dragDepth - 1)
  if (!dragDepth) dragging.value = false
}
function dragOver(event) {
  if (event.dataTransfer.types.includes('Files')) event.preventDefault()
}
function drop(event) {
  dragDepth = 0
  dragging.value = false
  if (!event.dataTransfer.files.length) return
  event.preventDefault()
  if (event.dataTransfer.files.length !== 1) {
    ElMessage.error('每次导入一个 .md 文件')
    return
  }
  importFile(event.dataTransfer.files[0])
}
</script>
<template>
  <section v-if="created" class="paste-created tool-panel tool-state" aria-live="polite">
    <el-icon class="created-ok"><CircleCheck /></el-icon>
    <h1>已发布</h1>
    <div class="created-row">
      <input readonly :value="`${origin}/paste/${created.id}`" aria-label="剪贴板链接" />
      <el-button type="primary" :icon="CopyDocument" @click="copy(`${origin}/paste/${created.id}`)"
        >复制链接</el-button
      >
    </div>
    <p v-if="created.has_password" class="created-note">
      已设访问密码，打开链接需输入，密码无法找回。
    </p>
    <p v-if="created.burn_after_read" class="created-note">阅后即焚：他人首次打开后即销毁。</p>
    <div class="created-token">
      <span class="paste-meta">删除令牌，仅此一次显示</span>
      <div class="created-row">
        <input readonly :value="created.delete_token" aria-label="删除令牌" />
        <el-button :icon="CopyDocument" @click="copy(created.delete_token)">复制</el-button>
      </div>
      <p class="paste-meta">已保存在本浏览器，换设备删除时需要它。</p>
    </div>
    <div class="created-actions">
      <el-button @click="again">再建一个</el-button>
      <el-button type="primary" @click="router.push(`/paste/${created.id}`)"
        >打开 <el-icon><ArrowRight /></el-icon
      ></el-button>
    </div>
  </section>
  <form
    v-else
    class="paste-compose"
    @submit.prevent="publish"
    @keydown.ctrl.enter.prevent="publish"
    @keydown.meta.enter.prevent="publish"
    @dragenter="dragEnter"
    @dragleave="dragLeave"
    @dragover="dragOver"
    @drop="drop"
  >
    <div class="compose-heading">
      <h1 class="tool-heading">新建</h1>
      <el-button
        text
        :icon="Upload"
        :disabled="!ready || busy || importing"
        :loading="importing"
        @click="fileInput?.click()"
        >导入 .md</el-button
      >
      <input
        ref="fileInput"
        type="file"
        accept=".md,.markdown,text/markdown,text/plain"
        class="import-file-input"
        tabindex="-1"
        aria-hidden="true"
        @change="importFile($event.target.files[0])"
      />
    </div>
    <div class="compose-document tool-panel">
      <div class="compose-title">
        <input
          v-model="title"
          placeholder="标题（可选）"
          aria-label="标题"
          :disabled="busy || importing"
        />
      </div>
      <div class="compose-tools">
        <div class="paste-tabs" role="group" aria-label="格式">
          <button
            v-for="f in FORMATS"
            :key="f.value"
            type="button"
            :aria-pressed="format === f.value"
            :disabled="busy"
            @click="format = f.value"
          >
            {{ f.label }}
          </button>
        </div>
        <el-select
          v-if="format === 'code'"
          v-model="language"
          class="compose-lang"
          placeholder="语言"
          clearable
          filterable
          aria-label="代码语言"
          :disabled="busy"
        >
          <el-option v-for="l in LANGUAGES" :key="l.value" :label="l.label" :value="l.value" />
        </el-select>
        <div class="paste-tabs compose-views" role="group" aria-label="编辑视图">
          <button
            v-for="tab in modes"
            :key="tab"
            type="button"
            :aria-pressed="mode === tab"
            :disabled="busy"
            @click="mode = tab"
          >
            {{ tab }}
          </button>
        </div>
      </div>
      <div class="compose-workspace" :class="{ 'is-split': mode === '分栏' }">
        <textarea
          v-show="mode !== '预览'"
          ref="input"
          v-model="content"
          class="compose-input"
          aria-label="正文"
          :placeholder="
            format === 'markdown'
              ? '写点什么…（Tab 缩进，Ctrl/⌘+Enter 发布）'
              : '粘贴内容…（Tab 缩进，Ctrl/⌘+Enter 发布）'
          "
          :disabled="busy || importing"
          spellcheck="false"
          @keydown.tab="indent"
        />
        <div v-if="mode !== '编辑'" class="compose-preview" aria-label="预览">
          <template v-if="content.trim()">
            <MarkdownDocument v-if="format === 'markdown'" :source="content" />
            <PasteCode
              v-else
              class="compose-code"
              :source="content"
              :language="format === 'code' ? language : ''"
            />
          </template>
          <div v-else class="compose-preview-empty">
            <el-icon><Document /></el-icon><span>预览</span>
          </div>
        </div>
      </div>
      <div class="compose-status paste-meta">
        <span>{{ lines }} 行</span>
        <span :class="{ 'over-limit': size > maxBytes }"
          >{{ fmtBytes(size) }} / {{ fmtBytes(maxBytes) }}</span
        >
      </div>
      <div v-if="dragging" class="compose-drop" aria-live="polite">
        <el-icon><Upload /></el-icon><span>松开导入 .md</span>
      </div>
    </div>
    <div class="paste-publish">
      <div class="publish-options">
        <el-checkbox v-model="unlisted" :disabled="busy || burn">仅凭链接访问</el-checkbox>
        <el-checkbox v-model="burn" :disabled="busy">阅后即焚</el-checkbox>
        <el-input
          v-model="password"
          class="publish-password"
          type="password"
          show-password
          autocomplete="new-password"
          maxlength="128"
          placeholder="访问密码（可选，6 至 128 字）"
          aria-label="访问密码"
          :disabled="busy"
        />
      </div>
      <div class="publish-actions">
        <label for="paste-expires" class="paste-meta">保留</label>
        <el-select id="paste-expires" v-model="expires" aria-label="保存期限" :disabled="busy"
          ><el-option v-for="o in expiryOptions" :key="o.value" :label="o.label" :value="o.value"
        /></el-select>
        <el-button
          type="primary"
          native-type="submit"
          :loading="busy"
          :disabled="!ready || importing || size > maxBytes"
          >发布 <el-icon v-if="!busy"><ArrowRight /></el-icon
        ></el-button>
      </div>
    </div>
    <p v-if="password" class="paste-meta publish-hint">设密码后列表只显示标题，密码无法找回。</p>
    <p v-if="burn" class="paste-meta publish-hint">阅后即焚的内容不进公开列表，首次打开后销毁。</p>
    <p v-else-if="unlisted" class="paste-meta publish-hint">
      不进公开列表和搜索，知道链接的人都能打开。
    </p>
    <p v-if="error" role="alert" class="compose-error">
      {{ error }} <el-button v-if="!ready" text @click="config">重试</el-button>
    </p>
  </form>
</template>
<style scoped>
.compose-heading {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: var(--tool-heading-gap);
}
.compose-heading .el-button {
  margin-right: -12px;
  color: var(--muted);
}
.import-file-input {
  position: fixed;
  top: -9999px;
  left: -9999px;
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
}
.compose-document {
  position: relative;
  overflow: hidden;
}
.compose-title {
  padding: 16px var(--tool-panel-padding);
}
.compose-title input {
  display: block;
  width: 100%;
  border: 0;
  padding: 0;
  outline: 0;
  background: transparent;
  color: var(--fg);
  font: inherit;
  font-size: 18px;
  font-weight: 600;
  line-height: 1.5;
}
.compose-title input::placeholder {
  color: var(--el-text-color-placeholder);
  font-weight: 400;
}
.compose-title:focus-within {
  box-shadow: inset 3px 0 var(--accent);
}
.compose-tools {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px var(--tool-panel-padding);
  border-top: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
}
.compose-lang {
  width: 150px;
}
.compose-views {
  margin-left: auto;
}
.compose-workspace {
  display: grid;
  min-height: 420px;
  height: clamp(420px, 52dvh, 600px);
}
.compose-workspace.is-split {
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
}
.compose-input {
  width: 100%;
  height: 100%;
  min-height: 0;
  border: 0;
  border-radius: 0;
  resize: none;
  outline: none;
  padding: 18px var(--tool-panel-padding);
  color: var(--fg);
  background: var(--bg);
  font:
    14px/1.9 ui-monospace,
    SFMono-Regular,
    Consolas,
    monospace;
  tab-size: 2;
}
.compose-input::placeholder {
  color: var(--el-text-color-placeholder);
}
.compose-input:focus {
  box-shadow: inset 3px 0 var(--accent);
}
.compose-preview {
  min-width: 0;
  min-height: 0;
  padding: 18px var(--tool-panel-padding);
  overflow: auto;
}
.compose-preview:has(.compose-code) {
  padding: 0;
}
.is-split .compose-preview {
  border-left: 1px solid var(--border);
}
.compose-preview-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  min-height: 350px;
  gap: 12px;
  color: var(--el-text-color-placeholder);
  font-size: 13px;
}
.compose-preview-empty .el-icon {
  font-size: 28px;
}
.compose-status {
  display: flex;
  justify-content: space-between;
  padding: 8px var(--tool-panel-padding);
  border-top: 1px solid var(--border);
  color: var(--muted);
  font-size: 13px;
}
.over-limit {
  color: var(--el-color-danger);
}
.compose-drop {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: center;
  gap: 16px;
  background: var(--el-color-primary-light-9);
  color: var(--accent);
  border: 2px dashed var(--accent);
  border-radius: var(--el-border-radius-base);
  pointer-events: none;
}
.compose-drop .el-icon {
  font-size: 36px;
}
.paste-publish {
  display: flex;
  justify-content: space-between;
  gap: 20px;
  align-items: center;
  margin-top: 16px;
}
.publish-options {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 20px;
}
.publish-password {
  width: 260px;
  max-width: 100%;
}
.publish-actions {
  display: flex;
  align-items: center;
  gap: 12px;
}
.publish-actions .el-select {
  width: 104px;
}
.publish-actions .el-button {
  min-width: 88px;
  gap: 8px;
}
.publish-actions .el-icon {
  margin-left: 8px;
}
.publish-hint {
  margin: 10px 0 0;
}
.compose-error {
  padding: 12px 16px;
  margin: 20px 0 0;
  border-radius: var(--el-border-radius-base);
  background: var(--el-color-danger-light-9);
  color: var(--el-color-danger);
  font-size: 13px;
}
.paste-created {
  max-width: 600px;
  text-align: left;
}
.paste-created h1 {
  margin: 8px 0 20px;
  text-align: center;
  font-size: 20px;
}
.created-ok {
  display: block;
  margin: 0 auto;
  font-size: 40px;
  color: var(--success);
}
.created-row {
  display: flex;
  gap: 8px;
  margin: 6px 0;
}
.created-row input {
  flex: 1;
  min-width: 0;
  height: 32px;
  padding: 0 10px;
  border: 1px solid var(--border-strong);
  border-radius: var(--el-border-radius-base);
  background: var(--layout-bg);
  color: var(--fg);
  font:
    13px ui-monospace,
    SFMono-Regular,
    Consolas,
    monospace;
}
.created-token {
  margin-top: 22px;
  padding-top: 18px;
  border-top: 1px solid var(--border);
}
.created-token p {
  margin: 8px 0 0;
  line-height: 1.7;
}
.created-note {
  margin: 12px 0 0;
  color: var(--el-color-warning);
}
.created-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 24px;
}
@media (max-width: 600px) {
  .compose-heading {
    margin-bottom: 16px;
  }
  .compose-title {
    padding: 14px var(--tool-panel-padding);
  }
  .compose-title input {
    font-size: 17px;
  }
  .compose-tools {
    flex-wrap: wrap;
    gap: 8px;
  }
  .compose-lang {
    flex: 1;
    min-width: 120px;
  }
  .compose-input,
  .compose-preview {
    padding: 16px var(--tool-panel-padding);
  }
  .compose-workspace {
    min-height: 320px;
    height: clamp(320px, 45dvh, 460px);
  }
  .compose-preview-empty {
    min-height: 300px;
  }
  .paste-publish {
    flex-wrap: wrap;
    gap: 12px;
  }
  .publish-options,
  .publish-actions {
    width: 100%;
  }
  .publish-password {
    width: 100%;
  }
  .publish-actions .el-button {
    margin-left: auto;
  }
  .created-row {
    flex-wrap: wrap;
  }
  .created-row input {
    flex-basis: 100%;
  }
}
@media (max-width: 380px) {
  .compose-title {
    padding: 12px var(--tool-panel-padding);
  }
  .compose-input,
  .compose-preview {
    padding: 14px var(--tool-panel-padding);
  }
}
</style>
