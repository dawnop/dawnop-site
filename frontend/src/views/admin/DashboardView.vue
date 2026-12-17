<script setup>
import { ref, onMounted } from 'vue'
import {
  Edit,
  Document,
  FolderOpened,
  Link,
  Setting,
  House,
  Collection,
  PriceTag,
  MagicStick,
  Odometer,
  Connection,
  CopyDocument,
  ChatDotRound,
} from '@element-plus/icons-vue'
import { articlesApi, pagesApi } from '../../api'
const stats = ref({})
const loading = ref(false)
const error = ref(false)
const cards = [
  { key: 'articles', label: '文章', to: '/admin/articles' },
  { key: 'drafts', label: '草稿', to: '/admin/articles' },
  { key: 'pages', label: '页面', to: '/admin/pages' },
  { key: 'views', label: '浏览量', to: '/admin/articles' },
]
const publicLinks = [
  { label: '首页', to: '/', icon: House },
  { label: '剪贴板', to: '/paste', icon: CopyDocument },
  { label: '聊天室', to: '/chat', icon: ChatDotRound },
  { label: '组网客户端', to: '/net', icon: Connection },
]
const adminLinks = [
  { label: '写文章', to: '/admin/articles/new', icon: Edit },
  { label: '文章', to: '/admin/articles', icon: Document },
  { label: '页面', to: '/admin/pages', icon: Collection },
  { label: '标签', to: '/admin/tags', icon: PriceTag },
  { label: '可视化', to: '/admin/viz', icon: MagicStick },
  { label: '文件管理', to: '/admin/files', icon: FolderOpened },
  { label: '上传链接', to: '/admin/drops', icon: Link },
  { label: '剪贴板', to: '/admin/pastes', icon: Document },
  { label: '组网', to: '/admin/net', icon: Connection },
  { label: '聊天室', to: '/admin/chat', icon: ChatDotRound },
  { label: '监控', to: '/admin/monitor', icon: Odometer },
  { label: '设置', to: '/admin/settings', icon: Setting },
]
async function load() {
  loading.value = true
  error.value = false
  try {
    const [s, pages] = await Promise.all([articlesApi.stats(), pagesApi.listAll()])
    stats.value = {
      articles: s.data.total,
      drafts: s.data.drafts,
      pages: pages.data.length,
      views: s.data.total_views,
    }
  } catch {
    error.value = true
  } finally {
    loading.value = false
  }
}
onMounted(load)
</script>
<template>
  <div>
    <section class="card features">
      <h2>功能入口</h2>
      <div class="feature-grid">
        <router-link v-for="f in adminLinks" :key="f.to" :to="f.to" class="feature">
          <el-icon><component :is="f.icon" /></el-icon>
          <span class="f-label">{{ f.label }}</span>
        </router-link>
      </div>
      <h3 class="sub">前台</h3>
      <div class="feature-grid">
        <router-link v-for="f in publicLinks" :key="f.to" :to="f.to" class="feature">
          <el-icon><component :is="f.icon" /></el-icon>
          <span class="f-label">{{ f.label }}</span>
        </router-link>
      </div>
    </section>
    <div v-loading="loading" class="stat-grid">
      <router-link v-for="card in cards" :key="card.key" :to="card.to" class="stat-card card">
        <span class="stat-label">{{ card.label }}</span>
        <strong>{{ stats[card.key]?.toLocaleString() ?? '—' }}</strong>
      </router-link>
    </div>
    <p v-if="error" role="alert" class="load-error">
      统计加载失败 <el-button text @click="load">重试</el-button>
    </p>
  </div>
</template>
<style scoped>
.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px;
  margin-bottom: 24px;
}
.stat-card {
  display: flex;
  flex-direction: column;
  gap: 16px;
  text-decoration: none;
  color: var(--fg);
  transition: border-color 0.15s;
}
.stat-card:hover {
  border-color: var(--accent);
}
.stat-label {
  color: var(--muted);
  font-size: 13px;
}
.stat-card strong {
  font-size: 30px;
  line-height: 1.2;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.features {
  margin-bottom: 24px;
}
.features h2 {
  font-size: 14px;
  font-weight: 600;
  margin: 0 0 16px;
}
.feature-grid {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: 8px;
}
.sub {
  font-size: 12px;
  font-weight: 600;
  color: var(--muted);
  margin: 16px 0 8px;
}
.feature {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 76px;
  padding: 0 4px;
  border: 1px solid var(--border);
  border-radius: 6px;
  text-decoration: none;
  color: var(--fg);
  font-size: 13px;
  text-align: center;
}
.feature:hover {
  background: var(--accent-soft);
  color: var(--accent);
  border-color: #bae0ff;
}
.feature .el-icon {
  color: var(--accent);
  font-size: 22px;
}
.f-label {
  max-width: 100%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.load-error {
  color: var(--muted);
  font-size: 13px;
}
@media (max-width: 768px) {
  .feature-grid {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }
  .stat-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px;
  }
  .stat-card strong {
    font-size: 26px;
  }
}
</style>
