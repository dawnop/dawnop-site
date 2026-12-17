# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

> **状态：已上线并持续演进**（[dawnop.com](https://dawnop.com)）。本文件最初是动工前
> 基于 `program.md` 写的开发计划，第 1–8 节的技术选型与约定仍然有效，但第 6 节的
> 「阶段计划」是历史记录——那些阶段早已完成，此后还发生了本文件未预见的事：Element Plus
> 重构、全站搜索、WebDAV、可视化组件，以及最大的一件——**M6 把整个后端用自制语言
> [Dawn](https://github.com/dawnop/dawn-lang) 重写并全量切流**（见第 2 节的「后端」一行）。
>
> 改动结构后请回来更新「常用命令」「目录结构」，别让本文件重蹈覆辙：它曾在有 4 万行代码
> 的仓库里，开篇写着「本仓库目前为空」。

## 1. 项目目标（来自 program.md）

`dawnop-site` 是一个**风格简洁、干净的个人博客网站**，同时内置一个**后台网盘 / 文件管理**模块。

- **博客前台**：首页、文章页、关于页。文章页需渲染 Markdown 并支持**内嵌 LaTeX**。
- **后台（需登录）**：
  - 文章管理：增删改查、Markdown 文件的上传 / 下载。
  - 文件管理：图片与文本的上传 / 下载，且图片、文本要支持**在线预览**；文件实际存储在
    **七牛云 Kodo 对象存储**（API 文档：https://developer.qiniu.com/kodo/3939/overview-of-the-api）。
- **前后端分离**：后台网盘后续可能要支持其他客户端，因此后端以纯 API 提供服务。
- **后端尽量用 Python**（求简单），数据库用 **SQLite** 即可。

## 2. 技术选型

| 层 | 选型 | 理由 |
|----|------|------|
| 后端 | **Dawn**（自制语言 → JVM 字节码），版本由根目录 `.dawn-version` 钉住 | M6 用 strangler-fig 逐路由迁移，2026-07 全量切流，uvicorn 已退役。见 `backend-dawn/` 与 [`docs/m6-retro.md`](https://github.com/dawnop/dawn-lang/blob/main/docs/m6-retro.md) |
| 后端框架（历史 / 回滚目标） | **FastAPI** + Uvicorn | 原选型。`backend/` 已**冻结**（新功能只进 Dawn，见 CONTRIBUTING）：紧急回滚目标（`backend-dawn/deploy/rollback-to-fastapi.sh`），仍在 CI 里跑确保能启动；契约参照已从「它」搬到 `scripts/golden/*.json` |
| ORM / DB | **SQLAlchemy 2.x** + **SQLite**（Dawn 侧直接用 sqlite-jdbc） | 需求明确指定 SQLite |
| 鉴权 | OAuth2 Password + **JWT**（**PyJWT** + **bcrypt**） | 前后端分离用 token；PyJWT/bcrypt 比 python-jose/passlib 维护更活跃、依赖更少 |
| 对象存储 | 七牛云 **Kodo**，官方 `qiniu` Python SDK | 需求指定 |
| 前端框架 | **Vue 3 + Vite** | 简单、构建快、契合「简洁干净」 |
| Markdown | `markdown-it` | 文章页渲染（`MarkdownView`） |
| Markdown 编辑器 | **md-editor-v3**（CodeMirror6 内核） | 后台写/编辑文章共用；分屏预览、工具栏、暗色 |
| LaTeX | **KaTeX**（编辑器内置 + 文章页 `@mdit/plugin-katex`） | 编辑器与文章页同款渲染；本地实例(不依赖 CDN) |
| 代码高亮 | `highlight.js` | 文章代码块 |
| 文件管理 UI | **自建**（Element Plus + `qiniu-js`） | SVAR 观感：目录树/面包屑/右键菜单/框选多选/拖拽上传/拖动移动/预览编辑/传输列表 |
| 部署 | **Nginx**（托管前端静态 + `/api` 反代 Dawn 后端 `dawnop-dawn`，:8001）+ systemd | 4 核 4G 足够。发版 = CI 出 artifact + `deploy.sh` 拉取，见 `deploy/README.md`。**nginx 配置在 `~/workspace/dawnop-ops/`（私有，不推送）** |

> 这些是推荐默认值。若你（用户）更倾向 Flask / React 等，请在动工前提出，我会相应调整计划。

> **Python 版本基线：`>=3.10`**。生产服务器是 Ubuntu 22.04 LTS，默认 `python3.10`（无 3.14、无 pyenv）。
> 故后端代码须保持 3.10 兼容，**不得使用 3.11+ / 3.14-only 语法**。本地若用更高版本（如 3.14）开发，
> 上线前请在 3.10 下跑一遍 `pytest`。服务器另需安装 nginx；前端只需把本地 `npm run build` 的 `dist/` 传上去，
> 服务器不必装 node。

## 3. 目录结构

> 权威的目录/模块地图在 [`README.md`](README.md#目录结构) 与
> [`backend-dawn/README.md`](backend-dawn/README.md)（§模块地图）——就在代码旁边，改结构时先改那儿。
> 这里给的是够用的骨架。

```
dawnop-site/
├── backend-dawn/               # 生产后端（Dawn → JVM 字节码）
│   ├── core/                   # 可移植包 site_core，66 个模块；共享路由与业务，零 Java
│   │   ├── src/                # config、db/sql、repo、svc 与纯 util/qiniu/tencent，含 Upstream 与 HTTP 类型
│   │   └── dawn.toml           # web/json/sha2，保持 v0.104.0 tag/hash
│   ├── app/jvm/                # JVM 应用，6 个模块；路径依赖 ../../core
│   │   ├── src/                # main、JDBC owner、HTTP 适配与测试用缓存构造
│   │   ├── dawn.toml           # web_jvm、sqlite-jdbc 与 site_core
│   │   └── dawn.lock           # JDBC 3.53.4.0 artifact 字节锁
│   ├── app/native/             # native 单交换入口、SQLite/curl handler 与有界 fd teardown
│   ├── test/{core,jvm}/        # 按原模块路径保存测试与专用夹具
│   ├── test/{sql,native,transport,monitor}/ # 共用 SQL/HTTP 场景与 native consumer
│   ├── build.sh                # 临时镜像跑测试 → 直接 build app/jvm
│   ├── scripts/test_project.py # 生成同模块白盒测试镜像，不扩大私有 API
│   ├── scripts/check_core.py   # native check 与源码依赖闭包门禁，含真实负控
│   ├── scripts/contract_*.py   # 513 golden + 7 具名 skip，本地假七牛
│   └── deploy/                # 既有部署与回滚脚本，S1 不改
│   # backend-dawn.jar 与 lib/ 保持原位置，CI artifact 与部署接口不变
├── backend/                    # FastAPI（已 disable，回滚目标 + 契约参照）。逐文件树见 backend/
│   ├── app/{main,config,database,deps}.py  api/  core/  models/  schemas/
│   ├── tests/                  # pytest（CI 钉 Python 3.10）
│   ├── extensions/             # libsimple.so（不入库，写文章的中文分词器要它）
│   ├── requirements.txt requirements-dev.txt  .env.example  scripts/seed_admin.py
├── frontend/                   # Vue 3 + Vite
│   ├── src/
│   │   ├── views/              # Home, Article, Page(内容/列表), Drop(公开上传链接页), paste/{Layout,List,New,Detail}, NotFound(404 提示页); admin/{Login,Dashboard,Articles,Pages,Tags,Viz,FilesLab,Drops,Net,Pastes,Settings,Monitor}
│   │   ├── components/         # PublicLayout, AdminLayout, ToolLayout(Drop/Paste 共用), SiteHeader, MarkdownView(md+katex), SearchModal, MarkdownDocument(安全预览); monitor/
│   │   ├── composables/        # useFileManager / useUnsavedGuard / useIsMobile
│   │   ├── viz/                # 文章内嵌 Vue 可视化组件的 SFC 编译 + island 运行时
│   │   ├── utils/              # frontmatter / markdownTitle / format / colWidths
│   │   ├── api/                # axios 封装(统一带 token) + fmApi.js(文件管理对接层) + dropApi.js(公开上传页，独立实例) + qiniuUpload.js(直传共用)
│   │   ├── router/ store/      # 公开+受保护路由 / 登录态与共享后台配置
│   │   └── hljs.js setupMdEditor.js  # 按需高亮语言 / 编辑器初始化
│   ├── package.json vite.config.js
├── client/                     # dawnnet 组网客户端（Go，MIT）：join/status/leave，内嵌 EasyTier 与 --remote SSH
│   ├── main.go internal/       # token 归一化、join 接口、et 参数与进程、sshd、state；roots.pem 内置 ISRG 根
│   ├── scripts/                # fetch-easytier.sh（钉 v2.6.4 + sha256，二进制不入库）/ build.sh / fetch-roots.sh
│   ├── e2e/                    # 本机端到端：真 easytier 服务节点 + 假 join 服务
│   └── THIRD_PARTY/            # EasyTier LGPL-3.0 全文与源码地址、Go 依赖许可
├── deploy/                     # nginx 配置不在本仓库，在 ~/workspace/dawnop-ops/（私有，不推送）
│   ├── fail2ban/               # dav 鉴权爆破 jail（**已上线** 2026-07-18，enabled=true）
│   ├── vaultwarden/            # vault.dawnop.com 相关件
│   ├── dawnop-backend.service  # systemd 单元（FastAPI，已 disable，回滚目标）
│   └── README.md               # 部署权威文档（现状 = Dawn）
├── docs/                       # 设计文档 + articles/ + viz/ 组件源
├── scripts/                    # check-no-server-identity.py（守卫）/ fetch-dawn.sh
├── .dawn-version               # 钉住 Dawn 编译器版本
├── .dawn-version.sha256        # 每个 tag 的编译器 jar sha256（与上面同批改，fetch-dawn.sh 强制）
├── .gitignore                  # 必含 .env、*.db、node_modules、__pycache__、dist、backend-dawn.jar
├── CLAUDE.md  CONTRIBUTING.md  README.md  program.md
```

## 4. 数据模型

- **User**：`id, username, password_hash, created_at`（单管理员，启动脚本注入）。
- **Article**：`id, title, slug(唯一), summary, content(markdown), published(bool), page_id(可空), created_at, updated_at`。
  `page_id` 指向所属「文章列表页」（一对多，删除页面置空）。
- **FileObject**：`id, path(相对路径, 唯一), is_dir, key(七牛 key, 可空), content_type, size, created_at, updated_at`。
  文件与**文件夹共用此表**（文件夹 `is_dir=True`、`key` 空），故空文件夹可持久化；
  七牛 `key` 是不透明 uuid，因此**重命名/移动只改 `path`（不动七牛对象）**，复制才真正复制七牛对象。
  本地只存元数据，文件本体在七牛私有空间。
- **Page**：`id, title, slug(唯一), type, description(摘要/SEO), content, nav_visible, nav_order, created_at, updated_at`。
  后台可管理的导航页面；`type` ∈ {`content`(Markdown 内容页), `article_list`(文章列表页, 充当分类)}。
  导航栏 = 固定「首页」+ `nav_visible` 的页面按 `nav_order` 排序。

> 无 Alembic / 无迁移：表结构由 `create_all` 创建；改了模型结构需**重建本地库**
> （删 `backend/*.db` 后重跑 `seed_admin.py`）。`scripts/wipe_qiniu.py` 可清空七牛空间。
>
> `backend/scripts/check_qiniu.py` 是七牛的连通性自检（上传 → stat → 签名下载 → 删一个临时对象），
> **要求 .env 里是真密钥**，故不进 CI、也不在假桶契约的覆盖范围里：假桶在别的每一件事上都更强，
> 唯独答不了「这把 AK/SK 现在还好使吗」。配错密钥或换了空间时跑它。

## 5. 关键 API 草图

- `POST /api/auth/login` → 返回 JWT。
- 文章：`GET /api/articles`（公开，分页）、`GET /api/articles/{slug}`（公开）、
  `POST/PUT/DELETE /api/articles`（需鉴权）、`POST /api/articles/import`（上传 .md）、
  `GET /api/articles/{id}/export`（下载 .md）。
- 文件（`/api/fm`，全部需鉴权；对接前端自建文件管理器 `FilesLabView` + `api/fmApi.js`）：
  `GET ""`（列目录，`?path=qiniu://dir`）、`POST /upload-token`+`POST /register`（**前端直传**，见下）、
  `POST /delete|/rename|/move|/copy`、`POST /create-folder|/create-file`、`POST /save`（文本编辑）、
  `GET /search`、`GET /preview`、`GET /download`、`GET /sign`（返回签名 URL，供直连取字节）、
  `GET /content`（后端代理回传字节，直连被 CORS 拦时的兜底）、`GET /stats`（存储用量）。
  还有 `POST /upload`（后端代理上传，备用 / 其他客户端）。
  返回体沿用 VueFinder 的 `FsData`/`DirEntry` 线格式（历史选型遗留，字段够用未改）。

> **上传 = 前端直传七牛**（省后端流量）：`/upload-token` 下发**限定到具体 key、短时效**的上传凭证
> （SecretKey 不出后端），前端用官方 `qiniu-js` 直传（≤4MB 表单直传、>4MB 自动分片 v2 +
> 断点续传），成功后 `/register` 登记 path↔key。同时上传多文件的并发数走后台「全局设置」。
> `/register` 会先 `stat` 校验对象确已落到七牛、并以七牛 fsize/mimeType 为准（不轻信前端上报），
> 校验不过则拒绝，故「已登记 ⟺ 七牛真实存在」。
>
> **孤儿治理靠账本（`pending_uploads` 表）**：`/upload-token` 每签发一个 key 就记一行，`/register`
> 成功后删该行。于是「孤儿」= 本环境**亲自签发过、却始终没登记**的 key——与共用空间里另一环境
> 登记的对象无关，共用空间清理也不误伤。`scripts/sweep_qiniu_orphans.py` 默认走账本模式（安全）、
> 可选 `--full` 全量比对（危险，仅唯一权威库/生产用，清账本机制上线前的历史孤儿）。
>
> **预览/下载 = 302 重定向到签名 URL**（不经后端中转，省流量）：后端校验登录后 302 跳到
> 七牛私有签名 URL，浏览器随后**直连七牛**取字节；下载用 `?attname=` 强制附件名。这两个 GET
> 由浏览器 `<img>`/下载链接直接发起、带不上 Authorization 头，故支持 `?token=`
> （`deps.get_current_user_flexible`）；前端 `fmApi.previewUrl/downloadUrl` 追加 token。
>
> **图片缩略图（省流量）**：`GET /preview?w=&h=&mode=fit|fill` 对**光栅图**（jpg/png/webp/gif/bmp/tiff，
> svg 等矢量排除）拼七牛 `imageView2` fop（`fit`=等比 `/2`、`fill`=裁剪铺满 `/1`，统一转 webp `q/82`）
> **再签名**（fop 是被签名 URL 的一部分），302 直连七牛取缩略图。网格用 `w320/h200/fill`、侧栏预览用
> `w900/fit`、点开放大查看器仍取**原图**。原图 `size ≤ 50KB`（`_THUMB_MIN_BYTES`）不缩略（省一次处理、
> 缩略图未必更小）。实测 416KB PNG→2.3KB webp。**本地开发七牛测试域名按 path 缓存、忽略 query，
> 无法生效（同它配不了 CORS 的原因），只在生产 storage.dawnop.com 起效**——本地图片仍能显示（回落原图）。
> **文本在线预览/编辑与带进度下载**不能走 302（跨域重定向会把 Origin 变 null，命不中七牛 CORS），
> 故先 `GET /sign` 拿签名 URL 再**直连七牛** `fetch`；直连被 CORS 拦（如本地开发走七牛测试域名，
> 测试域名配不了 CORS）时自动回退 `GET /fm/content` 后端代理，进度不丢。
>
> **需在七牛空间配置 CORS** 才能用文本预览（图片 `<img>`/下载不需要）：允许来源要**逐字匹配**
> （`http://localhost:5173` 与 `http://127.0.0.1:5173` 是两个来源，按需各加；生产加 `https://dawnop.com`），
> 方法 GET/HEAD。生产环境还需把私有空间**绑定自定义 HTTPS 域名**（测试域名 http 且限速，https 站点下混合内容会被拦）。
> 七牛无压缩能力，archive/unarchive 已禁用。

- **WebDAV（可读写，`api/webdav.py`）**：把 `FileObject` 的 path↔key 树以标准 WebDAV 暴露，
  供 Finder / RaiDrive / rclone / Mountain Duck 挂载浏览/预览/下载/**编辑**。读方法 `OPTIONS/PROPFIND/HEAD/GET`，
  写方法 `PUT`(新建/覆盖) / `DELETE` / `MKCOL`(建目录) / `MOVE`(移动改名) / `COPY` / `LOCK`+`UNLOCK`；
  广播 **DAV class 1,2**（含 LOCK → macOS Finder 据此可写挂载，否则只读）。写操作复用 fm 原语
  （`delete/copy/_reparent/_ensure_dirs`），语义同网页管理器：改名/移动只改 path 不动七牛对象、
  复制才真复制、覆盖走「写新 key + 删旧 key」避 CDN 缓存；父目录不存在的写入回 409（客户端应先 MKCOL）。
  **`PUT` 流式上传**：不 `await request.body()` 把整包读进内存，而是边收边写临时文件（内存恒定）、
  再用 `qiniu_client.proxy_upload_file`（`put_file` 自动分片续传、从磁盘按块读）上传，故拖大文件不会顶爆 4G 内存
  （**上传字节仍经后端**——WebDAV 客户端只会 PUT、七牛不接受，后端当翻译器；下载可 302 直连、上传绕不开）。
  `LOCK` 是**假锁**（单管理员无写并发，总是授予、回 opaquelocktoken 不真追踪，仅为让 webdavfs 认为可写）。
  鉴权 **HTTP Basic**（管理员账号，bcrypt 结果带 TTL 缓存挡住挂载高频请求）。
  取字节两条路：**UA 命中会跟随 302 的客户端**（rclone/cyberduck/mountain duck/raidrive）→ 302 直连七牛省流量；
  **其余**（含 macOS webdavfs、Windows mini-redirector，跨域 302 不可靠）→ 后端代理并**透传 Range**
  （QuickLook/流媒体/续传要分段读）。
  **唯一入口 = 专用子域名 `dav.dawnop.com`**（根挂载，客户端只填 `https://dav.dawnop.com`，比子路径更兼容
  iOS/内核挂载器）。**后端路由内部仍是 `/dav`**（FastAPI `prefix="/dav"`），子域名 vhost 把 `/` 反代到后端
  `/dav/`；主域 `dawnop.com/dav` 已下线（404）。href 前缀**跟随请求**（`_dav_prefix` 读 `X-Dav-Prefix`，
  默认 `/dav`；子域名 vhost 由 nginx 传 `X-Dav-Prefix: /` 归一化为空串，让 href 出 `/foo.txt` 而非 `/dav/foo.txt`，
  避免子域名下 `/dav/dav/...` 双前缀 404）。生产 nginx 的 `server dav.dawnop.com` 块在私有运维笔记里：
  DNS A 记录（备案随主域继承）、复用通配符证书 `*.dawnop.com`（acme.sh 自动续、续期钩子 reload nginx）、必须 HTTPS。

- **上传链接（drop，`api/api_drop.dawn` + `svc/drop.dawn`）**：管理员给某个目录发一个临时 token，
  持有者（匿名、不可信）只能往**那一个目录**里**新增**文件，到期/吊销/额度用尽即止。
  管理端 `POST/GET /api/fm/drops`、`POST /api/fm/drops/revoke|delete`（需鉴权）；公开端只认请求头
  `X-Drop-Token`（不读 query / Authorization / cookie）：`GET /api/drop`、`POST /api/drop/upload-token`
  + `POST /api/drop/register`（前端直传，凭证带 `insertOnly` 与 `fsizeLimit`）、`PUT /api/drop/files/{name}`
  （`curl -T` 一步式，流式落盘，必须带 Content-Length）。库里保存完整 token 与 `sha256(token)`（鉴权查摘要，管理列表带 token 供再次复制）；名字只当单个路径段，
  同名自动 `name (1).ext` 不覆盖；register 只收本 drop 签发过的 key（`drop_pending` 账本，同时照写
  `pending_uploads` 供孤儿治理）；额度在写文件行的即时事务里复核并扣减，超额删对象回 413。
  未知 token 404，过期/吊销/用尽/目录没了 410。两张表 `upload_drops`/`drop_pending` 是 Dawn 自己
  `create table if not exists` 建的（FastAPI 冻结，回滚时这组端点不存在）。分享链接形如 `/drop#<token>`。切换为保存 token 时，旧的仅摘要链接及其
  `drop_pending` 记录在一次事务内清除（用户明确要求不保留），已上传文件与 `pending_uploads` 孤儿账本保留。
  一步式 PUT 挂了路由 guard（web 5.1，dawn v0.81.0 起）：token、链接状态、名字、Content-Length（缺或
  chunked 411）与声明长度的额度（413）都在**读请求体之前**判完，被拒不建临时文件（dawn-lang#310 已修）；
  后端落盘上限 5GiB。生产上 curl 一步式的实际单文件上限由 nginx 的 `client_max_body_size` 决定，
  且该 location 须 `proxy_request_buffering off`（否则 nginx 先替匿名请求把体收完），见 `deploy/README.md`。
  WebDAV 除 OPTIONS 外同样先鉴权再读体，PUT 后端上限 512MiB。

- **组网（net，`api/api_net.dawn` + `svc/net.dawn` + `util/easytier.dawn`）**：管理员签发 8 位入网码
  （Crockford base32，显示 `XXXX-XXXX`，输入归一：大写、去横杠、I/L→1、O→0），持有者（匿名）用它向
  EasyTier 服务器节点换一把**设备凭据**入网；network_secret 永不下发。管理端 `POST/GET /api/net/tokens`、
  `POST /api/net/tokens/revoke`、`GET /api/net/devices`、`POST /api/net/devices/delete`（需鉴权）；公开端
  `POST /api/net/join`，只认请求头 `X-Net-Token`，体 `{name}`，回 `{device_id, network_name, credential,
  peers, ssh_authorized_keys, expires_at}`（`no-store`，凭据私钥只此一次，不落库不进日志）。库里存明文与
  `sha256`；未知码 404，过期/吊销/用尽 410。join 先只读复核码，再在**任何事务之外**调 `easytier-cli credential generate`
  （外部命令不得持有 SQLite 写锁；节点卡住也不阻塞其它写），失败回 502 且不扣次数不留设备；随后一个短的即时事务复核状态、
  用带条件的 UPDATE 扣次数、写设备行，这一步输了（并发抢最后一次、期间被吊销/过期）就对刚铸的凭据补一次 `revoke`
  （补偿失败只记日志，仍回原本的 410/404），不留下无设备行的有效凭据；删设备先
  `credential revoke`（实测 ≤5 s 断线）再删行，凭据已自然过期的不调，`force` 容节点不可达。EasyTier 经
  `EasyTier` 效果调用（照 `Upstream`），生产 handler 用 `io.Proc` 以参数数组执行
  `timeout 15 easytier-cli -p <rpc> ...`（不经 shell；JVM 与 native 共用 core 里这一份）。
  配置键 `EASYTIER_CLI`/`EASYTIER_NETWORK_NAME`/`EASYTIER_PEERS`（逗号分隔，下发给设备）/`EASYTIER_RPC`
  （默认 `127.0.0.1:15888`）；缺一则整组路由回 503，其它功能不受影响。两张表 `net_tokens`/`net_devices` 由 Dawn
  的 `--migrate` 建（FastAPI 冻结，回滚时这组端点不存在）。入网码只有 40 位，靠过期/次数/吊销与生产 nginx 对 join
  的限流兜底。后台页 `/admin/net`；设置里的 `net_token_expiry_hours`/`net_token_uses`/`net_device_ttl_days` 与文本项
  `net_authorized_keys`（远程控制授权公钥）见全局设置。契约：qiniu 套配假 `easytier-cli`
  （`scripts/fake_easytier_cli.sh`）跑全流程含竞态，其余套钉 503。

- **远程会话（net 的第二种用法，`svc/net.dawn` 的 remote 一节，表 `net_remotes`）**：同一个 8 位码，持码机器
  （`dawnnet remote <码>`）公布自己的 Tailcat 地址，操作者（`dawnnet connect <码>`）取回后经自建 derper
  中继 ssh/sftp。公开端只认 `X-Net-Token`：`GET /api/net/remote/config`（给授权公钥与中继，不扣次数，因为
  中继写在地址里、要先于地址）、`POST /api/net/remote/register`（扣一次次数，写会话行）、`.../heartbeat`
  （20 秒一次，410 = 会话已被结束，客户端据此退出）、`.../close`、`GET .../lookup`（只列心跳在 60 秒内的，
  不扣次数；用尽的码仍可 lookup，吊销/过期的回 410）。管理端 `GET /api/net/remotes`（不含地址）、
  `POST /api/net/remotes/close`（强制关闭 = 删行）。配置键 `TAILCAT_DERP_HOST/PORT/CERT_PIN/STUN_PORT`，缺
  主机或端口则这组端点 503；不依赖 EasyTier，签发码的三个管理端点在二者任一已配置时可用。会话最长 12 小时且
  不超过码的过期。同码同名的新注册会在同一事务里顶替旧会话（旧端下次心跳得 410 退出），`connect` 遇重名取最近心跳者并提示。后台 `/admin/net` 有「远程会话」卡片。e2e：`client/e2e/remote-r1.sh`（CI 的 `remote-e2e`）。
  部署与 nginx 限流见 `deploy/README.md`。
- 全局设置：`GET/PUT /api/settings`（需鉴权）→ key-value 存 `settings` 表与 DEFAULTS 合并；
  项目包括后台分页/密度、上传/下载并发、存储配额(GB, 用量条展示)、文本预览大小上限(KiB)、
  上传链接创建默认值；Paste 额度也集中到此页，仍走独立设置 API。见 `docs/admin-settings.md`。

- 页面：`GET /api/pages/nav`（公开，导航项）、`GET /api/pages/{slug}`（公开）、
  `GET /api/pages/{slug}/articles`（公开，列表页文章分页）、`GET /api/pages/admin`（需鉴权，全部）、
  `GET /api/pages/admin/{id}`（需鉴权，单行，编辑页取数）、
  `POST/PUT/DELETE /api/pages`（需鉴权）、`POST /api/pages/reorder`（需鉴权，按 id 列表排序）。
- 聊天室（匿名房间，`api/api_chat.dawn` + `svc/chat.dawn` + `repo/repo_chat.dawn` + `util/chat_token.dawn`，设计稿
  `agent-handoff/design-im-rooms-20261217.md`，分刀落地中）：公开端 `GET /api/chat/rooms`、`GET /api/chat/rooms/{slug}`、
  `GET /api/chat/rooms/{slug}/messages`（`limit`/`before`/`after`/`wait`，当前 `wait` 只答短轮询）、`POST .../messages`
  （头 `X-Chat-Key`=浏览器本地 43 字符成员密钥，服务端只存 HMAC；标记 tag 每房间不同；慢速模式、重复拦截、链接上限与
  来源/房间/全站分层额度同一个即时事务）。全部响应 `Cache-Control: no-store`；未知房间与密码房同答 401。
  额度、保留期、每房条数、证据留存、令牌天数等全部是 `chat_settings` 里的可配置项（`repo_chat.LIMITS`），默认值见该文件；
  只做服务端删除（软删留 `removed_body` 供站长看，公开 JSON 永不带出），没有举报、过滤词与举报表。
  表由 `--migrate` 与 JVM 启动建（`board` 种子房间），`--cleanup-chat` 分批清理。长轮询的进程内唤醒 `ChatHub` 见
  `util/chat_hub.dawn`（JVM 实现在 app/jvm，native 不等待）。
- 可视化组件：`GET /api/viz/{slug}`（公开）、`GET /api/viz`（需鉴权，全部）、
  `GET /api/viz/admin/{id}`（需鉴权，单行，编辑页取数）、`POST/PUT/DELETE /api/viz`（需鉴权）。
- 搜索：`GET /api/search?q=&page=&size=`（公开，只搜 `published=1`，size≤50）→ `{total,page,size,query,items[]}`，
  每项含服务端算好的高亮 `title_html`/`excerpt_html`（转义后包 `<mark>`）、`tags`、`word_count`。

> **全站搜索 = SQLite FTS5**（`core/search.py`）+ wangfenjin/simple 扩展做中文分词（字级 + 拼音，只用
> `simple_query` 不启用 jieba）；前端是 ⌘K 命令面板（`components/SearchModal.vue`）。冻结 FastAPI 的分词器启动时择优、
> 逐级降级 `simple → trigram → LIKE`。Dawn 显式配置的扩展加载失败会拒绝启动；
> JVM 同时要求 WAL 读回 `wal`、SQLite 至少 3.51.3，`--engine-info` 仅在内存连接上报告实际版本与 source id。**选型理由、详细设计、部署坑详见
> [`docs/search.md`](docs/search.md)**——尤其：simple 的 `.so` 不入库，**生产需手动下载 linux 版再 scp**
> （fetch 脚本在服务器上连不上 GitHub），rsync 后端要排除 `extensions/libsimple.*`。

> **前端结构**：单应用双布局——`PublicLayout`(前台) 与 `AdminLayout`(后台侧边栏)。登录页在 `/admin/login`，
> 前台不含登录/管理入口。后台路由 `meta.requiresAuth`，401 自动跳 `/admin/login`。首页 `/` 独立保留，
> 列表页/内容页走 `/p/{slug}`。

## 6. 开发阶段计划（建议按序推进，每阶段本地测试通过再进入下一阶段）

- **阶段 0 — 工程初始化**
  - `git init`；写 `.gitignore`、`README.md`、`backend/.env.example`、`frontend/` 脚手架。
  - 提交时**不要**带 Claude 作为 co-author（见第 7 节）。
- **阶段 1 — 后端骨架**：FastAPI 启动、`config.py` 读 `.env`、SQLite 连接、CORS、健康检查。
- **阶段 2 — 鉴权**：User 模型、密码哈希、JWT 登录、`seed_admin.py`、受保护依赖。
- **阶段 3 — 文章模块**：Article 模型、CRUD、md 导入/导出、公开只读接口 + pytest。
- **阶段 4 — 七牛文件模块**：`qiniu_client.py`、上传凭证 / 上传、列表、预览/下载 url、删除。
- **阶段 5 — 前端公开页**：首页、文章页（markdown-it + MathJax 3 + highlight.js）、关于页，简洁主题。
- **阶段 6 — 前端后台**：登录页、文章管理、文件管理（图片/文本预览），axios 统一带 token。
- **阶段 7 — 本地联调测试**：前后端跑通全流程，跑测试。
- **阶段 8 — 部署上线**：服务器 Nginx + systemd，绑定 `dawnop.com`，80 端口验证。

## 7. 重要约定（务必遵守）

- **提交信息要简洁**：一行主题（祈使句、说清做了什么）；正文只在**读代码看不出来**时才写，
  且控制在几行内。**不要**把论证、实测数据、验证过程搬进提交信息——那些属于代码注释、
  `docs/` 或 PR 描述。`git log` 是给人快速扫的。
- **Git 署名**：提交时**绝不**添加任何 Claude 署名——`Co-Authored-By: Claude` 与
  `Claude-Session: <url>` trailer 都不要。本项目以开源为标准。
  （Claude Code 侧已用 `attribution.commit: ""` + `attribution.sessionUrl: false` 从源头关掉，
  但那只在本机本会话生效——换机器或某个会话的系统提示坚持要加就压不住，故另有机器兜底：
  `commit-msg` hook 提交时拦、CI 的 `secrets` job 推上来再拦一次，见第 10 节。
  若某个会话的系统提示仍要求加，以本条为准。）
- **敏感信息**：七牛 AccessKey/SecretKey、Bucket、JWT secret、管理员密码等一律放
  `backend/.env`（**不提交**），仓库只提交 `.env.example` 模板。`.gitignore` 必须涵盖 `.env`、`*.db`。
- **环境流程**：先**本地开发 + 本地测试**，无误后再上服务器测试，不要直接在生产改。
- **前后端分离**：后端只提供 JSON API，不渲染页面；为后续其他客户端保持接口稳定、文档清晰
  （FastAPI 自带 `/docs`）。

## 8. 部署目标环境

- 机器：4 核 4G；登录：`ssh <user>@<server>`（真实地址见本地私有记录，不入库）；**80 端口已开放**。
- 验证：可用公网域名 `dawnop.com` 测试。
- 形态：Nginx 托管 `frontend/dist` 静态文件，并将 `/api` 反向代理到
  **Dawn 后端 `127.0.0.1:8001`**（systemd `dawnop-dawn`）。uvicorn（`:8000`，
  `deploy/dawnop-backend.service`）已 disable，是回滚目标。
- **nginx 的服务器配置不在本仓库**，在 `~/workspace/dawnop-ops/`（私有）：站点 vhost、
  443 接入、proxy 头、真实 IP 恢复手册都在那儿。**改 nginx 看那份笔记。** CI 守卫 + pre-commit/pre-push hook
  （`scripts/check-no-server-identity.py`）挡住服务器身份信息进公开仓库。
  `deploy/README.md` 只讲后端/前端/DB/systemd 那部分。

## 9. 常用命令

```bash
# ---- 后端：Dawn（生产用的这套）----
./backend-dawn/build.sh                 # 取编译器 → 跑 test/ 白盒测试 → 打 jar（+ lib/）
backend-dawn/scripts/download-transport/run.sh --full --work <empty-directory> # Isolated nginx download gates
backend-dawn/scripts/native-entry/run.sh # native 单交换、逐字节 wire、大体、冷启动与先红负控
python3 backend-dawn/scripts/native-package/package.py build <release> --work <new-work> # S12 私有引擎包；离线单元见 deploy/native-package.md
backend-dawn/scripts/native-sqlite/run.sh # native handler、SQL 双臂、真实 FTS、BUSY、ASan/LSan
java -jar backend-dawn/backend-dawn.jar # 跑起来（lib/ 须在 jar 旁边）
python3 backend-dawn/scripts/test_project.py # 独立运行全量白盒单测
python3 scripts/backup_db_mutants.py --work /tmp/site-backup-controls # 备份两臂先红负控，目录须为空
python3 backend-dawn/scripts/check_core.py --negative-controls # core native 门禁
backend-dawn/scripts/clock-fs/run.sh       # Clock/Fs 双臂与真实源码负控
backend-dawn/scripts/monitor-batch/run.sh # S9 双臂批次、隔离、并行和负控（含 HTTP 类型泄漏负控）

# 编译器版本由 .dawn-version 钉住，scripts/fetch-dawn.sh 自动下载并缓存到 .dawn/。
# **升钉是两个文件一起改**：.dawn-version 换 tag，.dawn-version.sha256 补该 tag 的
# sha256（fetch-dawn.sh 每次使用前都验，未记录的 tag 直接失败并把实测值打出来照抄）。
# 同时改语言和后端时的逃生阀（二选一，都跳过校验并明说）：
#   echo main > .dawn-version                                  # 克隆 dawn-lang 现编
#   DAWN_BIN=~/workspace/dawn-lang/bin/dawn ./backend-dawn/build.sh

# ---- 后端：FastAPI（回滚目标 + 契约参照）----
cd backend && python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt     # 生产只装 requirements.txt
python scripts/seed_admin.py            # 初始化管理员
python scripts/fetch_simple_ext.py      # 中文分词扩展（不入库；本机/服务器连不上 GitHub 时手动 scp）
uvicorn app.main:app --reload           # http://127.0.0.1:8000, 文档 /docs
pytest                                  # 全量
pytest tests/test_articles.py::test_x   # 单个测试

# ---- 客户端 dawnnet（Go 1.27.4，不用 Python）----
client/scripts/fetch-easytier.sh        # 先取钉死版本的 EasyTier（校验 sha256），产物在 .gitignore
cd client && go vet ./... && go test ./...     # 无 EasyTier 时加 -tags noembed
client/scripts/build.sh                 # 五平台交叉编译到 client/dist/ + SHA256SUMS；版本默认读 client/VERSION（须与 frontend/src/utils/dawnnet.js 一致，CI 校验）
client/e2e/run.sh <dawnnet> <easytier目录>  # 端到端；WSL2 上加 E2E_SOCKS_LISTEN=0.0.0.0
client/e2e/remote-r1.sh                  # 凭码远程控制：真后端 jar + 本地 derper（需先 build.sh，或设 JAR）

# ---- 前端 ----
cd frontend && npm install
npm run dev                             # Vite 开发服务器
npm run build                           # 产出 dist/
npm run lint                            # eslint（配置 eslint.config.js）
npm run format                          # prettier

# ---- 质量检查（CI 跑的就是这些）----
# ★ 这两条必须在**仓库根**跑，不是在 backend/ 里。根上的 pyproject.toml 同时管着
#   backend/、backend-dawn/scripts/、deploy/、scripts/；在 backend/ 里跑会漏掉后三个，
#   而 CI 是在根上跑的（2026-08-14 因此红过一次：scripts/ 下一个文件没格式化）。
ruff check . && ruff format --check .   # 配置见 pyproject.toml，target 钉 3.10
cd frontend && npm run lint && npm run format:check

# 配置默认值三张表（Dawn 的 get_or / config.py 的 Settings / backend/.env.example），
# 逐键比：值必须一致，只在一边有的键必须写进具名豁免并说明理由。模板还额外被逐行
# 校验只用两个解析器读法相同的写法（值里不许有 # $ \ 引号 export，= 两侧不许有空白）。
python3 scripts/check_config_defaults.py              # 比对，有分歧就 exit 1
python3 scripts/check_config_defaults.py --self-test   # 负控：合成表，每条判词都要能红
python3 scripts/check_config_defaults.py --mutants     # 负控：改真实输入(纯内存)，含干净输入必绿的阳性对照

# ---- 契约 golden（CI 每次 push 都跑，只需 Dawn 后端的 jar）----
python3 backend-dawn/scripts/contract_run.py            # JVM：播种 fixture→起后端→跑四套
backend-dawn/scripts/dual-arm/run.sh                    # JVM/native 各513、真实FTS与四负控
python3 backend-dawn/scripts/contract_run.py --record   # 改了行为后重录，diff 进 review
python3 backend-dawn/scripts/contract_run.py --only read
backend-dawn/scripts/auth-cache/run.sh                  # 双臂认证、40进程防击穿、崩溃恢复与负控
# 期望响应录在 backend-dawn/scripts/golden/*.json。read/edge/webdav 跑在「没有七牛凭据」
# 的后端上；qiniu 那套另起一个后端，把 QINIU_RS_HOST/UP_HOST/DOMAIN 指向本地假七牛
# （contract_qiniu_fake.py，会校验每个 HMAC 签名），于是子目录 COPY、PUT→GET 字节往返、
# 覆盖写换 key、register 的 stat 校验、七牛拒绝→502 全部有 golden。两边 golden 的
# 环境指纹不同（qiniu_configured），互相录不进去。**密钥不进 CI**：假桶只在 127.0.0.1。
# 具名 skip 共 7 条、两类：桶用量统计 3 条（read/edge/qiniu 各一，走计费/空间 API），
# webdav 那套里搬字节的 4 条（get/put/copy/delete file——它跑在无凭据的后端上，
# 同样的路径由 contract_qiniu.py 在假桶上钉住）。理由逐条写在 golden 的 skipped 里。
# 不再需要 FastAPI 陪跑（脚本仍可 --base 指向它，golden 就是契约）。

# ---- 变异体 harness（九个共 161 个变异体，CI 里分 15 个并行 job 跑）----
backend-dawn/scripts/fm-ancestor-contract/run.sh              # 全量，本地约 70 分钟
backend-dawn/scripts/fm-ancestor-contract/run.sh --shard 0/6  # CI 跑的那一片，约 9 分钟
backend-dawn/scripts/fm-ancestor-contract/run.sh --preflight-only  # 只验锚点，约 1 分钟
# 全量 = 不带 --shard。分片按 index 取模，所以 0/6..5/6 恰好是一次全量的划分。
# MUTANT_COVERAGE_OUT=<路径> 让本次运行记下真跑了哪些变异体；
# mutants_coverage.py --coverage-dir <目录> 把各分片拼回去，与 matrix.txt 对账。
python3 backend-dawn/scripts/mutants_coverage.py --self-test

# FastAPI 侧另有两个负控脚本，都**会临时改工作树里的生产文件**，故不进 CI，要手动跑：
#   backend/scripts/updated_at_mutants.py   # 「updated_at 只由显式编辑推进」那一族判词
#   backend/scripts/rollback_chain_mutants.py  # 回滚安全链（见 deploy/README.md「四」）
```

SQLite 五槽缓存的表、语义与验证命令见 `backend-dawn/README.md` 监控段；
`backend-dawn/scripts/ttl-cache/run.sh` 验证双臂、跨进程与只读命中。

## 10. 工程约定（机器强制的部分）

规范尽量落在 CI 与配置里，而不是文档里——文档会过期，CI 不会。

- **CI**（`.github/workflows/ci.yml`，push main + PR + 手动触发）：`changes`（按改动路径选要跑的 job 族，
  见下）、`secrets`（三道守卫 + shellcheck）、
  `backend`（Dawn 测试 + 打 jar 传 artifact + 四套 golden）、
  `native-entry`（native 单交换）、`download-transport`（nginx 下载协议，stock 与 1.31.3 两条腿）、
  `native-acceptance`（S4/S5/S6/S8 双臂验收，含完整负控、资源实测与 sanitizer；三条腿并行）、
  `native-package`（Ubuntu 22.04 私有引擎包、真 systemd 单元与 O1 混合压力）、`mutants`（**15 个并行分片**，
  跑九个变异体 harness 共 161 个变异体）、`mutants-complete`（断言各分片并集覆盖全矩阵）、
  `python-backend`（**钉 Python 3.10**，对齐生产 + ruff，pytest 走 xdist 并行）、`backup-mutants`（备份负控，原为 python-backend 的末步）、`frontend`（lint/format/build）。
  `client`（Go 客户端 `dawnnet`：fetch 钉版 EasyTier → gofmt/vet/test → 五平台交叉编译，产物传 artifact；
  预计约 2-3 分钟，远短于 mutants 分片，只多占一个排队位）。
  任一红都别合。
  Windows 版 dawnnet 暂不内嵌 EasyTier：官方 Windows 包的 `easytier-core.exe` 依赖 Npcap 的 `Packet.dll`
  （许可禁止未授权再分发），且 v2.6.4 在 Windows 上无条件调用 pnet（不止 faketcp 特性），关闭 faketcp
  去不掉这个依赖，故未设自编译 workflow；用户需自备官方 easytier 配合 `--easytier-bin`，详见
  `client/THIRD_PARTY/README.md`。
  > **变异体矩阵是分片跑的，加变异体要顺手看一眼 job 数**。单个变异体约 52s（实测
  > 2026-08-14：`dawn build` 5.9s 吃 236% CPU、`dawn test` 38.4s 只吃 41%），串行 154 个 =
  > 130 分钟出头，曾把 `backend` job 顶到 62 分钟上限被取消。分片规格写在 ci.yml 的
  > `mutants.strategy.matrix`，harness 侧的 `--shard I/N` 在 `backend-dawn/scripts/mutant-shard.sh`。
  > 15 个分片加上另外**十七个** job（changes / secrets / backend / native-entry / download-transport×2 /
  > native-acceptance×3 / native-package / download-metadata / python-backend / backup-mutants / frontend / client /
  > remote-e2e / mutants-complete）是 32（按 ci.yml 实数，全量运行时），并发上限 20，多十二个。再加不会失败，但会排队，
  > 也就不再省墙钟时间。上限的具体数字与这笔账记在 ci.yml 里，改分片数以那儿为准。
  > **这个数以前一直少算一个**（`mutants-complete` 没被数进去，两处都写「另外四个」），
  > 2026-08-15 按 GitHub API 逐次核实后改正：`30c7e79` 21、`52879b2` 22、`8c0046b` 23。
  > **新增 harness 不必改覆盖检查器**：`mutants_coverage.py` 的期望集合是从
  > `scripts/*/matrix.txt` 问树要的，但 ci.yml 的矩阵要手加一行，漏加会被它点名报红。
- **按路径裁剪（仅 PR）**：`changes` job 跑 `scripts/ci_changes.py`，由改动文件算出 `dawn` / `py` / `fe` /
  `client` 四个布尔，被裁掉的 job 显示为 skipped（GitHub 视为通过，分支保护目前没有 required checks）。
  push main 与手动触发永远全量：部署产物与变异体对账只信全量运行。**路径没被任何规则认出就全量**，
  `.github/**` 与该脚本自身改动也全量。新增 job 或新目录时，改脚本里的 `RULES` 与 `CASES`；
  `--self-test` 每次在 CI 里跑，并逐条删规则要求某个用例变红。`py` 族范围刻意宽：
  `.py` 任意位置（ruff）、`backend-dawn/{core,app,deploy}`（配置默认值比对、备份测试）都会带上它。
  **`backend-dawn/deploy/deploy_native.py` 按名字核对 CI 的 job**（含矩阵腿的完整名字，如
  `native-acceptance (sqlite-ttl)`），改 job 名或拆腿要同改它、`deploy-native.sh` 里的 blob 钉与
  `backend/tests/test_native_deploy_proxy.py`。同一 PR 的新推送会取消上一轮（`concurrency`），main 与手动触发不取消。
- **本地 hook（每台开发机装一次）**：`git config core.hooksPath .githooks`（`.githooks/` 已入库）。
  三个 hook 都是把 CI 的红灯提前、省一次往返，临时跳过 `git commit/push --no-verify`：
  `pre-commit`（身份守卫，`--allow-offline` 容离线）、`commit-msg`（Claude 署名守卫）、`pre-push`（身份守卫，严格在线）。
- **服务器身份守卫**（`scripts/check-no-server-identity.py`，CI 的 `secrets` job + 本地 pre-commit/pre-push）：
  拦住 ssh 用户名、本站真实 IP、旁路服务身份（proxy 隧道 / SNI 分流的主机名/端口/组件名）进公开仓库。
  nginx 服务器配置整体在 `~/workspace/dawnop-ops/`（私有，不推送）。
- **Claude 署名守卫**（`scripts/check-no-claude-trailer.py`，CI 的 `secrets` job + 本地 `commit-msg`）：
  拒绝含 `Co-Authored-By: Claude` / `Claude-Session:` 的提交（真人协作者的 `Co-Authored-By` 不拦）。
  规矩见第 7 节；这层是它的机器兜底。
- **密钥值守卫**（gitleaks + `.gitleaks.toml`，CI 的 `secrets` job）：`.gitignore` 只挡 `.env` 文件本身，
  挡不住把七牛 AK/SK、`SECRET_KEY` 抄进被跟踪的源文件/文档——gitleaks 扫的就是这个（钉版本的二进制，非 action）。
- **lint 基线是刻意放松的**：只开无争议的规则，排版归人。每条豁免在配置文件里都写了
  实测理由（`pyproject.toml`、`frontend/eslint.config.js`）。收紧是自觉决定，不是随手加规则。
- **Python 基线 3.10**：`pyproject.toml` 的 `target-version = "py310"` 会拦住 3.11+ 写法在
  3.14 的笔记本上过审。
- **依赖钉版本**：`requirements.txt`（生产）与 `requirements-dev.txt`（含 ruff，钉死）分离；
  `.dawn-version` 钉编译器；`package-lock.json` 入库并用 `npm ci`。
- **钉版本 ≠ 钉产物**：版本号只是个名字，从网上取回来的字节可以换。所以下载物另有 sha256——
  编译器 jar 见 `.dawn-version.sha256`（`fetch-dawn.sh` 下载后与每次缓存命中都验，
  未记录的 tag 硬失败），gitleaks 二进制的校验和直接钉在 `ci.yml` 里。**升钉 = 两个文件同批改。**
- **覆盖率只报数不设门槛**：backend ~80%、compiler ~88%。门槛会被防守。
