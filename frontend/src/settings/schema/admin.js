import { num, toggle } from './helpers.js'

export default {
  id: 'admin',
  source: 'admin',
  title: '后台显示',
  hint: '后台列表的分页与显示密度。',
  hidden: [],
  groups: [
    {
      key: 'main',
      tier: 'common',
      fields: [
        num('admin_page_size', '列表每页条数', '条', 10, 50, { tip: '文章、剪贴板列表。' }),
        toggle('admin_compact', '紧凑表格'),
      ],
    },
  ],
}
