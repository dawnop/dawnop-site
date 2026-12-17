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
        用管理员给的 8 位入网码，让管理员经 ssh / sftp
        远程操作这台机器，适合装系统、救援、WinPE。单个可执行文件，免安装，不需要管理员权限。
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
      <p class="net-note">
        下载后请核对 SHA-256（Linux / macOS：<code>sha256sum &lt;文件&gt;</code>，Windows：<code
          >certutil -hashfile &lt;文件&gt; SHA256</code
        >）。Linux / macOS 需要先 <code>chmod +x</code>。
      </p>
    </section>

    <section class="tool-panel net-panel" aria-labelledby="net-remote">
      <h2 id="net-remote">远程控制</h2>
      <p>
        流量走自建中继，两端都不需要公网地址、不需要管理员权限，Windows
        版也能用。入网码不区分大小写，横杠可省，<code>I L O</code> 会按 <code>1 1 0</code>
        处理。
      </p>
      <p>在要被控制的机器上运行（含 WinPE），启动后保持窗口开着：</p>
      <pre class="net-code">dawnnet remote ABCD-EFGH --name pe-box</pre>
      <p>在控制端运行，然后另开终端用 ssh / sftp 连本机的 2222 端口：</p>
      <pre class="net-code">
dawnnet connect ABCD-EFGH --name pe-box
ssh -p 2222 &lt;用户&gt;@127.0.0.1 &lt;命令&gt;
sftp -P 2222 &lt;用户&gt;@127.0.0.1</pre>
      <p>
        <code>connect</code> 打印的 ssh / sftp
        命令已带好主机密钥校验参数，直接照抄即可。被控端只提供执行命令和
        sftp，没有终端；登录用的是管理员在后台设置的公钥，所以只有管理员的私钥能登录。
      </p>
      <h3>WinPE / 受限环境</h3>
      <p>
        不需要安装，也不需要联网之外的任何依赖：把 <code>dawnnet-windows-amd64.exe</code> 放到 U
        盘或 PE 的可写目录，在命令提示符里直接运行。HTTPS 证书内置，不依赖系统根证书库。
      </p>
      <pre class="net-code">X:\&gt; dawnnet-windows-amd64.exe remote ABCD-EFGH --name pe-box</pre>
      <h3>要注意的几点</h3>
      <ul class="net-opts">
        <li>
          <strong>管理员须先配置公钥。</strong>管理员需在后台「全局设置」填好
          <code>net_authorized_keys</code>（授权公钥），否则被控端没有任何可登录的密钥。
        </li>
        <li>
          <strong>主机密钥指纹。</strong>被控端每次启动都会换一把 ssh
          主机密钥，启动时打印指纹，并随登记一并发布，<code>connect</code>
          会把它钉住：只有登记的那个进程能应答，对不上 ssh 就拒绝连接。
        </li>
        <li>
          <strong>必须指定 <code>--name</code>。</strong>拿到入网码的人都能登记一台假的被控端，所以
          <code>connect</code> 即使只有一台在线也不会静默选中：给 <code>--name</code>
          且名字对得上才直接连；在终端里不给名字时，会显示名字和指纹并要求输入 y
          确认；非交互环境不给
          <code>--name</code> 会直接报错。
        </li>
        <li>
          <strong>入网码的次数与过期。</strong>每台 <code>remote</code> 启动登记一次，消耗码的 1
          次使用；<code>connect</code> 只查询，不消耗。会话最长 12
          小时，且不超过码的过期时间，期间被控端每 20 秒发一次心跳，约 1
          分钟没有心跳就不再能被查到。
        </li>
        <li>
          <strong>强制关闭。</strong
          >管理员可在后台「远程会话」里强制关闭某个会话，或吊销入网码，被控端下一次心跳收到通知后自行退出；在被控端按
          Ctrl-C 则会先注销再退出。
        </li>
        <li>
          <strong>路径。</strong>两端会定期打印 <code>[path]</code> 行，显示当前是
          <code>direct</code>（直连）还是 <code>via DERP</code>（经中继转发），后者更慢但同样可用。
        </li>
        <li>
          Windows 首次运行可能弹出防火墙提示；被控端的 ssh
          服务只监听本机回环地址，选“取消”或“允许”都不影响使用。
        </li>
      </ul>
    </section>

    <section class="tool-panel net-panel" aria-labelledby="net-lic">
      <h2 id="net-lic">许可与源码</h2>
      <p>
        dawnnet 以 MIT 许可发布。传输层用了 tailscale 的
        <a href="https://github.com/tailscale/tailcat" target="_blank" rel="noopener">tailcat</a>
        库（BSD-3-Clause）及其依赖，许可证全文随源码发布在 <code>client/THIRD_PARTY/</code>，
        也可以运行 <code>dawnnet licenses</code> 查看。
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
