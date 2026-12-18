// 七牛直传的共用实现：管理端文件管理器（fmApi.uploadFile）与公开上传链接页（dropApi）都走这里。
// 本模块不依赖任何鉴权实例，只拿后端签好的「key + 上传凭证」干活，故公开页引入它不会带进管理员 token。
//
// qiniu-js 按文件大小自动选通道：≤4MB 表单直传，>4MB 分片上传（v2，4MB/片、分片并发、
// localStorage 断点续传），大文件不再受表单上传 1GB 上限约束。上传域名由 qiniu-js 按凭证里的
// 空间自动查询区域（useCdnDomain 走加速域名），不用后端回的 up_host：那是后端代理上传自己用的
// 地址，管理端一直不读它，这里保持同样的行为。
//
// qiniu-js 用动态 import：fmApi 经 api/index.js 处在首屏入口的静态依赖图里，静态引入会把
// qiniu-js（约 40KB gz）拖进每个读者都要下载的首屏 chunk。改成真正上传时才加载。

// file: File/Blob；key、token：后端 /upload-token 回的对象 key 与上传凭证；
// fname：七牛侧记录的原始文件名；onProgress(0..1) 可选；signal（AbortSignal）可选，中止时
// 退订上传并 reject 名为 AbortError 的 Error。成功 resolve，失败 reject Error。
//
// upHost（可选）：后端回的 up_host。只有它不是七牛默认上传域时才采用（本地假七牛、私有部署），
// 默认域保持 qiniu-js 按空间区域自动查询，不因后端默认值而改变既有行为。
const DEFAULT_UP = /^https:\/\/upload\.qiniup\.com\/?$/i
function upConfig(upHost) {
  if (!upHost || DEFAULT_UP.test(upHost)) return {}
  try {
    const u = new URL(upHost)
    return { uphost: u.host, upprotocol: u.protocol.replace(':', '') }
  } catch {
    return {}
  }
}
export async function directUpload(file, key, token, fname, onProgress, signal, upHost, mimeType) {
  const qiniuJs = await import('qiniu-js')
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(Object.assign(new Error('已取消'), { name: 'AbortError' }))
    const observable = qiniuJs.upload(
      file,
      key,
      token,
      { fname, ...(mimeType ? { mimeType } : {}) },
      { useCdnDomain: true, ...upConfig(upHost) },
    )
    const sub = observable.subscribe({
      next: (res) => {
        if (onProgress && res?.total) onProgress(res.total.percent / 100)
      },
      error: (err) => reject(new Error(err?.message || '上传失败')),
      complete: () => resolve(),
    })
    signal?.addEventListener('abort', () => {
      sub.unsubscribe()
      reject(Object.assign(new Error('已取消'), { name: 'AbortError' }))
    })
  })
}
