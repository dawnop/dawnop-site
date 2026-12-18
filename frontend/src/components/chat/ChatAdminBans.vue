<script setup>
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { chatAdmin as api } from '../../api/chatApi'
import { confirmDanger } from '../../utils/confirm'
import { fmtDateTime } from '../../utils/format'
import { useIsMobile } from '../../composables/useIsMobile'
import AdminCardList from '../AdminCardList.vue'

const emit = defineEmits(['changed'])
const isMobile = useIsMobile()
const items = ref([])
const loading = ref(false)

async function load() {
  loading.value = true
  try {
    items.value = (await api.bans()).items
  } catch {
    /* 拦截器已提示 */
  } finally {
    loading.value = false
  }
}
onMounted(load)

async function lift(row) {
  const ok = await confirmDanger('解除后此来源或成员可以立刻重新发言。', '解除封禁', {
    confirmText: '解除',
    danger: false,
  })
  if (!ok) return
  try {
    await api.unban([row.id])
    ElMessage.success('已解除')
    emit('changed')
    load()
  } catch {
    /* 同上 */
  }
}
</script>

<template>
  <el-table v-if="!isMobile" v-loading="loading" :data="items" border empty-text="没有封禁记录">
    <el-table-column label="对象" width="80">
      <template #default="{ row }">{{ row.scope === 'source' ? '来源' : '成员' }}</template>
    </el-table-column>
    <el-table-column label="摘要" width="100">
      <template #default="{ row }"
        ><code>{{ row.digest_short }}</code></template
      >
    </el-table-column>
    <el-table-column label="范围" width="110" show-overflow-tooltip>
      <template #default="{ row }">{{ row.room_slug || '全部房间' }}</template>
    </el-table-column>
    <el-table-column label="原因" min-width="140" show-overflow-tooltip>
      <template #default="{ row }">{{ row.reason || '—' }}</template>
    </el-table-column>
    <el-table-column label="封禁时间" width="140">
      <template #default="{ row }">{{ fmtDateTime(row.created_at) }}</template>
    </el-table-column>
    <el-table-column label="到期" width="140">
      <template #default="{ row }">{{
        row.expires_at ? fmtDateTime(row.expires_at) : '永久'
      }}</template>
    </el-table-column>
    <el-table-column label="状态" width="78">
      <template #default="{ row }">
        <el-tag :type="row.expired ? 'info' : 'danger'" size="small" disable-transitions>{{
          row.expired ? '已过期' : '生效中'
        }}</el-tag>
      </template>
    </el-table-column>
    <el-table-column label="操作" width="80" fixed="right">
      <template #default="{ row }">
        <el-button link type="primary" @click="lift(row)">解除</el-button>
      </template>
    </el-table-column>
  </el-table>
  <AdminCardList v-else :items="items" :loading="loading" empty-text="没有封禁记录">
    <template #title="{ row }"
      >{{ row.scope === 'source' ? '来源' : '成员' }} <code>{{ row.digest_short }}</code></template
    >
    <template #badge="{ row }">
      <el-tag :type="row.expired ? 'info' : 'danger'" size="small" disable-transitions>{{
        row.expired ? '已过期' : '生效中'
      }}</el-tag>
    </template>
    <template #actions="{ row }">
      <el-button size="small" @click="lift(row)">解除</el-button>
    </template>
    <template #body="{ row }">{{ row.reason || '无原因' }}</template>
    <template #meta="{ row }">
      <span>{{ row.room_slug || '全部房间' }}</span>
      <span>{{ fmtDateTime(row.created_at) }} 封禁</span>
      <span>{{ row.expires_at ? fmtDateTime(row.expires_at) + ' 到期' : '永久' }}</span>
    </template>
  </AdminCardList>
</template>
