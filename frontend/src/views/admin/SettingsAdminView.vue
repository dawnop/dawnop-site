<script setup>
import { ref, reactive, watch, nextTick, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import SettingsForm from '../../components/settings/SettingsForm.vue'
import { admin, files, drop, net, paste, chat } from '../../settings/schema'
import { useUnsavedGuard } from '../../composables/useUnsavedGuard'

const route = useRoute()
const layout = ref(null)
const schemas = [admin, files, drop, net, paste, chat]
const dirtyMap = reactive({})
// 基线始终是「无改动」；各卡片单独保存，互不清掉对方尚未保存的输入。
useUnsavedGuard(() => JSON.stringify(Object.keys(dirtyMap).filter((k) => dirtyMap[k])))
const onDirty = (id, v) => {
  dirtyMap[id] = v
}

async function scrollToSection() {
  const target = schemas.find((s) => s.id === route.query.section)
  if (!target) return
  await nextTick()
  layout.value?.querySelector(`#settings-${target.id}`)?.scrollIntoView({ block: 'start' })
}
watch(() => route.query.section, scrollToSection)
onMounted(scrollToSection)
</script>

<template>
  <div ref="layout" class="settings-layout">
    <SettingsForm v-for="s in schemas" :key="s.id" :schema="s" @dirty-change="onDirty" />
  </div>
</template>

<style scoped>
.settings-layout {
  display: grid;
  gap: 16px;
  width: 100%;
  max-width: 880px;
}
</style>
