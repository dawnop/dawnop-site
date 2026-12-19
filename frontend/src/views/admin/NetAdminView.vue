<script setup>
// 入网码管理：签发 / 吊销 8 位入网码，查看远程会话并可强制关闭。
// 入网码交给持有者，由客户端 dawnnet remote 公布本机；这里只管发码与管会话。
import { ref, reactive, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { RefreshRight, Plus, MoreFilled } from '@element-plus/icons-vue'
import { netApi } from '../../api'
import { adminSettings, loadAdminSettings } from '../../store/adminSettings'
import { useIsMobile } from '../../composables/useIsMobile'
import { confirmDanger } from '../../utils/confirm'
import { fmtDateTime } from '../../utils/format'
import SettingsForm from '../../components/settings/SettingsForm.vue'
import { net as schema } from '../../settings/schema'
import { useTabQuery } from '../../composables/useTabQuery'
import { useUnsavedGuard } from '../../composables/useUnsavedGuard'

const tab = useTabQuery(['main', 'settings'])
const settingsDirty = ref(false)
useUnsavedGuard(() => (settingsDirty.value ? 'dirty' : ''))
const isMobile = useIsMobile()

const tokens = ref([])
const remotes = ref([])
const loading = ref(true)
// 接口 503 = 远程控制的中继没配，页面只给提示
const unavailable = ref(false)

const STATUS = {
  active: { text: '有效', type: 'primary' },
  expired: { text: '已过期', type: 'info' },
  revoked: { text: '已吊销', type: 'info' },
  exhausted: { text: '次数用完', type: 'warning' },
}
const statusOf = (s) => STATUS[s] || { text: s || '未知', type: 'info' }

const REMOTE_STATUS = {
  active: { text: '在线', type: 'success' },
  stale: { text: '失联', type: 'warning' },
  expired: { text: '已结束', type: 'info' },
}
const remoteStatus = (s) => REMOTE_STATUS[s] || { text: s || '未知', type: 'info' }

// 最后心跳：几秒 / 几分钟前，久了退回日期
function ago(sec) {
  const d = Math.max(0, Math.floor(Date.now() / 1000 - sec))
  if (d < 60) return `${d} 秒前`
  if (d < 3600) return `${Math.floor(d / 60)} 分钟前`
  return fmtDateTime(sec)
}

async function load() {
  loading.value = true
  unavailable.value = false
  // 两组接口分开取；其余错误由拦截器提示
  const [t, r] = await Promise.allSettled([netApi.listTokens(), netApi.listRemotes()])
  const off = (x) => x.status === 'rejected' && x.reason?.response?.status === 503
  if (t.status === 'fulfilled') tokens.value = t.value
  else if (off(t)) unavailable.value = true
  if (r.status === 'fulfilled') remotes.value = r.value
  loading.value = false
}

async function closeRemoteRow(row) {
  const ok = await confirmDanger(`强制关闭远程会话「${row.name}」，客户端随即退出。`, '强制关闭', {
    confirmText: '关闭',
  })
  if (!ok) return
  try {
    await netApi.closeRemote(row.id)
    ElMessage.success('已关闭')
  } catch {
    // 拦截器已提示
  }
  load()
}

async function copy(text, done = '已复制') {
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success(done)
  } catch {
    ElMessage.info('请手动选中复制')
  }
}

// ---- 签发 ----
const creating = ref(false)
const saving = ref(false)
const form = reactive({ note: '', hours: 24, uses: 1 })
async function openCreate() {
  try {
    await loadAdminSettings()
  } catch {
    /* 用本地默认值 */
  }
  form.note = ''
  form.hours = adminSettings.values.net_token_expiry_hours
  form.uses = adminSettings.values.net_token_uses
  creating.value = true
}
async function submitCreate() {
  if (!Number.isInteger(form.hours) || !Number.isInteger(form.uses)) {
    ElMessage.error('请填写有效的有效期与次数')
    return
  }
  saving.value = true
  try {
    const made = await netApi.createToken({
      note: form.note.trim(),
      expires_in_s: form.hours * 3600,
      max_uses: form.uses,
    })
    creating.value = false
    ElMessage.success(`已签发 ${made.token}`)
    await copy(made.token, `已签发并复制 ${made.token}`)
  } catch {
    // 失败提示由 axios 拦截器统一给
  } finally {
    saving.value = false
  }
  load()
}

async function revoke(row) {
  const ok = await confirmDanger(
    `吊销入网码 ${row.token} 后不能再使用，在线会话随即结束。`,
    '吊销入网码',
    { confirmText: '吊销' },
  )
  if (!ok) return
  try {
    await netApi.revokeToken(row.id)
    ElMessage.success('已吊销')
  } catch {
    // 拦截器已提示
  }
  load()
}

function tokenCmd(cmd, row) {
  if (cmd === 'copy') copy(row.token)
  else if (cmd === 'revoke') revoke(row)
}

// 授权公钥为空时，持码机器运行 remote 会被服务端拒绝（见 svc/net.remote_keys）。
const noKeys = computed(
  () =>
    adminSettings.ready &&
    !String(adminSettings.values.net_authorized_keys || '')
      .split('\n')
      .some((l) => l.trim() && !l.trim().startsWith('#')),
)
onMounted(() => {
  load()
  loadAdminSettings().catch(() => {})
})
</script>

<template>
  <div class="net-page">
    <el-tabs v-model="tab">
      <el-tab-pane label="入网码与会话" name="main">
        <el-alert
          v-if="unavailable"
          type="warning"
          :closable="false"
          title="远程控制未配置"
          description="未配置中继（TAILCAT_DERP_HOST / TAILCAT_DERP_PORT）。"
        />
        <template v-else>
          <el-card shadow="never">
            <template #header>
              <div class="toolbar">
                <span class="title">入网码</span>
                <span class="muted tip"
                  >持码者运行 dawnnet remote，管理员用 dawnnet connect 连接</span
                >
                <a href="#" class="defaults-link" @click.prevent="tab = 'settings'"
                  >默认值与授权公钥</a
                >
                <el-button class="tb-refresh" :icon="RefreshRight" @click="load">刷新</el-button>
                <el-button type="primary" :icon="Plus" @click="openCreate">签发入网码</el-button>
              </div>
            </template>

            <el-alert v-if="noKeys" type="warning" show-icon :closable="false" class="keys-note">
              还没有配置授权公钥，持码机器无法运行 remote。
              <a href="#" @click.prevent="tab = 'settings'">去设置</a>
            </el-alert>
            <el-table
              v-if="!isMobile"
              v-loading="loading"
              :data="tokens"
              border
              empty-text="还没有入网码"
            >
              <el-table-column label="入网码" width="140">
                <template #default="{ row }"
                  ><code class="code">{{ row.token }}</code></template
                >
              </el-table-column>
              <el-table-column label="备注" min-width="140" show-overflow-tooltip>
                <template #default="{ row }">
                  <span v-if="row.note">{{ row.note }}</span>
                  <span v-else class="muted">无</span>
                </template>
              </el-table-column>
              <el-table-column label="状态" width="110">
                <template #default="{ row }">
                  <el-tag :type="statusOf(row.status).type" size="small" disable-transitions>{{
                    statusOf(row.status).text
                  }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="已用 / 次数" width="110">
                <template #default="{ row }">{{ row.used }} / {{ row.max_uses }}</template>
              </el-table-column>
              <el-table-column label="过期时间" width="150">
                <template #default="{ row }">{{ fmtDateTime(row.expires_at) }}</template>
              </el-table-column>
              <el-table-column label="创建时间" width="150">
                <template #default="{ row }">{{ fmtDateTime(row.created_at) }}</template>
              </el-table-column>
              <el-table-column label="操作" width="170" fixed="right">
                <template #default="{ row }">
                  <el-button link type="primary" @click="copy(row.token)">复制</el-button>
                  <el-button
                    link
                    type="danger"
                    :disabled="row.status === 'revoked'"
                    @click="revoke(row)"
                    >吊销</el-button
                  >
                </template>
              </el-table-column>
            </el-table>

            <div v-else v-loading="loading" class="m-list">
              <el-empty
                v-if="!tokens.length && !loading"
                description="还没有入网码"
                :image-size="80"
              />
              <div v-for="row in tokens" :key="row.id" class="m-row">
                <div class="m-info">
                  <div class="m-head">
                    <code class="code">{{ row.token }}</code>
                    <el-tag :type="statusOf(row.status).type" size="small" disable-transitions>{{
                      statusOf(row.status).text
                    }}</el-tag>
                  </div>
                  <div v-if="row.note" class="muted m-line">{{ row.note }}</div>
                  <div class="muted m-line">
                    {{ row.used }} / {{ row.max_uses }} 次 · {{ fmtDateTime(row.expires_at) }} 过期
                  </div>
                </div>
                <el-dropdown trigger="click" @command="(c) => tokenCmd(c, row)">
                  <el-button size="small" :icon="MoreFilled" />
                  <template #dropdown>
                    <el-dropdown-menu>
                      <el-dropdown-item command="copy">复制</el-dropdown-item>
                      <el-dropdown-item command="revoke" :disabled="row.status === 'revoked'"
                        >吊销</el-dropdown-item
                      >
                    </el-dropdown-menu>
                  </template>
                </el-dropdown>
              </div>
            </div>
          </el-card>

          <el-card shadow="never" class="remotes">
            <template #header>
              <div class="toolbar">
                <span class="title">远程会话</span>
                <span class="muted tip">共 {{ remotes.length }} 个</span>
              </div>
            </template>
            <el-table
              v-if="!isMobile"
              v-loading="loading"
              :data="remotes"
              border
              empty-text="没有远程会话"
            >
              <el-table-column label="名称" min-width="160" show-overflow-tooltip prop="name" />
              <el-table-column label="入网码" width="110">
                <template #default="{ row }"
                  ><code class="code">{{ row.token_prefix }}…</code></template
                >
              </el-table-column>
              <el-table-column label="创建时间" width="150">
                <template #default="{ row }">{{ fmtDateTime(row.created_at) }}</template>
              </el-table-column>
              <el-table-column label="最后心跳" width="130">
                <template #default="{ row }">{{ ago(row.last_seen) }}</template>
              </el-table-column>
              <el-table-column label="状态" width="90">
                <template #default="{ row }">
                  <el-tag :type="remoteStatus(row.status).type" size="small" disable-transitions>{{
                    remoteStatus(row.status).text
                  }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="110" fixed="right">
                <template #default="{ row }">
                  <el-button link type="danger" @click="closeRemoteRow(row)">强制关闭</el-button>
                </template>
              </el-table-column>
            </el-table>

            <div v-else v-loading="loading" class="m-list">
              <el-empty
                v-if="!remotes.length && !loading"
                description="没有远程会话"
                :image-size="80"
              />
              <div v-for="row in remotes" :key="row.id" class="m-row">
                <div class="m-info">
                  <div class="m-head">
                    <span class="m-label">{{ row.name }}</span>
                    <el-tag
                      :type="remoteStatus(row.status).type"
                      size="small"
                      disable-transitions
                      >{{ remoteStatus(row.status).text }}</el-tag
                    >
                  </div>
                  <div class="muted m-line">
                    <code class="code">{{ row.token_prefix }}…</code> · {{ ago(row.last_seen) }}心跳
                  </div>
                </div>
                <el-button size="small" type="danger" plain @click="closeRemoteRow(row)"
                  >强制关闭</el-button
                >
              </div>
            </div>
          </el-card>
        </template>
      </el-tab-pane>
      <el-tab-pane label="设置" name="settings">
        <SettingsForm bare :schema="schema" @dirty-change="(_id, v) => (settingsDirty = v)" />
      </el-tab-pane>
    </el-tabs>
    <el-dialog
      v-model="creating"
      title="签发入网码"
      :width="isMobile ? '94%' : '460px'"
      @keyup.enter="submitCreate"
    >
      <el-form label-position="top" @submit.prevent="submitCreate">
        <el-form-item label="备注">
          <el-input v-model="form.note" maxlength="100" placeholder="给谁用的（可空）" />
        </el-form-item>
        <el-form-item label="有效期（小时）">
          <el-input-number v-model="form.hours" :min="1" :max="720" :precision="0" />
        </el-form-item>
        <el-form-item label="可用次数">
          <el-input-number v-model="form.uses" :min="1" :max="1000" :precision="0" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="creating = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitCreate">签发并复制</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.net-page {
  display: grid;
  gap: 16px;
}
.toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
}
.title {
  font-weight: 600;
}
.tb-refresh {
  margin-left: auto;
}
.tip {
  font-size: 0.85rem;
}
.muted {
  color: var(--muted);
}
.code {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.9rem;
  letter-spacing: 0.04em;
}
.defaults-link {
  font-size: 13px;
  text-decoration: none;
  white-space: nowrap;
}
.m-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 2px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}
.m-row:last-child {
  border-bottom: none;
}
.m-info {
  flex: 1;
  min-width: 0;
}
.m-head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.m-label {
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.m-line {
  font-size: 0.8rem;
  margin-top: 2px;
  word-break: break-all;
}
@media (max-width: 640px) {
  .tip {
    display: none;
  }
}
.keys-note {
  margin-bottom: 12px;
}
</style>
