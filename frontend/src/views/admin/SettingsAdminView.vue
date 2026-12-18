<script setup>
import { ref, reactive, watch, nextTick, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { settingsApi } from '../../api'
import * as pasteApi from '../../api/pasteAdminApi'
import { chatAdmin as chatApi } from '../../api/chatApi'
import { adminSettings, loadAdminSettings, applyAdminSettings } from '../../store/adminSettings'
import { useUnsavedGuard } from '../../composables/useUnsavedGuard'

const route = useRoute()
const layout = ref(null)
const sections = [
  {
    key: 'admin',
    title: '后台',
    hint: '文章与剪贴板的分页，以及后台列表的显示密度。',
    fields: [
      { key: 'admin_page_size', label: '每页条数', min: 10, max: 50, unit: '条' },
      { key: 'admin_compact', label: '紧凑列表', switch: true },
    ],
  },
  {
    key: 'files',
    title: '文件',
    hint: '文件管理的传输、预览与用量统计。',
    fields: [
      { key: 'upload_concurrency', label: '上传并发', min: 1, max: 8, unit: '个文件' },
      { key: 'download_concurrency', label: '下载并发', min: 1, max: 8, unit: '个文件' },
      {
        key: 'storage_quota_gb',
        label: '存储配额',
        min: 1,
        max: 1024,
        unit: 'GB',
        tip: '用量条的总容量，按七牛资源包填写。',
      },
      {
        key: 'text_preview_max_kb',
        label: '文本预览上限',
        min: 16,
        max: 10240,
        unit: 'KiB',
        tip: '超过上限只提供下载。',
      },
    ],
  },
  {
    key: 'drop',
    title: '上传链接',
    hint: '创建链接时的默认值，已有链接不受影响。',
    fields: [
      { key: 'drop_expiry_hours', label: '默认有效期', min: 1, max: 720, unit: '小时' },
      { key: 'drop_max_files', label: '文件数上限', min: 1, max: 1000, unit: '个' },
      { key: 'drop_file_max_mb', label: '单文件上限', min: 1, max: 5120, unit: 'MiB' },
      { key: 'drop_total_max_mb', label: '总上限', min: 1, max: 51200, unit: 'MiB' },
    ],
  },
  {
    key: 'net',
    title: '入网码',
    hint: '创建入网码时的默认值，已签发的不受影响。',
    fields: [
      { key: 'net_token_expiry_hours', label: '入网码有效期', min: 1, max: 720, unit: '小时' },
      { key: 'net_token_uses', label: '入网码可用次数', min: 1, max: 1000, unit: '次' },
      {
        key: 'net_authorized_keys',
        label: '远程控制授权公钥',
        text: true,
        tip: '每行一把 ssh 公钥，可用 # 写注释。',
      },
    ],
  },
  {
    key: 'paste',
    title: '剪贴板',
    hint: '匿名公开提交的频率、正文大小与存量上限。按 UTC 日期计额。',
    fields: [
      { key: 'max_bytes', label: '单条正文', min: 1, max: 262144, factor: 1024, unit: 'KiB' },
      { key: 'source_minute', label: '单来源 / 分钟', min: 1, max: 60, unit: '条' },
      { key: 'source_day', label: '单来源 / 天', min: 1, max: 10000, unit: '条' },
      {
        key: 'source_day_bytes',
        label: '单来源正文 / 天',
        min: 1,
        max: 104857600,
        factor: 1048576,
        unit: 'MiB',
      },
      { key: 'global_day', label: '全站 / 天', min: 1, max: 100000, unit: '条' },
      {
        key: 'global_day_bytes',
        label: '全站正文 / 天',
        min: 1,
        max: 1073741824,
        factor: 1048576,
        unit: 'MiB',
      },
      {
        key: 'allow_permanent',
        label: '允许永久保存',
        switch: true,
        min: 0,
        max: 1,
        tip: '开启后提交者可选「永久」；关闭时只有 1 小时、1 天、7 天、30 天。',
      },
      { key: 'stored_count', label: '存量条数', min: 1, max: 100000, unit: '条' },
      {
        key: 'stored_bytes',
        label: '存量正文',
        min: 1,
        max: 1073741824,
        factor: 1048576,
        unit: 'MiB',
      },
    ],
  },
  {
    key: 'chat',
    title: '聊天室',
    hint: '匿名消息的大小、保留、额度、新建房间默认值与长轮询名额。按 UTC 日期计额。',
    fields: [
      { key: 'chat_max_chars', label: '单条字数上限', min: 1, max: 2000, unit: '字' },
      { key: 'chat_max_links', label: '每条最多链接数', min: 0, max: 20, unit: '个' },
      {
        key: 'chat_self_delete_minutes',
        label: '自删时限',
        min: 0,
        max: 1440,
        unit: '分钟',
        tip: '0 表示不可自删。',
      },
      {
        key: 'chat_duplicate_window_s',
        label: '重复消息间隔',
        min: 0,
        max: 86400,
        unit: '秒',
        tip: '0 表示不拦截。',
      },
      {
        key: 'chat_retention_days',
        label: '默认保留天数',
        min: 0,
        max: 3650,
        unit: '天',
        tip: '0 表示不限。',
      },
      {
        key: 'chat_max_messages',
        label: '默认每房条数上限',
        min: 0,
        max: 1000000,
        unit: '条',
        tip: '0 表示不限。',
      },
      {
        key: 'chat_evidence_days',
        label: '已删原文留存',
        min: 0,
        max: 180,
        unit: '天',
        tip: '0 表示不留。',
      },
      {
        key: 'chat_stored_bytes',
        label: '全站存储上限',
        min: 1,
        max: 1073741824,
        factor: 1048576,
        unit: 'MiB',
      },
      { key: 'chat_source_minute', label: '单来源 / 分钟', min: 1, max: 120, unit: '条' },
      { key: 'chat_source_day', label: '单来源 / 天', min: 1, max: 20000, unit: '条' },
      {
        key: 'chat_source_day_bytes',
        label: '单来源字节 / 天',
        min: 1,
        max: 20971520,
        factor: 1048576,
        unit: 'MiB',
      },
      { key: 'chat_room_minute', label: '单房 / 分钟', min: 1, max: 1200, unit: '条' },
      { key: 'chat_global_minute', label: '全站 / 分钟', min: 1, max: 3000, unit: '条' },
      { key: 'chat_global_day', label: '全站 / 天', min: 1, max: 200000, unit: '条' },
      {
        key: 'chat_global_day_bytes',
        label: '全站字节 / 天',
        min: 1,
        max: 209715200,
        factor: 1048576,
        unit: 'MiB',
      },
      { key: 'chat_slowmode_public', label: '公开房默认慢速', min: 0, max: 3600, unit: '秒' },
      { key: 'chat_slowmode_password', label: '密码房默认慢速', min: 0, max: 3600, unit: '秒' },
      { key: 'chat_room_token_days', label: '房间令牌有效期', min: 1, max: 30, unit: '天' },
      {
        key: 'chat_listed_password',
        label: '新密码房进列表',
        switch: true,
        min: 0,
        max: 1,
        tip: '建密码房时的默认值，关闭则只能凭链接进入。',
      },
      {
        key: 'chat_guest_create',
        label: '访客建房',
        switch: true,
        min: 0,
        max: 1,
        tip: '尚未实现。',
      },
      {
        key: 'chat_max_waiters',
        label: '全站等待名额',
        min: 0,
        max: 2000,
        unit: '个',
        tip: '0 表示只做短轮询。',
      },
      { key: 'chat_max_waiters_per_source', label: '单来源等待名额', min: 1, max: 50, unit: '个' },
      { key: 'chat_max_wait_s', label: '单次最长等待', min: 0, max: 60, unit: '秒' },
      {
        key: 'chat_join_room_source_minute',
        label: '入房尝试 / 房间 / 来源 / 分钟',
        min: 1,
        max: 60,
        unit: '次',
        advanced: true,
      },
      {
        key: 'chat_join_room_source_day',
        label: '入房尝试 / 房间 / 来源 / 天',
        min: 1,
        max: 2000,
        unit: '次',
        advanced: true,
      },
      {
        key: 'chat_join_source_minute',
        label: '入房尝试 / 来源 / 分钟',
        min: 1,
        max: 600,
        unit: '次',
        advanced: true,
      },
      {
        key: 'chat_join_source_day',
        label: '入房尝试 / 来源 / 天',
        min: 1,
        max: 20000,
        unit: '次',
        advanced: true,
      },
      {
        key: 'chat_att_enabled',
        label: '附件总开关',
        switch: true,
        min: 0,
        max: 1,
        tip: '关闭后不再接收新附件，已发出的照常显示；房间还要单独开启。',
      },
      {
        key: 'chat_att_default_public',
        label: '新公开房附件',
        min: 0,
        max: 2,
        unit: '0 关 / 1 图 / 2 图文',
      },
      {
        key: 'chat_att_default_password',
        label: '新密码房附件',
        min: 0,
        max: 2,
        unit: '0 关 / 1 图 / 2 图文',
      },
      { key: 'chat_att_per_message', label: '每条附件数', min: 1, max: 9, unit: '个' },
      {
        key: 'chat_att_max_image_bytes',
        label: '单张图片上限',
        min: 1,
        max: 20971520,
        factor: 1048576,
        unit: 'MiB',
      },
      {
        key: 'chat_att_max_file_bytes',
        label: '单个文件上限',
        min: 1,
        max: 536870912,
        factor: 1048576,
        unit: 'MiB',
      },
      {
        key: 'chat_att_pending_per_member',
        label: '待发送附件 / 成员',
        min: 1,
        max: 50,
        unit: '个',
      },
      { key: 'chat_att_source_minute', label: '附件单来源 / 分钟', min: 1, max: 60, unit: '个' },
      { key: 'chat_att_source_day', label: '附件单来源 / 天', min: 1, max: 2000, unit: '个' },
      {
        key: 'chat_att_source_day_bytes',
        label: '附件单来源 / 天字节',
        min: 1,
        max: 10737418240,
        factor: 1048576,
        unit: 'MiB',
      },
      {
        key: 'chat_att_room_day_bytes',
        label: '附件单房 / 天字节',
        min: 1,
        max: 53687091200,
        factor: 1048576,
        unit: 'MiB',
      },
      { key: 'chat_att_global_day', label: '附件全站 / 天', min: 1, max: 100000, unit: '个' },
      {
        key: 'chat_att_global_day_bytes',
        label: '附件全站 / 天字节',
        min: 1,
        max: 107374182400,
        factor: 1048576,
        unit: 'MiB',
      },
      {
        key: 'chat_att_stored_bytes',
        label: '附件存量上限',
        min: 1,
        max: 107374182400,
        factor: 1048576,
        unit: 'MiB',
        tip: '超出后拒收新附件（503）。',
      },
      {
        key: 'chat_att_upload_ttl_s',
        label: '上传凭证有效期',
        min: 60,
        max: 3600,
        unit: '秒',
        advanced: true,
      },
      {
        key: 'chat_att_draft_hours',
        label: '未发送附件保留',
        min: 1,
        max: 168,
        unit: '小时',
        advanced: true,
      },
      {
        key: 'chat_att_evidence_days',
        label: '撤回后对象保留',
        min: 0,
        max: 180,
        unit: '天',
        tip: '撤回或删除后保留原文件的天数，之后删除对象；0 = 下次清理即删。',
      },
      {
        key: 'chat_att_url_ttl_hours',
        label: '图片链接寿命',
        min: 1,
        max: 12,
        unit: '小时',
        advanced: true,
      },
      {
        key: 'chat_join_room_fail_hour',
        label: '单房错误密码 / 小时',
        min: 1,
        max: 1000,
        unit: '次',
        advanced: true,
        tip: '全部来源合计，满了该房暂停验证。',
      },
      {
        key: 'chat_join_fail_global_minute',
        label: '全站错误密码 / 分钟',
        min: 1,
        max: 6000,
        unit: '次',
        advanced: true,
      },
      {
        key: 'chat_join_hash_global_minute',
        label: '全站密码校验 / 分钟',
        min: 1,
        max: 2000,
        unit: '次',
        advanced: true,
        tip: 'CPU 上限，满了暂停入房。调到 1 可近似关闭新入房。',
      },
    ],
  },
]
const advancedOpen = reactive({})
const hasAdvanced = (section) => section.fields.some((f) => f.advanced)
const shownFields = (section) =>
  section.fields.filter((f) => !f.advanced || advancedOpen[section.key])
const sourceOf = (s) => (s.key === 'paste' || s.key === 'chat' ? s.key : 'admin')
const CHAT_PREFIX = 'chat_'
let chatRaw = {}
const form = reactive({ ...adminSettings.values })
const ready = reactive({})
const errors = reactive({})
const saved = reactive({})
const saving = ref('')
const loading = reactive({})
function payload(section) {
  return Object.fromEntries(section.fields.map((f) => [f.key, form[f.key]]))
}
function dirty(section) {
  return ready[section.key] && JSON.stringify(payload(section)) !== saved[section.key]
}
// 基线始终是「无改动」；各分组单独保存，避免清掉另一组尚未保存的输入。
useUnsavedGuard(() => JSON.stringify(sections.filter(dirty).map((s) => s.key)))
function hydrate(section, values) {
  for (const field of section.fields) form[field.key] = values[field.key]
  saved[section.key] = JSON.stringify(payload(section))
  ready[section.key] = true
  errors[section.key] = false
}
async function load(source = 'admin') {
  const targets = sections.filter((s) => sourceOf(s) === source)
  targets.forEach((s) => {
    loading[s.key] = true
    errors[s.key] = false
  })
  try {
    let values
    if (source === 'paste') values = await pasteApi.settings()
    else if (source === 'chat') {
      chatRaw = await chatApi.settings()
      // 与剪贴板键名冲突，表单里统一加前缀
      values = Object.fromEntries(Object.entries(chatRaw).map(([k, v]) => [CHAT_PREFIX + k, v]))
    } else values = await loadAdminSettings(true)
    targets.forEach((s) => hydrate(s, values))
  } catch {
    targets.forEach((s) => {
      errors[s.key] = true
    })
  } finally {
    targets.forEach((s) => {
      loading[s.key] = false
    })
  }
}
function update(field, value) {
  form[field.key] = value == null ? null : Math.round(value * (field.factor || 1))
}
async function save(section) {
  if (saving.value || !ready[section.key] || !dirty(section)) return
  const values = payload(section)
  for (const f of section.fields) {
    if (f.text) continue
    const n = values[f.key]
    if (!Number.isInteger(n) || n < (f.min ?? 0) || n > (f.max ?? 1)) {
      ElMessage.error(`请填写有效的${f.label}`)
      return
    }
  }
  if (section.key === 'drop' && values.drop_total_max_mb < values.drop_file_max_mb) {
    ElMessage.error('总上限不能小于单个文件上限')
    return
  }
  saving.value = section.key
  try {
    if (section.key === 'paste') await pasteApi.saveSettings(values)
    else if (section.key === 'chat') {
      // 后端要求 PUT 带齐全部键：以加载值为底，覆盖本组字段
      const body = { ...chatRaw }
      for (const [k, v] of Object.entries(values)) body[k.slice(CHAT_PREFIX.length)] = v
      await chatApi.saveSettings(body)
      chatRaw = body
    } else applyAdminSettings((await settingsApi.update(values)).data)
    saved[section.key] = JSON.stringify(values)
    ElMessage.success('已保存')
  } catch {
    // 请求失败保留输入与未保存状态。
  } finally {
    saving.value = ''
  }
}
async function scrollToSection() {
  const section = sections.find((s) => s.key === route.query.section)
  if (!section) return
  await nextTick()
  layout.value?.querySelector(`#settings-${section.key}`)?.scrollIntoView({ block: 'start' })
}
watch(() => route.query.section, scrollToSection)
onMounted(async () => {
  await Promise.all([load(), load('paste'), load('chat')])
  scrollToSection()
})
</script>

<template>
  <div ref="layout" class="settings-layout">
    <section
      v-for="section in sections"
      :id="`settings-${section.key}`"
      :key="section.key"
      class="settings-panel card"
      :aria-labelledby="`settings-${section.key}-title`"
    >
      <header class="section-head">
        <h2 :id="`settings-${section.key}-title`">{{ section.title }}</h2>
        <p>{{ section.hint }}</p>
      </header>
      <div v-if="errors[section.key]" class="load-error" role="alert">
        加载失败，重试后可编辑。<el-button @click="load(sourceOf(section))">重试</el-button>
      </div>
      <el-form
        novalidate
        v-else-if="ready[section.key]"
        v-loading="loading[section.key]"
        label-position="top"
        :disabled="!ready[section.key] || !!saving"
        @submit.prevent="save(section)"
      >
        <div class="settings-fields">
          <el-form-item v-for="field in shownFields(section)" :key="field.key" :label="field.label">
            <el-switch
              v-if="field.switch"
              v-model="form[field.key]"
              :active-value="1"
              :inactive-value="0"
              :aria-label="field.label"
            />
            <template v-else-if="field.text">
              <el-input
                v-model="form[field.key]"
                type="textarea"
                :rows="5"
                :aria-label="field.label"
                placeholder="ssh-ed25519 AAAA... name"
                spellcheck="false"
              />
              <p v-if="field.tip" class="field-note">{{ field.tip }}</p>
            </template>
            <template v-else>
              <div class="number-field">
                <el-input-number
                  :model-value="
                    form[field.key] == null ? undefined : form[field.key] / (field.factor || 1)
                  "
                  :min="field.min / (field.factor || 1)"
                  :max="field.max / (field.factor || 1)"
                  :precision="field.factor ? undefined : 0"
                  :aria-label="field.label"
                  controls-position="right"
                  @update:model-value="update(field, $event)"
                />
                <span class="unit">{{ field.unit }}</span>
              </div>
              <p v-if="field.tip" class="field-note">{{ field.tip }}</p>
            </template>
          </el-form-item>
        </div>
        <el-button
          v-if="hasAdvanced(section)"
          link
          type="primary"
          class="settings-advanced"
          @click="advancedOpen[section.key] = !advancedOpen[section.key]"
          >{{ advancedOpen[section.key] ? '收起高级' : '高级：入房限流' }}</el-button
        >
        <footer class="settings-footer">
          <span class="save-state" :class="{ 'is-dirty': dirty(section) }">{{
            dirty(section) ? '未保存' : ready[section.key] ? '已保存' : '加载中'
          }}</span>
          <el-button
            :disabled="!dirty(section) || !!saving"
            @click="hydrate(section, JSON.parse(saved[section.key]))"
            >还原</el-button
          >
          <el-button
            type="primary"
            native-type="submit"
            :loading="saving === section.key"
            :disabled="!dirty(section) || !!saving"
            >保存</el-button
          >
        </footer>
      </el-form>
      <div v-else class="settings-loading" role="status" aria-label="加载设置">
        <el-skeleton :rows="4" animated />
      </div>
    </section>
  </div>
</template>

<style scoped>
.settings-layout {
  display: grid;
  gap: 16px;
  width: 100%;
  max-width: 880px;
}
.settings-panel {
  min-width: 0;
  scroll-margin-top: 80px;
}
.section-head {
  border-bottom: 1px solid var(--border);
  padding-bottom: 20px;
  margin-bottom: 24px;
}
.section-head h2 {
  margin: 0 0 8px;
  font-size: 16px;
  font-weight: 600;
}
.section-head p {
  margin: 0;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.7;
}
.settings-fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  column-gap: 32px;
}
.settings-fields :deep(.el-textarea__inner) {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
}
.settings-fields :deep(.el-form-item__content) {
  display: block;
}
.settings-fields :deep(.el-form-item__label) {
  font-size: 13px;
}
.number-field {
  display: flex;
  align-items: center;
  gap: 10px;
}
.number-field .el-input-number {
  width: 156px;
  max-width: 100%;
}
.unit {
  font-size: 12px;
  color: var(--muted);
  white-space: nowrap;
}
.field-note {
  margin: 6px 0 0;
  color: var(--muted);
  line-height: 1.6;
  font-size: 12px;
}
.settings-advanced {
  margin-bottom: 8px;
}
.settings-footer {
  border-top: 1px solid var(--border);
  padding-top: 20px;
  margin-top: 8px;
  display: flex;
  align-items: center;
  gap: 8px;
}
.settings-footer .el-button + .el-button {
  margin-left: 0;
}
.save-state {
  font-size: 12px;
  color: var(--muted);
  margin-right: auto;
}
.save-state.is-dirty {
  color: var(--accent);
}
.load-error {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
  font-size: 13px;
  color: var(--muted);
}
@media (max-width: 900px) {
  .settings-fields {
    column-gap: 16px;
  }
}
@media (min-width: 769px) and (max-width: 900px) {
  .settings-fields {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 768px) {
  .settings-panel {
    padding: 20px;
  }
  .number-field {
    flex-wrap: wrap;
    gap: 4px;
  }
  .number-field .el-input-number {
    width: 100%;
  }
}
@media (max-width: 390px) {
  .settings-fields {
    grid-template-columns: minmax(0, 1fr);
  }
  .number-field {
    flex-wrap: nowrap;
  }
  .number-field .el-input-number {
    width: 156px;
  }
}
</style>
