<script setup>
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import { Lock } from '@element-plus/icons-vue'
import ToolLayout from '../../components/ToolLayout.vue'
import NickDialog from '../../components/chat/NickDialog.vue'
import EnterRoomDialog from '../../components/chat/EnterRoomDialog.vue'
import { identity } from '../../composables/useChatIdentity'

const route = useRoute()
const enterOpen = ref(false)
// 房间页占满视口高度（消息区自己滚动），列表页走普通文档流
const inRoom = computed(() => route.name === 'chat-room')
const tag = computed(() => (inRoom.value ? identity.tags[route.params.slug] || '' : ''))
</script>

<template>
  <ToolLayout name="聊天室" :class="['chat-shell', { 'chat-shell-room': inRoom }]">
    <template #nav>
      <nav class="chat-nav" aria-label="聊天室">
        <RouterLink to="/chat" class="chat-nav-link">房间</RouterLink>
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
