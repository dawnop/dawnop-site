<script setup>
// 带行号的只读代码/纯文本视图。行号可点：单击选一行，Shift+单击扩成区间；
// 选区由父组件通过 range（[起, 止]）传入，点击时 emit('pick', [起, 止])。
import { computed, ref } from 'vue'
import 'highlight.js/styles/github.css'
import { highlightLines } from '../utils/pasteMeta'
const props = defineProps({
  source: { type: String, default: '' },
  language: { type: String, default: '' },
  range: { type: Array, default: null },
})
const emit = defineEmits(['pick'])
const lines = computed(() => highlightLines(props.source, props.language))
const width = computed(() => String(lines.value.length).length)
const anchor = ref(0)
function pick(n, event) {
  if (event.shiftKey && anchor.value) {
    emit('pick', [Math.min(anchor.value, n), Math.max(anchor.value, n)])
  } else {
    anchor.value = n
    emit('pick', [n, n])
  }
}
const hit = (n) => props.range && n >= props.range[0] && n <= props.range[1]
</script>
<template>
  <div class="paste-code" :style="{ '--ln-width': `${width + 1}ch` }">
    <div class="paste-code-inner">
      <div
        v-for="(html, i) in lines"
        :id="`L${i + 1}`"
        :key="i"
        class="code-line"
        :class="{ 'is-hit': hit(i + 1) }"
      >
        <a
          class="code-ln"
          :href="`#L${i + 1}`"
          :aria-label="`第 ${i + 1} 行`"
          @click.prevent="pick(i + 1, $event)"
          >{{ i + 1 }}</a
        ><span class="code-text" v-html="html || '&#8203;'" />
      </div>
    </div>
  </div>
</template>
<style scoped>
.paste-code {
  overflow-x: auto;
  background: var(--container);
  font:
    13px/1.75 ui-monospace,
    SFMono-Regular,
    Consolas,
    monospace;
  tab-size: 2;
  color: var(--fg);
}
.paste-code-inner {
  width: max-content;
  min-width: 100%;
  padding: 14px 0;
}
.code-line {
  display: flex;
  scroll-margin-top: 80px;
}
.code-ln {
  position: sticky;
  left: 0;
  flex: none;
  box-sizing: content-box;
  width: var(--ln-width);
  padding: 0 14px 0 var(--tool-panel-padding);
  background: var(--container);
  color: var(--el-text-color-placeholder);
  text-align: right;
  text-decoration: none;
  user-select: none;
  font-variant-numeric: tabular-nums;
}
.code-ln:hover {
  color: var(--accent);
}
.code-text {
  flex: 1;
  padding-right: var(--tool-panel-padding);
  white-space: pre;
}
.code-line.is-hit,
.code-line.is-hit .code-ln {
  background: var(--el-color-warning-light-9, #fdf6ec);
}
.code-line.is-hit .code-ln {
  color: var(--accent);
  box-shadow: inset 3px 0 var(--accent);
}
@media (max-width: 600px) {
  .paste-code {
    font-size: 12.5px;
  }
  .code-ln {
    padding-left: var(--tool-panel-padding);
    padding-right: 10px;
  }
}
</style>
