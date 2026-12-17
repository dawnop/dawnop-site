<script setup>
import { ref, watch, nextTick } from 'vue'
import { identity } from '../../composables/useChatIdentity'

// 首次发言或点身份按钮时弹出。昵称只存本浏览器；#标记由服务端按房间推出，不能自选。
const draft = ref('')
const error = ref('')
const input = ref(null)

watch(
  () => identity.dialogOpen,
  (open) => {
    if (!open) return
    draft.value = identity.nick
    error.value = ''
    nextTick(() => input.value?.focus())
  },
)

function submit() {
  const n = draft.value.trim()
  if (!n) {
    error.value = '请输入昵称'
    return
  }
  if ([...n].length > 24) {
    error.value = '昵称最多 24 字'
    return
  }
  identity.finishNick(n)
}
function cancel() {
  identity.finishNick('')
}
</script>

<template>
  <el-dialog
    :model-value="identity.dialogOpen"
    title="你的昵称"
    width="min(360px, calc(100vw - 32px))"
    align-center
    @close="cancel"
  >
    <el-form @submit.prevent="submit">
      <el-input
        ref="input"
        v-model="draft"
        maxlength="24"
        placeholder="1 至 24 字"
        aria-label="昵称"
        @keyup.enter="submit"
      />
      <p v-if="error" class="nick-hint nick-error" role="status">{{ error }}</p>
    </el-form>
    <template #footer>
      <el-button @click="cancel">取消</el-button>
      <el-button type="primary" @click="submit">确定</el-button>
    </template>
  </el-dialog>
</template>

<style>
.nick-hint {
  margin: 10px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--muted);
}
.nick-hint.nick-error {
  color: var(--danger);
}
</style>
