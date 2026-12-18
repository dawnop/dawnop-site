<script setup>
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { chatAdmin as api } from '../../api/chatApi'
import { confirmDanger } from '../../utils/confirm'
import { fmtBytes } from '../../utils/format'

// 管理端消息里的附件：缩略图、状态、下载、跳文件管理、销毁。URL 只认 http(s)。
defineProps({ atts: { type: Array, default: () => [] } })
const emit = defineEmits(['changed'])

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
  } catch {
    /* 拦截器已提示 */
  }
}
</script>

<template>
  <div v-if="atts?.length" class="cm-atts">
    <div v-for="a in atts" :key="a.id" class="cm-att">
      <!-- 后端对已销毁或对象已不在的附件只回 {id, removed:true}，没有名字和状态 -->
      <span v-if="a.removed && !a.state" class="muted cm-att-info">附件已销毁或不可用</span>
      <template v-else>
        <button
          v-if="a.kind === 'image' && safe(a.thumb_url)"
          type="button"
          class="cm-thumb"
          :aria-label="`查看 ${a.name}`"
          @click="viewImage(a)"
        >
          <img :src="safe(a.thumb_url)" :alt="a.name" referrerpolicy="no-referrer" />
        </button>
        <span v-else class="cm-thumb cm-thumb-file">{{ a.kind === 'image' ? '图' : '文件' }}</span>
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
      </template>
    </div>
  </div>
  <el-image-viewer
    v-if="viewer.show"
    :url-list="viewer.urls"
    hide-on-click-modal
    teleported
    @close="viewer.show = false"
  />
</template>

<style>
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
</style>
