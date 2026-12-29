import { reactive, computed } from 'vue'
import { requestAttachment, completeAttachment, errorText, errorStatus } from '../api/chatApi'
import { directUpload } from '../api/qiniuUpload'
import { identity } from './useChatIdentity'
import { fmtBytes } from '../utils/format'
import {
  isImageFile,
  displayName,
  stripJpegExif,
  shrinkImage,
  uploadMime,
} from '../utils/chatAttach'

// 输入框的附件托盘（设计稿 4）：选中即上传，流程 申请 -> 七牛直传 -> 完成，发送时只带 id。
// opts.slug；opts.room()：当前房间 JSON（读 attachments 模式与上限）；opts.token()：房间令牌；
// opts.onGate()：401 时回调（令牌失效）。

const DEFAULTS = { perMessage: 4, maxImage: 10 * 1048576, maxFile: 20 * 1048576 }

let seq = 0

function probe(file) {
  // 图片本地预览与宽高（HEIC 等浏览器解不了的会失败，退回文件图标）
  return new Promise((resolve) => {
    const url = URL.createObjectURL(file)
    const img = new Image()
    img.onload = () => resolve({ url, w: img.naturalWidth, h: img.naturalHeight })
    img.onerror = () => {
      URL.revokeObjectURL(url)
      resolve(null)
    }
    img.src = url
  })
}

const REASONS = {
  401: '需要房间密码',
  403: '这个房间不能发送附件',
  413: '文件太大',
  422: '这个文件不能发送',
  423: '房间已锁定',
  429: '操作太频繁，请稍后再试',
  503: '附件功能暂不可用',
}

export function useChatAttachments(opts) {
  const items = reactive([])

  const mode = computed(() => {
    const r = opts.room()
    if (!r || r.state === 'locked') return 0
    return Number(r.attachments) || 0 // 0 关 / 1 仅图片 / 2 图片与文件
  })
  const lim = computed(() => {
    // 房间 JSON：attachments = 生效模式（总开关关时恒为 0），attachment_limits 仅开启时带
    const l = opts.room()?.attachment_limits || {}
    return {
      perMessage: l.per_message || DEFAULTS.perMessage,
      maxImage: l.max_image_bytes || DEFAULTS.maxImage,
      maxFile: l.max_file_bytes || DEFAULTS.maxFile,
    }
  })
  const enabled = computed(() => mode.value > 0)
  const accept = computed(() => (mode.value === 1 ? 'image/*' : undefined))
  const uploading = computed(() => items.some((i) => i.state === 'uploading'))
  const hasError = computed(() => items.some((i) => i.state === 'error'))
  const readyIds = computed(() => items.filter((i) => i.state === 'ready').map((i) => i.id))
  const full = computed(() => items.length >= lim.value.perMessage)

  function reason(e) {
    const st = errorStatus(e)
    const text = errorText(e)
    // 服务端的 detail 本身就是面向用户的中文，优先用；没有再退回状态码映射
    return text && text !== '请求失败，请稍后重试' ? text : REASONS[st] || text
  }

  // 返回拒收提示数组（调用方 toast）
  function add(files, { pasted = false } = {}) {
    const notes = []
    if (!enabled.value) return ['这个房间不能发送附件']
    for (const file of files) {
      if (items.length >= lim.value.perMessage) {
        notes.push(`一条消息最多 ${lim.value.perMessage} 个附件`)
        break
      }
      if (!file.size) {
        notes.push(`「${file.name || '文件'}」是空文件或文件夹，已跳过`)
        continue
      }
      const image = isImageFile(file)
      if (mode.value === 1 && !image) {
        notes.push(`这个房间只能发送图片：「${file.name}」`)
        continue
      }
      const it = reactive({
        uid: ++seq,
        file,
        name: displayName(file, pasted),
        size: file.size,
        kind: image ? 'image' : 'file',
        preview: '',
        w: 0,
        h: 0,
        state: 'uploading',
        progress: 0,
        error: '',
        id: 0,
        att: null,
        stage: '准备中',
      })
      items.push(it)
      run(it)
    }
    return notes
  }

  async function run(it) {
    it.state = 'uploading'
    it.error = ''
    it.progress = 0
    it.ctl?.abort()
    const ctl = new AbortController()
    it.ctl = ctl
    try {
      let blob = it.file
      if (it.kind === 'image') {
        if (!it.preview) {
          const p = await probe(blob)
          if (ctl.signal.aborted) {
            if (p?.url) URL.revokeObjectURL(p.url)
            return
          }
          if (p) Object.assign(it, { preview: p.url, w: p.w, h: p.h })
        }
        blob = await stripJpegExif(blob)
        if (blob.size > lim.value.maxImage) {
          if (/gif$/i.test(blob.type)) throw new Error('GIF 超过大小上限，无法缩放')
          blob = await shrinkImage(blob)
          it.name = it.name.replace(/\.[^.]+$/, '') + blob.name.replace(/^.*(\.[^.]+)$/, '$1')
          if (blob.size > lim.value.maxImage)
            throw new Error(`图片超过 ${fmtBytes(lim.value.maxImage)}`)
        }
      } else if (blob.size > lim.value.maxFile) {
        throw new Error(`文件超过 ${fmtBytes(lim.value.maxFile)}`)
      }
      if (ctl.signal.aborted) return
      it.size = blob.size
      it.stage = '上传中'
      const ctx = { key: identity.key, token: opts.token(), signal: ctl.signal }
      const g = await requestAttachment(
        opts.slug,
        { name: it.name, size: blob.size, kind_hint: it.kind },
        ctx,
      )
      if (ctl.signal.aborted) return
      it.id = g.attachment_id
      await directUpload(
        blob,
        g.key,
        g.token,
        it.name,
        (p) => (it.progress = Math.min(0.99, p)),
        ctl.signal,
        g.up_host,
        it.kind === 'image' ? uploadMime(it.file, blob) : undefined,
      )
      if (ctl.signal.aborted) return
      it.stage = '确认中'
      it.progress = 1
      it.att = await completeAttachment(opts.slug, g.attachment_id, ctx)
      if (ctl.signal.aborted) return
      it.state = 'ready'
    } catch (e) {
      if (
        e?.name === 'AbortError' ||
        e?.code === 'ERR_CANCELED' ||
        e?.name === 'CanceledError' ||
        ctl.signal.aborted
      ) {
        return
      }
      if (errorStatus(e) === 401) opts.onGate?.()
      it.state = 'error'
      it.error = e?.response ? reason(e) : e?.message || '上传失败'
      it.id = 0
    }
  }

  function retry(it) {
    if (it.state === 'error') run(it)
  }
  function remove(it) {
    it.ctl?.abort()
    if (it.preview) URL.revokeObjectURL(it.preview)
    const i = items.indexOf(it)
    if (i >= 0) items.splice(i, 1)
  }
  // 发送时取走托盘里的已完成项；失败可 restore 放回
  function take() {
    return items.splice(0, items.length)
  }
  function restore(taken) {
    if (!taken?.length) return
    if (!items.length) {
      items.splice(0, 0, ...taken)
      return
    }
    // 托盘已有新附件时保留未超上限的部分，其余释放本地预览 URL
    const roomLeft = Math.max(0, lim.value.perMessage - items.length)
    const keep = taken.slice(0, roomLeft)
    const drop = taken.slice(roomLeft)
    if (keep.length) items.splice(0, 0, ...keep)
    release(drop)
  }
  function release(taken) {
    for (const it of taken) if (it.preview) URL.revokeObjectURL(it.preview)
  }
  function clear() {
    items.slice().forEach(remove)
  }

  return {
    items,
    mode,
    lim,
    enabled,
    accept,
    uploading,
    hasError,
    readyIds,
    full,
    add,
    retry,
    remove,
    take,
    restore,
    release,
    clear,
  }
}
