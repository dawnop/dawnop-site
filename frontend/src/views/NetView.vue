<script setup>
// 公开下载页 /net：dawnnet 客户端的各平台下载、校验值与用法。纯静态，不请求后端 API。
// sha256 从本站同源的 /dawnnet/<版本>/SHA256SUMS 读（站点自己托管，不取自下载源 CDN）；读不到就整列隐藏，不影响下载。
import { ref, computed, onMounted } from 'vue'
import { Download } from '@element-plus/icons-vue'
import ToolLayout from '../components/ToolLayout.vue'
import {
  DAWNNET_VERSION,
  DAWNNET_PLATFORMS,
  dawnnetFile,
  dawnnetUrl,
  isAvailable,
  sumsUrl,
  parseSums,
} from '../utils/dawnnet'

const sums = ref({})
const hasSums = computed(() => Object.keys(sums.value).length > 0)

onMounted(async () => {
  try {
    const res = await fetch(sumsUrl(), { cache: 'no-cache' })
    if (res.ok) sums.value = parseSums(await res.text())
  } catch {
    // 校验值只是附加信息，取不到就不显示
  }
})

const rows = DAWNNET_PLATFORMS.map((p) => ({
  ...p,
  file: dawnnetFile(p),
  url: dawnnetUrl(p),
  ok: isAvailable(p),
}))
</script>

<template>
  <ToolLayout name="远程控制">
    <header class="net-intro">
      <h1 class="tool-heading">dawnnet 客户端</h1>
      <p class="net-lead">
        凭管理员给的 8 位入网码，让管理员远程操作这台机器。单文件，免安装，无需管理员权限。
      </p>
    </header>

    <section class="tool-panel net-panel" aria-labelledby="net-dl">
      <h2 id="net-dl">
        下载 <span class="net-ver">v{{ DAWNNET_VERSION }}</span>
      </h2>
      <div class="net-table-wrap">
        <table class="net-table">
          <thead>
            <tr>
              <th>系统</th>
              <th>架构</th>
              <th>下载</th>
              <th v-if="hasSums">SHA-256</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in rows" :key="r.file">
              <td>{{ r.osLabel }}</td>
              <td>{{ r.archLabel }}</td>
              <td>
                <a v-if="r.ok" class="net-dl" :href="r.url" download
                  ><el-icon><Download /></el-icon>{{ r.file }}</a
                >
                <span v-else class="net-soon">暂不提供</span>
              </td>
              <td v-if="hasSums" class="net-hash">
                <code v-if="sums[r.file]" :title="sums[r.file]">{{ sums[r.file] }}</code>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="net-note">Linux / macOS 下载后需先 <code>chmod +x</code>。</p>
    </section>

    <section class="tool-panel net-panel" aria-labelledby="net-remote">
      <h2 id="net-remote">使用</h2>
      <p>在要被控制的机器上运行，并保持窗口开着（WinPE 同样适用）：</p>
      <pre class="net-code">dawnnet remote ABCD-EFGH --name pe-box</pre>
      <p>管理员在自己的机器上运行 connect，再按它打印的命令用 ssh / sftp 连接：</p>
      <pre class="net-code">dawnnet connect ABCD-EFGH --name pe-box</pre>
      <ul class="net-opts">
        <li>入网码不区分大小写，横杠可省。</li>
        <li>两端的 <code>--name</code> 要一致。</li>
        <li>码有次数和有效期，用完或过期请向管理员重新申请。</li>
        <li>结束时在被控端按 Ctrl-C。</li>
        <li>Windows 弹出防火墙提示时，允许或取消均可。</li>
      </ul>
    </section>

    <section class="tool-panel net-panel" aria-labelledby="net-lic">
      <h2 id="net-lic">许可</h2>
      <p>
        dawnnet 以 MIT 许可发布。第三方许可见源码 <code>client/THIRD_PARTY/</code>，或运行
        <code>dawnnet licenses</code>。
      </p>
    </section>
  </ToolLayout>
</template>

<style scoped>
.net-intro {
  margin-bottom: var(--tool-heading-gap);
}
.net-lead {
  margin: 8px 0 0;
  color: var(--muted);
  font-size: 14px;
  line-height: 1.7;
}
.net-panel {
  padding: var(--tool-panel-padding);
  margin-bottom: 16px;
  font-size: 14px;
  line-height: 1.75;
  overflow-wrap: anywhere;
}
.net-panel h2 {
  margin: 0 0 12px;
  font-size: 16px;
  font-weight: 600;
}
.net-panel h3 {
  margin: 22px 0 6px;
  font-size: 14px;
  font-weight: 600;
}
.net-panel p {
  margin: 8px 0;
}
.net-ver {
  margin-left: 6px;
  color: var(--muted);
  font-size: 13px;
  font-weight: 400;
}
.net-table-wrap {
  overflow-x: auto;
}
.net-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.net-table th,
.net-table td {
  padding: 8px 10px;
  text-align: left;
  border-bottom: 1px solid var(--border);
  white-space: nowrap;
}
.net-table th {
  color: var(--muted);
  font-weight: 500;
}
.net-dl {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--accent);
  text-decoration: none;
}
.net-dl:hover {
  text-decoration: underline;
}
.net-hash code {
  display: inline-block;
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
  vertical-align: bottom;
}
.net-soon {
  color: var(--muted);
  font-size: 12px;
  white-space: normal;
}
.net-note {
  color: var(--muted);
  font-size: 12px;
}
.net-code {
  margin: 8px 0;
  padding: 10px 12px;
  overflow-x: auto;
  border-radius: 6px;
  background: var(--el-fill-color-light);
  font:
    13px/1.7 ui-monospace,
    SFMono-Regular,
    Consolas,
    monospace;
  white-space: pre;
}
.net-opts {
  margin: 8px 0;
  padding-left: 20px;
}
.net-panel code {
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--el-fill-color-light);
  font-size: 12.5px;
}
.net-code {
  tab-size: 4;
}
</style>
