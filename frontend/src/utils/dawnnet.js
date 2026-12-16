// dawnnet 客户端的发布信息，公开下载页 /net 的唯一数据源。
// 发新版客户端时只改 DAWNNET_VERSION（并把产物与 SHA256SUMS 传到对应 CDN 目录）。

export const DAWNNET_VERSION = '0.1.0'
export const DAWNNET_CDN = 'https://cdn.dawnop.com/dawnnet'

// 与 client/scripts/build.sh 产出的文件名一一对应：dawnnet-<os>-<arch>[.exe]
export const DAWNNET_PLATFORMS = [
  { os: 'windows', osLabel: 'Windows / WinPE', arch: 'amd64', archLabel: 'x86-64', ext: '.exe' },
  { os: 'linux', osLabel: 'Linux', arch: 'amd64', archLabel: 'x86-64', ext: '' },
  { os: 'linux', osLabel: 'Linux', arch: 'arm64', archLabel: 'ARM64', ext: '' },
  { os: 'darwin', osLabel: 'macOS', arch: 'amd64', archLabel: 'Intel', ext: '' },
  { os: 'darwin', osLabel: 'macOS', arch: 'arm64', archLabel: 'Apple 芯片', ext: '' },
]

export function dawnnetFile(p) {
  return `dawnnet-${p.os}-${p.arch}${p.ext}`
}

function base() {
  return `${DAWNNET_CDN}/${DAWNNET_VERSION}`
}

export function dawnnetUrl(p) {
  return `${base()}/${dawnnetFile(p)}`
}

export function sumsUrl() {
  return `${base()}/SHA256SUMS`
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
