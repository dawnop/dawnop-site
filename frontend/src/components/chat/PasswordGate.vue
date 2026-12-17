<script setup>
import { ref, onMounted } from 'vue'
import { Lock } from '@element-plus/icons-vue'

// 密码房门禁。这一版只是占位：加入流程（POST /rooms/{slug}/join，换 7 天令牌）在 P2，
// 后端还没有这个端点，所以提交只提示「暂未开放」，不发请求。
defineProps({ hadToken: Boolean })
const password = ref('')
const message = ref('')
const input = ref(null)
onMounted(() => input.value?.focus())

function submit() {
  message.value = '密码房间的加入功能还没有开放'
}
</script>

<template>
  <div class="gate tool-panel">
    <el-icon class="gate-lock"><Lock /></el-icon>
    <h2>这个房间需要密码</h2>
    <p v-if="hadToken" class="gate-note">房间密码可能已更换，或你已被请出。</p>
    <form class="gate-form" @submit.prevent="submit">
      <label class="gate-label" for="gate-pw">密码</label>
      <el-input
        id="gate-pw"
        ref="input"
        v-model="password"
        type="password"
        show-password
        maxlength="128"
        aria-describedby="gate-msg"
      />
      <p id="gate-msg" class="gate-msg" role="status">{{ message }}</p>
      <el-button type="primary" native-type="submit" :disabled="!password">进入</el-button>
    </form>
  </div>
</template>

<style>
.gate {
  align-self: center;
  width: min(380px, 100%);
  margin: 28px auto 0;
  padding: 32px 28px 24px;
  text-align: center;
}
.gate-lock {
  font-size: 34px;
  color: var(--accent);
}
.gate h2 {
  margin: 12px 0 6px;
  font-size: 17px;
  font-weight: 600;
}
.gate-note {
  margin: 0 0 4px;
  font-size: 13px;
  color: var(--muted);
}
.gate-form {
  margin-top: 16px;
  text-align: left;
}
.gate-label {
  display: block;
  margin-bottom: 6px;
  font-size: 13px;
  color: var(--muted);
}
.gate-msg {
  min-height: 20px;
  margin: 8px 0 12px;
  font-size: 13px;
  color: var(--danger);
}
.gate-form .el-button {
  width: 100%;
}
</style>
