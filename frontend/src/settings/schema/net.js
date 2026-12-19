import { num, text } from './helpers.js'

export default {
  id: 'net',
  source: 'admin',
  title: '远程控制',
  hint: '授权公钥决定被控端接受谁登录；入网码默认值只影响新签发的码。',
  hidden: [],
  groups: [
    {
      key: 'keys',
      tier: 'common',
      title: '授权公钥',
      fields: [
        text('net_authorized_keys', '公钥列表', {
          tip: '每行一把 ssh 公钥，可用 # 写注释。为空时持码机器无法运行 remote：服务端会拒绝并提示「服务器还没有配置授权公钥」。',
        }),
      ],
    },
    {
      key: 'defaults',
      tier: 'common',
      title: '新入网码默认值',
      fields: [
        num('net_token_expiry_hours', '有效期', '小时', 1, 720),
        num('net_token_uses', '可用次数', '次', 1, 1000),
      ],
    },
  ],
}
