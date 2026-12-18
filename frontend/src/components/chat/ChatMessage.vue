<script setup>
import { computed } from 'vue'
import { splitBody, msgTime, fullTime } from '../../utils/chatText'
import ChatAttachments from './ChatAttachments.vue'

// 一条消息。正文一律走插值，不用 v-html；链接只认 http/https，且房间允许链接时才渲染成 <a>。
const props = defineProps({
  msg: { type: Object, required: true },
  own: Boolean,
  head: Boolean, // 是否显示昵称与时间（同一人 5 分钟内的连续消息只在第一条显示）
  allowLinks: { type: Boolean, default: true },
})
defineEmits(['retry', 'discard', 'att-broken'])

const isAdmin = computed(() => props.msg.kind === 'admin')
const parts = computed(() =>
  props.allowLinks ? splitBody(props.msg.body) : [{ text: props.msg.body }],
)
// 标记只靠颜色会不友好，所以文字照样显示；这里给昵称一点稳定的色相区分
const hue = computed(() => {
  const s = props.msg.tag || props.msg.nick || ''
  let h = 0
  for (const c of s) h = (h * 31 + c.charCodeAt(0)) % 360
  return h
})
// 撤回：管理员或本人撤回的消息留一行占位；删除的消息不会到这里（服务端不再下发）
const tomb = computed(() => '消息已撤回')
</script>

<template>
  <div
    class="msg"
    :class="{
      'msg-own': own,
      'msg-admin': isAdmin,
      'msg-head': head,
      'msg-sending': msg.state === 'sending',
    }"
  >
    <div v-if="head" class="msg-meta">
      <span v-if="isAdmin" class="msg-badge">站长</span>
      <span v-else class="msg-nick" :style="own ? undefined : { color: `hsl(${hue} 45% 38%)` }">{{
        own ? '我' : msg.nick
      }}</span>
      <span v-if="!isAdmin && !own && msg.tag" class="msg-tag">#{{ msg.tag }}</span>
      <time class="msg-time" :title="fullTime(msg.created_at)">{{ msgTime(msg.created_at) }}</time>
    </div>
    <div v-if="msg.deleted" class="msg-bubble msg-tomb">（{{ tomb }}）</div>
    <div v-else-if="msg.body || !msg.attachments?.length" class="msg-bubble">
      <template v-for="(p, i) in parts" :key="i"
        ><a v-if="p.href" :href="p.href" target="_blank" rel="nofollow ugc noopener">{{ p.text }}</a
        ><template v-else>{{ p.text }}</template></template
      >
    </div>
    <ChatAttachments
      v-if="!msg.deleted && msg.attachments?.length"
      class="msg-atts"
      :attachments="msg.attachments"
      @broken="(id) => $emit('att-broken', id)"
    />
    <div v-if="msg.state === 'failed'" class="msg-failed" role="alert">
      <span>发送失败</span>
      <button type="button" @click="$emit('retry', msg)">重试</button>
      <button type="button" @click="$emit('discard', msg)">删除</button>
    </div>
  </div>
</template>

<style>
.msg {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  max-width: 100%;
  padding: 1px 0;
}
.msg-head {
  margin-top: 10px;
}
.msg-own {
  align-items: flex-end;
}
.msg-meta {
  display: flex;
  align-items: baseline;
  gap: 6px;
  margin-bottom: 3px;
  font-size: 12px;
  color: var(--muted);
}
.msg-nick {
  font-weight: 600;
  font-size: 13px;
  max-width: 14em;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.msg-own .msg-nick {
  color: var(--accent);
}
.msg-tag,
.msg-time {
  font-variant-numeric: tabular-nums;
}
.msg-badge {
  align-self: center;
  padding: 0 7px;
  border-radius: 4px;
  background: var(--accent);
  color: #fff;
  font-size: 11px;
  font-weight: 600;
  line-height: 18px;
}
.msg-bubble {
  max-width: min(100%, 34em);
  padding: 7px 12px;
  border-radius: 4px 12px 12px 12px;
  background: var(--el-fill-color-light);
  color: var(--fg);
  font-size: 14px;
  line-height: 1.6;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.msg-own .msg-bubble {
  border-radius: 12px 4px 12px 12px;
  background: color-mix(in srgb, var(--accent) 12%, var(--container));
}
.msg-admin .msg-bubble {
  background: var(--accent-soft);
  border: 1px solid color-mix(in srgb, var(--accent) 25%, transparent);
}
.msg-bubble a {
  color: var(--accent);
  text-decoration: underline;
  text-underline-offset: 2px;
  word-break: break-all;
}
.msg-tomb {
  background: transparent;
  border: 1px dashed var(--border-strong);
  color: var(--muted);
  font-style: italic;
  font-size: 13px;
}
.msg-atts {
  margin-top: 3px;
}
.msg-own .msg-atts {
  align-items: flex-end;
}
.msg-sending .msg-bubble,
.msg-sending .atts {
  opacity: 0.55;
}
.msg-failed {
  display: flex;
  gap: 10px;
  margin-top: 3px;
  font-size: 12px;
  color: var(--danger);
}
.msg-failed button {
  padding: 0;
  border: 0;
  background: none;
  color: var(--accent);
  font: inherit;
  cursor: pointer;
}
</style>
