<script setup>
import { computed, ref, provide, onMounted, onBeforeUnmount } from 'vue'
import { useRoute } from 'vue-router'
import { Lock } from '@element-plus/icons-vue'
import ToolLayout from '../../components/ToolLayout.vue'
import NickDialog from '../../components/chat/NickDialog.vue'
import EnterRoomDialog from '../../components/chat/EnterRoomDialog.vue'
import { identity } from '../../composables/useChatIdentity'
import { CHAT_DISPLAY_KEY, createChatDisplay } from '../../composables/useChatDisplay'

const route = useRoute()
const enterOpen = ref(false)
// 房间页占满视口高度（消息区自己滚动），列表页走普通文档流
const inRoom = computed(() => route.name === 'chat-room')
const tag = computed(() => (inRoom.value ? identity.tags[route.params.slug] || '' : ''))

const display = createChatDisplay({
  openEnterRoom: () => {
    enterOpen.value = true
  },
})
provide(CHAT_DISPLAY_KEY, display)

// 仅在聊天室路由挂载 PWA manifest 与主题色，离开时清理以免影响博客其他页面
let insertedManifest = null
let insertedThemeColor = null

onMounted(() => {
  if (!document.head.querySelector('link[rel="manifest"]')) {
    const link = document.createElement('link')
    link.rel = 'manifest'
    link.href = '/chat-manifest.json'
    document.head.appendChild(link)
    insertedManifest = link
  }
  if (!document.head.querySelector('meta[name="theme-color"]')) {
    const meta = document.createElement('meta')
    meta.name = 'theme-color'
    meta.content = '#ffffff'
    document.head.appendChild(meta)
    insertedThemeColor = meta
  }
})

onBeforeUnmount(() => {
  insertedManifest?.remove()
  insertedManifest = null
  insertedThemeColor?.remove()
  insertedThemeColor = null
})
</script>

<template>
  <ToolLayout
    name="聊天室"
    :class="[
      'chat-shell',
      { 'chat-shell-room': inRoom, 'chat-shell-compact': display.isCompact.value },
    ]"
  >
    <template #nav>
      <nav class="chat-nav" aria-label="聊天室">
        <RouterLink :to="display.chatRoute()" class="chat-nav-link">房间</RouterLink>
        <button type="button" class="chat-nav-link chat-enter" @click="enterOpen = true">
          <el-icon aria-hidden="true"><Lock /></el-icon>密码房
        </button>
        <button
          type="button"
          class="chat-identity"
          :title="identity.nick ? '修改昵称' : '设置昵称'"
          @click="identity.askNick()"
        >
          <template v-if="identity.nick">
            <span class="chat-identity-nick">{{ identity.nick }}</span>
            <span v-if="tag" class="chat-identity-tag">#{{ tag }}</span>
          </template>
          <span v-else class="chat-identity-nick chat-identity-empty">设置昵称</span>
        </button>
      </nav>
    </template>
    <RouterView v-slot="{ Component, route: r }">
      <component :is="Component" :key="r.params.slug || r.name" />
    </RouterView>
    <NickDialog />
    <EnterRoomDialog v-model="enterOpen" />
  </ToolLayout>
</template>

<style>
.chat-nav {
  display: flex;
  align-items: center;
  gap: 22px;
  min-width: 0;
  font-size: 14px;
}
.chat-nav-link {
  color: var(--muted);
  text-decoration: none;
}
.chat-enter {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 0;
  border: 0;
  background: none;
  font: inherit;
  cursor: pointer;
}
.chat-nav-link:hover,
.chat-nav-link.router-link-exact-active {
  color: var(--accent);
}
.chat-identity {
  display: inline-flex;
  align-items: baseline;
  gap: 4px;
  min-width: 0;
  max-width: 180px;
  padding: 4px 10px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--container);
  color: var(--fg);
  font: inherit;
  font-size: 13px;
  cursor: pointer;
}
.chat-identity:hover {
  border-color: var(--accent);
}
.chat-identity-nick {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.chat-identity-empty {
  color: var(--muted);
}
.chat-identity-tag {
  flex: none;
  color: var(--muted);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.chat-shell .tool-main {
  max-width: 760px;
}
/* 房间页：纵向 flex，消息区 flex:1 自己滚动，输入框贴底；顶栏压到 48px */
.chat-shell-room {
  height: 100dvh;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.chat-shell-room .tool-header {
  flex: none;
}
.chat-shell-room .tool-main {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  padding-bottom: 14px;
}
/* 紧凑小窗或独立应用模式：隐藏站点顶栏，聊天区铺满整个视口 */
.chat-shell-compact {
  height: 100dvh;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.chat-shell-compact .tool-header {
  display: none;
}
.chat-shell-compact .tool-main {
  flex: 1;
  min-height: 0;
  max-width: none;
  padding: 0;
  display: flex;
  flex-direction: column;
}
.chat-shell-compact:not(.chat-shell-room) .tool-main {
  overflow-y: auto;
}
.chat-shell-compact .room.tool-panel {
  border: 0;
  border-radius: 0;
  box-shadow: none;
}
@media (max-width: 760px) {
  .chat-shell-room .tool-header {
    height: 48px;
  }
  .chat-shell-room .tool-main {
    padding: 0;
  }
  .chat-nav {
    gap: 14px;
  }
}
</style>
