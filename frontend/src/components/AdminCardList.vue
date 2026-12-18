<script setup>
import { ref, watch } from 'vue'

// 后台列表的移动端卡片：一行一张卡，首行名称优先，次要信息收进 meta，
// 操作由调用方放进 #actions（通常是 RowActions 的「⋯」）。桌面端仍用各页自己的 el-table。
// selectable：卡片左上角多一个勾选框，v-model:selection 给出选中的行（按 rowKey 对账）。
const props = defineProps({
  items: { type: Array, required: true },
  loading: { type: Boolean, default: false },
  emptyText: { type: String, default: '暂无数据' },
  rowKey: { type: String, default: 'id' },
  selectable: { type: Boolean, default: false },
})
const selection = defineModel('selection', { type: Array, default: () => [] })

const picked = ref(new Set())
watch(
  () => props.items,
  (rows) => {
    // 翻页或刷新后丢掉已不在列表里的勾选
    const keep = new Set(rows.map((r) => r[props.rowKey]))
    picked.value = new Set([...picked.value].filter((k) => keep.has(k)))
    sync()
  },
)
function sync() {
  selection.value = props.items.filter((r) => picked.value.has(r[props.rowKey]))
}
function toggle(row, on) {
  const next = new Set(picked.value)
  if (on) next.add(row[props.rowKey])
  else next.delete(row[props.rowKey])
  picked.value = next
  sync()
}
</script>

<template>
  <div v-loading="loading" class="m-list acl">
    <el-empty v-if="!items.length && !loading" :description="emptyText" :image-size="80" />
    <el-card v-for="row in items" :key="row[rowKey]" shadow="never" class="m-card">
      <div class="acl-head">
        <el-checkbox
          v-if="selectable"
          class="acl-check"
          :model-value="picked.has(row[rowKey])"
          aria-label="选择此行"
          @change="(v) => toggle(row, v)"
        />
        <div class="acl-title"><slot name="title" :row="row" /></div>
        <div v-if="$slots.badge" class="acl-badge"><slot name="badge" :row="row" /></div>
        <div v-if="$slots.actions" class="acl-actions"><slot name="actions" :row="row" /></div>
      </div>
      <div v-if="$slots.body" class="acl-body"><slot name="body" :row="row" /></div>
      <div v-if="$slots.meta" class="acl-meta"><slot name="meta" :row="row" /></div>
    </el-card>
  </div>
</template>

<style scoped>
.acl {
  gap: 10px;
}
.acl-head {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.acl-check {
  flex: none;
  height: auto;
}
.acl-title {
  flex: 1;
  min-width: 0;
  font-weight: 600;
  line-height: 1.35;
  overflow-wrap: anywhere;
}
.acl-badge {
  flex: none;
}
.acl-actions {
  flex: none;
  margin-left: 2px;
}
.acl-body {
  overflow-wrap: anywhere;
  line-height: 1.5;
}
.acl-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 8px;
  font-size: 0.8rem;
  color: var(--muted);
}
</style>
