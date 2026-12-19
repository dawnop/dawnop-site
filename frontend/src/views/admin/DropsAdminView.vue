<script setup>
// 上传链接（drop）管理：列出全部链接，可吊销或删除。创建入口在文件管理器（文件夹右键 / 工具栏），
// 因为链接总是绑定到某个目录。管理员可随时查看、复制已保存的分享链接。
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { RefreshRight, MoreFilled } from '@element-plus/icons-vue'
import { fmApi } from '../../api'
import { useColWidths } from '../../composables/useColWidths'
import { useIsMobile } from '../../composables/useIsMobile'
import { confirmDanger } from '../../utils/confirm'
import { fmtBytes, fmtDateTime } from '../../utils/format'
import SettingsForm from '../../components/settings/SettingsForm.vue'
import { drop as schema } from '../../settings/schema'
import { useTabQuery } from '../../composables/useTabQuery'
import { useUnsavedGuard } from '../../composables/useUnsavedGuard'

const { colW, onHeaderDrag } = useColWidths('dawnop_colw_drops')
const tab = useTabQuery(['main', 'settings'])
const settingsDirty = ref(false)
useUnsavedGuard(() => (settingsDirty.value ? 'dirty' : ''))
const isMobile = useIsMobile()

const items = ref([])
const loading = ref(true)
const sharing = ref(null)
const shareLink = (row) => `${location.origin}/drop#${row.token}`

async function copyLink(row) {
  try {
    await navigator.clipboard.writeText(shareLink(row))
    ElMessage.success('链接已复制')
  } catch {
    sharing.value = row
    ElMessage.info('请在窗口中手动复制链接')
  }
}

// 状态由后端算（active | expired | revoked | exhausted | dir_missing），这里只管文案与颜色
const STATUS = {
  active: { text: '有效', type: 'primary' },
  expired: { text: '已过期', type: 'info' },
  revoked: { text: '已吊销', type: 'info' },
  exhausted: { text: '额度用完', type: 'warning' },
  dir_missing: { text: '目录已不存在', type: 'danger' },
}
const statusOf = (s) => STATUS[s] || { text: s || '未知', type: 'info' }
const dirText = (rel) => (rel ? `/${rel}` : '/')

async function load() {
  loading.value = true
  try {
    items.value = await fmApi.listDrops()
  } catch {
    /* 拦截器已提示 */
  } finally {
    loading.value = false
  }
}

const nameOf = (row) => (row.label ? `「${row.label}」` : `指向 ${dirText(row.dir)} 的链接`)

async function revoke(row) {
  const ok = await confirmDanger(
    `吊销后${nameOf(row)}立即失效，已上传的文件保留。`,
    '吊销上传链接',
    { confirmText: '吊销' },
  )
  if (!ok) return
  try {
    await fmApi.revokeDrop(row.id)
    ElMessage.success('已吊销')
  } catch {
    // 失败提示由 axios 拦截器统一给
  }
  load()
}

async function remove(row) {
  const ok = await confirmDanger(
    `删除${nameOf(row)}，链接随之失效，已上传的文件保留。`,
    '删除上传链接',
  )
  if (!ok) return
  try {
    await fmApi.deleteDrop(row.id)
    ElMessage.success('已删除')
  } catch {
    // 失败提示由 axios 拦截器统一给
  }
  load()
}

function rowCmd(cmd, row) {
  if (cmd === 'share') sharing.value = row
  else if (cmd === 'copy') copyLink(row)
  else if (cmd === 'revoke') revoke(row)
  else if (cmd === 'delete') remove(row)
}

onMounted(load)
</script>

<template>
  <div>
    <el-tabs v-model="tab">
      <el-tab-pane label="上传链接" name="main">
        <el-card shadow="never">
          <div class="toolbar">
            <span class="muted total">共 {{ items.length }} 个上传链接</span>
            <span class="muted tip">在「文件管理」里右键文件夹即可创建</span>
            <a href="#" class="defaults-link" @click.prevent="tab = 'settings'">默认额度</a>
            <el-button class="tb-refresh" :icon="RefreshRight" @click="load">刷新</el-button>
          </div>

          <el-table
            v-if="!isMobile"
            v-loading="loading"
            :data="items"
            border
            empty-text="还没有上传链接"
            @header-dragend="onHeaderDrag"
          >
            <el-table-column label="标签" :width="colW['标签'] || 160" show-overflow-tooltip>
              <template #default="{ row }">
                <span v-if="row.label">{{ row.label }}</span>
                <span v-else class="muted">未命名</span>
              </template>
            </el-table-column>
            <!-- 目录列不定宽，吃掉剩余空间 -->
            <el-table-column label="目录" :min-width="colW['目录'] || 140" show-overflow-tooltip>
              <template #default="{ row }">{{ dirText(row.dir) }}</template>
            </el-table-column>
            <el-table-column label="状态" :width="colW['状态'] || 110">
              <template #default="{ row }">
                <el-tag :type="statusOf(row.status).type" size="small" disable-transitions>
                  {{ statusOf(row.status).text }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="已用 / 上限" :width="colW['已用 / 上限'] || 170">
              <template #default="{ row }">
                <div class="usage">
                  <span>{{ row.used_files }} / {{ row.max_files }} 个</span>
                  <span class="muted"
                    >{{ fmtBytes(row.used_bytes) }} / {{ fmtBytes(row.max_total_bytes) }}</span
                  >
                </div>
              </template>
            </el-table-column>
            <el-table-column label="过期时间" :width="colW['过期时间'] || 140">
              <template #default="{ row }">{{ fmtDateTime(row.expires_at) }}</template>
            </el-table-column>
            <el-table-column label="创建时间" :width="colW['创建时间'] || 140">
              <template #default="{ row }">{{ fmtDateTime(row.created_at) }}</template>
            </el-table-column>
            <el-table-column label="操作" :width="colW['操作'] || 230" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" @click="sharing = row">查看链接</el-button>
                <el-button
                  link
                  type="primary"
                  :disabled="row.status !== 'active'"
                  @click="copyLink(row)"
                  >复制</el-button
                >
                <el-button
                  link
                  type="primary"
                  :disabled="row.status === 'revoked'"
                  @click="revoke(row)"
                  >吊销</el-button
                >
                <el-button link type="danger" @click="remove(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>

          <!-- 移动端卡片列表 -->
          <div v-else v-loading="loading" class="m-list">
            <el-empty
              v-if="!items.length && !loading"
              description="还没有上传链接"
              :image-size="80"
            />
            <div v-for="row in items" :key="row.id" class="m-row">
              <div class="m-info">
                <div class="m-head">
                  <span class="m-label">{{ row.label || '未命名' }}</span>
                  <el-tag :type="statusOf(row.status).type" size="small" disable-transitions>
                    {{ statusOf(row.status).text }}
                  </el-tag>
                </div>
                <div class="muted m-line">{{ dirText(row.dir) }}</div>
                <div class="muted m-line">
                  {{ row.used_files }} / {{ row.max_files }} 个 · {{ fmtBytes(row.used_bytes) }} /
                  {{ fmtBytes(row.max_total_bytes) }}
                </div>
                <div class="muted m-line">{{ fmtDateTime(row.expires_at) }} 过期</div>
              </div>
              <el-dropdown trigger="click" @command="(c) => rowCmd(c, row)">
                <el-button size="small" :icon="MoreFilled" />
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item command="share">查看链接</el-dropdown-item>
                    <el-dropdown-item command="copy" :disabled="row.status !== 'active'"
                      >复制链接</el-dropdown-item
                    >
                    <el-dropdown-item command="revoke" :disabled="row.status === 'revoked'"
                      >吊销</el-dropdown-item
                    >
                    <el-dropdown-item command="delete" divided>删除</el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
            </div>
          </div>
        </el-card>
      </el-tab-pane>
      <el-tab-pane label="设置" name="settings">
        <SettingsForm bare :schema="schema" @dirty-change="(_id, v) => (settingsDirty = v)" />
      </el-tab-pane>
    </el-tabs>
    <el-dialog
      :model-value="!!sharing"
      title="分享上传链接"
      :width="isMobile ? '94%' : '560px'"
      @close="sharing = null"
    >
      <template v-if="sharing">
        <p>{{ sharing.label || '未命名' }} · {{ dirText(sharing.dir) }}</p>
        <el-alert
          v-if="sharing.status !== 'active'"
          type="warning"
          :closable="false"
          :title="`此链接${statusOf(sharing.status).text}，无法继续上传。`"
          class="share-warning"
        />
        <el-input :model-value="shareLink(sharing)" readonly @focus="$event.target.select()" />
      </template>
      <template #footer>
        <el-button @click="sharing = null">关闭</el-button>
        <el-button
          type="primary"
          :disabled="sharing?.status !== 'active'"
          @click="copyLink(sharing)"
          >复制链接</el-button
        >
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.share-warning {
  margin-bottom: 14px;
}
.share-tip {
  font-size: 12px;
}
.toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
  margin-bottom: 14px;
}
.tb-refresh {
  margin-left: auto;
}
.total,
.tip {
  font-size: 0.85rem;
}
.muted {
  color: var(--muted);
}
.usage {
  display: flex;
  flex-direction: column;
  line-height: 1.5;
}
.usage .muted {
  font-size: 0.8rem;
}

/* 移动端卡片列表 */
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

.defaults-link {
  font-size: 13px;
  text-decoration: none;
  white-space: nowrap;
}
</style>
