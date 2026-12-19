<script setup>
import { reactive } from 'vue'
import SettingsForm from '../../components/settings/SettingsForm.vue'
import { admin, files } from '../../settings/schema'
import { useUnsavedGuard } from '../../composables/useUnsavedGuard'

// 跨功能的设置：后台显示与文件。各功能自己的设置在各自页面的「设置」标签里。
const schemas = [admin, files]
const links = [
  { to: '/admin/chat?tab=settings', title: '聊天室', note: '消息、保留、附件、额度、入房防猜' },
  { to: '/admin/pastes?tab=settings', title: '剪贴板', note: '大小、存量与提交额度' },
  { to: '/admin/drops?tab=settings', title: '上传链接', note: '新链接默认值' },
  { to: '/admin/net?tab=settings', title: '远程控制', note: '授权公钥与入网码默认值' },
]
const dirtyMap = reactive({})
// 基线始终是「无改动」；各卡片单独保存，互不清掉对方尚未保存的输入。
useUnsavedGuard(() => JSON.stringify(Object.keys(dirtyMap).filter((k) => dirtyMap[k])))
const onDirty = (id, v) => {
  dirtyMap[id] = v
}
</script>

<template>
  <div class="settings-layout">
    <SettingsForm v-for="s in schemas" :key="s.id" :schema="s" @dirty-change="onDirty" />
    <section class="settings-panel card" aria-labelledby="settings-links-title">
      <header class="links-head">
        <h2 id="settings-links-title">各功能的设置</h2>
        <p>这些设置跟着功能走，在对应页面的「设置」标签里修改。</p>
      </header>
      <ul class="links">
        <li v-for="l in links" :key="l.to">
          <router-link :to="l.to">{{ l.title }}</router-link>
          <span>{{ l.note }}</span>
        </li>
      </ul>
    </section>
  </div>
</template>

<style scoped>
.settings-layout {
  display: grid;
  gap: 16px;
  width: 100%;
  max-width: 880px;
}
.links-head h2 {
  margin: 0 0 8px;
  font-size: 16px;
  font-weight: 600;
}
.links-head p {
  margin: 0 0 12px;
  color: var(--muted);
  font-size: 13px;
}
.links {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 10px;
}
.links li {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 16px;
  font-size: 13px;
}
.links a {
  min-width: 6em;
  font-weight: 600;
}
.links span {
  color: var(--muted);
}
</style>
