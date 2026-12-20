// 聊天附件的纯函数：粘贴/拖放取文件、长文本转附件、JPEG 无损去元数据、超限缩放、命名。
// 全部不碰 DOM 状态，便于单独验证。

// 与后端 svc/chat.dawn 对齐的单条消息文本上限
export const MAX_TEXT_LINES = 20
export const MAX_TEXT_BYTES = 8192

const IMG_EXT = /\.(jpe?g|png|gif|webp|bmp|tiff?|heic|heif|avif)$/i

export function isImageFile(file) {
  return (file.type || '').startsWith('image/') || IMG_EXT.test(file.name || '')
}

const IMG_MIME = {
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  png: 'image/png',
  gif: 'image/gif',
  webp: 'image/webp',
  bmp: 'image/bmp',
  tif: 'image/tiff',
  tiff: 'image/tiff',
  heic: 'image/heic',
  heif: 'image/heif',
  avif: 'image/avif',
}

// 直传时声明给七牛的类型。七牛的 mimeLimit 按它判断，而部分浏览器给 HEIC 等的 file.type 是空串
// （表单里会变成 application/octet-stream），故图片在类型缺失时按扩展名补上。
export function uploadMime(file, blob = file) {
  const t = blob.type || file.type || ''
  if (t.startsWith('image/')) return t
  const m = /\.([A-Za-z0-9]+)$/.exec(file.name || '')
  return (m && IMG_MIME[m[1].toLowerCase()]) || t || undefined
}

// 粘贴事件里的文件。截图常以 items 形式给出而 files 为空，两处都看，按引用去重。
export function filesFromClipboard(data) {
  const out = []
  if (!data) return out
  for (const f of data.files || []) out.push(f)
  if (!out.length) {
    for (const it of data.items || []) {
      if (it.kind === 'file') {
        const f = it.getAsFile()
        if (f) out.push(f)
      }
    }
  }
  return out
}

// 拖放：目录拿不到字节，直接计数后丢弃。返回 {files, folders}。
export function filesFromDrop(dt) {
  const files = []
  let folders = 0
  const items = [...(dt?.items || [])]
  if (items.length && items[0].webkitGetAsEntry) {
    for (const it of items) {
      if (it.kind !== 'file') continue
      const entry = it.webkitGetAsEntry()
      if (entry?.isDirectory) {
        folders++
        continue
      }
      const f = it.getAsFile()
      if (f) files.push(f)
    }
  } else {
    for (const f of dt?.files || []) files.push(f)
  }
  return { files, folders }
}

const pad = (n) => String(n).padStart(2, '0')
export function stamp(d = new Date()) {
  return `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`
}
function extOf(file) {
  const m = /\.([A-Za-z0-9]{1,8})$/.exec(file.name || '')
  if (m) return m[1].toLowerCase()
  const t = (file.type || '').split('/')[1] || 'png'
  return t === 'jpeg' ? 'jpg' : t.replace(/\+.*/, '')
}
// 粘贴来的截图没有文件名（浏览器给 image.png 或空），改成 截图-时间戳.扩展名
export function displayName(file, pasted) {
  const raw = (file.name || '').trim()
  if (pasted && (!raw || /^image\.\w+$/i.test(raw))) return `截图-${stamp()}.${extOf(file)}`
  return raw || `文件-${stamp()}.${extOf(file)}`
}

// 统一换行符，确保行数、字节数计算与上传文件内容一致
export function normalizePastedText(text) {
  return String(text || '').replace(/\r\n?/g, '\n')
}

// 判断粘贴的纯文本是否应自动转为 .txt 附件（纯空白不转）
export function shouldAttachPastedText(text, maxChars = 1000) {
  const normalized = normalizePastedText(text)
  const trimmed = normalized.trim()
  if (!trimmed) return false
  if ([...trimmed].length > maxChars) return true
  if (trimmed.split('\n').length > MAX_TEXT_LINES) return true
  if (new Blob([normalized]).size > MAX_TEXT_BYTES) return true
  return false
}

// 将粘贴文本打包为 UTF-8 纯文本文件，文件名由 displayName(file, false) 原样保留
export function textToAttachmentFile(text) {
  const normalized = normalizePastedText(text)
  return new File([normalized], `文本-${stamp()}.txt`, { type: 'text/plain' })
}

// ---- JPEG 无损去元数据 ----
// 删 APP1（Exif 与 XMP）和 APP13（Photoshop/IPTC），其余段与像素数据原样复制，不重新编码。
// 若原图 EXIF 的 Orientation 不是 1，写回只含 Orientation 的最小 Exif 段，否则手机竖拍照片会被转歪
// （服务端 imageView2 按 Orientation 自动旋转）。返回新 Blob；非 JPEG 或解析失败原样返回。

function readOrientation(view, start, end) {
  // start 指向 "Exif\0\0" 之后的 TIFF 头
  if (end - start < 8) return 1
  const le = view.getUint16(start) === 0x4949
  if (!le && view.getUint16(start) !== 0x4d4d) return 1
  const u16 = (o) => view.getUint16(o, le)
  const u32 = (o) => view.getUint32(o, le)
  if (u16(start + 2) !== 42) return 1
  const ifd = start + u32(start + 4)
  if (ifd + 2 > end) return 1
  const n = u16(ifd)
  for (let i = 0; i < n; i++) {
    const e = ifd + 2 + i * 12
    if (e + 12 > end) return 1
    if (u16(e) === 0x0112) {
      const v = u16(e + 8)
      return v >= 1 && v <= 8 ? v : 1
    }
  }
  return 1
}

function orientationSegment(o) {
  // FFE1 len "Exif\0\0" MM 002A 00000008 0001 | 0112 0003 00000001 oo00 0000 | 00000000
  const b = new Uint8Array(36)
  const v = new DataView(b.buffer)
  v.setUint16(0, 0xffe1)
  v.setUint16(2, 34)
  b.set([0x45, 0x78, 0x69, 0x66, 0, 0], 4)
  v.setUint16(10, 0x4d4d)
  v.setUint16(12, 42)
  v.setUint32(14, 8)
  v.setUint16(18, 1)
  v.setUint16(20, 0x0112)
  v.setUint16(22, 3)
  v.setUint32(24, 1)
  v.setUint16(28, o)
  v.setUint32(32, 0)
  return b
}

export function stripJpegBytes(buf) {
  const u8 = new Uint8Array(buf)
  if (u8.length < 4 || u8[0] !== 0xff || u8[1] !== 0xd8) return null
  const view = new DataView(buf)
  const keep = [u8.subarray(0, 2)]
  let orientation = 1
  let pos = 2
  let removed = false
  while (pos + 4 <= u8.length) {
    if (u8[pos] !== 0xff) return null
    const marker = u8[pos + 1]
    if (marker === 0xff) {
      pos++ // 填充字节
      continue
    }
    if (marker === 0xda) {
      keep.push(u8.subarray(pos)) // SOS 起为熵编码数据，直到文件尾原样保留
      break
    }
    if (marker === 0xd9 || (marker >= 0xd0 && marker <= 0xd8) || marker === 0x01) {
      keep.push(u8.subarray(pos, pos + 2))
      pos += 2
      continue
    }
    const len = view.getUint16(pos + 2)
    if (len < 2 || pos + 2 + len > u8.length) return null
    const seg = u8.subarray(pos, pos + 2 + len)
    const isExif =
      marker === 0xe1 &&
      len >= 8 &&
      u8[pos + 4] === 0x45 &&
      u8[pos + 5] === 0x78 &&
      u8[pos + 6] === 0x69 &&
      u8[pos + 7] === 0x66
    if (marker === 0xe1 || marker === 0xed) {
      removed = true
      if (isExif) orientation = readOrientation(view, pos + 10, pos + 2 + len)
    } else {
      keep.push(seg)
    }
    pos += 2 + len
  }
  if (!removed) return null
  if (orientation !== 1) keep.splice(1, 0, orientationSegment(orientation))
  const total = keep.reduce((s, p) => s + p.length, 0)
  const out = new Uint8Array(total)
  let at = 0
  for (const p of keep) {
    out.set(p, at)
    at += p.length
  }
  return out
}

export async function stripJpegExif(file) {
  if (!/^image\/jpe?g$/i.test(file.type) && !/\.jpe?g$/i.test(file.name || '')) return file
  try {
    const out = stripJpegBytes(await file.arrayBuffer())
    return out
      ? new File([out], file.name, { type: 'image/jpeg', lastModified: file.lastModified })
      : file
  } catch {
    return file
  }
}

// ---- 超限缩放：长边压到 4096，重新编码（顺带去掉所有元数据）----
export async function shrinkImage(file, maxEdge = 4096) {
  const bmp = await createImageBitmap(file, { imageOrientation: 'from-image' })
  try {
    const k = Math.min(1, maxEdge / Math.max(bmp.width, bmp.height))
    const w = Math.max(1, Math.round(bmp.width * k))
    const h = Math.max(1, Math.round(bmp.height * k))
    const canvas = document.createElement('canvas')
    canvas.width = w
    canvas.height = h
    canvas.getContext('2d').drawImage(bmp, 0, 0, w, h)
    const type =
      file.type === 'image/png' || file.type === 'image/webp' ? 'image/webp' : 'image/jpeg'
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, type, 0.85))
    if (!blob) throw new Error('图片缩放失败')
    const ext = type === 'image/webp' ? 'webp' : 'jpg'
    const name = (file.name || 'image').replace(/\.[^.]+$/, '') + '.' + ext
    return new File([blob], name, { type })
  } finally {
    bmp.close?.()
  }
}
