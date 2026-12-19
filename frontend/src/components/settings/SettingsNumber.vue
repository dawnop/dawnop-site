<script setup>
// 数字项：存储值按 factor 换成显示单位，最多 precision 位小数。
const props = defineProps({
  field: { type: Object, required: true },
  modelValue: { type: Number, default: null },
})
const emit = defineEmits(['update:modelValue'])
const factor = props.field.factor || 1
const minShown = Math.max(
  props.field.min / factor,
  props.field.precision ? 10 ** -props.field.precision : 0,
)
const onInput = (v) => emit('update:modelValue', v == null ? null : Math.round(v * factor))
</script>

<template>
  <div class="number-field">
    <el-input-number
      :model-value="modelValue == null ? undefined : modelValue / factor"
      :min="minShown"
      :max="field.max / factor"
      :precision="field.precision"
      :aria-label="field.label"
      controls-position="right"
      @update:model-value="onInput"
    />
    <span class="unit">{{ field.unit }}</span>
  </div>
</template>

<style scoped>
.number-field {
  display: flex;
  align-items: center;
  gap: 10px;
}
.number-field .el-input-number {
  width: 156px;
  max-width: 100%;
}
.unit {
  font-size: 12px;
  color: var(--muted);
  white-space: nowrap;
}
</style>
