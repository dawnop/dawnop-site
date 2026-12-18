<script setup>
import { MoreFilled } from '@element-plus/icons-vue'

// 行操作收成一个「⋯」下拉（移动端卡片用）。
// actions: [{ label, onClick, type?: 'danger' | 'warning', disabled?, hidden?, divided?, title? }]
// 确认框由各 onClick 自己弹，这里只负责排布与配色。
defineProps({
  actions: { type: Array, required: true },
  size: { type: String, default: 'small' },
})

function run(action) {
  action.onClick?.()
}
</script>

<template>
  <el-dropdown trigger="click" @command="run">
    <el-button :size="size" :icon="MoreFilled" aria-label="更多操作" />
    <template #dropdown>
      <el-dropdown-menu>
        <template v-for="(a, i) in actions" :key="i">
          <el-dropdown-item
            v-if="!a.hidden"
            :command="a"
            :disabled="a.disabled"
            :divided="a.divided"
            :title="a.title"
            :class="a.type ? `ra-${a.type}` : ''"
            >{{ a.label }}</el-dropdown-item
          >
        </template>
      </el-dropdown-menu>
    </template>
  </el-dropdown>
</template>

<style>
.el-dropdown-menu__item.ra-danger:not(.is-disabled) {
  color: var(--el-color-danger);
}
.el-dropdown-menu__item.ra-warning:not(.is-disabled) {
  color: var(--el-color-warning);
}
</style>
