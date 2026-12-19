import { num } from './helpers.js'

export default {
  id: 'files',
  source: 'admin',
  title: '文件',
  hint: '文件管理的传输、预览与用量统计。',
  hidden: [],
  groups: [
    {
      key: 'main',
      tier: 'common',
      fields: [
        num('upload_concurrency', '同时上传', '个文件', 1, 8),
        num('download_concurrency', '同时下载', '个文件', 1, 8),
        num('storage_quota_gb', '容量（未购资源包时）', 'GB', 1, 1024, {
          tip: '用量条的总容量；有七牛资源包时自动用资源包容量。',
        }),
        num('text_preview_max_kb', '文本预览大小上限', 'KiB', 16, 10240, {
          tip: '超过上限只提供下载。',
        }),
      ],
    },
  ],
}
