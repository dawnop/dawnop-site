import { num, bytes, toggle, QUOTA_NOTE } from './helpers.js'

export default {
  id: 'paste',
  source: 'paste',
  putAll: true,
  title: '剪贴板',
  hint: `匿名公开提交的大小与存量上限。${QUOTA_NOTE}`,
  hidden: [],
  groups: [
    {
      key: 'main',
      tier: 'common',
      fields: [
        bytes('max_bytes', '单条正文上限', 'KiB', 1, 262144, { tip: '最大 256 KiB，只能调小。' }),
        toggle('allow_permanent', '允许「永久」有效期', {
          tip: '开启后提交者可选「永久」；关闭时只有 1 小时、1 天、7 天、30 天。',
        }),
        num('stored_count', '全站最多保存条数', '条', 1, 100000),
        bytes('stored_bytes', '全站正文总量', 'MiB', 1, 1073741824),
      ],
    },
    {
      key: 'quota',
      tier: 'advanced',
      title: '提交额度',
      matrix: {
        cols: ['每分钟条数', '每天条数', '每天正文'],
        rows: [
          { label: '单来源', keys: ['source_minute', 'source_day', 'source_day_bytes'] },
          { label: '全站', keys: [null, 'global_day', 'global_day_bytes'] },
        ],
      },
      fields: [
        num('source_minute', '单来源 每分钟条数', '条', 1, 60),
        num('source_day', '单来源 每天条数', '条', 1, 10000),
        bytes('source_day_bytes', '单来源 每天正文', 'MiB', 1, 104857600),
        num('global_day', '全站 每天条数', '条', 1, 100000),
        bytes('global_day_bytes', '全站 每天正文', 'MiB', 1, 1073741824),
      ],
    },
  ],
}
