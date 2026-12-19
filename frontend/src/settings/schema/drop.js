import { num } from './helpers.js'

export default {
  id: 'drop',
  source: 'admin',
  title: '上传链接',
  hint: '新链接默认值，已有链接不受影响。',
  hidden: [],
  validate: (v) => (v.drop_total_max_mb < v.drop_file_max_mb ? '合计不能小于单个文件上限' : ''),
  groups: [
    {
      key: 'main',
      tier: 'common',
      fields: [
        num('drop_expiry_hours', '有效期', '小时', 1, 720),
        num('drop_max_files', '文件数', '个', 1, 1000),
        num('drop_file_max_mb', '单个文件', 'MiB', 1, 5120),
        num('drop_total_max_mb', '合计', 'MiB', 1, 51200),
      ],
    },
  ],
}
