<script setup>
// 额度矩阵：行是主体（单来源 / 单房间 / 全站），列是周期与计量；空格表示该组合没有对应的设置。
// 窄屏退化为按行分组的纵向列表，每格自带列名。
import SettingsNumber from './SettingsNumber.vue'

defineEmits(['update'])
defineProps({
  matrix: { type: Object, required: true },
  fields: { type: Object, required: true },
  form: { type: Object, required: true },
})
</script>

<template>
  <div class="matrix" :style="{ '--cols': matrix.cols.length }">
    <div class="m-head m-corner" aria-hidden="true"></div>
    <div v-for="c in matrix.cols" :key="c" class="m-head">{{ c }}</div>
    <template v-for="row in matrix.rows" :key="row.label">
      <div class="m-row">{{ row.label }}</div>
      <div
        v-for="(key, i) in row.keys"
        :key="i"
        class="m-cell"
        :class="{ 'is-empty': !key }"
        :data-key="key || undefined"
      >
        <template v-if="key">
          <span class="m-col">{{ matrix.cols[i] }}</span>
          <SettingsNumber
            :field="fields[key]"
            :model-value="form[key]"
            @update:model-value="$emit('update', key, $event)"
          />
        </template>
      </div>
    </template>
  </div>
</template>

<style scoped>
.matrix {
  display: grid;
  grid-template-columns: 9em repeat(var(--cols), minmax(0, 1fr));
  gap: 10px 16px;
  align-items: center;
  margin-bottom: 14px;
}
.m-head {
  font-size: 12px;
  color: var(--muted);
}
.m-row {
  font-size: 13px;
}
.m-col {
  display: none;
}
@media (max-width: 768px) {
  .matrix {
    display: block;
  }
  .m-head {
    display: none;
  }
  .m-row {
    margin: 14px 0 6px;
    font-weight: 600;
    border-top: 1px dashed var(--border);
    padding-top: 12px;
  }
  .m-cell.is-empty {
    display: none;
  }
  .m-cell {
    margin-bottom: 8px;
  }
  .m-col {
    display: block;
    font-size: 12px;
    color: var(--muted);
    margin-bottom: 4px;
  }
}
</style>
