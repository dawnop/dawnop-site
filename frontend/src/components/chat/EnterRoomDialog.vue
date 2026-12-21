<script setup>
import { ref, computed, watch, onBeforeUnmount, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import { joinByPassword, errorText, errorStatus, retryAfterMs } from '../../api/chatApi'
import { saveToken, tokenKey } from '../../composables/useChatRoom'
import { useChatDisplay } from '../../composables/useChatDisplay'

// 只凭密码进密码房：POST /join 返回房间与令牌，令牌存法同分享链接门禁，然后进入该房间。
const open = defineModel({ type: Boolean, default: false })
const router = useRouter()
const display = useChatDisplay()
const password = ref('')
const message = ref('')
const busy = ref(false)
const input = ref(null)
const until = ref(0)
const now = ref(Date.now())
let timer = 0
const wait = computed(() => Math.max(0, Math.ceil((until.value - now.value) / 1000)))

watch(open, async (v) => {
  clearInterval(timer)
  if (!v) {
    password.value = ''
    message.value = ''
    return
  }
  timer = setInterval(() => (now.value = Date.now()), 1000)
  await nextTick()
  input.value?.focus()
})
onBeforeUnmount(() => clearInterval(timer))

async function submit() {
  if (busy.value || wait.value > 0 || !password.value) return
  busy.value = true
  message.value = ''
  try {
    const r = await joinByPassword(password.value)
    saveToken(r.slug, r.room_token, r.expires_at)
    // 本页若正停在这个房间的门禁上，让它立即重进（同窗口不会触发 storage 事件）
    window.dispatchEvent(
      new StorageEvent('storage', { key: tokenKey(r.slug), newValue: r.room_token }),
    )
    open.value = false
    router.push(display.chatRoute(r.slug))
  } catch (e) {
    message.value = errorText(e)
    password.value = ''
    const ra = retryAfterMs(e)
    const st = errorStatus(e)
    if ((st === 429 || st === 503) && ra) until.value = Date.now() + ra
    await nextTick()
    input.value?.focus()
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <el-dialog v-model="open" title="进入密码房" width="360px" align-center append-to-body>
    <form class="enter-form" @submit.prevent="submit">
      <label class="enter-label" for="enter-pw">房间密码</label>
      <el-input
        id="enter-pw"
        ref="input"
        v-model="password"
        type="password"
        show-password
        maxlength="128"
        autocomplete="off"
        aria-describedby="enter-msg"
      />
      <p id="enter-msg" class="enter-msg" role="status">{{ message }}</p>
      <el-button
        type="primary"
        native-type="submit"
        :loading="busy"
        :disabled="!password || wait > 0"
        >{{ wait > 0 ? `${wait} 秒后重试` : '进入' }}</el-button
      >
    </form>
  </el-dialog>
</template>

<style>
.enter-label {
  display: block;
  margin-bottom: 6px;
  font-size: 13px;
  color: var(--muted);
}
.enter-msg {
  min-height: 20px;
  margin: 8px 0 12px;
  font-size: 13px;
  color: var(--danger);
}
.enter-form .el-button {
  width: 100%;
}
@media (max-width: 420px) {
  .el-dialog {
    --el-dialog-width: 92vw;
    width: 92vw;
  }
}
</style>
