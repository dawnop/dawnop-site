<script setup>
import { ref, watch, computed } from 'vue'
import { Search, Document, ArrowRight, Warning, Delete, Lock } from '@element-plus/icons-vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { listPastes, getPaste, deletePaste, errorText } from '../../api/pasteApi'
import { pasteExcerpt, pasteRowTitle, isPlain } from '../../utils/pasteExcerpt'
import { fmtDateTime, fmtBytes } from '../../utils/format'
import { FORMATS, formatTag, fmtRemaining, getMine, removeMine } from '../../utils/pasteMeta'
const route = useRoute(),
  router = useRouter()
const search = ref(''),
  items = ref([]),
  total = ref(0),
  loading = ref(false),
  error = ref('')
const page = ref(1)
const mine = ref([])
const tabs = [{ value: '', label: '全部' }, ...FORMATS, { value: 'mine', label: '我的' }]
const tab = computed(() => {
  const f = route.query.format
  return typeof f === 'string' && tabs.some((t) => t.value === f) ? f : ''
})
const query = computed(() => (typeof route.query.q === 'string' ? route.query.q : ''))
const isMine = computed(() => tab.value === 'mine')
let revision = 0
async function load() {
  const ticket = ++revision
  loading.value = true
  error.value = ''
  const q = typeof route.query.q === 'string' ? route.query.q : ''
  search.value = q
  if (tab.value === 'mine') {
    // 「我的」只读本机保存的创建凭据，不请求列表。
    mine.value = getMine()
    items.value = []
    total.value = mine.value.length
    loading.value = false
    prune(ticket)
    return
  }
  page.value = Math.max(1, Math.min(1000000, Number(route.query.page) || 1))
  try {
    const result = await listPastes({
      q,
      page: page.value,
      size: 20,
      ...(tab.value ? { format: tab.value } : {}),
    })
    if (ticket !== revision) return
    items.value = result.items
    total.value = result.total
  } catch (e) {
    if (ticket === revision) error.value = errorText(e)
  } finally {
    if (ticket === revision) loading.value = false
  }
}
// 清掉已不存在的本机记录。用现有详情接口带本机删除令牌读取：创建者读取永远不会触发
// 阅后即焚，所以对 burn 帖也安全；只有 404 才当作「不在了」，网络错误不动记录。
async function prune(ticket) {
  const gone = []
  await Promise.all(
    mine.value.slice(0, 50).map(async (entry) => {
      try {
        await getPaste(entry.id, { token: entry.token })
      } catch (e) {
        if (e.response?.status === 404) gone.push(entry.id)
      }
    }),
  )
  if (!gone.length || ticket !== revision) return
  gone.forEach(removeMine)
  mine.value = getMine()
  total.value = mine.value.length
}
function navigate(nextPage = 1) {
  router.push({
    path: '/paste',
    query: {
      ...(tab.value ? { format: tab.value } : {}),
      ...(search.value ? { q: search.value } : {}),
      ...(nextPage > 1 ? { page: nextPage } : {}),
    },
  })
}
function pickTab(value) {
  router.push({ path: '/paste', query: value ? { format: value } : {} })
}
async function removeOwn(entry) {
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
    await deletePaste(entry.id, entry.token)
  } catch (e) {
    // 404：已被删除、已到期或已销毁，本机记录同样应清掉。
    if (e.response?.status !== 404) {
      ElMessage.error(errorText(e))
      return
    }
  }
  removeMine(entry.id)
  mine.value = getMine()
  total.value = mine.value.length
  ElMessage.success('已删除')
}
function clearSearch() {
  search.value = ''
  navigate()
}
watch(() => route.fullPath, load, { immediate: true })
</script>
<template>
  <section class="paste-index">
    <div class="paste-index-head">
      <div class="paste-index-heading">
        <h1 class="tool-heading">{{ query ? '搜索结果' : '公开记录' }}</h1>
        <span v-if="!loading && !error" class="paste-meta">{{ total }} 条</span>
      </div>
      <form v-if="!isMine" class="paste-search" role="search" @submit.prevent="navigate()">
        <el-input
          v-model="search"
          placeholder="搜索内容"
          maxlength="120"
          clearable
          aria-label="搜索剪贴板"
          :prefix-icon="Search"
        />
        <el-button native-type="submit" aria-label="搜索" :icon="ArrowRight" />
      </form>
    </div>
    <div class="paste-tabs paste-filter" role="group" aria-label="格式筛选">
      <button
        v-for="t in tabs"
        :key="t.value"
        type="button"
        :aria-pressed="tab === t.value"
        @click="pickTab(t.value)"
      >
        {{ t.label }}
      </button>
    </div>
    <div v-if="isMine" class="paste-mine">
      <div v-if="!mine.length" class="paste-state tool-state tool-panel">
        <el-icon><Document /></el-icon>
        <h2>本机还没有创建过剪贴板</h2>
        <p>创建时的删除令牌保存在此浏览器里，清除站点数据后将无法再从这里删除。</p>
      </div>
      <ul v-else class="paste-list tool-panel">
        <li v-for="entry in mine" :key="entry.id">
          <div class="paste-row">
            <RouterLink :to="`/paste/${entry.id}`" class="paste-row-main mine-link">
              <h2>{{ entry.title || entry.id }}</h2>
              <div class="paste-row-meta paste-meta">
                <time>{{ fmtDateTime(entry.created_at * 1000) }}</time>
              </div>
            </RouterLink>
            <el-button text type="danger" :icon="Delete" aria-label="删除" @click="removeOwn(entry)"
              >删除</el-button
            >
          </div>
        </li>
      </ul>
    </div>
    <div v-else-if="error" class="paste-state tool-state tool-panel" role="alert">
      <el-icon><Warning /></el-icon>
      <p>{{ error }}</p>
      <el-button @click="load">重试</el-button>
    </div>
    <div v-else-if="loading" class="paste-skeleton" aria-label="加载中" aria-busy="true">
      <el-skeleton v-for="n in 4" :key="n" animated>
        <template #template
          ><el-skeleton-item variant="h3" /><el-skeleton-item variant="text" /><el-skeleton-item
            variant="text"
        /></template>
      </el-skeleton>
    </div>
    <div v-else-if="!items.length" class="paste-state tool-state tool-panel">
      <el-icon><component :is="query ? Search : Document" /></el-icon>
      <h2>{{ query ? '没有找到内容' : '还没有内容' }}</h2>
      <el-button v-if="query" @click="clearSearch">清除搜索</el-button>
      <RouterLink v-else to="/paste/new"
        >新建剪贴板 <el-icon><ArrowRight /></el-icon
      ></RouterLink>
    </div>
    <ul v-else class="paste-list tool-panel">
      <li v-for="item in items" :key="item.id">
        <RouterLink :to="`/paste/${item.id}`" class="paste-row">
          <div class="paste-row-main">
            <h2>{{ pasteRowTitle(item) }}</h2>
            <p :class="{ 'is-pre': isPlain(item) }">{{ pasteExcerpt(item) }}</p>
            <div class="paste-row-meta paste-meta">
              <time :datetime="new Date(item.created_at * 1000).toISOString()">{{
                fmtDateTime(item.created_at * 1000)
              }}</time>
              <span class="row-tag">{{ formatTag(item) }}</span>
              <span v-if="item.has_password" class="row-tag is-lock"
                ><el-icon><Lock /></el-icon> 需密码</span
              >
              <span>{{ fmtBytes(item.size_bytes) }}</span>
              <span>{{ fmtRemaining(item.expires_at) }}</span>
            </div>
          </div>
          <el-icon class="paste-row-arrow"><ArrowRight /></el-icon>
        </RouterLink>
      </li>
    </ul>
    <el-pagination
      v-if="!isMine && !error && !loading && total > 20"
      class="paste-pagination"
      background
      :total="total"
      :current-page="page"
      :page-size="20"
      :pager-count="5"
      layout="prev, pager, next"
      @current-change="navigate"
    />
  </section>
</template>
<style scoped>
.paste-filter {
  margin-bottom: 16px;
}
.row-tag {
  padding: 0 8px;
  border-radius: 10px;
  background: var(--accent-soft);
  color: var(--accent);
}
.row-tag.is-lock {
  display: inline-flex;
  align-items: center;
  gap: 3px;
}
.mine-link {
  color: inherit;
  text-decoration: none;
}
.paste-index {
  width: 100%;
}
.paste-index-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 16px;
  margin-bottom: var(--tool-heading-gap);
}
.paste-index-heading {
  display: flex;
  align-items: baseline;
  gap: 14px;
  flex-shrink: 0;
}
.paste-search {
  display: flex;
  align-items: center;
  width: 300px;
  min-width: 0;
  background: var(--container);
  border: 1px solid var(--border-strong);
  border-radius: var(--el-border-radius-base);
}
.paste-search:focus-within {
  border-color: var(--accent);
}
.paste-search :deep(.el-input__wrapper) {
  box-shadow: none;
  background: transparent;
  padding-left: 12px;
}
.paste-search .el-button {
  border: 0;
  margin: 3px;
  width: 30px;
  padding: 0;
  color: var(--muted);
}
.paste-search .el-button:hover {
  color: var(--accent);
  background: var(--el-color-primary-light-9);
}
.paste-list {
  list-style: none;
  padding: 0 var(--tool-panel-padding);
  margin: 0;
}
.paste-list > li:last-child {
  border-bottom: 0;
}
.paste-row {
  display: flex;
  gap: 16px;
  align-items: center;
  padding: 16px 12px;
  margin: 0 -12px;
  color: var(--fg);
  text-decoration: none;
  transition: background 0.15s;
}
.paste-list > li {
  border-bottom: 1px solid var(--border);
}
.paste-row:hover {
  background: var(--el-fill-color-lighter);
}
.paste-row-main {
  flex: 1;
  min-width: 0;
}
.paste-row h2 {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  line-height: 1.5;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.paste-row:hover h2 {
  color: var(--accent);
}
.paste-row p {
  margin: 6px 0 10px;
  font-size: 13px;
  color: var(--muted);
  line-height: 1.7;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
  overflow-wrap: anywhere;
}
.paste-row p.is-pre {
  display: block;
  max-height: calc(3 * 1.7em);
  font:
    12.5px/1.7 ui-monospace,
    SFMono-Regular,
    Consolas,
    monospace;
  white-space: pre;
  text-overflow: ellipsis;
}
.paste-row-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 16px;
}
.paste-row-arrow {
  color: var(--el-text-color-placeholder);
  flex: none;
}
.paste-row:hover .paste-row-arrow {
  color: var(--accent);
}
.paste-skeleton .el-skeleton {
  padding: 16px 0;
  border-top: 1px solid var(--border);
}
.paste-skeleton :deep(.el-skeleton__h3) {
  width: 40%;
  margin-bottom: 16px;
}
.paste-skeleton :deep(.el-skeleton__text:last-child) {
  width: 25%;
  margin-top: 12px;
}
.paste-state a {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.paste-pagination {
  justify-content: center;
  margin-top: 20px;
}
@media (max-width: 600px) {
  .paste-pagination :deep(.el-pager li),
  .paste-pagination :deep(.btn-prev),
  .paste-pagination :deep(.btn-next) {
    min-width: 28px;
    margin: 0 2px;
  }
  .paste-index-head {
    align-items: stretch;
    flex-direction: column;
    gap: 12px;
    margin-bottom: 16px;
  }
  .paste-search {
    width: 100%;
  }
  .paste-row {
    padding-top: 14px;
    padding-bottom: 14px;
    gap: 12px;
  }
  .paste-row h2 {
    font-size: 15px;
  }
}
</style>
