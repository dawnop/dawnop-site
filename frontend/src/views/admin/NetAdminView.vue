<script setup>
// 组网管理：签发 / 吊销 8 位入网码，查看已入网设备并可踢出。
// 入网码交给持有者，由客户端换一把设备凭据；这里只管发码与管人。
import { ref, reactive, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { RefreshRight, Plus, MoreFilled } from '@element-plus/icons-vue'
import { netApi } from '../../api'
import { adminSettings, loadAdminSettings } from '../../store/adminSettings'
import { useIsMobile } from '../../composables/useIsMobile'
import { confirmDanger } from '../../utils/confirm'
import { fmtDateTime } from '../../utils/format'

const isMobile = useIsMobile()

const tokens = ref([])
const devices = ref([])
const remotes = ref([])
const loading = ref(true)
// 入网码接口 503 = EasyTier 与中继都没配，页面只给提示；
// 设备（EasyTier）与远程会话（中继）两半各自 503 时只隐藏对应卡片
const unavailable = ref(false)
const devicesOff = ref(false)
const remotesOff = ref(false)

const STATUS = {
  active: { text: '有效', type: 'primary' },
  expired: { text: '已过期', type: 'info' },
  revoked: { text: '已吊销', type: 'info' },
  exhausted: { text: '次数用完', type: 'warning' },
}
const statusOf = (s) => STATUS[s] || { text: s || '未知', type: 'info' }
const deviceStatus = (s) =>
  s === 'active' ? { text: '凭据有效', type: 'primary' } : { text: '凭据已过期', type: 'info' }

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
  // 三组接口分开取：各自被 503 时只关掉自己那一块
  const [t, d, r] = await Promise.allSettled([
    netApi.listTokens(),
    netApi.listDevices(),
    netApi.listRemotes(),
  ])
  const off = (x) => x.status === 'rejected' && x.reason?.response?.status === 503
  // 其余错误由拦截器提示
  if (t.status === 'fulfilled') tokens.value = t.value
  else if (off(t)) unavailable.value = true
  devicesOff.value = off(d)
  remotesOff.value = off(r)
  if (d.status === 'fulfilled') devices.value = d.value
  if (r.status === 'fulfilled') remotes.value = r.value
  loading.value = false
}

async function closeRemoteRow(row) {
  const ok = await confirmDanger(
    `强制关闭远程会话「${row.name}」：它的下一次心跳会收到结束通知，客户端随即退出。`,
    '强制关闭',
    { confirmText: '关闭' },
  )
  if (!ok) return
  try {
    await netApi.closeRemote(row.id)
    ElMessage.success('已关闭')
  } catch {
    // 拦截器已提示
  }
  load()
}

// token 以 XXXX-XXXX 显示，设备按所用入网码的备注标注来源
const noteOfToken = (id) => tokens.value.find((t) => t.id === id)?.note || ''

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
    `吊销入网码 ${row.token} 后不能再用来加入；已入网的设备不受影响，需在下方单独移除。`,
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

async function removeDevice(row) {
  const ok = await confirmDanger(
    `移除设备「${row.name}」：撤销它的凭据（约 5 秒内断线）并删除记录。`,
    '移除设备',
    { confirmText: '移除' },
  )
  if (!ok) return
  try {
    await netApi.deleteDevice(row.id)
    ElMessage.success('已移除')
  } catch (e) {
    // 节点不可达（502/504）时凭据可能仍有效，让管理员明确选择是否只删记录
    const status = e?.response?.status
    if (status === 502 || status === 504) {
      const force = await confirmDanger(
        '组网节点没有响应，凭据未能撤销，设备可能仍能入网。仍要删除记录吗？',
        '节点不可达',
        { confirmText: '仍然删除' },
      )
      if (force) {
        try {
          await netApi.deleteDevice(row.id, true)
          ElMessage.warning('记录已删除，凭据未撤销')
        } catch {
          // 拦截器已提示
        }
      }
    }
  }
  load()
}

const empty = computed(() => !tokens.value.length && !devices.value.length)

function tokenCmd(cmd, row) {
  if (cmd === 'copy') copy(row.token)
  else if (cmd === 'revoke') revoke(row)
}

onMounted(load)
</script>

<template>
  <div class="net-page">
    <el-alert
      v-if="unavailable"
      type="warning"
      :closable="false"
      title="组网功能未配置"
      description="服务器既没有配置 EasyTier（EASYTIER_CLI、EASYTIER_NETWORK_NAME、EASYTIER_PEERS），也没有配置远程控制的中继（TAILCAT_DERP_HOST、TAILCAT_DERP_PORT），入网码、设备与远程会话暂不可用。"
    />
    <template v-else>
      <el-card shadow="never">
        <template #header>
          <div class="toolbar">
            <span class="title">入网码</span>
            <span class="muted tip"
              >持有者用客户端 dawnnet join 换取设备凭据，或 dawnnet remote 公布本机供远程连接</span
            >
            <router-link to="/admin/settings?section=net" class="defaults-link"
              >默认值与授权公钥</router-link
            >
            <el-button class="tb-refresh" :icon="RefreshRight" @click="load">刷新</el-button>
            <el-button type="primary" :icon="Plus" @click="openCreate">签发入网码</el-button>
          </div>
        </template>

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
          <el-empty v-if="!tokens.length && !loading" description="还没有入网码" :image-size="80" />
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

      <el-card v-if="!remotesOff" shadow="never" class="devices">
        <template #header>
          <div class="toolbar">
            <span class="title">远程会话</span>
            <span class="muted tip"
              >用 dawnnet remote 公布的机器；共 {{ remotes.length }} 个，地址不在此显示</span
            >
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
                <el-tag :type="remoteStatus(row.status).type" size="small" disable-transitions>{{
                  remoteStatus(row.status).text
                }}</el-tag>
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

      <el-card v-if="!devicesOff" shadow="never" class="devices">
        <template #header>
          <div class="toolbar">
            <span class="title">已入网设备</span>
            <span class="muted tip">共 {{ devices.length }} 台</span>
          </div>
        </template>
        <el-table
          v-if="!isMobile"
          v-loading="loading"
          :data="devices"
          border
          empty-text="还没有设备入网"
        >
          <el-table-column label="设备名" min-width="160" show-overflow-tooltip prop="name" />
          <el-table-column label="设备 ID" width="150" show-overflow-tooltip>
            <template #default="{ row }"
              ><code class="code">{{ row.device_id.slice(0, 12) }}</code></template
            >
          </el-table-column>
          <el-table-column label="入网码备注" min-width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ noteOfToken(row.token_id) || '-' }}</template>
          </el-table-column>
          <el-table-column label="凭据" width="130">
            <template #default="{ row }">
              <el-tag :type="deviceStatus(row.status).type" size="small" disable-transitions>{{
                deviceStatus(row.status).text
              }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="凭据到期" width="150">
            <template #default="{ row }">{{ fmtDateTime(row.expires_at) }}</template>
          </el-table-column>
          <el-table-column label="加入时间" width="150">
            <template #default="{ row }">{{ fmtDateTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="90" fixed="right">
            <template #default="{ row }">
              <el-button link type="danger" @click="removeDevice(row)">移除</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div v-else v-loading="loading" class="m-list">
          <el-empty
            v-if="!devices.length && !loading"
            description="还没有设备入网"
            :image-size="80"
          />
          <div v-for="row in devices" :key="row.id" class="m-row">
            <div class="m-info">
              <div class="m-head">
                <span class="m-label">{{ row.name }}</span>
                <el-tag :type="deviceStatus(row.status).type" size="small" disable-transitions>{{
                  deviceStatus(row.status).text
                }}</el-tag>
              </div>
              <div class="muted m-line">
                <code class="code">{{ row.device_id.slice(0, 12) }}</code> ·
                {{ fmtDateTime(row.created_at) }} 加入
              </div>
            </div>
            <el-button size="small" type="danger" plain @click="removeDevice(row)">移除</el-button>
          </div>
        </div>
      </el-card>
      <p v-if="empty && !loading" class="muted hint">
        签发入网码后，把它发给要入网的人；他在客户端输入后设备会出现在这里。
      </p>
    </template>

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
.hint {
  font-size: 0.85rem;
  margin: 0;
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
</style>
