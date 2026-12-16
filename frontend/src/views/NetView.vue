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
  DAWNNET_WINDOWS_BUNDLED,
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

const EASYTIER_SRC = 'https://github.com/EasyTier/EasyTier/tree/v2.6.4'
</script>

<template>
  <ToolLayout name="组网">
    <header class="net-intro">
      <h1 class="tool-heading">dawnnet 客户端</h1>
      <p class="net-lead">
        用管理员给的 8 位加入码，把这台机器接入 dawnop
        的私有网络。单个可执行文件，免安装，默认不需要管理员权限。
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
                <span v-else class="net-soon"
                  >Windows 版即将提供；现可自备 easytier 配合 <code>--easytier-bin</code></span
                >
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

    <section class="tool-panel net-panel" aria-labelledby="net-use">
      <h2 id="net-use">用法</h2>
      <p>
        加入网络，并在本机 <code>127.0.0.1:1080</code> 开一个 SOCKS5
        网关，经它访问网络里的其他设备：
      </p>
      <pre class="net-code">dawnnet join ABCD-EFGH</pre>
      <p>
        加入码不区分大小写，横杠可省，<code>I L O</code> 会按
        <code>1 1 0</code> 处理。成功后会打印虚拟 IP；按 Ctrl-C 退出，或在另一个终端运行：
      </p>
      <pre class="net-code">
dawnnet status
dawnnet leave</pre>

      <h3>让管理员远程操作这台机器（--remote）</h3>
      <p>
        加上 <code>--remote</code> 会在本机 <code>127.0.0.1</code> 启动一个极简 SSH
        服务，只认管理员的公钥，只支持执行命令和
        sftp，没有终端和端口转发，每次启动换一把主机密钥（指纹会打印出来）。网络里只有这一个端口可达。它以启动
        dawnnet 的用户权限运行。
      </p>
      <pre class="net-code">dawnnet join ABCD-EFGH --remote</pre>
      <p>管理员一侧经 SOCKS5 连过来：</p>
      <pre class="net-code">
ssh -o ProxyCommand="ncat --proxy 127.0.0.1:1080 --proxy-type socks5 %h %p" \
    -p &lt;ssh 端口&gt; &lt;用户&gt;@&lt;虚拟 IP&gt; &lt;命令&gt;</pre>
      <p>没有 ncat 的话，OpenBSD 版 <code>nc</code> 等价：</p>
      <pre class="net-code">
ssh -o ProxyCommand="nc -X 5 -x 127.0.0.1:1080 %h %p" \
    -p &lt;ssh 端口&gt; &lt;用户&gt;@&lt;虚拟 IP&gt; &lt;命令&gt;</pre>
      <p>
        Windows 自带的 OpenSSH 客户端没有现成的 SOCKS 工具，可借用 Git for Windows 自带的
        <code>connect.exe</code>（路径按实际安装位置调整）：
      </p>
      <pre class="net-code">
ssh -o ProxyCommand="\"C:/Program Files/Git/mingw64/bin/connect.exe\" -S 127.0.0.1:1080 %h %p" -p &lt;ssh 端口&gt; &lt;用户&gt;@&lt;虚拟 IP&gt; &lt;命令&gt;</pre>

      <h3>WinPE / 受限环境</h3>
      <p>
        不需要安装，也不需要联网之外的任何依赖：把 <code>dawnnet-windows-amd64.exe</code> 放到 U
        盘或 PE 的可写目录，在命令提示符里直接运行。HTTPS 证书内置，不依赖系统根证书库。
      </p>
      <pre class="net-code">
X:\&gt; dawnnet-windows-amd64.exe join ABCD-EFGH --remote
X:\&gt; dawnnet-windows-amd64.exe status</pre>
      <p v-if="!DAWNNET_WINDOWS_BUNDLED" class="net-note">
        Windows 版目前不内嵌 EasyTier：官方 Windows 包里带的 Packet.dll 属于
        Npcap，许可不允许我们再分发，而关闭 faketcp 特性也去不掉这个依赖，暂无可行的自编译方案。
        请自备官方 <code>easytier-core.exe</code> 与 <code>easytier-cli.exe</code>（需自行安装
        Npcap，放在同一目录），运行
        <code>dawnnet join ABCD-EFGH --easytier-bin 目录\easytier-core.exe</code>。
      </p>
      <h3>其他选项</h3>
      <ul class="net-opts">
        <li><code>--name 名称</code> 在管理后台显示的设备名，默认取主机名</li>
        <li><code>--socks5 端口</code> SOCKS5 端口，默认 1080，<code>0</code> 关闭</li>
        <li>
          <code>--tun</code>
          改为创建虚拟网卡（需要 root / 管理员；Windows 还需要 wintun.dll），整机流量可直接访问网络
        </li>
        <li>
          <code>--ssh-port 端口</code> <code>--remote</code> 的本地端口，默认自动选一个空闲端口
        </li>
      </ul>
      <p class="net-note">
        <code>leave</code> 只停止本机进程；设备凭据会在到期或被管理员移除时失效。
      </p>
    </section>

    <section class="tool-panel net-panel" aria-labelledby="net-lic">
      <h2 id="net-lic">许可与源码</h2>
      <p>
        dawnnet 以 MIT 许可发布。它内置并原样分发了
        <a href="https://github.com/EasyTier/EasyTier" target="_blank" rel="noopener">EasyTier</a>
        v2.6.4（<code>easytier-core</code> / <code>easytier-cli</code>，Windows 版另含
        <code>wintun.dll</code>），EasyTier 以 GNU LGPL-3.0 许可。dawnnet
        把它当作独立程序运行，没有链接，也没有修改；该版本的完整源码在
        <a :href="EASYTIER_SRC" target="_blank" rel="noopener">{{ EASYTIER_SRC }}</a
        >。用 <code>--easytier-bin</code> 可以换成你自己编译的 <code>easytier-core</code>（<code
          >easytier-cli</code
        >
        放在同一目录）。许可证全文随源码发布在 <code>client/THIRD_PARTY/</code>。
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
