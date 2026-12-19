<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import * as api from '../../api/pasteAdminApi'
import { useIsMobile } from '../../composables/useIsMobile'
import { adminSettings, loadAdminSettings } from '../../store/adminSettings'
import ListPager from '../../components/ListPager.vue'
import MarkdownDocument from '../../components/MarkdownDocument.vue'
import PasteCode from '../../components/PasteCode.vue'
import { FORMATS, formatTag } from '../../utils/pasteMeta'
import { pasteRowTitle } from '../../utils/pasteExcerpt'
import { fmtBytes, fmtDateTime } from '../../utils/format'
import SettingsForm from '../../components/settings/SettingsForm.vue'
import { paste as schema } from '../../settings/schema'
import { useTabQuery } from '../../composables/useTabQuery'
import { useUnsavedGuard } from '../../composables/useUnsavedGuard'
const items = ref([]),
  total = ref(0),
  page = ref(1),
  selection = ref([]),
  loading = ref(false),
  busy = ref(false),
  error = ref(false)
const search = ref(''),
  status = ref(''),
  format = ref(''),
  visibility = ref(''),
  burn = ref(''),
  dates = ref(null),
  counts = ref({ count: 0, bytes: 0, expired: 0 })
const view = ref(null),
  mode = ref('预览')
const tab = useTabQuery(['main', 'settings'])
const settingsDirty = ref(false)
useUnsavedGuard(() => (settingsDirty.value ? 'dirty' : ''))
const isMobile = useIsMobile()
const size = computed(() => adminSettings.values.admin_page_size)
const mobileIds = computed({
  get: () => selection.value.map((row) => row.id),
  set: (ids) => {
    selection.value = items.value.filter((row) => ids.includes(row.id))
  },
})
const allSelected = computed({
  get: () => items.value.length > 0 && selection.value.length === items.value.length,
  set: (value) => {
    selection.value = value ? [...items.value] : []
  },
})
function title(row) {
  return pasteRowTitle(row)
}
let revision = 0
async function load() {
  const ticket = ++revision
  loading.value = true
  error.value = false
  selection.value = []
  try {
    await loadAdminSettings().catch(() => {})
    const [result, stats] = await Promise.all([
      api.list({
        page: page.value,
        size: size.value,
        q: search.value,
        status: status.value,
        ...(format.value ? { format: format.value } : {}),
        ...(visibility.value ? { visibility: visibility.value } : {}),
        ...(burn.value !== '' ? { burn: burn.value } : {}),
        ...(dates.value
          ? {
              after: Math.floor(dates.value[0] / 1000),
              before: Math.floor(dates.value[1] / 1000) + 86399,
            }
          : {}),
      }),
      api.stats(),
    ])
    if (ticket !== revision) return
    items.value = result.items
    total.value = result.total
    counts.value = stats
    if (!items.value.length && page.value > 1) {
      page.value--
      return load()
    }
  } catch {
    if (ticket === revision) error.value = true
  } finally {
    if (ticket === revision) loading.value = false
  }
}
function filter() {
  page.value = 1
  load()
}
async function show(item) {
  try {
    const result = await api.detail(item.id)
    mode.value = '预览'
    view.value = result
  } catch {
    /* 统一提示 */
  }
}
async function action(operation, message) {
  if (busy.value) return
  try {
    await ElMessageBox.confirm(message, '剪贴板', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning',
    })
    busy.value = true
    await operation()
    ElMessage.success('已完成')
    await load()
  } catch {
    /* 取消或统一错误提示 */
  } finally {
    busy.value = false
  }
}
function remove(ids) {
  action(() => api.remove(ids), `删除 ${ids.length} 条记录？`)
}
watch(size, () => {
  page.value = 1
})
function goPage(value) {
  page.value = value
  load()
}
onMounted(load)
</script>
<template>
  <div class="pastes-admin">
    <el-tabs v-model="tab">
      <el-tab-pane label="剪贴板" name="main">
        <el-card class="toolbar-card" shadow="never">
          <div class="admin-toolbar">
            <div class="search-controls">
              <el-input
                v-model="search"
                placeholder="搜索"
                aria-label="搜索剪贴板"
                maxlength="120"
                clearable
                @keyup.enter="filter"
              />
              <el-select v-model="status" aria-label="记录状态" placeholder="全部" @change="filter">
                <el-option label="全部" value="" />
                <el-option label="未到期" value="active" />
                <el-option label="已到期" value="expired" />
                <el-option label="永久" value="permanent" />
              </el-select>
              <el-select
                v-model="format"
                aria-label="格式"
                placeholder="全部格式"
                clearable
                @change="filter"
              >
                <el-option v-for="f in FORMATS" :key="f.value" :label="f.label" :value="f.value" />
              </el-select>
              <el-select
                v-model="visibility"
                aria-label="可见性"
                placeholder="全部可见性"
                clearable
                @change="filter"
              >
                <el-option label="公开列表" value="public" />
                <el-option label="仅链接" value="unlisted" />
              </el-select>
              <el-select
                v-model="burn"
                aria-label="阅后即焚"
                placeholder="全部"
                clearable
                @change="filter"
              >
                <el-option label="阅后即焚" :value="1" />
                <el-option label="非阅后即焚" :value="0" />
              </el-select>
              <el-date-picker
                v-model="dates"
                type="daterange"
                start-placeholder="起日"
                end-placeholder="止日"
                range-separator="–"
                format="YYYY-MM-DD"
                @change="filter"
              />
              <el-button @click="filter">搜索</el-button>
            </div>
            <div class="bulk-actions">
              <el-button
                :disabled="!selection.length || busy"
                @click="remove(selection.map((row) => row.id))"
                >删除所选</el-button
              >
              <el-button
                :disabled="!counts.expired || busy"
                @click="action(api.cleanup, '清理所有到期记录？')"
                >清理到期</el-button
              >
            </div>
          </div>
        </el-card>
        <el-card class="list-card" shadow="never">
          <p class="stats">
            {{ counts.count }} 条 · {{ fmtBytes(counts.bytes) }} · {{ counts.expired }} 条到期
          </p>
          <p v-if="error" role="alert">加载失败 <el-button text @click="load">重试</el-button></p>
          <el-table
            v-else-if="!isMobile"
            border
            v-loading="loading"
            :data="items"
            row-key="id"
            @selection-change="selection = $event"
          >
            <el-table-column type="selection" width="44" />
            <el-table-column label="正文" min-width="220"
              ><template #default="{ row }"
                ><el-button link type="primary" class="paste-name" @click="show(row)">{{
                  title(row)
                }}</el-button></template
              ></el-table-column
            >
            <el-table-column label="类型" width="170"
              ><template #default="{ row }"
                ><el-tag size="small" effect="plain">{{ formatTag(row) }}</el-tag>
                <el-tag
                  v-if="row.visibility === 'unlisted'"
                  size="small"
                  type="info"
                  class="row-tag"
                  >仅链接</el-tag
                >
                <el-tag v-if="row.burn_after_read" size="small" type="warning" class="row-tag"
                  >阅后即焚</el-tag
                >
                <el-tag v-if="row.has_password" size="small" type="danger" class="row-tag"
                  >密码</el-tag
                ></template
              ></el-table-column
            >
            <el-table-column label="创建" width="165"
              ><template #default="{ row }">{{
                fmtDateTime(row.created_at * 1000)
              }}</template></el-table-column
            >
            <el-table-column label="到期" width="165"
              ><template #default="{ row }">{{
                row.expires_at ? fmtDateTime(row.expires_at * 1000) : '永久'
              }}</template></el-table-column
            >
            <el-table-column label="大小" width="90"
              ><template #default="{ row }">{{
                fmtBytes(row.size_bytes)
              }}</template></el-table-column
            >
            <el-table-column label="操作" width="150"
              ><template #default="{ row }"
                ><el-button
                  v-if="row.expires_at"
                  link
                  type="primary"
                  :disabled="busy"
                  @click="action(() => api.retain(row.id), '永久保留此记录？')"
                  >保留</el-button
                ><el-button link :disabled="busy" @click="remove([row.id])"
                  >删除</el-button
                ></template
              ></el-table-column
            >
          </el-table>
          <div v-else v-loading="loading" class="mobile-pastes">
            <el-checkbox
              v-if="items.length"
              v-model="allSelected"
              :indeterminate="selection.length > 0 && !allSelected"
              >全选本页</el-checkbox
            >
            <el-empty v-if="!items.length && !loading" description="没有记录" :image-size="64" />
            <el-checkbox-group v-model="mobileIds">
              <article v-for="row in items" :key="row.id" class="mobile-paste">
                <div class="mobile-title">
                  <el-checkbox :value="row.id" :aria-label="`选择 ${title(row)}`" /><el-button
                    link
                    type="primary"
                    class="paste-name"
                    @click="show(row)"
                    >{{ title(row) }}</el-button
                  >
                </div>
                <p class="mobile-meta">
                  {{ formatTag(row) }}{{ row.visibility === 'unlisted' ? ' · 仅链接' : ''
                  }}{{ row.burn_after_read ? ' · 阅后即焚' : ''
                  }}{{ row.has_password ? ' · 密码' : '' }} ·
                  {{ fmtDateTime(row.created_at * 1000) }} ·
                  {{ fmtBytes(row.size_bytes) }}
                </p>
                <div class="mobile-bottom">
                  <span>{{
                    row.expires_at ? `到期 ${fmtDateTime(row.expires_at * 1000)}` : '永久'
                  }}</span>
                  <div>
                    <el-button
                      v-if="row.expires_at"
                      link
                      type="primary"
                      :disabled="busy"
                      @click="action(() => api.retain(row.id), '永久保留此记录？')"
                      >保留</el-button
                    ><el-button link :disabled="busy" @click="remove([row.id])">删除</el-button>
                  </div>
                </div>
              </article>
            </el-checkbox-group>
          </div>
          <ListPager
            :current-page="page"
            :page-size="size"
            :total="total"
            variant="admin"
            :small="isMobile"
            @change="goPage"
          />
        </el-card>
      </el-tab-pane>
      <el-tab-pane label="设置" name="settings">
        <SettingsForm bare :schema="schema" @dirty-change="(_id, v) => (settingsDirty = v)" />
      </el-tab-pane>
    </el-tabs>
    <el-dialog
      :model-value="!!view"
      :title="view?.title || '剪贴板'"
      width="min(880px, 94vw)"
      @close="view = null"
      ><template v-if="view"
        ><el-radio-group v-if="view.format === 'markdown'" v-model="mode" size="small"
          ><el-radio-button label="预览" /><el-radio-button label="原文" /></el-radio-group
        ><MarkdownDocument
          v-if="view.format === 'markdown' && mode === '预览'"
          :source="view.content"
          class="detail"
        />
        <pre v-else-if="view.format === 'markdown'" class="source">{{ view.content }}</pre>
        <PasteCode
          v-else
          class="source-code"
          :source="view.content"
          :language="view.format === 'code' ? view.language || '' : ''"
        /> </template
    ></el-dialog>
  </div>
</template>
<style scoped>
.row-tag {
  margin-left: 4px;
}
.source-code {
  max-height: 60vh;
  overflow: auto;
  border: 1px solid var(--border);
  border-radius: 6px;
}
.admin-toolbar,
.search-controls,
.bulk-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.admin-toolbar {
  align-items: flex-start;
  gap: 16px;
}
.search-controls {
  flex-wrap: wrap;
  min-width: 0;
}
.search-controls .el-input {
  width: 180px;
}
.search-controls .el-select {
  width: 96px;
}
.search-controls :deep(.el-date-editor) {
  width: 232px;
  max-width: 100%;
  flex: 0 1 232px;
  min-width: 0;
}
.bulk-actions {
  margin-left: auto;
  flex-shrink: 0;
}
.stats {
  color: var(--muted);
  margin: 0 0 14px;
  font-size: 13px;
}
.paste-name {
  display: block;
  max-width: 100%;
  white-space: nowrap;
  text-overflow: ellipsis;
  overflow: hidden;
}
.detail,
.source {
  margin-top: 24px;
}
.source {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font:
    13px/1.8 ui-monospace,
    monospace;
}
.el-pagination {
  margin-top: 20px;
  justify-content: flex-end;
}

.toolbar-card {
  margin-bottom: 16px;
}
.admin-toolbar .el-button + .el-button {
  margin-left: 0;
}
.list-card :deep(.el-card__body) {
  padding: 16px;
}
.mobile-paste {
  border-bottom: 1px solid var(--border);
  padding: 16px 0;
}
.mobile-paste:last-child {
  border-bottom: 0;
}
.mobile-title {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.mobile-title .el-checkbox {
  margin-right: 0;
}
.mobile-title .paste-name {
  flex: 1;
  text-align: left;
  min-width: 0;
  font-weight: 500;
}
.mobile-meta {
  font-size: 12px;
  color: var(--muted);
  margin: 6px 0 8px 26px;
}
.mobile-bottom {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
  color: var(--muted);
}
.detail,
.source {
  max-height: 65dvh;
  overflow-y: auto;
}
@media (max-width: 768px) {
  .admin-toolbar {
    flex-wrap: wrap;
    gap: 12px;
  }
  .search-controls {
    flex: 1 1 auto;
  }
  .search-controls .el-input {
    width: 140px;
  }
  .search-controls .el-select {
    width: 88px;
  }
  .toolbar-card :deep(.el-card__body) {
    padding: 14px;
  }
}
</style>
