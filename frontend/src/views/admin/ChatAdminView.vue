<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { ElMessage } from 'element-plus'
import { RefreshRight, Lock } from '@element-plus/icons-vue'
import { ElMessageBox } from 'element-plus'
import { chatAdmin as api } from '../../api/chatApi'
import { confirmDanger } from '../../utils/confirm'
import { fmtBytes, fmtDateTime } from '../../utils/format'
import { useIsMobile } from '../../composables/useIsMobile'
import ChatAdminMessages from '../../components/chat/ChatAdminMessages.vue'
import ChatAdminBans from '../../components/chat/ChatAdminBans.vue'
import AdminCardList from '../../components/AdminCardList.vue'
import RowActions from '../../components/RowActions.vue'
import SettingsForm from '../../components/settings/SettingsForm.vue'
import { chat as chatSchema } from '../../settings/schema'
import { useTabQuery } from '../../composables/useTabQuery'
import { useUnsavedGuard } from '../../composables/useUnsavedGuard'

// 聊天室后台：房间 / 消息 / 封禁三个标签页，站长发言框。
const isMobile = useIsMobile()
const ATT_MODES = ['关闭', '仅图片', '图片与文件']
const tab = useTabQuery(['rooms', 'messages', 'bans', 'settings'])
const settingsDirty = ref(false)
useUnsavedGuard(() => (settingsDirty.value ? 'dirty' : ''))
const stats = ref(null)
const rooms = ref([])
const loading = ref(false)
let statTimer = 0

async function loadRooms() {
  loading.value = true
  try {
    rooms.value = (await api.rooms()).items
    if (sayRoom.value && !rooms.value.some((r) => r.id === sayRoom.value)) {
      sayRoom.value = ''
    }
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
  kind: 'public',
  password: '',
  slug: '',
  name: '',
  topic: '',
  listed: true,
  slowmode_s: 3,
  retention_days: null,
  max_messages: null,
  allow_links: true,
  attachments: 1,
  sort_order: 0,
})
const form = ref(blank())

// Crockford base32，10 位约 50 位熵，显示为 xxxxx-xxxxx
const B32 = '0123456789abcdefghjkmnpqrstvwxyz'
function randomB32(n) {
  const bytes = new Uint8Array(n)
  crypto.getRandomValues(bytes)
  return [...bytes].map((b) => B32[b % 32]).join('')
}
function genPassword() {
  const s = randomB32(10)
  return `${s.slice(0, 5)}-${s.slice(5)}`
}
const gset = ref({})
function goSettings() {
  dialog.value = false
  tab.value = 'settings'
}
async function loadSettings() {
  try {
    gset.value = await api.settings()
  } catch {
    /* 拦截器已提示 */
  }
}
let listedPassword = false
let slowPublic = 3
let slowPassword = 0
let attPublic = 1
let attPassword = 2
async function openCreate() {
  editing.value = null
  form.value = blank()
  dialog.value = true
  try {
    const st = await api.settings()
    gset.value = st
    listedPassword = !!st.listed_password
    slowPublic = st.slowmode_public ?? 3
    slowPassword = st.slowmode_password ?? 0
    attPublic = st.att_default_public ?? 1
    attPassword = st.att_default_password ?? 2
    form.value.attachments = attPublic
    form.value.slowmode_s = slowPublic
  } catch {
    listedPassword = false
  }
}
function onKind(kind) {
  const f = form.value
  if (kind === 'password') {
    f.listed = listedPassword
    f.slowmode_s = slowPassword
    f.attachments = attPassword
    if (!f.slug) f.slug = 'r-' + randomB32(8)
    if (!f.password) f.password = genPassword()
  } else {
    f.listed = true
    f.slowmode_s = slowPublic
    f.attachments = attPublic
  }
}
function openEdit(r) {
  editing.value = r
  loadSettings()
  form.value = {
    slug: r.slug,
    name: r.name,
    topic: r.topic,
    listed: r.listed,
    slowmode_s: r.slowmode_s,
    retention_days: r.retention_days,
    max_messages: r.max_messages,
    allow_links: r.allow_links,
    attachments: r.attachments ?? 0,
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
      delete body.kind
      delete body.password
      await api.updateRoom(editing.value.id, body)
    } else {
      body.slug = body.slug.trim()
      if (body.kind !== 'password') delete body.password
      await api.createRoom(body)
    }
    ElMessage.success('已保存')
    dialog.value = false
    if (!editing.value && f.kind === 'password') showSecret(body.slug, f.password)
    reload()
  } catch {
    /* 拦截器已提示 */
  } finally {
    saving.value = false
  }
}
// ---- 密码：一次性展示 / 修改 / 去掉 / 请出 ----
const secret = ref(null) // {link, password}
function showSecret(slug, password) {
  secret.value = { link: `${location.origin}/chat/${slug}`, password }
}
async function copy(text) {
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('已复制')
  } catch {
    ElMessage.error('复制失败，请手动选择')
  }
}
const pwDialog = ref(null) // {room, password}
function openPassword(r) {
  pwDialog.value = { room: r, password: genPassword() }
}
async function savePassword() {
  const { room, password } = pwDialog.value
  if (!password.trim()) return
  if (room.kind === 'password') {
    const ok = await confirmDanger('所有人需要输入新密码。', '修改密码', {
      confirmText: '修改',
      danger: false,
    })
    if (!ok) return
  }
  saving.value = true
  try {
    await api.setPassword(room.id, password)
    pwDialog.value = null
    showSecret(room.slug, password)
    reload()
  } catch {
    /* 拦截器已提示 */
  } finally {
    saving.value = false
  }
}
async function evict(r) {
  const ok = await confirmDanger(
    '所有人需要重新输入密码，密码不变。',
    `请出「${r.name}」的所有人`,
    {
      confirmText: '请出',
    },
  )
  if (!ok) return
  try {
    await api.evictRoom(r.id)
    ElMessage.success('已请出')
    reload()
  } catch {
    /* 同上 */
  }
}
async function clearPassword(r) {
  try {
    await ElMessageBox.prompt(
      `去掉密码后，房间里的全部历史消息对任何人可见。输入房间名「${r.name}」确认。`,
      '去掉密码',
      {
        type: 'warning',
        confirmButtonText: '去掉密码',
        cancelButtonText: '取消',
        confirmButtonClass: 'el-button--danger',
        inputValidator: (v) => v === r.name || '房间名不符',
      },
    )
  } catch {
    return
  }
  try {
    await api.setPassword(r.id, null)
    ElMessage.success('已去掉密码')
    reload()
  } catch {
    /* 同上 */
  }
}
const pwdAction = (cmd, r) => ({ password: openPassword, evict, clear: clearPassword })[cmd]?.(r)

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
    /* 失败时拦截器已提示 */
  }
}

// 移动端卡片的「⋯」菜单：与桌面操作列同一批动作、同样的前置条件
function roomActions(r) {
  const pw = r.kind === 'password'
  return [
    { label: '编辑', onClick: () => openEdit(r) },
    { label: r.state === 'locked' ? '解锁' : '锁定', onClick: () => toggleLock(r) },
    { label: '清空', onClick: () => purge(r) },
    {
      label: pw ? '修改密码' : '设置密码',
      onClick: () => pwdAction('password', r),
    },
    { label: '全员请出', hidden: !pw, onClick: () => pwdAction('evict', r) },
    { label: '去掉密码', hidden: !pw, onClick: () => pwdAction('clear', r) },
    {
      label: '删除',
      type: 'danger',
      divided: true,
      onClick: () => remove(r),
    },
  ]
}

// ---- 站长发言 ----
const sayRoom = ref('')
const sayText = ref('')
const saying = ref(false)
// 公开房与密码房均可由站长发言；未手动选择时优先默认公开房，其次首个房间
const defaultSayRoom = computed(
  () => rooms.value.find((r) => r.kind === 'public') || rooms.value[0] || null,
)
const sayRoomLabel = (r) => (r.kind === 'password' ? `${r.name}（密码）` : r.name)
async function say() {
  const text = sayText.value.trim()
  if (!text) return
  const id = sayRoom.value || defaultSayRoom.value?.id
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
          <el-alert
            v-if="gset.att_enabled === 0"
            type="info"
            :closable="false"
            show-icon
            class="ca-att-note"
          >
            附件总开关未开，房间的附件设置暂不生效。
            <a href="#" @click.prevent="tab = 'settings'">去设置</a>
          </el-alert>
          <div class="ca-tools">
            <el-button type="primary" @click="openCreate">新建房间</el-button>
          </div>
          <el-table
            v-if="!isMobile"
            v-loading="loading"
            :data="rooms"
            border
            empty-text="还没有房间"
          >
            <el-table-column label="名称" min-width="150" show-overflow-tooltip>
              <template #default="{ row }">{{ row.name }}</template>
            </el-table-column>
            <el-table-column prop="slug" label="slug" width="110" show-overflow-tooltip />
            <el-table-column label="类型" width="72">
              <template #default="{ row }">
                <span
                  v-if="row.kind === 'password'"
                  class="ca-lock"
                  :title="row.pw_changed_at ? `密码更新于 ${fmtDateTime(row.pw_changed_at)}` : ''"
                  ><el-icon><Lock /></el-icon>密码</span
                >
                <template v-else>公开</template>
              </template>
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
            <el-table-column label="附件" width="76">
              <template #default="{ row }">{{ ATT_MODES[row.attachments ?? 0] }}</template>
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
            <el-table-column label="操作" width="300" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
                <el-button link type="primary" @click="toggleLock(row)">
                  {{ row.state === 'locked' ? '解锁' : '锁定' }}
                </el-button>
                <el-button link type="primary" @click="purge(row)">清空</el-button>
                <el-dropdown class="ca-dd" trigger="click" @command="(c) => pwdAction(c, row)">
                  <el-button link type="primary">密码</el-button>
                  <template #dropdown>
                    <el-dropdown-menu>
                      <el-dropdown-item command="password">{{
                        row.kind === 'password' ? '修改密码' : '设置密码'
                      }}</el-dropdown-item>
                      <el-dropdown-item v-if="row.kind === 'password'" command="evict"
                        >全员请出</el-dropdown-item
                      >
                      <el-dropdown-item v-if="row.kind === 'password'" command="clear"
                        >去掉密码</el-dropdown-item
                      >
                    </el-dropdown-menu>
                  </template>
                </el-dropdown>
                <el-button link type="danger" @click="remove(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
          <AdminCardList v-else :items="rooms" :loading="loading" empty-text="还没有房间">
            <template #title="{ row }">{{ row.name }}</template>
            <template #badge="{ row }">
              <el-tag
                :type="row.state === 'locked' ? 'warning' : 'success'"
                size="small"
                disable-transitions
                >{{ row.state === 'locked' ? '已锁定' : '开放' }}</el-tag
              >
            </template>
            <template #actions="{ row }">
              <RowActions :actions="roomActions(row)" />
            </template>
            <template #meta="{ row }">
              <span>{{ row.slug }}</span>
              <span v-if="row.kind === 'password'" class="ca-lock"
                ><el-icon><Lock /></el-icon>密码</span
              >
              <span v-else>公开</span>
              <span>{{ row.listed ? '列表可见' : '列表隐藏' }}</span>
              <span>慢速 {{ row.slowmode_s }}s</span>
              <span>{{ row.messages }} 条，今日 {{ row.today_messages }}</span>
              <span v-if="row.last_msg_at">最近 {{ fmtDateTime(row.last_msg_at) }}</span>
            </template>
          </AdminCardList>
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

        <el-tab-pane label="设置" name="settings">
          <SettingsForm
            bare
            :schema="chatSchema"
            @dirty-change="(_id, v) => (settingsDirty = v)"
            @saved="loadSettings"
          />
        </el-tab-pane>
      </el-tabs>
    </el-card>

    <el-card shadow="never" class="ca-say">
      <form class="say-row" @submit.prevent="say">
        <span class="say-label">站长发言</span>
        <el-select
          v-model="sayRoom"
          aria-label="发言的房间"
          :placeholder="defaultSayRoom ? sayRoomLabel(defaultSayRoom) : '房间'"
          class="say-room"
        >
          <el-option v-for="r in rooms" :key="r.id" :label="sayRoomLabel(r)" :value="r.id">
            <span class="ca-say-opt">
              <span class="ca-say-opt-name">{{ r.name }}</span>
              <el-tag v-if="r.kind === 'password'" size="small" type="info" effect="plain"
                >密码</el-tag
              >
            </span>
          </el-option>
        </el-select>
        <el-input
          v-model="sayText"
          maxlength="1000"
          placeholder="以「站长」身份发言，不受慢速与额度限制"
          aria-label="站长发言内容"
          class="say-text"
        />
        <el-button
          type="primary"
          native-type="submit"
          :loading="saying"
          :disabled="!sayText.trim() || !(sayRoom || defaultSayRoom)"
          >发送</el-button
        >
      </form>
    </el-card>

    <el-dialog
      v-model="dialog"
      :title="editing ? `编辑房间：${editing.name}` : '新建房间'"
      :width="isMobile ? '94%' : '520px'"
    >
      <el-form :model="form" label-width="104px" :label-position="isMobile ? 'top' : 'right'">
        <el-form-item v-if="!editing" label="类型">
          <el-radio-group v-model="form.kind" @change="onKind">
            <el-radio-button value="public">公开</el-radio-button>
            <el-radio-button value="password">密码</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="!editing && form.kind === 'password'" label="密码">
          <div class="ca-pw">
            <el-input
              v-model="form.password"
              maxlength="128"
              aria-label="房间密码"
              placeholder="至少 8 位，建议用高强度密码，不能与其他房间相同"
            />
            <el-button @click="form.password = genPassword()">生成</el-button>
          </div>
        </el-form-item>
        <el-form-item v-if="!editing" label="slug">
          <div class="ca-pw">
            <el-input v-model="form.slug" maxlength="32" placeholder="地址里的名字，如 dawn" />
            <el-button v-if="form.kind === 'password'" @click="form.slug = 'r-' + randomB32(8)"
              >随机</el-button
            >
          </div>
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
        <el-form-item label="附件">
          <el-radio-group v-model="form.attachments">
            <el-radio-button :value="0">关闭</el-radio-button>
            <el-radio-button :value="1">仅图片</el-radio-button>
            <el-radio-button :value="2">图片与文件</el-radio-button>
          </el-radio-group>
          <span v-if="gset.att_enabled === 0" class="field-hint">
            附件总开关未开，<a href="#" @click.prevent="goSettings">去设置</a>
          </span>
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
            :placeholder="gset.retention_days != null ? `默认 ${gset.retention_days}` : '默认'"
          />
          <span class="field-hint">留空用全局默认，0 = 不限</span>
        </el-form-item>
        <el-form-item label="消息上限">
          <el-input-number
            v-model="form.max_messages"
            :min="0"
            :max="1000000"
            :value-on-clear="null"
            :placeholder="gset.max_messages != null ? `默认 ${gset.max_messages}` : '默认'"
          />
          <span class="field-hint">留空用全局默认，0 = 不限</span>
        </el-form-item>
        <el-form-item label="排序">
          <el-input-number v-model="form.sort_order" :min="-1000" :max="1000" />
          <span class="field-hint">越小越靠前</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog
      :model-value="!!pwDialog"
      :title="pwDialog?.room.kind === 'password' ? '修改密码' : '设置密码'"
      :width="isMobile ? '94%' : '420px'"
      @update:model-value="pwDialog = null"
    >
      <div v-if="pwDialog" class="ca-pw">
        <el-input
          v-model="pwDialog.password"
          maxlength="128"
          aria-label="新密码"
          placeholder="至少 8 位，建议用高强度密码，不能与其他房间相同"
        />
        <el-button @click="pwDialog.password = genPassword()">生成</el-button>
      </div>
      <template #footer>
        <el-button @click="pwDialog = null">取消</el-button>
        <el-button
          type="primary"
          :loading="saving"
          :disabled="!pwDialog?.password.trim()"
          @click="savePassword"
          >保存</el-button
        >
      </template>
    </el-dialog>

    <el-dialog
      :model-value="!!secret"
      title="房间已加密"
      :width="isMobile ? '94%' : '460px'"
      @update:model-value="secret = null"
    >
      <template v-if="secret">
        <p class="ca-secret-tip">链接与密码分开发送。关闭后无法再看到密码。</p>
        <div class="ca-secret">
          <span class="ca-secret-label">链接</span>
          <code>{{ secret.link }}</code>
          <el-button size="small" @click="copy(secret.link)">复制</el-button>
        </div>
        <div class="ca-secret">
          <span class="ca-secret-label">密码</span>
          <code>{{ secret.password }}</code>
          <el-button size="small" @click="copy(secret.password)">复制</el-button>
        </div>
      </template>
      <template #footer>
        <el-button type="primary" @click="secret = null">完成</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style>
.ca-dd {
  margin: 0 12px;
  vertical-align: baseline;
}
.ca-lock {
  display: inline-flex;
  align-items: center;
  gap: 3px;
}
.ca-pw {
  display: flex;
  gap: 8px;
  width: 100%;
}
.ca-secret-tip {
  margin: 0 0 12px;
  font-size: 13px;
  color: var(--muted);
}
.ca-secret {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.ca-secret-label {
  flex: none;
  width: 32px;
  font-size: 13px;
  color: var(--muted);
}
.ca-secret code {
  flex: 1;
  min-width: 0;
  padding: 4px 8px;
  border-radius: 4px;
  background: var(--accent-soft);
  overflow-wrap: anywhere;
}
.chat-admin > .el-card + .el-card {
  margin-top: 16px;
}
.chat-admin .muted {
  color: var(--muted);
}
.ca-att-note {
  margin-bottom: 12px;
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
  width: 180px;
}
.ca-say-opt {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.ca-say-opt-name {
  overflow: hidden;
  text-overflow: ellipsis;
}
.say-text {
  flex: 1;
  min-width: 0;
}
@media (max-width: 768px) {
  .ca-stat {
    flex: 1 1 100%;
  }
  .ca-open {
    margin-right: auto;
  }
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
