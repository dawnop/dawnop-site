import { num, bytes, toggle, radio, ATTACH_MODES, QUOTA_NOTE } from './helpers.js'

export default {
  id: 'chat',
  source: 'chat',
  putAll: true,
  title: '聊天室',
  hint: `匿名消息的大小、保留、附件与新建房间默认值。${QUOTA_NOTE}`,
  // 不渲染、但随保存原样带回的键（后端 PUT 要求带齐全部键）。
  hidden: [
    'max_waiters_per_source',
    'max_wait_s',
    'att_upload_ttl_s',
    'att_url_ttl_hours',
    'att_draft_hours',
    'guest_create',
  ],
  groups: [
    {
      key: 'messages',
      tier: 'common',
      title: '消息',
      fields: [
        num('max_chars', '单条消息字数上限', '字', 1, 2000),
        num('max_links', '每条链接数上限', '个', 0, 20, { tip: '房间允许链接时才生效。' }),
        num('self_delete_minutes', '发送者可撤回时限', '分钟', 0, 1440, {
          tip: '0 表示不能撤回。',
        }),
        num('duplicate_window_s', '重复消息拦截', '秒', 0, 86400, { tip: '0 表示不拦。' }),
      ],
    },
    {
      key: 'defaults',
      tier: 'common',
      title: '新房间默认值',
      fields: [
        num('slowmode_public', '公开房慢速', '秒', 0, 3600),
        num('slowmode_password', '密码房慢速', '秒', 0, 3600),
        toggle('listed_password', '新密码房显示在列表', {
          tip: '关闭则只能凭链接进入。公开房固定显示在列表。',
        }),
        radio('att_default_public', '新公开房附件', ATTACH_MODES),
        radio('att_default_password', '新密码房附件', ATTACH_MODES),
      ],
    },
    {
      key: 'retention',
      tier: 'common',
      title: '保留',
      fields: [
        num('retention_days', '消息保留天数', '天', 0, 3650, {
          tip: '房间未单独设置时生效，0 表示不限。',
        }),
        num('max_messages', '每房最多保留条数', '条', 0, 1000000, {
          tip: '房间未单独设置时生效，0 表示不限。',
        }),
        num('evidence_days', '已删消息原文留存', '天', 0, 180, {
          tip: '仅站长可见，0 表示不留。',
        }),
        num('att_evidence_days', '已删附件文件保留', '天', 0, 180, {
          tip: '撤回或删除后保留原文件的天数，之后删除对象；0 表示下次清理即删。',
        }),
      ],
    },
    {
      key: 'attach',
      tier: 'common',
      title: '附件',
      fields: [
        toggle('att_enabled', '附件总开关', {
          tip: '关闭后不再接收新附件，已发出的照常显示；房间还要单独开启。',
        }),
        num('att_per_message', '每条消息附件数', '个', 1, 9),
        bytes('att_max_image_bytes', '单张图片上限', 'MiB', 1, 20971520, {
          tip: '最大 20 MiB（七牛图片处理限制）。',
        }),
        bytes('att_max_file_bytes', '单个文件上限', 'MiB', 1, 536870912),
        bytes('att_stored_bytes', '附件总量上限', 'GiB', 1, 107374182400, {
          tip: '超出后拒收新附件。',
        }),
      ],
    },
    {
      key: 'quota',
      tier: 'advanced',
      title: '发言额度',
      matrix: {
        cols: ['每分钟条数', '每天条数', '每天正文'],
        rows: [
          { label: '单来源', keys: ['source_minute', 'source_day', 'source_day_bytes'] },
          { label: '单房间', keys: ['room_minute', null, null] },
          { label: '全站', keys: ['global_minute', 'global_day', 'global_day_bytes'] },
        ],
      },
      fields: [
        bytes('stored_bytes', '消息正文总量上限', 'MiB', 1, 1073741824),
        num('source_minute', '单来源 每分钟条数', '条', 1, 120),
        num('source_day', '单来源 每天条数', '条', 1, 20000),
        bytes('source_day_bytes', '单来源 每天正文', 'MiB', 1, 20971520),
        num('room_minute', '单房间 每分钟条数', '条', 1, 1200),
        num('global_minute', '全站 每分钟条数', '条', 1, 3000),
        num('global_day', '全站 每天条数', '条', 1, 200000),
        bytes('global_day_bytes', '全站 每天正文', 'MiB', 1, 209715200),
      ],
    },
    {
      key: 'attquota',
      tier: 'advanced',
      title: '附件额度',
      matrix: {
        cols: ['每分钟附件数', '每天附件数', '每天附件体积'],
        rows: [
          {
            label: '单来源',
            keys: ['att_source_minute', 'att_source_day', 'att_source_day_bytes'],
          },
          { label: '单房间', keys: [null, null, 'att_room_day_bytes'] },
          { label: '全站', keys: [null, 'att_global_day', 'att_global_day_bytes'] },
        ],
      },
      fields: [
        num('att_pending_per_member', '每人未发送附件数', '个', 1, 50),
        num('att_source_minute', '单来源 每分钟附件数', '个', 1, 60),
        num('att_source_day', '单来源 每天附件数', '个', 1, 2000),
        bytes('att_source_day_bytes', '单来源 每天附件体积', 'MiB', 1, 10737418240),
        bytes('att_room_day_bytes', '单房间 每天附件体积', 'MiB', 1, 53687091200),
        num('att_global_day', '全站 每天附件数', '个', 1, 100000),
        bytes('att_global_day_bytes', '全站 每天附件体积', 'GiB', 1, 107374182400),
      ],
    },
    {
      key: 'join',
      tier: 'advanced',
      title: '入房防猜',
      matrix: {
        cols: ['每分钟尝试', '每天尝试'],
        rows: [
          {
            label: '同一来源对同一房间',
            keys: ['join_room_source_minute', 'join_room_source_day'],
          },
          { label: '同一来源', keys: ['join_source_minute', 'join_source_day'] },
        ],
      },
      fields: [
        num('room_token_days', '入房凭证有效期', '天', 1, 30, {
          tip: '输对密码进入密码房后，该浏览器免输密码的天数；改密码或清退全员会提前失效。',
        }),
        num('join_room_source_minute', '同一来源对同一房间 每分钟尝试', '次', 1, 60),
        num('join_room_source_day', '同一来源对同一房间 每天尝试', '次', 1, 2000),
        num('join_source_minute', '同一来源 每分钟尝试', '次', 1, 600),
        num('join_source_day', '同一来源 每天尝试', '次', 1, 20000),
        num('join_room_fail_hour', '单房间错误密码 每小时', '次', 1, 1000, {
          tip: '全部来源合计，满了该房暂停验证。',
        }),
        num('join_fail_global_minute', '全站错误密码 每分钟', '次', 1, 6000),
        num('join_hash_global_minute', '全站密码校验 每分钟', '次', 1, 2000, {
          tip: 'CPU 上限，满了暂停入房。调到 1 可近似关闭新入房。',
        }),
      ],
    },
    {
      key: 'live',
      tier: 'advanced',
      title: '实时连接',
      fields: [
        num('max_waiters', '实时连接总数', '个', 0, 2000, {
          tip: '0 表示关闭实时推送，客户端退回定时刷新（应急开关）。',
        }),
      ],
    },
  ],
}
