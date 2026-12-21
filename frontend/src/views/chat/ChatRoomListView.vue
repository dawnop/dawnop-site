<script setup>
import { ref, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { Lock, ArrowRight } from '@element-plus/icons-vue'
import { listRooms, errorStatus } from '../../api/chatApi'
import { useChatDisplay } from '../../composables/useChatDisplay'
import { identity } from '../../composables/useChatIdentity'
import { ago } from '../../utils/chatText'

const router = useRouter()
const display = useChatDisplay()
const rooms = ref([])
const loading = ref(true)
const unavailable = ref(false)
const failed = ref(false)

async function load() {
  loading.value = true
  failed.value = false
  try {
    // 列表只放公开房间；密码房凭密码从顶栏「密码房」进入，分享链接 /chat/<slug> 照旧
    const items = (await listRooms()).items
    // 只有一个公开房间时不必先看列表
    if (items.length === 1) {
      router.replace(display.chatRoute(items[0].slug))
      return
    }
    rooms.value = items
  } catch (e) {
    // 后端回滚到不带聊天的版本时是 404
    if (errorStatus(e) === 404) unavailable.value = true
    else failed.value = true
  } finally {
    loading.value = false
  }
}
onMounted(load)
</script>

<template>
  <section class="rooms" :class="{ 'rooms-compact': display.isCompact.value }">
    <header v-if="display.isCompact.value" class="rooms-compact-head">
      <h1 class="rooms-compact-title">聊天室</h1>
      <div class="rooms-compact-actions">
        <button type="button" class="rooms-compact-btn" @click="display.openEnterRoom?.()">
          <el-icon aria-hidden="true"><Lock /></el-icon>
          <span>密码房</span>
        </button>
        <button
          type="button"
          class="rooms-compact-btn rooms-compact-nick"
          :title="identity.nick ? '修改昵称' : '设置昵称'"
          @click="identity.askNick()"
        >
          <span>{{ identity.nick || '设置昵称' }}</span>
        </button>
        <button
          v-if="!display.isStandalone.value"
          type="button"
          class="rooms-compact-btn"
          @click="display.setCompact(false)"
        >
          完整版
        </button>
      </div>
    </header>
    <h1 v-else class="tool-heading">聊天室</h1>

    <div class="rooms-body">
      <div v-if="loading" class="rooms-list tool-panel" aria-busy="true">
        <el-skeleton v-for="i in 3" :key="i" animated class="room-skel">
          <template #template>
            <el-skeleton-item variant="h3" style="width: 40%" />
            <el-skeleton-item variant="text" style="width: 65%; margin-top: 8px" />
          </template>
        </el-skeleton>
      </div>

      <div v-else-if="unavailable" class="tool-state tool-panel">
        <h2>聊天室暂不可用</h2>
        <p>服务正在维护，请稍后再来。</p>
        <RouterLink to="/">返回首页</RouterLink>
      </div>

      <div v-else-if="failed" class="tool-state tool-panel">
        <h2>房间列表加载失败</h2>
        <el-button @click="load">重试</el-button>
      </div>

      <template v-else>
        <ul class="rooms-list tool-panel">
          <li v-for="r in rooms" :key="r.slug">
            <RouterLink :to="display.chatRoute(r.slug)" class="room-card">
              <div class="room-main">
                <span class="room-name">
                  <el-icon v-if="r.kind === 'password'" aria-hidden="true"><Lock /></el-icon>
                  {{ r.name }}
                  <span v-if="r.state === 'locked'" class="room-chip">已锁定</span>
                </span>
                <span v-if="r.topic" class="room-topic">{{ r.topic }}</span>
              </div>
              <div class="room-side">
                <span v-if="r.kind === 'password'" class="room-meta">需要密码</span>
                <template v-else>
                  <span v-if="r.online" class="room-meta">{{ r.online }} 人在线</span>
                  <span class="room-meta">{{
                    r.last_msg_at ? ago(r.last_msg_at) : '还没有消息'
                  }}</span>
                </template>
              </div>
              <el-icon class="room-go" aria-hidden="true"><ArrowRight /></el-icon>
            </RouterLink>
          </li>
          <li v-if="!rooms.length" class="room-empty">暂时没有公开的房间</li>
        </ul>
      </template>
    </div>
  </section>
</template>

<style>
.tool-page .rooms .tool-heading {
  margin-bottom: var(--tool-heading-gap);
}
/* 紧凑模式下的房间列表顶栏与内容留白 */
.rooms-compact {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.rooms-compact-head {
  flex: none;
  position: sticky;
  top: 0;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 12px;
  background: var(--container);
  border-bottom: 1px solid var(--border);
}
.rooms-compact-title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  line-height: 1.4;
  color: var(--fg);
  white-space: nowrap;
}
.rooms-compact-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.rooms-compact-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 28px;
  padding: 0 9px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--container);
  color: var(--fg);
  font: inherit;
  font-size: 12px;
  line-height: 1;
  white-space: nowrap;
  cursor: pointer;
}
.rooms-compact-btn:hover {
  color: var(--accent);
  border-color: var(--accent);
  background: var(--accent-soft);
}
.rooms-compact-nick {
  max-width: 112px;
}
.rooms-compact-nick span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rooms-compact .rooms-body {
  padding: 12px;
}
.rooms-list {
  list-style: none;
  margin: 0;
  padding: 0;
  overflow: hidden;
}
.rooms-list > li + li {
  border-top: 1px solid var(--border);
}
.room-skel {
  padding: 18px 20px;
  border-top: 1px solid var(--border);
}
.room-skel:first-child {
  border-top: 0;
}
.room-card {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 16px 20px;
  color: var(--fg);
  text-decoration: none;
}
.room-card:hover {
  background: var(--accent-soft);
}
.room-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.room-name {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 15px;
  font-weight: 600;
  overflow-wrap: anywhere;
}
.room-topic {
  font-size: 13px;
  color: var(--muted);
  overflow-wrap: anywhere;
}
.room-chip {
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--el-fill-color);
  color: var(--muted);
  font-size: 11px;
  font-weight: 400;
}
.room-side {
  flex: none;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 3px;
}
.room-meta {
  font-size: 12px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.room-go {
  flex: none;
  color: var(--border-strong);
}
.room-card:hover .room-go {
  color: var(--accent);
}
.room-empty {
  padding: 32px 20px;
  text-align: center;
  color: var(--muted);
  font-size: 14px;
}
@media (max-width: 480px) {
  .room-card {
    padding: 14px 14px;
    gap: 10px;
  }
  .room-go {
    display: none;
  }
}
</style>
