<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { ElMessage } from 'element-plus'
import { RefreshRight } from '@element-plus/icons-vue'
import { chatAdmin as api } from '../../api/chatApi'
import { confirmDanger } from '../../utils/confirm'
import { fmtBytes, fmtDateTime } from '../../utils/format'
import { useIsMobile } from '../../composables/useIsMobile'
import ChatAdminMessages from '../../components/chat/ChatAdminMessages.vue'
import ChatAdminBans from '../../components/chat/ChatAdminBans.vue'
import ChatAdminSettings from '../../components/chat/ChatAdminSettings.vue'

// 聊天室后台：房间 / 消息 / 封禁三个标签页，站长发言框，额度设置卡片。
const isMobile = useIsMobile()
const tab = ref('rooms')
const stats = ref(null)
const rooms = ref([])
const loading = ref(false)
let statTimer = 0

async function loadRooms() {
  loading.value = true
  try {
    rooms.value = (await api.rooms()).items
  } catch {
    /* 拦截器已提示 */
  } finally {
    loading.value = false
  }
}
async function loadStats() {
  try {
    stats.value = await api.stats()
  } catch {
    /* 同上 */
  }
}
function reload() {
  loadRooms()
  loadStats()
}
onMounted(() => {
  reload()
  statTimer = setInterval(loadStats, 30000)
})
onBeforeUnmount(() => clearInterval(statTimer))

const statLine = computed(() => {
  const s = stats.value
  if (!s) return ''
  const parts = [`今日 ${s.today_messages} 条`]
  if (s.waiters !== null && s.waiters !== undefined) parts.push(`在线 ${s.waiters}`)
  parts.push(`共 ${s.messages} 条 · ${fmtBytes(s.bytes)}`, `${s.rooms} 个房间`)
  if (s.bans_active) parts.push(`${s.bans_active} 个有效封禁`)
  return parts.join(' · ')
})

// ---- 房间 ----
const dialog = ref(false)
const editing = ref(null) // 正在编辑的房间；null = 新建
const saving = ref(false)
const blank = () => ({
  slug: '',
  name: '',
  topic: '',
  listed: true,
  slowmode_s: 3,
  retention_days: null,
  max_messages: null,
  allow_links: true,
  sort_order: 0,
})
const form = ref(blank())

function openCreate() {
  editing.value = null
  form.value = blank()
  dialog.value = true
}
function openEdit(r) {
  editing.value = r
  form.value = {
    slug: r.slug,
    name: r.name,
    topic: r.topic,
    listed: r.listed,
    slowmode_s: r.slowmode_s,
    retention_days: r.retention_days,
    max_messages: r.max_messages,
    allow_links: r.allow_links,
    sort_order: r.sort_order,
  }
  dialog.value = true
}
async function save() {
  const f = form.value
  if (!f.name.trim() || (!editing.value && !f.slug.trim())) {
    ElMessage.warning('请填写名称和 slug')
    return
  }
  saving.value = true
  try {
    const body = { ...f, name: f.name.trim(), topic: f.topic.trim() }
    if (editing.value) {
      delete body.slug
      await api.updateRoom(editing.value.id, body)
    } else {
      body.slug = body.slug.trim()
      await api.createRoom(body)
    }
    ElMessage.success('已保存')
    dialog.value = false
    reload()
  } catch {
    /* 拦截器已提示 */
  } finally {
    saving.value = false
  }
}
async function toggleLock(r) {
  const locking = r.state !== 'locked'
  try {
    await api.lockRoom(r.id, locking)
    ElMessage.success(locking ? '已锁定，访客只能阅读' : '已解锁')
    reload()
  } catch {
    /* 同上 */
  }
}
async function purge(r) {
  const ok = await confirmDanger(`清空「${r.name}」里的全部消息？此操作不可撤销。`, '清空房间', {
    confirmText: '清空',
  })
  if (!ok) return
  try {
    const { deleted } = await api.purgeRoom(r.id)
    ElMessage.success(`已清空 ${deleted} 条`)
    reload()
  } catch {
    /* 同上 */
  }
}
async function remove(r) {
  const ok = await confirmDanger(`删除房间「${r.name}」及其全部消息？此操作不可撤销。`, '删除房间')
  if (!ok) return
  try {
    await api.deleteRoom(r.id)
    ElMessage.success('已删除')
    reload()
  } catch {
    /* 默认房间 409 等，拦截器已提示 */
  }
}

// ---- 站长发言 ----
const sayRoom = ref('')
const sayText = ref('')
const saying = ref(false)
const openRooms = computed(() => rooms.value.filter((r) => r.kind === 'public'))
async function say() {
  const text = sayText.value.trim()
  if (!text) return
  const id = sayRoom.value || openRooms.value[0]?.id
  if (!id) return
  saying.value = true
  try {
    await api.say(id, text)
    sayText.value = ''
    ElMessage.success('已发送')
    reload()
  } catch {
    /* 同上 */
  } finally {
    saying.value = false
  }
}
</script>

<template>
  <div class="chat-admin">
    <el-card shadow="never">
      <div class="ca-bar">
        <span class="muted ca-stat">{{ statLine }}</span>
        <RouterLink to="/chat" class="ca-open" target="_blank">打开聊天室</RouterLink>
        <el-button :icon="RefreshRight" @click="reload">刷新</el-button>
      </div>
      <el-tabs v-model="tab" @tab-change="loadStats">
        <el-tab-pane label="房间" name="rooms">
          <div class="ca-tools">
            <el-button type="primary" @click="openCreate">新建房间</el-button>
          </div>
          <el-table v-loading="loading" :data="rooms" border empty-text="还没有房间">
            <el-table-column label="名称" min-width="150" show-overflow-tooltip>
              <template #default="{ row }">{{ row.name }}</template>
            </el-table-column>
            <el-table-column prop="slug" label="slug" width="110" show-overflow-tooltip />
            <el-table-column label="类型" width="72">
              <template #default="{ row }">{{
                row.kind === 'password' ? '密码' : '公开'
              }}</template>
            </el-table-column>
            <el-table-column label="列表" width="62">
              <template #default="{ row }">{{ row.listed ? '是' : '否' }}</template>
            </el-table-column>
            <el-table-column label="状态" width="78">
              <template #default="{ row }">
                <el-tag
                  :type="row.state === 'locked' ? 'warning' : 'success'"
                  size="small"
                  disable-transitions
                  >{{ row.state === 'locked' ? '已锁定' : '开放' }}</el-tag
                >
              </template>
            </el-table-column>
            <el-table-column label="慢速" width="68">
              <template #default="{ row }">{{ row.slowmode_s }}s</template>
            </el-table-column>
            <el-table-column label="消息" width="84">
              <template #default="{ row }">{{ row.messages }}</template>
            </el-table-column>
            <el-table-column label="今日" width="68" prop="today_messages" />
            <el-table-column label="最近发言" width="156">
              <template #default="{ row }">{{ fmtDateTime(row.last_msg_at) }}</template>
            </el-table-column>
            <el-table-column label="操作" width="230" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
                <el-button link type="primary" @click="toggleLock(row)">
                  {{ row.state === 'locked' ? '解锁' : '锁定' }}
                </el-button>
                <el-button link type="primary" @click="purge(row)">清空</el-button>
                <el-button
                  link
                  type="danger"
                  :disabled="row.slug === 'board'"
                  :title="row.slug === 'board' ? '默认房间不能删除，可以锁定或清空' : ''"
                  @click="remove(row)"
                  >删除</el-button
                >
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <el-tab-pane label="消息" name="messages" lazy>
          <ChatAdminMessages :rooms="rooms" @changed="loadStats" />
        </el-tab-pane>

        <el-tab-pane
          :label="stats?.bans_active ? `封禁 ${stats.bans_active}` : '封禁'"
          name="bans"
          lazy
        >
          <ChatAdminBans @changed="loadStats" />
        </el-tab-pane>
      </el-tabs>
    </el-card>

    <el-card shadow="never" class="ca-say">
      <form class="say-row" @submit.prevent="say">
        <span class="say-label">站长发言</span>
        <el-select
          v-model="sayRoom"
          aria-label="发言的房间"
          :placeholder="openRooms[0]?.name || '房间'"
          class="say-room"
        >
          <el-option v-for="r in openRooms" :key="r.id" :label="r.name" :value="r.id" />
        </el-select>
        <el-input
          v-model="sayText"
          maxlength="1000"
          placeholder="以「站长」身份发言，不受慢速与额度限制"
          aria-label="站长发言内容"
          class="say-text"
        />
        <el-button type="primary" native-type="submit" :loading="saying" :disabled="!sayText.trim()"
          >发送</el-button
        >
      </form>
    </el-card>

    <ChatAdminSettings />

    <el-dialog
      v-model="dialog"
      :title="editing ? `编辑房间：${editing.name}` : '新建房间'"
      :width="isMobile ? '94%' : '520px'"
    >
      <el-form :model="form" label-width="104px" :label-position="isMobile ? 'top' : 'right'">
        <el-form-item v-if="!editing" label="slug">
          <el-input v-model="form.slug" maxlength="32" placeholder="地址里的名字，如 dawn" />
        </el-form-item>
        <el-form-item label="名称">
          <el-input v-model="form.name" maxlength="40" />
        </el-form-item>
        <el-form-item label="话题">
          <el-input v-model="form.topic" maxlength="120" />
        </el-form-item>
        <el-form-item label="显示在列表">
          <el-switch v-model="form.listed" />
        </el-form-item>
        <el-form-item label="允许链接">
          <el-switch v-model="form.allow_links" />
        </el-form-item>
        <el-form-item label="慢速（秒）">
          <el-input-number v-model="form.slowmode_s" :min="0" :max="3600" />
        </el-form-item>
        <el-form-item label="保留天数">
          <el-input-number
            v-model="form.retention_days"
            :min="0"
            :max="3650"
            :value-on-clear="null"
            placeholder="默认"
          />
          <span class="field-hint">留空用全局默认，0 = 不限</span>
        </el-form-item>
        <el-form-item label="消息上限">
          <el-input-number
            v-model="form.max_messages"
            :min="0"
            :max="1000000"
            :value-on-clear="null"
            placeholder="默认"
          />
          <span class="field-hint">留空用全局默认，0 = 不限</span>
        </el-form-item>
        <el-form-item label="排序">
          <el-input-number v-model="form.sort_order" :min="-1000" :max="1000" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style>
.chat-admin > .el-card + .el-card {
  margin-top: 16px;
}
.chat-admin .muted {
  color: var(--muted);
}
.ca-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 14px;
  margin-bottom: 4px;
}
.ca-stat {
  flex: 1;
  min-width: 0;
  font-size: 0.85rem;
  font-variant-numeric: tabular-nums;
}
.ca-open {
  font-size: 13px;
  color: var(--accent);
  text-decoration: none;
}
.ca-tools {
  margin-bottom: 12px;
}
.field-hint {
  margin-left: 10px;
  font-size: 12px;
  color: var(--muted);
}
.say-row {
  display: flex;
  align-items: center;
  gap: 10px;
}
.say-label {
  flex: none;
  font-size: 14px;
  font-weight: 600;
}
.say-room {
  flex: none;
  width: 160px;
}
.say-text {
  flex: 1;
  min-width: 0;
}
@media (max-width: 768px) {
  .say-row {
    flex-wrap: wrap;
  }
  .say-room,
  .say-text {
    flex: 1 1 100%;
    width: auto;
  }
}
</style>
