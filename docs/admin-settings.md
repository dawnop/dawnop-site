# 后台设置

设置跟着功能走：各功能的设置在它自己页面的「设置」标签里，`/admin/settings` 只放跨功能的「后台显示」与「文件」，
底部列出各功能设置的入口。侧栏分组为 总览 / 内容 / 文件 / 互动 / 系统，「设置」在系统组。

| 页面 | 标签 | 设置内容 |
| --- | --- | --- |
| `/admin/settings` | 无 | 后台显示、文件，以及各功能设置的链接 |
| `/admin/chat` | 房间 / 消息 / 封禁 / 设置 | 消息、新房间默认值、保留、附件（常用）；发言额度、附件额度、入房防猜、实时连接（高级，各自折叠） |
| `/admin/pastes` | 剪贴板 / 设置 | 大小与存量（常用）；提交额度（高级） |
| `/admin/drops` | 上传链接 / 设置 | 新链接默认值 |
| `/admin/net` | 入网码与会话 / 设置 | 授权公钥、新入网码默认值 |

标签进地址：`?tab=settings`。不再有 `/admin/settings?section=...` 深链，也没有重定向。
切换标签不会丢未保存的输入；通过侧栏等离开页面时会提示放弃未保存的修改。每张卡片独立保存和还原；
加载失败时禁用编辑并可重试，保存失败时保留输入。窄屏（≤768px）单列，保存条吸附在底部。
额度类设置用矩阵排列：行是主体（单来源 / 单房间 / 全站），列是周期与计量，窄屏退化为按行分组的纵向列表。
来源指同一 IP；每天的额度按 UTC 日期计，北京时间 08:00 重置。

## 谁来定义

字段（键、标签、单位、范围、层、分组）只在 `frontend/src/settings/schema/*.js` 写一次，
由 `components/settings/SettingsForm.vue` 渲染。范围与后端的校验一致，后端才是权威。
字节类设置按存储单位（KiB / MiB / GiB）显示，最多两位小数，保存为整数字节。

## 每个键在哪一页、哪一层

「常用」直接显示，「高级」在各组的折叠按钮后面。

| 键 | 页面·分组 | 层 | 标签 | 单位 |
| --- | --- | --- | --- | --- |
| `admin_page_size` | 后台显示 | 常用 | 列表每页条数 | 条 |
| `admin_compact` | 后台显示 | 常用 | 紧凑表格 | 开关 |
| `upload_concurrency` | 文件 | 常用 | 同时上传 | 个文件 |
| `download_concurrency` | 文件 | 常用 | 同时下载 | 个文件 |
| `storage_quota_gb` | 文件 | 常用 | 容量（未购资源包时） | GB |
| `text_preview_max_kb` | 文件 | 常用 | 文本预览大小上限 | KiB |
| `drop_expiry_hours` | 上传链接 | 常用 | 有效期 | 小时 |
| `drop_max_files` | 上传链接 | 常用 | 文件数 | 个 |
| `drop_file_max_mb` | 上传链接 | 常用 | 单个文件 | MiB |
| `drop_total_max_mb` | 上传链接 | 常用 | 合计 | MiB |
| `net_authorized_keys` | 远程控制·授权公钥 | 常用 | 公钥列表 | 文本 |
| `net_token_expiry_hours` | 远程控制·新入网码默认值 | 常用 | 有效期 | 小时 |
| `net_token_uses` | 远程控制·新入网码默认值 | 常用 | 可用次数 | 次 |
| `max_bytes` | 剪贴板 | 常用 | 单条正文上限 | KiB |
| `allow_permanent` | 剪贴板 | 常用 | 允许「永久」有效期 | 开关 |
| `stored_count` | 剪贴板 | 常用 | 全站最多保存条数 | 条 |
| `stored_bytes` | 剪贴板 | 常用 | 全站正文总量 | MiB |
| `source_minute` | 剪贴板·提交额度 | 高级 | 单来源 每分钟条数 | 条 |
| `source_day` | 剪贴板·提交额度 | 高级 | 单来源 每天条数 | 条 |
| `source_day_bytes` | 剪贴板·提交额度 | 高级 | 单来源 每天正文 | MiB |
| `global_day` | 剪贴板·提交额度 | 高级 | 全站 每天条数 | 条 |
| `global_day_bytes` | 剪贴板·提交额度 | 高级 | 全站 每天正文 | MiB |
| `max_chars` | 聊天室·消息 | 常用 | 单条消息字数上限 | 字 |
| `max_links` | 聊天室·消息 | 常用 | 每条链接数上限 | 个 |
| `self_delete_minutes` | 聊天室·消息 | 常用 | 发送者可撤回时限 | 分钟 |
| `duplicate_window_s` | 聊天室·消息 | 常用 | 重复消息拦截 | 秒 |
| `slowmode_public` | 聊天室·新房间默认值 | 常用 | 公开房慢速 | 秒 |
| `slowmode_password` | 聊天室·新房间默认值 | 常用 | 密码房慢速 | 秒 |
| `listed_password` | 聊天室·新房间默认值 | 常用 | 新密码房显示在列表 | 开关 |
| `att_default_public` | 聊天室·新房间默认值 | 常用 | 新公开房附件 | 关闭 / 仅图片 / 图片与文件 |
| `att_default_password` | 聊天室·新房间默认值 | 常用 | 新密码房附件 | 关闭 / 仅图片 / 图片与文件 |
| `retention_days` | 聊天室·保留 | 常用 | 消息保留天数 | 天 |
| `max_messages` | 聊天室·保留 | 常用 | 每房最多保留条数 | 条 |
| `evidence_days` | 聊天室·保留 | 常用 | 已删消息原文留存 | 天 |
| `att_evidence_days` | 聊天室·保留 | 常用 | 已删附件文件保留 | 天 |
| `att_enabled` | 聊天室·附件 | 常用 | 附件总开关 | 开关 |
| `att_per_message` | 聊天室·附件 | 常用 | 每条消息附件数 | 个 |
| `att_max_image_bytes` | 聊天室·附件 | 常用 | 单张图片上限 | MiB |
| `att_max_file_bytes` | 聊天室·附件 | 常用 | 单个文件上限 | MiB |
| `att_stored_bytes` | 聊天室·附件 | 常用 | 附件总量上限 | GiB |
| `stored_bytes` | 聊天室·发言额度 | 高级 | 消息正文总量上限 | MiB |
| `source_minute` | 聊天室·发言额度 | 高级 | 单来源 每分钟条数 | 条 |
| `source_day` | 聊天室·发言额度 | 高级 | 单来源 每天条数 | 条 |
| `source_day_bytes` | 聊天室·发言额度 | 高级 | 单来源 每天正文 | MiB |
| `room_minute` | 聊天室·发言额度 | 高级 | 单房间 每分钟条数 | 条 |
| `global_minute` | 聊天室·发言额度 | 高级 | 全站 每分钟条数 | 条 |
| `global_day` | 聊天室·发言额度 | 高级 | 全站 每天条数 | 条 |
| `global_day_bytes` | 聊天室·发言额度 | 高级 | 全站 每天正文 | MiB |
| `att_pending_per_member` | 聊天室·附件额度 | 高级 | 每人未发送附件数 | 个 |
| `att_source_minute` | 聊天室·附件额度 | 高级 | 单来源 每分钟附件数 | 个 |
| `att_source_day` | 聊天室·附件额度 | 高级 | 单来源 每天附件数 | 个 |
| `att_source_day_bytes` | 聊天室·附件额度 | 高级 | 单来源 每天附件体积 | MiB |
| `att_room_day_bytes` | 聊天室·附件额度 | 高级 | 单房间 每天附件体积 | MiB |
| `att_global_day` | 聊天室·附件额度 | 高级 | 全站 每天附件数 | 个 |
| `att_global_day_bytes` | 聊天室·附件额度 | 高级 | 全站 每天附件体积 | GiB |
| `room_token_days` | 聊天室·入房防猜 | 高级 | 入房凭证有效期 | 天 |
| `join_room_source_minute` | 聊天室·入房防猜 | 高级 | 同一来源对同一房间 每分钟尝试 | 次 |
| `join_room_source_day` | 聊天室·入房防猜 | 高级 | 同一来源对同一房间 每天尝试 | 次 |
| `join_source_minute` | 聊天室·入房防猜 | 高级 | 同一来源 每分钟尝试 | 次 |
| `join_source_day` | 聊天室·入房防猜 | 高级 | 同一来源 每天尝试 | 次 |
| `join_room_fail_hour` | 聊天室·入房防猜 | 高级 | 单房间错误密码 每小时 | 次 |
| `join_fail_global_minute` | 聊天室·入房防猜 | 高级 | 全站错误密码 每分钟 | 次 |
| `join_hash_global_minute` | 聊天室·入房防猜 | 高级 | 全站密码校验 每分钟 | 次 |
| `max_waiters` | 聊天室·实时连接 | 高级 | 实时连接总数 | 个 |

## 隐藏键

聊天设置另有六个键不在界面显示：它们与别处耦合，日常不该动。后端照存照校验，界面读到后在保存时原样带回
（聊天与剪贴板的 `PUT` 都要求带齐全部键）。需要改时直接调接口 `PUT /api/chat/admin/settings`（先 `GET` 整个对象，改一个键再整体 `PUT`）。

| 键 | 默认 | 范围 | 为什么藏 |
| --- | --- | --- | --- |
| `max_waiters_per_source` | 6 | 1–50 | 单来源长轮询名额，与客户端同时开的标签页数耦合 |
| `max_wait_s` | 25 | 0–60 | 单次最长等待，与 nginx `proxy_read_timeout` 耦合，改错会 504 |
| `att_upload_ttl_s` | 600 | 60–3600 | 七牛上传凭证寿命 |
| `att_url_ttl_hours` | 2 | 1–12 | 图片链接寿命，与整点取整签名和 CDN 缓存键耦合 |
| `att_draft_hours` | 24 | 1–168 | 未发送附件的清理时限 |
| `guest_create` | 0 | 0 / 1 | 访客建房尚未实现，开关没有效果 |

## 接口

| 存储 | 接口 | 说明 |
| --- | --- | --- |
| `settings` 表 | `GET/PUT /api/settings` | 整数与文本；`PUT` 部分更新，全量校验后同一事务写入 |
| `paste_settings` 表 | `GET/PUT /api/pastes/admin/settings` | `PUT` 必须带齐 9 个键 |
| `chat_settings` 表 | `GET/PUT /api/chat/admin/settings` | `PUT` 必须带齐 48 个键 |

七牛、登录、Tailcat 中继等凭据与连接参数仍走环境配置，不在后台。
单个房间的选项（类型、密码、慢速、保留天数、消息上限、附件模式等）在 `/admin/chat` 的房间对话框里，不属于全局设置。
一些值的含义：

- 授权公钥为空时，持码机器运行 `dawnnet remote` 会被服务端拒绝（`svc/net.remote_keys`，提示「服务器还没有配置授权公钥」）；入网码卡片在这种情况下显示提醒。
- 入房凭证有效期（`room_token_days`）是输对密码进入密码房后，该浏览器免输密码的天数；凭证绑定房间的密码与纪元，改密码或清退全员会让它提前失效。
- 存储配额（`storage_quota_gb`）只是用量条的分母，有七牛资源包时被资源包容量取代；不是上传硬限制。

## 验证

```bash
python3 backend-dawn/scripts/check-settings.py
python3 backend-dawn/scripts/contract_run.py
# 回环：每个可见键在界面改值、保存、从 API 读回；隐藏键不变；schema 键集合与三个 GET 一致
cd frontend && BASE_URL=... API_URL=... node scripts/check-settings-roundtrip.mjs
```

回环脚本需要本地起好带 `contract_fixture` 库的后端与 Vite 开发服务器（见脚本头部注释），不进 CI。
`check-settings.py` 在隔离 JVM/SQLite 中验证默认值、鉴权、上下限、严格整数、部分更新、回滚、并发交叉约束与重启持久化。
