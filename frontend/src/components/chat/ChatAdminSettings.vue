<script setup>
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { chatAdmin as api } from '../../api/chatApi'

// 额度与保留设置。后端要求 PUT 时给齐全部键，范围与后端 LIMITS 一致（越界后端回 422）。
const GROUPS = [
  {
    title: '消息',
    fields: [
      ['max_chars', '单条字数上限', 1, 2000],
      ['max_links', '每条最多链接数', 0, 20],
      ['self_delete_minutes', '自删时限（分钟，0 = 不可自删）', 0, 1440],
    ],
  },
  {
    title: '保留',
    fields: [
      ['retention_days', '默认保留天数（0 = 不限）', 0, 3650],
      ['max_messages', '默认每房条数上限（0 = 不限）', 0, 1000000],
      ['evidence_days', '已删原文留存天数（0 = 不留）', 0, 180],
      ['stored_bytes', '全站存储上限（字节）', 1, 1073741824],
    ],
  },
  {
    title: '额度',
    fields: [
      ['source_minute', '每来源每分钟条数', 1, 120],
      ['source_day', '每来源每日条数', 1, 20000],
      ['source_day_bytes', '每来源每日字节', 1, 20971520],
      ['room_minute', '每房每分钟条数', 1, 1200],
      ['global_minute', '全站每分钟条数', 1, 3000],
      ['global_day', '全站每日条数', 1, 200000],
      ['global_day_bytes', '全站每日字节', 1, 209715200],
    ],
  },
  {
    title: '新建房间与进入',
    fields: [
      ['slowmode_public', '公开房默认慢速（秒）', 0, 3600],
      ['slowmode_password', '密码房默认慢速（秒）', 0, 3600],
      ['room_token_days', '房间令牌有效天数', 1, 30],
      ['guest_create', '访客建房（0 关 / 1 开，尚未实现）', 0, 1],
    ],
  },
  {
    title: '长轮询',
    fields: [
      ['max_waiters', '全站等待名额（0 = 只做短轮询）', 0, 2000],
      ['max_waiters_per_source', '每来源等待名额', 1, 50],
      ['max_wait_s', '单次最长等待（秒）', 0, 60],
    ],
  },
]

const form = ref(null)
const saved = ref('')
const loading = ref(false)
const saving = ref(false)

async function load() {
  loading.value = true
  try {
    form.value = await api.settings()
    saved.value = JSON.stringify(form.value)
  } catch {
    /* 拦截器已提示 */
  } finally {
    loading.value = false
  }
}
onMounted(load)

async function save() {
  saving.value = true
  try {
    await api.saveSettings(form.value)
    saved.value = JSON.stringify(form.value)
    ElMessage.success('设置已保存')
  } catch {
    /* 同上 */
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <el-card v-loading="loading" shadow="never" class="cs-card">
    <el-collapse>
      <el-collapse-item title="聊天室设置：额度、保留与长轮询" name="settings">
        <template v-if="form">
          <section v-for="g in GROUPS" :key="g.title" class="cs-group">
            <h3>{{ g.title }}</h3>
            <div class="cs-grid">
              <label v-for="[key, label, lo, hi] in g.fields" :key="key" class="cs-field">
                <span>{{ label }}</span>
                <el-input-number
                  v-model="form[key]"
                  :min="lo"
                  :max="hi"
                  :step="key.endsWith('bytes') ? 1024 : 1"
                  controls-position="right"
                />
              </label>
            </div>
          </section>
          <div class="cs-actions">
            <el-button
              type="primary"
              :loading="saving"
              :disabled="JSON.stringify(form) === saved"
              @click="save"
              >保存设置</el-button
            >
          </div>
        </template>
      </el-collapse-item>
    </el-collapse>
  </el-card>
</template>

<style>
.cs-card {
  margin-top: 16px;
}
.cs-group + .cs-group {
  margin-top: 18px;
}
.cs-group h3 {
  margin: 0 0 10px;
  font-size: 14px;
  font-weight: 600;
}
.cs-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 12px 24px;
}
.cs-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13px;
  color: var(--muted);
}
.cs-field .el-input-number {
  width: 100%;
}
.cs-actions {
  margin-top: 18px;
}
</style>
