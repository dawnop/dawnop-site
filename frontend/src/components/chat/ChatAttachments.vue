<script setup>
import { ref, computed, watch } from 'vue'
import { Document, Download, Picture, WarningFilled } from '@element-plus/icons-vue'
import { fmtBytes } from '../../utils/format'

// 消息里的附件。只渲染服务端给的 http(s) URL；乐观气泡的本地预览（blob:）走单独的 local 字段。
// 图片按服务端宽高先占位，到达不跳动；点开用 el-image-viewer 看 view_url。文件只给下载行。
const props = defineProps({ attachments: { type: Array, default: () => [] } })
const emit = defineEmits(['broken'])

const safe = (u) => (typeof u === 'string' && /^https?:\/\//i.test(u) ? u : '')
const list = computed(() => props.attachments.filter(Boolean))
const images = computed(() => list.value.filter((a) => a.kind === 'image' && !a.removed))
const grid = computed(() => images.value.length > 1)

// 单图占位：长边上限 320，按宽高等比；网格里每格方形
function box(a) {
  if (grid.value || !a.width || !a.height) return {}
  const k = Math.min(1, 320 / Math.max(a.width, a.height))
  return { '--aw': Math.round(a.width * k) + 'px', aspectRatio: `${a.width} / ${a.height}` }
}
const src = (a) => safe(a.thumb_url) || a.local || ''

const viewer = ref({ show: false, urls: [], index: 0 })
function open(a) {
  const urls = []
  let index = 0
  for (const x of images.value) {
    const u = safe(x.view_url) || x.local
    if (!u) continue
    if (x === a) index = urls.length
    urls.push(u)
  }
  if (urls.length) viewer.value = { show: true, urls, index }
}
const broken = ref(new Set())
const failedSrc = new Map() // 记录失败时的 URL，换签拿到新 URL 才清除 broken，避免同 URL 死循环

watch(
  () => list.value.map((a) => [a.id, src(a)]),
  (entries) => {
    const alive = new Set()
    let changed = false
    const next = new Set(broken.value)
    for (const [id, cur] of entries) {
      alive.add(id)
      if (next.has(id) && cur && cur !== failedSrc.get(id)) {
        next.delete(id)
        failedSrc.delete(id)
        changed = true
      }
    }
    for (const id of [...next]) {
      if (!alive.has(id)) {
        next.delete(id)
        failedSrc.delete(id)
        changed = true
      }
    }
    for (const id of [...failedSrc.keys()]) {
      if (!alive.has(id)) failedSrc.delete(id)
    }
    if (changed) broken.value = next
  },
)

function onError(a) {
  const cur = src(a)
  if (cur) failedSrc.set(a.id, cur)
  broken.value = new Set(broken.value).add(a.id)
  if (a.thumb_url) emit('broken', a.id)
}
const typeLabel = (a) => (/\.([A-Za-z0-9]{1,5})$/.exec(a.name || '')?.[1] || '文件').toUpperCase()
</script>

<template>
  <div v-if="list.length" class="atts">
    <div v-if="images.length" class="atts-imgs" :class="{ grid }">
      <button
        v-for="a in images"
        :key="a.id"
        type="button"
        class="att-img"
        :style="box(a)"
        :aria-label="`查看图片 ${a.name}`"
        @click="open(a)"
      >
        <img
          v-if="src(a) && !broken.has(a.id)"
          :src="src(a)"
          :alt="a.name"
          loading="lazy"
          decoding="async"
          referrerpolicy="no-referrer"
          @error="onError(a)"
        />
        <span v-else class="att-img-miss"
          ><el-icon><Picture /></el-icon>加载失败</span
        >
      </button>
    </div>
    <template v-for="a in list" :key="'f' + a.id">
      <div v-if="a.removed" class="att-row att-gone">
        <el-icon><WarningFilled /></el-icon><span>附件已被移除</span>
      </div>
      <a
        v-else-if="a.kind === 'file' && safe(a.download_url)"
        class="att-row"
        :href="safe(a.download_url)"
        rel="noopener noreferrer"
        referrerpolicy="no-referrer"
        :download="a.name"
      >
        <span class="att-ic"
          ><el-icon><Document /></el-icon><i>{{ typeLabel(a) }}</i></span
        >
        <span class="att-meta">
          <span class="att-name">{{ a.name }}</span>
          <span class="att-size">{{ fmtBytes(a.size) }}</span>
        </span>
        <el-icon class="att-dl"><Download /></el-icon>
      </a>
      <div v-else-if="a.kind === 'file'" class="att-row">
        <span class="att-ic"
          ><el-icon><Document /></el-icon
        ></span>
        <span class="att-meta"
          ><span class="att-name">{{ a.name }}</span
          ><span class="att-size">{{ fmtBytes(a.size) }}</span></span
        >
      </div>
    </template>
    <el-image-viewer
      v-if="viewer.show"
      :url-list="viewer.urls"
      :initial-index="viewer.index"
      hide-on-click-modal
      teleported
      @close="viewer.show = false"
    />
  </div>
</template>

<style>
.atts {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-width: min(100%, 340px);
}
.atts-imgs {
  display: flex;
}
.atts-imgs.grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 4px;
  width: min(70vw, 280px);
}
.att-img {
  display: block;
  position: relative;
  padding: 0;
  border: 1px solid var(--border);
  border-radius: 8px;
  overflow: hidden;
  background: var(--el-fill-color-light);
  cursor: zoom-in;
  /* 单图：宽由 --aw 给出，高由 aspect-ratio 推出；无宽高时给个保守方框 */
  width: min(var(--aw, 220px), 70vw);
  max-width: 100%;
  aspect-ratio: 4 / 3;
}
.grid .att-img {
  width: auto;
  aspect-ratio: 1 / 1;
}
.att-img img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.att-img-miss {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  font-size: 12px;
  color: var(--muted);
}
.att-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--container);
  color: var(--fg);
  font-size: 13px;
  text-decoration: none;
  min-width: 0;
}
a.att-row:hover {
  border-color: var(--accent);
}
.att-gone {
  color: var(--muted);
  font-style: italic;
  background: transparent;
  border-style: dashed;
}
.att-ic {
  flex: none;
  display: flex;
  flex-direction: column;
  align-items: center;
  width: 36px;
  font-size: 20px;
  color: var(--accent);
}
.att-ic i {
  font-style: normal;
  font-size: 9px;
  line-height: 1.2;
  font-weight: 600;
}
.att-meta {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.att-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.att-size {
  font-size: 12px;
  color: var(--muted);
}
.att-dl {
  flex: none;
  color: var(--muted);
}
</style>
