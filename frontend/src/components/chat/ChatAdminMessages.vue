<script setup>
import { ref, watch, onMounted, onBeforeUnmount } from 'vue'
import { ElMessage } from 'element-plus'
import { chatAdmin as api } from '../../api/chatApi'
import { confirmDanger } from '../../utils/confirm'
import { fmtDateTime, fmtBytes } from '../../utils/format'
import { useIsMobile } from '../../composables/useIsMobile'
import ListPager from '../ListPager.vue'
import AdminCardList from '../AdminCardList.vue'
import RowActions from '../RowActions.vue'

// 消息标签页：筛选、撤回、删除（均可批量）、封禁。管理端列表不做实时，手动刷新加一个 10 秒自动刷新开关。
defineProps({ rooms: { type: Array, default: () => [] } })
const emit = defineEmits(['changed'])
const isMobile = useIsMobile()

const SIZE = 20
const items = ref([])
const total = ref(0)
const page = ref(1)
const loading = ref(false)
const selection = ref([])
const f = ref({ room: '', q: '', source: '', member: '', state: 'all', att: 'all' })
const auto = ref(false)
let timer = 0

async function load() {
  loading.value = true
  try {
    const p = { page: page.value, size: SIZE }
    for (const k of ['room', 'q', 'source', 'member']) if (f.value[k]) p[k] = f.value[k].trim()
    if (f.value.att === '1') p.has_attachments = 1
    const st = f.value.state
    if (st === 'live') p.deleted = 0
    else if (st === 'recalled') Object.assign(p, { deleted: 1, hidden: 0 })
    else if (st === 'hidden') p.hidden = 1
    const r = await api.messages(p)
    items.value = r.items
    total.value = r.total
    if (!r.items.length && page.value > 1) {
      page.value--
      return load()
    }
  } catch {
    /* 拦截器已提示 */
  } finally {
    loading.value = false
  }
}
function filter() {
  page.value = 1
  load()
}
function goPage(p) {
  page.value = p
  load()
}
function onSource(row) {
  f.value.source = row.source_short
  filter()
}
onMounted(load)
watch(auto, (on) => {
  clearInterval(timer)
  if (on) timer = setInterval(() => !document.hidden && load(), 10000)
})
onBeforeUnmount(() => clearInterval(timer))

async function recall(ids) {
  if (!ids.length) return
  const ok = await confirmDanger(
    `撤回 ${ids.length} 条消息？访客端会显示“消息已撤回”。`,
    '撤回消息',
  )
  if (!ok) return
  try {
    const { recalled } = await api.recallMessages(ids)
    ElMessage.success(`已撤回 ${recalled} 条`)
    emit('changed')
    load()
  } catch {
    /* 拦截器已提示 */
  }
}
async function del(ids) {
  if (!ids.length) return
  const ok = await confirmDanger(
    `删除 ${ids.length} 条消息？访客端会直接消失，原文仅你可见。`,
    '删除消息',
  )
  if (!ok) return
  try {
    const { deleted } = await api.deleteMessages(ids)
    ElMessage.success(`已删除 ${deleted} 条`)
    emit('changed')
    load()
  } catch {
    /* 同上 */
  }
}

// ---- 封禁 ----
const banning = ref(null)
const ban = ref({ scope: 'source', room: 'this', hours: 24, reason: '', delete_recent: true })
const busy = ref(false)
function openBan(row, scope) {
  banning.value = row
  ban.value = { scope, room: 'this', hours: 24, reason: '', delete_recent: true }
}
async function doBan() {
  busy.value = true
  try {
    await api.ban({ message_id: banning.value.id, ...ban.value })
    ElMessage.success('已封禁')
    banning.value = null
    emit('changed')
    load()
  } catch {
    /* 同上 */
  } finally {
    busy.value = false
  }
}
const HOURS = [
  { label: '1 小时', value: 1 },
  { label: '24 小时', value: 24 },
  { label: '7 天', value: 168 },
  { label: '30 天', value: 720 },
  { label: '永久', value: 0 },
]
// 移动端卡片的「⋯」菜单，与桌面操作列一致
function msgActions(row) {
  const human = row.kind !== 'admin'
  return [
    { label: '撤回', type: 'warning', disabled: row.deleted, onClick: () => recall([row.id]) },
    { label: '删除', type: 'danger', disabled: row.hidden, onClick: () => del([row.id]) },
    { label: '封来源', hidden: !human, divided: true, onClick: () => openBan(row, 'source') },
    { label: '封成员', hidden: !human, onClick: () => openBan(row, 'member') },
    { label: '只看此来源', hidden: !human, onClick: () => onSource(row) },
  ]
}
const shown = (row) => (row.deleted ? row.removed_body || '' : row.body)

// ---- 附件 ----
const safe = (u) => (typeof u === 'string' && /^https?:\/\//i.test(u) ? u : '')
const viewer = ref({ show: false, urls: [] })
function viewImage(a) {
  const u = safe(a.view_url) || safe(a.thumb_url)
  if (u) viewer.value = { show: true, urls: [u] }
}
const ATT_STATE = {
  pending: '上传中',
  ready: '未发送',
  linked: '正常',
  removed: '已移除',
  purging: '销毁中',
  gone: '已销毁',
}
// 镜像路径所在目录，供文件管理器定位；路径形如 chat/<房间>/<年月>/<id>-<名字>
function fmDir(a) {
  const p = String(a.fm_path || a.mirror_path || '').replace(/^qiniu:\/\//, '')
  const i = p.lastIndexOf('/')
  return i > 0 ? p.slice(0, i) : ''
}
const fmLink = (a) => ({ path: '/admin/files', query: { path: fmDir(a) } })
async function destroy(a, block) {
  const ok = await confirmDanger(
    block
      ? `立即销毁「${a.name}」并拒收相同内容的文件？对象与文件管理里的镜像都会删除，无法恢复。`
      : `立即销毁「${a.name}」？对象与文件管理里的镜像都会删除，无法恢复。`,
    block ? '销毁并封禁文件' : '销毁附件',
    { confirmText: '销毁' },
  )
  if (!ok) return
  try {
    await api.destroyAttachments([a.id], block)
    ElMessage.success('已销毁')
    emit('changed')
    load()
  } catch {
    /* 拦截器已提示 */
  }
}
</script>

<template>
  <div>
    <div class="cm-filter">
      <el-select
        v-model="f.room"
        aria-label="房间"
        placeholder="全部房间"
        clearable
        @change="filter"
      >
        <el-option v-for="r in rooms" :key="r.id" :label="r.name" :value="r.slug" />
      </el-select>
      <el-input
        v-model="f.q"
        placeholder="正文关键词"
        aria-label="正文关键词"
        maxlength="120"
        clearable
        @keyup.enter="filter"
        @clear="filter"
      />
      <el-input
        v-model="f.source"
        placeholder="来源摘要"
        aria-label="来源摘要"
        clearable
        @keyup.enter="filter"
        @clear="filter"
      />
      <el-select v-model="f.att" aria-label="附件" @change="filter">
        <el-option label="全部消息" value="all" />
        <el-option label="只看带附件" value="1" />
      </el-select>
      <el-select v-model="f.state" aria-label="状态" @change="filter">
        <el-option label="全部状态" value="all" />
        <el-option label="正常" value="live" />
        <el-option label="已撤回" value="recalled" />
        <el-option label="已删除" value="hidden" />
      </el-select>
      <el-button @click="filter">查询</el-button>
      <el-switch v-model="auto" active-text="10 秒自动刷新" />
    </div>

    <el-table
      v-if="!isMobile"
      v-loading="loading"
      :data="items"
      border
      empty-text="没有符合条件的消息"
      @selection-change="(s) => (selection = s)"
    >
      <el-table-column type="selection" width="42" />
      <el-table-column label="时间" width="136">
        <template #default="{ row }">{{ fmtDateTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column prop="room_slug" label="房间" width="86" show-overflow-tooltip />
      <el-table-column label="昵称" width="140" show-overflow-tooltip>
        <template #default="{ row }">
          <el-tag v-if="row.kind === 'admin'" size="small" disable-transitions>站长</el-tag>
          <template v-else
            >{{ row.nick }}<span class="muted"> #{{ row.tag }}</span></template
          >
        </template>
      </el-table-column>
      <el-table-column label="正文" min-width="220">
        <template #default="{ row }">
          <el-tag v-if="row.hidden" type="danger" size="small" disable-transitions>已删除</el-tag>
          <el-tag v-else-if="row.deleted" type="info" size="small" disable-transitions
            >已撤回</el-tag
          >
          <span :class="{ 'cm-gone': row.deleted }">{{ shown(row) }}</span>
          <div v-if="row.attachments?.length" class="cm-atts">
            <div v-for="a in row.attachments" :key="a.id" class="cm-att">
              <button
                v-if="a.kind === 'image' && safe(a.thumb_url)"
                type="button"
                class="cm-thumb"
                :aria-label="`查看 ${a.name}`"
                @click="viewImage(a)"
              >
                <img :src="safe(a.thumb_url)" :alt="a.name" referrerpolicy="no-referrer" />
              </button>
              <span v-else class="cm-thumb cm-thumb-file">{{
                a.kind === 'image' ? '图' : '文件'
              }}</span>
              <div class="cm-att-info">
                <span class="cm-att-name" :title="a.name">{{ a.name }}</span>
                <span class="muted"
                  >{{ fmtBytes(a.size) }} · {{ ATT_STATE[a.state] || a.state || '—'
                  }}<template v-if="a.removed_by"> · {{ a.removed_by }}</template></span
                >
                <span class="cm-att-ops">
                  <a
                    v-if="safe(a.download_url)"
                    :href="safe(a.download_url)"
                    rel="noopener noreferrer"
                    referrerpolicy="no-referrer"
                    >下载</a
                  >
                  <RouterLink v-if="fmDir(a)" :to="fmLink(a)" target="_blank"
                    >在文件管理中打开</RouterLink
                  >
                  <template v-if="a.state !== 'gone'">
                    <button type="button" @click="destroy(a, false)">销毁</button>
                    <button type="button" @click="destroy(a, true)">销毁并封禁</button>
                  </template>
                </span>
              </div>
            </div>
          </div>
        </template>
      </el-table-column>
      <el-table-column label="来源" width="92">
        <template #default="{ row }"
          ><code>{{ row.source_short }}</code></template
        >
      </el-table-column>
      <el-table-column label="操作" :width="isMobile ? 150 : 310" fixed="right">
        <template #default="{ row }">
          <el-button link type="warning" :disabled="row.deleted" @click="recall([row.id])"
            >撤回</el-button
          >
          <el-button link type="danger" :disabled="row.hidden" @click="del([row.id])"
            >删除</el-button
          >
          <template v-if="row.kind !== 'admin'">
            <el-button link type="primary" @click="openBan(row, 'source')">封来源</el-button>
            <el-button link type="primary" @click="openBan(row, 'member')">封成员</el-button>
            <el-button link type="primary" @click="onSource(row)">只看此来源</el-button>
          </template>
        </template>
      </el-table-column>
    </el-table>
    <AdminCardList
      v-else
      v-model:selection="selection"
      selectable
      :items="items"
      :loading="loading"
      empty-text="没有符合条件的消息"
    >
      <template #title="{ row }">
        <el-tag v-if="row.kind === 'admin'" size="small" disable-transitions>站长</el-tag>
        <template v-else
          >{{ row.nick }}<span class="muted"> #{{ row.tag }}</span></template
        >
      </template>
      <template #actions="{ row }">
        <RowActions :actions="msgActions(row)" />
      </template>
      <template #body="{ row }">
        <el-tag v-if="row.hidden" type="danger" size="small" disable-transitions>已删除</el-tag>
        <el-tag v-else-if="row.deleted" type="info" size="small" disable-transitions>已撤回</el-tag>
        <span :class="{ 'cm-gone': row.deleted }">{{ shown(row) }}</span>
      </template>
      <template #meta="{ row }">
        <span>{{ fmtDateTime(row.created_at) }}</span>
        <span>{{ row.room_slug }}</span>
        <code>{{ row.source_short }}</code>
      </template>
    </AdminCardList>

    <el-image-viewer
      v-if="viewer.show"
      :url-list="viewer.urls"
      hide-on-click-modal
      teleported
      @close="viewer.show = false"
    />

    <div class="cm-foot">
      <el-button
        type="warning"
        plain
        :disabled="!selection.length"
        @click="recall(selection.map((r) => r.id))"
        >批量撤回{{ selection.length ? `（${selection.length}）` : '' }}</el-button
      >
      <el-button
        type="danger"
        plain
        :disabled="!selection.length"
        @click="del(selection.map((r) => r.id))"
        >批量删除{{ selection.length ? `（${selection.length}）` : '' }}</el-button
      >
      <span class="muted">共 {{ total }} 条</span>
    </div>
    <ListPager
      :total="total"
      :page-size="SIZE"
      :current-page="page"
      variant="admin"
      :small="isMobile"
      @change="goPage"
    />

    <el-dialog
      :model-value="!!banning"
      title="封禁"
      :width="isMobile ? '94%' : '460px'"
      @close="banning = null"
    >
      <p class="cm-ban-target">
        {{ banning?.nick }} #{{ banning?.tag }}：{{ banning ? shown(banning) : '' }}
      </p>
      <el-form label-width="92px" :label-position="isMobile ? 'top' : 'right'">
        <el-form-item label="封禁对象">
          <el-radio-group v-model="ban.scope">
            <el-radio value="source">此来源</el-radio>
            <el-radio value="member">此成员</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="范围">
          <el-radio-group v-model="ban.room">
            <el-radio value="this">本房间</el-radio>
            <el-radio value="all">全部房间</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="时长">
          <el-select v-model="ban.hours">
            <el-option v-for="h in HOURS" :key="h.value" :label="h.label" :value="h.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="原因">
          <el-input v-model="ban.reason" maxlength="120" placeholder="只有站长能看到" />
        </el-form-item>
        <el-form-item label="清理消息">
          <el-checkbox v-model="ban.delete_recent"
            >同时删除此人近 24 小时的消息（访客端直接消失）</el-checkbox
          >
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="banning = null">取消</el-button>
        <el-button type="danger" :loading="busy" @click="doBan">封禁</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style>
.cm-filter {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 10px;
  margin-bottom: 12px;
}
.cm-filter .el-select {
  width: 130px;
}
.cm-filter .el-input {
  width: 160px;
}
.cm-gone {
  color: var(--muted);
  text-decoration: line-through;
}
.cm-atts {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 6px;
}
.cm-att {
  display: flex;
  gap: 8px;
  align-items: flex-start;
}
.cm-thumb {
  flex: none;
  width: 56px;
  height: 56px;
  padding: 0;
  border: 1px solid var(--border);
  border-radius: 6px;
  overflow: hidden;
  background: var(--el-fill-color-light);
  cursor: zoom-in;
}
.cm-thumb img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.cm-thumb-file {
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  color: var(--muted);
  cursor: default;
}
.cm-att-info {
  display: flex;
  flex-direction: column;
  min-width: 0;
  font-size: 12px;
}
.cm-att-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 24em;
}
.cm-att-ops {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
}
.cm-att-ops a,
.cm-att-ops button {
  padding: 0;
  border: 0;
  background: none;
  color: var(--accent);
  font: inherit;
  cursor: pointer;
}
.cm-foot {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-top: 12px;
}
.cm-ban-target {
  margin: 0 0 14px;
  padding: 8px 10px;
  border-radius: 6px;
  background: var(--el-fill-color-light);
  font-size: 13px;
  overflow-wrap: anywhere;
}
.chat-admin code {
  font-size: 12px;
}
</style>
