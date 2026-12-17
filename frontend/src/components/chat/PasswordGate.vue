<script setup>
import { ref, computed, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { Lock } from '@element-plus/icons-vue'
import { joinRoom, errorText, errorStatus, retryAfterMs } from '../../api/chatApi'
import { saveToken } from '../../composables/useChatRoom'

// 密码房门禁：POST /rooms/{slug}/join 换入房令牌，存在本浏览器，成功后通知房间页重新进入。
const props = defineProps({ slug: { type: String, required: true }, hadToken: Boolean })
const emit = defineEmits(['joined'])
const password = ref('')
const message = ref('')
const busy = ref(false)
const persisted = ref(true)
const days = ref(0)
const input = ref(null)
const until = ref(0)
const now = ref(Date.now())
let timer = 0
const wait = computed(() => Math.max(0, Math.ceil((until.value - now.value) / 1000)))
onMounted(() => {
  input.value?.focus()
  timer = setInterval(() => (now.value = Date.now()), 1000)
})
onBeforeUnmount(() => clearInterval(timer))

const note = computed(() => {
  if (!persisted.value) return '关闭页面后需要重新输入'
  return days.value > 0
    ? `${days.value} 天内本浏览器无需再次输入`
    : '输入正确后一段时间内无需再次输入'
})

async function submit() {
  if (busy.value || wait.value > 0 || !password.value) return
  busy.value = true
  message.value = ''
  try {
    const r = await joinRoom(props.slug, password.value)
    persisted.value = saveToken(props.slug, r.room_token, r.expires_at)
    days.value = Math.max(1, Math.round((r.expires_at - Date.now() / 1000) / 86400))
    emit('joined')
  } catch (e) {
    const st = errorStatus(e)
    message.value = errorText(e)
    password.value = ''
    const ra = retryAfterMs(e)
    if ((st === 429 || st === 503) && ra) until.value = Date.now() + ra
    await nextTick()
    input.value?.focus()
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="gate tool-panel">
    <el-icon class="gate-lock"><Lock /></el-icon>
    <h2>这个房间需要密码</h2>
    <p v-if="hadToken" class="gate-note">密码可能已更换，或你已被请出。</p>
    <form class="gate-form" @submit.prevent="submit">
      <label class="gate-label" for="gate-pw">密码</label>
      <el-input
        id="gate-pw"
        ref="input"
        v-model="password"
        type="password"
        show-password
        maxlength="128"
        autocomplete="off"
        aria-describedby="gate-msg"
      />
      <p id="gate-msg" class="gate-msg" role="status">{{ message }}</p>
      <el-button
        type="primary"
        native-type="submit"
        :loading="busy"
        :disabled="!password || wait > 0"
        >{{ wait > 0 ? `${wait} 秒后重试` : '进入' }}</el-button
      >
      <p class="gate-hint">{{ note }}</p>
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
.gate-hint {
  margin: 10px 0 0;
  font-size: 12px;
  text-align: center;
  color: var(--muted);
}
.gate-form .el-button {
  width: 100%;
}
</style>
