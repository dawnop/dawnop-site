<script setup>
// 一张设置卡片：按 schema 渲染常用项与按组折叠的高级项，负责加载、脏检测、还原、保存。
// schema 里 hidden 的键不渲染，但对「必须带齐全部键」的接口（剪贴板、聊天）以加载值为底原样回传。
import { ref, reactive, computed, watch, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { settingsApi } from '../../api'
import * as pasteApi from '../../api/pasteAdminApi'
import { chatAdmin as chatApi } from '../../api/chatApi'
import { loadAdminSettings, applyAdminSettings } from '../../store/adminSettings'
import { fieldsOf } from '../../settings/schema/helpers'

const props = defineProps({ schema: { type: Object, required: true } })
const emit = defineEmits(['dirty-change'])

const fields = fieldsOf(props.schema)
const common = props.schema.groups.filter((g) => g.tier === 'common')
const advanced = props.schema.groups.filter((g) => g.tier === 'advanced')
const form = reactive({})
const open = reactive({})
const ready = ref(false)
const failed = ref(false)
const loading = ref(false)
const saving = ref(false)
const baseline = ref('')
// 服务端当前的完整对象（含隐藏键），putAll 接口以它为底合并。
let raw = {}

const payload = () => Object.fromEntries(fields.map((f) => [f.key, form[f.key]]))
const dirty = computed(() => ready.value && JSON.stringify(payload()) !== baseline.value)
watch(dirty, (v) => emit('dirty-change', props.schema.id, v))

function hydrate(values) {
  for (const f of fields) form[f.key] = values[f.key]
  baseline.value = JSON.stringify(payload())
  ready.value = true
  failed.value = false
}
async function load() {
  loading.value = true
  failed.value = false
  try {
    const src = props.schema.source
    if (src === 'paste') raw = await pasteApi.settings()
    else if (src === 'chat') raw = await chatApi.settings()
    else raw = { ...(await loadAdminSettings(true)) }
    hydrate(raw)
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
}
function revert() {
  hydrate(JSON.parse(baseline.value))
}

const unitOf = (f) => f.factor || 1
const shown = (f) => (form[f.key] == null ? undefined : form[f.key] / unitOf(f))
const minOf = (f) => Math.max(f.min / unitOf(f), f.precision ? 10 ** -f.precision : 0)
function update(f, value) {
  form[f.key] = value == null ? null : Math.round(value * unitOf(f))
}

async function save() {
  if (saving.value || !dirty.value) return
  const values = payload()
  for (const f of fields) {
    if (f.kind === 'text') continue
    const n = values[f.key]
    if (!Number.isInteger(n) || n < f.min || n > f.max) {
      ElMessage.error(`请填写有效的${f.label}`)
      return
    }
  }
  const problem = props.schema.validate?.(values)
  if (problem) {
    ElMessage.error(problem)
    return
  }
  saving.value = true
  try {
    const src = props.schema.source
    if (src === 'paste') await pasteApi.saveSettings({ ...raw, ...values })
    else if (src === 'chat') await chatApi.saveSettings({ ...raw, ...values })
    else applyAdminSettings((await settingsApi.update(values)).data)
    raw = { ...raw, ...values }
    baseline.value = JSON.stringify(values)
    ElMessage.success('已保存')
  } catch {
    // 请求失败保留输入与未保存状态。
  } finally {
    saving.value = false
  }
}

onMounted(load)
defineExpose({ dirty, save, load })
</script>

<template>
  <section
    :id="`settings-${schema.id}`"
    class="settings-panel card"
    :aria-labelledby="`settings-${schema.id}-title`"
    :data-settings="schema.id"
  >
    <header class="section-head">
      <h2 :id="`settings-${schema.id}-title`">{{ schema.title }}</h2>
      <p>{{ schema.hint }}</p>
    </header>
    <div v-if="failed" class="load-error" role="alert">
      加载失败，重试后可编辑。<el-button @click="load">重试</el-button>
    </div>
    <el-form
      v-else-if="ready"
      v-loading="loading"
      novalidate
      label-position="top"
      :disabled="saving"
      @submit.prevent="save"
    >
      <template v-for="(group, gi) in common" :key="group.key">
        <h3 v-if="group.title" class="group-title" :class="{ 'is-first': gi === 0 }">
          {{ group.title }}
        </h3>
        <div class="settings-fields">
          <el-form-item
            v-for="f in group.fields"
            :key="f.key"
            :label="f.label"
            :class="{ 'is-wide': f.kind === 'text' }"
            :data-key="f.key"
          >
            <el-switch
              v-if="f.kind === 'switch'"
              v-model="form[f.key]"
              :active-value="1"
              :inactive-value="0"
              :aria-label="f.label"
            />
            <el-radio-group
              v-else-if="f.kind === 'radio'"
              v-model="form[f.key]"
              :aria-label="f.label"
            >
              <el-radio-button v-for="o in f.options" :key="o.value" :value="o.value">{{
                o.label
              }}</el-radio-button>
            </el-radio-group>
            <el-input
              v-else-if="f.kind === 'text'"
              v-model="form[f.key]"
              type="textarea"
              :rows="5"
              :aria-label="f.label"
              placeholder="ssh-ed25519 AAAA... name"
              spellcheck="false"
            />
            <div v-else class="number-field">
              <el-input-number
                :model-value="shown(f)"
                :min="minOf(f)"
                :max="f.max / unitOf(f)"
                :precision="f.precision"
                :aria-label="f.label"
                controls-position="right"
                @update:model-value="update(f, $event)"
              />
              <span class="unit">{{ f.unit }}</span>
            </div>
            <p v-if="f.tip" class="field-note">{{ f.tip }}</p>
          </el-form-item>
        </div>
      </template>
      <div v-for="group in advanced" :key="group.key" class="advanced-group">
        <el-button
          link
          type="primary"
          class="settings-advanced"
          :aria-expanded="!!open[group.key]"
          @click="open[group.key] = !open[group.key]"
          >{{ open[group.key] ? '收起' : '高级' }}：{{ group.title }}</el-button
        >
        <div v-show="open[group.key]" class="settings-fields">
          <el-form-item v-for="f in group.fields" :key="f.key" :label="f.label" :data-key="f.key">
            <div class="number-field">
              <el-input-number
                :model-value="shown(f)"
                :min="minOf(f)"
                :max="f.max / unitOf(f)"
                :precision="f.precision"
                :aria-label="f.label"
                controls-position="right"
                @update:model-value="update(f, $event)"
              />
              <span class="unit">{{ f.unit }}</span>
            </div>
            <p v-if="f.tip" class="field-note">{{ f.tip }}</p>
          </el-form-item>
        </div>
      </div>
      <footer class="settings-footer">
        <span class="save-state" :class="{ 'is-dirty': dirty }">{{
          dirty ? '未保存' : '已保存'
        }}</span>
        <el-button :disabled="!dirty || saving" @click="revert">还原</el-button>
        <el-button
          type="primary"
          native-type="submit"
          :loading="saving"
          :disabled="!dirty || saving"
          >保存</el-button
        >
      </footer>
    </el-form>
    <div v-else class="settings-loading" role="status" aria-label="加载设置">
      <el-skeleton :rows="4" animated />
    </div>
  </section>
</template>

<style scoped>
.settings-panel {
  min-width: 0;
  scroll-margin-top: 80px;
}
.section-head {
  border-bottom: 1px solid var(--border);
  padding-bottom: 20px;
  margin-bottom: 24px;
}
.section-head h2 {
  margin: 0 0 8px;
  font-size: 16px;
  font-weight: 600;
}
.section-head p {
  margin: 0;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.7;
}
.group-title {
  margin: 8px 0 12px;
  padding-top: 16px;
  border-top: 1px dashed var(--border);
  font-size: 13px;
  font-weight: 600;
}
.group-title.is-first {
  border-top: 0;
  padding-top: 0;
  margin-top: 0;
}
.settings-fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  column-gap: 32px;
}
.settings-fields .is-wide {
  grid-column: 1 / -1;
}
.settings-fields :deep(.el-textarea__inner) {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
}
.settings-fields :deep(.el-form-item__content) {
  display: block;
}
.settings-fields :deep(.el-form-item__label) {
  font-size: 13px;
}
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
.field-note {
  margin: 6px 0 0;
  color: var(--muted);
  line-height: 1.6;
  font-size: 12px;
}
.advanced-group {
  border-top: 1px dashed var(--border);
  padding-top: 4px;
  margin-top: 8px;
}
.settings-advanced {
  margin: 4px 0 8px;
}
.settings-footer {
  border-top: 1px solid var(--border);
  padding: 16px 0 0;
  margin-top: 8px;
  display: flex;
  align-items: center;
  gap: 8px;
}
.settings-footer .el-button + .el-button {
  margin-left: 0;
}
.save-state {
  font-size: 12px;
  color: var(--muted);
  margin-right: auto;
}
.save-state.is-dirty {
  color: var(--accent);
}
.load-error {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
  font-size: 13px;
  color: var(--muted);
}
/* 断点与布局一致：≤768px 单列，保存条吸附在滚动区底部。 */
@media (max-width: 768px) {
  .settings-panel {
    padding: 20px;
  }
  .settings-fields {
    grid-template-columns: minmax(0, 1fr);
  }
  .settings-footer {
    position: sticky;
    bottom: -24px;
    z-index: 5;
    margin: 8px -20px -20px;
    padding: 12px 20px;
    background: var(--bg, #fff);
    box-shadow: 0 -4px 12px rgba(0, 0, 0, 0.06);
  }
}
</style>
