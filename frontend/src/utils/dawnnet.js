// dawnnet 客户端的发布信息，公开下载页 /net 的唯一数据源。
// 发新版客户端时只改 DAWNNET_VERSION（并把产物与 SHA256SUMS 传到对应 CDN 目录）。

export const DAWNNET_VERSION = '0.1.0'
export const DAWNNET_CDN = 'https://cdn.dawnop.com/dawnnet'

// Windows 版是否已内嵌 EasyTier。官方 Windows 包里的 Packet.dll 属于 Npcap，不能再分发，
// 所以 Windows 版内嵌的是本仓库 workflow 自编译（关闭 faketcp）的 easytier。
// 那份产物的 sha256 钉进 client/scripts/fetch-easytier.sh 的 WIN_NOFAKETCP_SHA256、
// Windows 版 dawnnet 也据此构建并上传 CDN 之后，才把这里改成 true；在此之前页面隐藏该项下载。
export const DAWNNET_WINDOWS_BUNDLED = false

// 与 client/scripts/build.sh 产出的文件名一一对应：dawnnet-<os>-<arch>[.exe]
export const DAWNNET_PLATFORMS = [
  {
    os: 'windows',
    osLabel: 'Windows / WinPE',
    arch: 'amd64',
    archLabel: 'x86-64',
    ext: '.exe',
    // 未内嵌 EasyTier 时不提供下载
    available: DAWNNET_WINDOWS_BUNDLED,
  },
  { os: 'linux', osLabel: 'Linux', arch: 'amd64', archLabel: 'x86-64', ext: '' },
  { os: 'linux', osLabel: 'Linux', arch: 'arm64', archLabel: 'ARM64', ext: '' },
  { os: 'darwin', osLabel: 'macOS', arch: 'amd64', archLabel: 'Intel', ext: '' },
  { os: 'darwin', osLabel: 'macOS', arch: 'arm64', archLabel: 'Apple 芯片', ext: '' },
]

// 其余平台恒可下载
export function isAvailable(p) {
  return p.available !== false
}

export function dawnnetFile(p) {
  return `dawnnet-${p.os}-${p.arch}${p.ext}`
}

function base() {
  return `${DAWNNET_CDN}/${DAWNNET_VERSION}`
}

export function dawnnetUrl(p) {
  return `${base()}/${dawnnetFile(p)}`
}

// 校验值由站点自己托管（同源 /dawnnet/<版本>/SHA256SUMS，部署时放进前端静态目录），
// 与二进制的下载源（CDN）分开：既不涉及跨域，也避免下载源被替换时校验值跟着一起被换。
// 文件不存在时 SPA 兜底会回 index.html，parseSums 解析不出任何行，页面就不显示这一列。
export function sumsUrl() {
  return `/dawnnet/${DAWNNET_VERSION}/SHA256SUMS`
}

// 解析 sha256sum 的输出：每行「<64 位十六进制>  <文件名>」，文件名前可能有 * 号（二进制模式）。
// 返回 { 文件名: 哈希 }；格式不对的行直接忽略。
export function parseSums(text) {
  const out = {}
  for (const line of String(text).split('\n')) {
    const m = /^([0-9a-fA-F]{64}) [ *](.+)$/.exec(line.trim())
    if (m) out[m[2]] = m[1].toLowerCase()
  }
  return out
}
