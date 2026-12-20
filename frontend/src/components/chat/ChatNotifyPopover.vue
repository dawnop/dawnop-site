<script setup>
import { Bell, MuteNotification } from '@element-plus/icons-vue'

// 聊天室顶栏的消息提醒弹出面板：控制提示音、桌面通知开关与一键测试。
defineProps({
  sound: { type: Boolean, required: true },
  desktop: { type: Boolean, required: true },
  anyEnabled: { type: Boolean, required: true },
  supported: { type: Boolean, required: true },
  permission: { type: String, required: true },
  roomKind: { type: String, default: 'public' },
})

const emit = defineEmits(['toggle-sound', 'toggle-desktop', 'test'])
</script>

<template>
  <el-popover placement="bottom-end" :width="248" trigger="click" popper-class="chat-notify-pop">
    <template #reference>
      <button
        type="button"
        class="notify-btn"
        :class="{ 'is-on': anyEnabled }"
        aria-label="消息提醒"
        title="消息提醒"
      >
        <el-icon>
          <Bell v-if="anyEnabled" />
          <MuteNotification v-else />
        </el-icon>
      </button>
    </template>

    <div class="notify-panel">
      <div class="notify-head">
        <span class="notify-title">消息提醒</span>
        <button type="button" class="notify-test" @click="emit('test')">测试</button>
      </div>

      <div class="notify-row">
        <span>提示音</span>
        <el-switch
          size="small"
          :model-value="sound"
          aria-label="提示音"
          @change="(v) => emit('toggle-sound', Boolean(v))"
        />
      </div>

      <div class="notify-row">
        <span>桌面通知</span>
        <el-switch
          size="small"
          :model-value="desktop"
          :disabled="!supported || permission === 'denied'"
          aria-label="桌面通知"
          @change="(v) => emit('toggle-desktop', Boolean(v))"
        />
      </div>

      <p v-if="!supported" class="notify-hint">当前浏览器不支持桌面通知</p>
      <p v-else-if="permission === 'denied'" class="notify-hint">
        通知权限已被浏览器拦截，请在站点设置中允许
      </p>
      <p v-if="roomKind === 'password'" class="notify-hint">密码房的桌面通知不显示消息正文</p>

      <p class="notify-note">离开当前窗口时将在标签页标题提示未读</p>
    </div>
  </el-popover>
</template>

<style>
.notify-btn {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--muted);
  font-size: 16px;
  cursor: pointer;
}
.notify-btn.is-on {
  color: var(--accent);
}
.notify-btn:hover {
  color: var(--accent);
  background: var(--accent-soft);
}
.chat-notify-pop {
  padding: 12px 14px !important;
}
.notify-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
  font-size: 13px;
  color: var(--fg);
}
.notify-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--border);
}
.notify-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--fg);
}
.notify-test {
  padding: 0;
  border: 0;
  background: none;
  color: var(--accent);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}
.notify-test:hover {
  color: var(--accent-hover);
}
.notify-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.notify-hint {
  margin: 0;
  font-size: 12px;
  line-height: 1.45;
  color: var(--muted);
}
.notify-note {
  margin: 2px 0 0;
  padding-top: 8px;
  border-top: 1px solid var(--border);
  font-size: 12px;
  line-height: 1.45;
  color: var(--muted);
}
</style>
