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
| 后端 | **Dawn**（自制语言，生产为独立 Native ELF `dawnop-native.service`，JVM 字节码 `dawnop-dawn.service` 保留用于回滚），版本由根目录 `.dawn-version` 钉住 | M6 用 strangler-fig 逐路由迁移，2026-07 全量切流至 Dawn JVM，2026-12 切至独立 Native 守护进程并移除 FastAPI 实现。见 `backend-dawn/` 与 [`docs/m6-retro.md`](https://github.com/dawnop/dawn-lang/blob/main/docs/m6-retro.md) |
| DB | **SQLite**（WAL 模式强制；Native 自带固定私有 SQLite 3.54.1，JVM 回滚臂用 sqlite-jdbc 3.53.4.0） | 需求明确指定 SQLite |
| 鉴权 | OAuth2 Password + **JWT**（HS256，bcrypt 校验） | 前后端分离用 token；Dawn 自实现（`util/jwt.dawn`） |
| 对象存储 | 七牛云 **Kodo**（Dawn 自拼 REST，`qiniu/`） | 需求指定 |
| 前端框架 | **Vue 3 + Vite** | 简单、构建快、契合「简洁干净」 |
| Markdown | `markdown-it` | 文章页渲染（`MarkdownView`） |
| Markdown 编辑器 | **md-editor-v3**（CodeMirror6 内核） | 后台写/编辑文章共用；分屏预览、工具栏、暗色 |
| LaTeX | **KaTeX**（编辑器内置 + 文章页 `@mdit/plugin-katex`） | 编辑器与文章页同款渲染；本地实例(不依赖 CDN) |
| 代码高亮 | `highlight.js` | 文章代码块 |
| 文件管理 UI | **自建**（Element Plus + `qiniu-js`） | SVAR 观感：目录树/面包屑/右键菜单/框选多选/拖拽上传/拖动移动/预览编辑/传输列表 |
| 部署 | **Nginx**（托管前端静态 + `/api` 与 `dav.dawnop.com` 反代 Dawn Native 后端 `dawnop-native.service` `:8001` + 内部 `/_dawn_object` K2 下载交接）+ systemd | 4 核 4G 足够。发版 = CI 出 artifact + `deploy-native.sh` 拉取（JVM 回滚走 `deploy.sh`），见 `deploy/README.md`。**nginx 配置在 `~/workspace/dawnop-ops/`（私有，不推送）** |

> 这些是推荐默认值。若你（用户）更倾向 Flask / React 等，请在动工前提出，我会相应调整计划。

> **Python 版本基线：`>=3.10`**。生产服务器是 Ubuntu 22.04 LTS，默认 `python3.10`（无 3.14、无 pyenv）。
> 故仓库里的 Python（`scripts/`、`tests/`、`backend-dawn/scripts/`、`deploy/`）须保持 3.10 兼容，
> **不得使用 3.11+ / 3.14-only 语法**。本地若用更高版本（如 3.14）开发，上线前请在 3.10 下跑一遍 `pytest`。服务器另需安装 nginx；前端只需把本地 `npm run build` 的 `dist/` 传上去，
> 服务器不必装 node。

## 3. 目录结构

> 权威的目录/模块地图在 [`README.md`](README.md#目录结构) 与
> [`backend-dawn/README.md`](backend-dawn/README.md)（§模块地图）——就在代码旁边，改结构时先改那儿。
> 这里给的是够用的骨架。

```
dawnop-site/
├── backend-dawn/               # 生产后端（Dawn：Native ELF 生产 + JVM 回滚）
│   ├── core/                   # 可移植包 site_core；共享路由与业务，零 Java
│   │   ├── src/                # config、db/sql、repo、svc 与纯 util/qiniu/tencent，含 Upstream 与 HTTP 类型
│   │   └── dawn.toml           # web/json/sha2，保持 v0.110.0 tag/hash
│   ├── app/jvm/                # JVM 回滚应用；路径依赖 ../../core
│   │   ├── src/                # main、JDBC owner、HTTP 适配与测试用缓存构造
│   │   ├── dawn.toml           # web_jvm、sqlite-jdbc 与 site_core
│   │   └── dawn.lock           # JDBC 3.53.4.0 artifact 字节锁
│   ├── app/native/             # 生产独立常驻 TCP 守护进程：合作式 WakeHub 聊天长轮询、纯 Dawn tls/outbound 与 SQLite handler
│   ├── test/{core,jvm}/        # 按原模块路径保存测试与专用夹具
│   ├── test/{sql,native,transport,monitor}/ # 共用 SQL/HTTP 场景与 native consumer
│   ├── build.sh                # 临时镜像跑测试 → 直接 build app/jvm
│   ├── scripts/test_project.py # 生成同模块白盒测试镜像，不扩大私有 API
│   ├── scripts/check_core.py   # native check 与源码依赖闭包门禁，含真实负控
│   ├── scripts/contract_*.py   # 675 golden + 7 具名 skip，本地假七牛
│   └── deploy/                 # Native 生产部署（deploy-native.sh / deploy_native.py / dawnop-native.*）与 JVM 回滚单元（deploy.sh / dawnop-dawn.service）
│   # backend-dawn.jar 与 lib/ 保持原位置，CI artifact 与部署接口不变
├── config/                     # .env.example 模板；本地开发的默认 .env / dawnop.db / extensions/libsimple 都落这里（生产由 systemd 单元的 DAWNOP_ENV 等显式指定）
├── tests/                      # pytest：native 部署代理、库备份（真引擎）、服务器漂移（CI 的 python job）
├── frontend/                   # Vue 3 + Vite
│   ├── src/
│   │   ├── views/              # Home, Article, Page(内容/列表), Drop(公开上传链接页), paste/{Layout,List,New,Detail}, NotFound(404 提示页); admin/{Login,Dashboard,Articles,Pages,Tags,Viz,FilesLab,Drops,Net,Pastes,Chat,Settings,Monitor}
│   │   ├── settings/schema/    # 后台设置字段定义(键/标签/单位/层)，components/settings/SettingsForm 渲染
│   │   ├── components/         # PublicLayout, AdminLayout, ToolLayout(Drop/Paste 共用), SiteHeader, MarkdownView(md+katex), SearchModal, MarkdownDocument(安全预览); monitor/
│   │   ├── composables/        # useFileManager / useUnsavedGuard / useIsMobile
│   │   ├── viz/                # 文章内嵌 Vue 可视化组件的 SFC 编译 + island 运行时
│   │   ├── utils/              # frontmatter / markdownTitle / format / colWidths
│   │   ├── api/                # axios 封装(统一带 token) + fmApi.js(文件管理对接层) + dropApi.js(公开上传页，独立实例) + qiniuUpload.js(直传共用)
│   │   ├── router/ store/      # 公开+受保护路由 / 登录态与共享后台配置
│   │   └── hljs.js setupMdEditor.js  # 按需高亮语言 / 编辑器初始化
│   ├── package.json vite.config.js
├── client/                     # dawnnet 远程控制客户端（Go，MIT）：remote / connect，Tailcat 传输 + 内置 SSH 服务
│   ├── main.go cmd_remote.go internal/  # token 归一化、netapi（/api/net/remote 客户端）、sshd、tcnet；roots.pem 内置 ISRG 根
│   ├── scripts/                # build.sh / fetch-roots.sh / third_party.py
│   ├── e2e/                    # 本机端到端：真 derper + ssh/sftp（tailcat.sh）、真后端 jar（remote-r1.sh）
│   └── THIRD_PARTY/            # Go 依赖许可
├── deploy/                     # nginx 配置不在本仓库，在 ~/workspace/dawnop-ops/（私有，不推送）
│   ├── fail2ban/               # dav 鉴权爆破 jail（**已上线** 2026-07-18，enabled=true）
│   ├── vaultwarden/            # vault.dawnop.com 相关件
│   └── README.md               # 部署权威文档（现状 = Dawn）
├── docs/                       # 设计文档 + articles/ + viz/ 组件源
├── scripts/                    # check-no-server-identity.py（守卫）/ fetch-dawn.sh / fetch-dawn-native.sh
├── .dawn-version               # 钉住 Dawn 编译器版本
├── .dawn-version.sha256        # 每个 tag 的编译器 jar sha256（升钉时须与 .dawn-version 及 scripts/fetch-dawn-native.sh 同批改）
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

> 无 Alembic：表结构由 Dawn 的 `--migrate` 与启动时的 `create table if not exists` 建。
> 建/重置管理员用 Dawn 的 `--seed-admin`（密码走 `DAWNOP_ADMIN_PASSWORD` 或 stdin，见 `deploy/README.md`）；
> 本地要整库 fixture 用 `backend-dawn/scripts/contract_fixture.py`。
>
> 七牛的连通性自检是 `--check-qiniu`（**要求配置里是真密钥**：上传 → stat → 签名下载比对字节 → 删除一个
> 临时对象，退出码 0 通过 / 1 某步失败 / 2 七牛配置不全，不打印密钥），不进 CI；CI 只在假桶上跑它的逻辑。
> 配错密钥或换了空间时在服务器上跑。孤儿清理是 `--sweep-orphans`（默认干跑，`--apply` 才删；默认账本模式，`--full` 全量比对仅限唯一权威库，细则见 `deploy/README.md` 2c）。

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
> 断点续传），成功后 `/register` 登记 path↔key。同时上传多文件的并发数走后台「设置」页。
> `/register` 会先 `stat` 校验对象确已落到七牛、并以七牛 fsize/mimeType 为准（不轻信前端上报），
> 校验不过则拒绝，故「已登记 ⟺ 七牛真实存在」。
>
> **孤儿治理靠账本（`pending_uploads` 表）**：`/upload-token` 每签发一个 key 就记一行，`/register`
> 成功后删该行。于是「孤儿」= 本环境**亲自签发过、却始终没登记**的 key——与共用空间里另一环境
> 登记的对象无关，共用空间清理也不误伤。清理用 Dawn 的 `--sweep-orphans`（账本模式，见第 9 节）。
>
> **预览/下载 = 302 重定向到签名 URL**（不经后端中转，省流量）：后端校验登录后 302 跳到
> 七牛私有签名 URL，浏览器随后**直连七牛**取字节；下载用 `?attname=` 强制附件名。这两个 GET
> 由浏览器 `<img>`/下载链接直接发起、带不上 Authorization 头，故支持 `?token=`
> （`svc/auth.dawn` 的 `current_user_flexible`）；前端 `fmApi.previewUrl/downloadUrl` 追加 token。
>
> **图片缩略图（省流量）**：`GET /preview?w=&h=&mode=fit|fill` 对**光栅图**（jpg/png/webp/gif/bmp/tiff，
> svg 等矢量排除）拼七牛 `imageView2` fop（`fit`=等比 `/2`、`fill`=裁剪铺满 `/1`，统一转 webp `q/82`）
> **再签名**（fop 是被签名 URL 的一部分），302 直连七牛取缩略图。网格用 `w320/h200/fill`、侧栏预览用
> `w900/fit`、点开放大查看器仍取**原图**。原图 `size ≤ 50KB`（`api/api_fm.dawn` 里的 51200 字节阈值）不缩略（省一次处理、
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

- **WebDAV（可读写，`core/src/api/webdav.dawn`）**：把 `FileObject` 的 path↔key 树以标准 WebDAV 暴露，
  供 Finder / RaiDrive / rclone / Mountain Duck 挂载浏览/预览/下载/**编辑**。读方法 `OPTIONS/PROPFIND/HEAD/GET`，
  写方法 `PUT`(新建/覆盖) / `DELETE` / `MKCOL`(建目录) / `MOVE`(移动改名) / `COPY` / `LOCK`+`UNLOCK`；
  广播 **DAV class 1,2**（含 LOCK → macOS Finder 据此可写挂载，否则只读）。写操作复用 fm 原语
  （`delete/copy/_reparent/_ensure_dirs`），语义同网页管理器：改名/移动只改 path 不动七牛对象、
  复制才真复制、覆盖走「写新 key + 删旧 key」避 CDN 缓存；父目录不存在的写入回 409（客户端应先 MKCOL）。
  **`PUT` 流式上传**：不 `await request.body()` 把整包读进内存，而是边收边写临时文件（内存恒定）、
  再用 `qiniu/rs.dawn` 的 `upload_file`（从磁盘按块读）上传，故拖大文件不会顶爆 4G 内存
  （**上传字节仍经后端**——WebDAV 客户端只会 PUT、七牛不接受，后端当翻译器；下载可 302 直连、上传绕不开）。
  `LOCK` 是**假锁**（单管理员无写并发，总是授予、回 opaquelocktoken 不真追踪，仅为让 webdavfs 认为可写）。
  鉴权 **HTTP Basic**（管理员账号，bcrypt 结果带 TTL 缓存挡住挂载高频请求）。
  取字节两条路：**UA 命中会跟随 302 的客户端**（rclone/cyberduck/mountain duck/raidrive）→ 302 直连七牛省流量；
  **其余**（含 macOS webdavfs、Windows mini-redirector，跨域 302 不可靠）→ 生产已上线 **K2 下载交接**
  （`/opt/dawnop/backend/.env` 配置 `DAWN_DOWNLOAD_HANDOFF=on` 与 `DAWN_DOWNLOAD_ORIGIN`，后端仅签发
  `X-Accel-Redirect: /_dawn_object` + `X-Dawn-Download-Target`，由 Nginx 内部直连七牛拉流并**透传 Range**，
  大文件流式传输不再经后端缓冲；未配置 K2 的本地开发默认 `off`，回退后端代理）。
  **唯一入口 = 专用子域名 `dav.dawnop.com`**（根挂载，客户端只填 `https://dav.dawnop.com`，比子路径更兼容
  iOS/内核挂载器）。**后端路由内部仍是 `/dav`**（路由前缀 `/dav`），子域名 vhost 把 `/` 反代到后端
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
  `create table if not exists` 建的。分享链接形如 `/drop#<token>`。切换为保存 token 时，旧的仅摘要链接及其
  `drop_pending` 记录在一次事务内清除（用户明确要求不保留），已上传文件与 `pending_uploads` 孤儿账本保留。
  一步式 PUT 挂了路由 guard（web 5.1，dawn v0.81.0 起）：token、链接状态、名字、Content-Length（缺或
  chunked 411）与声明长度的额度（413）都在**读请求体之前**判完，被拒不建临时文件（dawn-lang#310 已修）；
  后端落盘上限 5GiB。生产上 curl 一步式的实际单文件上限由 nginx 的 `client_max_body_size` 决定，
  且该 location 须 `proxy_request_buffering off`（否则 nginx 先替匿名请求把体收完），见 `deploy/README.md`。
  WebDAV 除 OPTIONS 外同样先鉴权再读体，PUT 后端上限 512MiB。

- **入网码（net，`api/api_net.dawn` + `svc/net.dawn`）**：管理员签发 8 位入网码
  （Crockford base32，显示 `XXXX-XXXX`，输入归一：大写、去横杠、I/L→1、O→0），持有者（匿名）用它做远程控制
  （见下一条）。管理端 `POST/GET /api/net/tokens`、`POST /api/net/tokens/revoke`（需鉴权）。库里存明文与
  `sha256`；未知码 404，过期/吊销/用尽 410。使用次数用带条件的 UPDATE 在即时事务里扣，竞争只一个赢。
  配置只看 Tailcat 中继（`TAILCAT_DERP_HOST`/`TAILCAT_DERP_PORT`），缺一则整组 `/api/net` 路由回 503，其它功能不受影响。
  表 `net_tokens` 由 Dawn 的 `--migrate` 建；`--migrate` 同时 `drop table if exists
  net_devices`（已下线的 EasyTier 设备表）。入网码只有 40 位，靠过期/次数/吊销与生产 nginx 对公开端点的限流兜底。
  后台页 `/admin/net`；设置里的 `net_token_expiry_hours`/`net_token_uses` 与文本项 `net_authorized_keys`（远程控制
  授权公钥）在 `/admin/net` 的「设置」标签里。曾经的 EasyTier 组网（`join`/设备）已于 2026-12 整条下线，由远程控制取代。

- **远程会话（`svc/net.dawn` 的 remote 一节，表 `net_remotes`）**：同一个 8 位码，持码机器
  （`dawnnet remote <码>`）公布自己的 Tailcat 地址，操作者（`dawnnet connect <码>`）取回后经自建 derper
  中继 ssh/sftp。公开端只认 `X-Net-Token`：`GET /api/net/remote/config`（给授权公钥与中继，不扣次数，因为
  中继写在地址里、要先于地址）、`POST /api/net/remote/register`（扣一次次数，写会话行）、`.../heartbeat`
  （20 秒一次，410 = 会话已被结束，客户端据此退出）、`.../close`、`GET .../lookup`（只列心跳在 60 秒内的，
  不扣次数；用尽的码仍可 lookup，吊销/过期的回 410）。管理端 `GET /api/net/remotes`（不含地址）、
  `POST /api/net/remotes/close`（强制关闭 = 删行）。配置键 `TAILCAT_DERP_HOST/PORT/CERT_PIN/STUN_PORT`，缺
  主机或端口则整组 `/api/net` 端点 503。会话最长 12 小时且
  不超过码的过期。同码同名的新注册会在同一事务里顶替旧会话（旧端下次心跳得 410 退出），`connect` 遇重名取最近心跳者并提示。后台 `/admin/net` 有「远程会话」卡片。e2e：`client/e2e/remote-r1.sh`（CI 的 `remote-e2e`）。
  部署与 nginx 限流见 `deploy/README.md`。
- 设置：设置跟着功能走。`GET/PUT /api/settings`（需鉴权，部分更新）存 `settings` 表；剪贴板与聊天各有独立接口
  （`/api/pastes/admin/settings`、`/api/chat/admin/settings`，`PUT` 须带齐全部键）。前端字段只在
  `frontend/src/settings/schema/*.js` 定义，由 `SettingsForm` 渲染：聊天、剪贴板、上传链接、远程控制的设置在各自页面的
  `?tab=settings` 标签里，`/admin/settings` 只留「后台显示」与「文件」及各功能设置的入口；聊天有 6 个隐藏键（保存时原样带回）。
  每个键在哪一页哪一层见 `docs/admin-settings.md`。

- 页面：`GET /api/pages/nav`（公开，导航项）、`GET /api/pages/{slug}`（公开）、
  `GET /api/pages/{slug}/articles`（公开，列表页文章分页）、`GET /api/pages/admin`（需鉴权，全部）、
  `GET /api/pages/admin/{id}`（需鉴权，单行，编辑页取数）、
  `POST/PUT/DELETE /api/pages`（需鉴权）、`POST /api/pages/reorder`（需鉴权，按 id 列表排序）。
- 聊天室（匿名房间，`api/api_chat.dawn` + `svc/chat.dawn` + `repo/repo_chat.dawn` + `util/chat_token.dawn`）：公开端 `GET /api/chat/rooms`（只列公开房，密码房不出现，不泄露其 slug/名称）、`GET /api/chat/rooms/{slug}`、
  `GET /api/chat/rooms/{slug}/messages`（`limit`/`before`/`after`/`wait`；`after`+`wait` 是长轮询，生产 Native 独立守护进程通过合作式 `WakeHub`、JVM 回滚臂通过 `CompletableFuture` 最多挂 `max_wait_s` 秒，名额满或 `max_waiters=0` 时立刻回 `waited:false, retry_ms`）、`POST .../messages`
  （头 `X-Chat-Key`=浏览器本地 43 字符成员密钥，服务端只存 HMAC；标记 tag 每房间不同；慢速模式、重复拦截、链接上限与
  来源/房间/全站分层额度同一个即时事务）。全部响应 `Cache-Control: no-store`；未知房间与密码房同答 401。密码房也可只凭密码进入：`POST /api/chat/join {password}` 经 `chat_rooms.pw_lookup`（HMAC(SECRET_KEY, 密码) 的唯一部分索引，由 `--migrate` 加列，旧密码房改一次密码后才有）找房，限流同 slug 入房但无「每房间失败」档，后台设同一密码回 409，密码最短 8 位；前端 `/chat` 只列公开房，顶栏「密码房」按钮开对话框。
  额度、保留期、每房条数、证据留存、令牌天数等全部是 `chat_settings` 里的可配置项（`repo_chat.LIMITS`），默认值见该文件；
  移除分两种：撤回（`/messages/recall`，公开端留“消息已撤回”占位）与删除（`/messages/delete`，列 `hidden_at`，历史页不再返回，增量读只给 `{id,seq,gone:true}` 让在线客户端摘掉）；两者都留 `removed_body` 供站长看，公开 JSON 永不带出，没有举报、过滤词与举报表。
  表由 `--migrate` 与启动初始化建，不内置任何房间（所有房间一视同仁，站长在后台自建，可锁、可清空、可设密码、可删），`--cleanup-chat` 分批清理。长轮询的进程内唤醒 `ChatHub` 见
  `util/chat_hub.dawn`（生产 Native 守护进程在 `app/native/src/main.dawn` 用合作式 `WakeHub` 异步路由处理，JVM 实现在 `app/jvm`）；先挂号再查库、等待期间不占连接、写事务提交后才 `notify`。
  管理端 `/api/chat/admin/*`（`api/api_chat_admin.dawn` + `svc/chat_admin.dawn`，需鉴权）：房间增改删（只公开房间）、锁/解锁、清空、
  站长发言（`kind=admin`，不受慢速与额度限制）、撤回/删除消息、按来源/成员封禁（可限时、可连带删近 24 小时消息）、设置 GET/PUT、统计。
  `scripts/check-chat.py` 测唤醒时延、丢唤醒竞态、等待名额与各档额度恰好放行 N 条，另含密码房的请出/换密码/加密码唤醒（1.5 秒内回 401）、请出后发帖竞争、入房第 1 档与第 5 档恰好放行 N 次、未知房间与错密码 403 逐字节相同；`chat-boundary-mutants`（2 个分片）钉住游标、公开 JSON、挂号顺序、慢速、封禁，以及入房令牌绑定、五档入房额度与退还、请出/换密码的唤醒，共 28 处。
- 聊天附件（设计稿 `agent-handoff/design-chat-attachments-20261218.md`，后端 B1 至 B6；总开关 `att_enabled` 默认关，房间 `attachments` 为 0 关 / 1 仅图片 / 2 图片与文件）：
  公开端 `POST /api/chat/rooms/{slug}/attachments`（申请槽位：七牛直传凭证，限定单 key、insertOnly、`fsizeLimit`）、`POST .../attachments/{id}/complete`
  （服务端自己 `stat` + `?imageInfo` 判定，不信客户端：大小与声明不符、哈希在封禁表、不是白名单类型一律 422 并删对象；通过才写 files 镜像行
  `chat/<slug>/<yyyy-mm>/<id>-<name>`、销账本、`pending → ready`）、`POST .../attachments/sign`（换签）。消息带 `attachments:[id]` 发送，
  绑定与消息在同一个即时事务里（`ready → linked`，room/member/未绑定三项在预检与 SQL 里各判一次）。读 URL 是整点取整的私有签名 URL。
  生命周期（表 `chat_attachments`，状态 `pending/ready/linked/removed/purging/gone`，`purging` 行就是删除队列，没有第二张表）：撤回或删除消息时 `linked → removed`，
  立即不再签名，对象与镜像行留到 `att_evidence_days`（默认 7，0 = 下一次清理）；到期 `removed → purging`；`--cleanup-chat` 逐行删镜像行与七牛对象，
  再让 CDN 刷新（`QINIU_FUSION_HOST`，尽力而为，失败只记日志），然后 `gone`。**收养**：镜像行的 path 被站长在文件管理器里挪走（不再等于聊天写入的路径），
  清理就不删这个文件也不删对象（行标 `gone`，字节退出计数）。删对象失败的行留在 `purging`，下次重试。未完成的槽位、无人发送的草稿（`att_draft_hours`）、
  消息已被物理删除的附件也由同一趟清理收口；`att-stored` 计数（`chat_budgets`）每趟由行重算。
  **清理要七牛凭据**：`--cleanup-chat` 读和服务同一份 `DAWNOP_ENV`，没有 AK/SK/桶则只做数据库部分、`purging` 队列留给下一次有凭据的运行（队列非空时日志有一行说明）。
  管理端：`GET /api/chat/admin/attachments`（按房间/状态/类型/成员前缀/来源前缀/哈希筛，分页，行总是写明状态与 `removed_by`，只签仍该被看的）、
  `POST .../attachments/destroy`（`{ids,block?,reason?}`，立即销毁，不等保留期，镜像行无论被挪到哪都删；`block` 同时封该内容哈希并带走同哈希未发送的草稿；
  没有七牛凭据回 503，且先于任何改动）、`GET .../blocked-hashes`、`POST .../blocked-hashes/delete`，消息列表加 `has_attachments` 过滤，统计加附件数与字节。
  销毁给原消息换新 `seq` 并唤醒房间，在线读者立刻看到附件消失。门禁：`scripts/chat-attachments-mutants/`（22 个变异体，钉住保留期、镜像行、收养、封禁、队列重试与所有权）、
  `scripts/check-chat.py` 的槽位分钟额度并发、存量上限并发与清理杀进程重跑，契约在 `contract_chat_attach.py`（qiniu 套）与 `contract_chat.py`（无凭据的 503 与参数校验）。
- 可视化组件：`GET /api/viz/{slug}`（公开）、`GET /api/viz`（需鉴权，全部）、
  `GET /api/viz/admin/{id}`（需鉴权，单行，编辑页取数）、`POST/PUT/DELETE /api/viz`（需鉴权）。
- 搜索：`GET /api/search?q=&page=&size=`（公开，只搜 `published=1`，size≤50）→ `{total,page,size,query,items[]}`，
  每项含服务端算好的高亮 `title_html`/`excerpt_html`（转义后包 `<mark>`）、`tags`、`word_count`。

> **全站搜索 = SQLite FTS5**（`core/src/svc/search.dawn`）+ wangfenjin/simple 扩展做中文分词（字级 + 拼音，只用
> `simple_query` 不启用 jieba）；前端是 ⌘K 命令面板（`components/SearchModal.vue`）。原 FastAPI 的分词器启动时择优、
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
  `config/.env`（本地，**不提交**；生产在服务器 `/opt/dawnop/backend/.env`），仓库只提交 `config/.env.example` 模板。`.gitignore` 必须涵盖 `.env`、`*.db`。
- **环境流程**：先**本地开发 + 本地测试**，无误后再上服务器测试，不要直接在生产改。
- **前后端分离**：后端只提供 JSON API，不渲染页面；为后续其他客户端保持接口稳定、文档清晰
  （FastAPI 退役后没有自动生成的 API 文档；契约以 `backend-dawn/scripts/golden/*.json` 为准）。

## 8. 部署目标环境

- 机器：4 核 4G；登录：`ssh <user>@<server>`（真实地址见本地私有记录，不入库）；**80 端口已开放**。
- 验证：可用公网域名 `dawnop.com` 测试。
- 形态：Nginx 托管 `frontend/dist` 静态文件，将 `/api` 与 `dav.dawnop.com` 反向代理到
  **Dawn Native 独立守护进程 `127.0.0.1:8001`**（systemd `dawnop-native.service`，配 `dawnop-native-cleanup.timer`），
  并通过内部 `/_dawn_object` 承接 K2 下载交接。回滚可还原 Native `.prev` 或切回 JVM 回滚单元 `dawnop-dawn.service`（见 `deploy/README.md`）。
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
printf '%s\n' "$PW" | java -jar backend-dawn/backend-dawn.jar --seed-admin [username] # 建/重置管理员，密码不进 argv
java -jar backend-dawn/backend-dawn.jar --check-qiniu # 七牛真密钥自检（临时对象，退出码 0/1/2）
java -jar backend-dawn/backend-dawn.jar --sweep-orphans [--full] [--apply] # 七牛孤儿清理，默认干跑
python3 backend-dawn/scripts/ops-cli/run.py --jar backend-dawn/backend-dawn.jar # 三个运维子命令对假七牛的端到端
python3 backend-dawn/scripts/ops-cli/mutants.py --jar backend-dawn/backend-dawn.jar # 它们的先红负控（每个变异体建一个 jar，约 10 s）
python3 backend-dawn/scripts/test_project.py # 独立运行全量白盒单测
python3 backend-dawn/scripts/test_project.py --check-only # 几秒跑白盒镜像的 dawn check（含未用 import），报错已映射回仓库路径与行号；--self-test 校验映射
python3 scripts/backup_db_mutants.py --work /tmp/site-backup-controls # 备份两臂先红负控，目录须为空
python3 backend-dawn/scripts/check_core.py --negative-controls # core native 门禁
backend-dawn/scripts/clock-fs/run.sh       # Clock/Fs 双臂与真实源码负控
backend-dawn/scripts/monitor-batch/run.sh # S9 双臂批次、隔离、并行和负控（含 HTTP 类型泄漏负控）

# 编译器版本由 .dawn-version 钉住，scripts/fetch-dawn.sh 与 scripts/fetch-dawn-native.sh 自动下载并缓存到 .dawn/。
# **升钉须同批更新三处**：.dawn-version 换 tag，.dawn-version.sha256 补该 tag 的
# jar sha256，并在 scripts/fetch-dawn-native.sh 补该 tag 的 dawnc-linux-x86_64 sha256。
# 同时改语言和后端时的逃生阀（二选一，都跳过校验并明说）：
#   echo main > .dawn-version                                  # 克隆 dawn-lang 现编
#   DAWN_BIN=~/workspace/dawn-lang/bin/dawn ./backend-dawn/build.sh

# ---- Python 工具与测试（根 tests/ + scripts/，CI 的 python job）----
pip install -r requirements-dev.txt     # ruff、pytest、xdist，版本钉死
python3 scripts/fetch_simple_ext.py     # 中文分词扩展 -> config/extensions（不入库；连不上 GitHub 时手动 scp）
pytest -n auto --dist loadfile          # 根 tests/（备份测试会编译 JVM/native 引擎）

# ---- 客户端 dawnnet（Go 1.27.4，不用 Python）----
cd client && gofmt -l . && go vet ./... && go test ./...
client/scripts/build.sh                 # 五平台交叉编译到 client/dist/ + SHA256SUMS；版本默认读 client/VERSION（须与 frontend/src/utils/dawnnet.js 一致，CI 校验）
client/e2e/tailcat.sh                    # remote/connect 端到端：本地 derper + ssh/sftp
client/e2e/remote-r1.sh                  # 凭码远程控制：真后端 jar + 本地 derper（需先 build.sh，或设 JAR）

# ---- 前端 ----
cd frontend && npm install
npm run dev                             # Vite 开发服务器
npm run build                           # 产出 dist/
npm run lint                            # eslint（配置 eslint.config.js）
npm run format                          # prettier

# ---- 质量检查（CI 跑的就是这些）----
# ★ 这两条必须在**仓库根**跑。根上的 pyproject.toml 同时管着
#   backend-dawn/scripts/、deploy/、tests/、scripts/，CI 也是在根上跑的。
ruff check . && ruff format --check .   # 配置见 pyproject.toml，target 钉 3.10
cd frontend && npm run lint && npm run format:check

# 配置默认值两张表（Dawn 的 get_or / config/.env.example），
# 逐键比：值必须一致，模板不提供的键必须写进具名豁免并说明理由。模板还额外被逐行
# 校验只用各 .env 读法相同的写法（值里不许有 # $ \ 引号 export，= 两侧不许有空白）。
python3 scripts/check_config_defaults.py              # 比对，有分歧就 exit 1
python3 scripts/check_config_defaults.py --self-test   # 负控：合成表，每条判词都要能红
python3 scripts/check_config_defaults.py --mutants     # 负控：改真实输入(纯内存)，含干净输入必绿的阳性对照

# ---- 契约 golden（CI 每次 push 都跑，只需 Dawn 后端的 jar）----
python3 backend-dawn/scripts/contract_run.py            # JVM：播种 fixture→起后端→跑四套
backend-dawn/scripts/dual-arm/run.sh                    # JVM/native 各675、真实FTS与四负控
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

# ---- 变异体 harness（十一个共 230 个变异体，CI 里分 18 个并行 job 跑）----
backend-dawn/scripts/fm-ancestor-contract/run.sh              # 全量，本地约 70 分钟
backend-dawn/scripts/fm-ancestor-contract/run.sh --shard 0/6  # CI 跑的那一片，约 9 分钟
backend-dawn/scripts/fm-ancestor-contract/run.sh --preflight-only  # 只验锚点，约 1 分钟
# 全量 = 不带 --shard。分片按 index 取模，所以 0/6..5/6 恰好是一次全量的划分。
# MUTANT_COVERAGE_OUT=<路径> 让本次运行记下真跑了哪些变异体；
# mutants_coverage.py --coverage-dir <目录> 把各分片拼回去，与 matrix.txt 对账。
python3 backend-dawn/scripts/mutants_coverage.py --self-test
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
  `native-package`（Ubuntu 22.04 私有引擎包、真 systemd 单元与 O1 混合压力）、`mutants`（**18 个并行分片**，
  跑十一个变异体 harness 共 230 个变异体）、`mutants-complete`（断言各分片并集覆盖全矩阵）、
  `python`（**钉 Python 3.10**，对齐生产 + ruff + 配置默认值比对 + 根 `tests/`，pytest 走 xdist 并行）、`backup-mutants`（备份负控，原为 python job 的末步）、`frontend`（lint/format/build）。
  `client`（Go 客户端 `dawnnet`：gofmt/vet/test → tailcat 端到端 → 五平台交叉编译，产物传 artifact；
  预计约 2-3 分钟，远短于 mutants 分片，只多占一个排队位）。
  任一红都别合。
  > **变异体矩阵是分片跑的，加变异体要顺手看一眼 job 数**。单个变异体约 52s（实测
  > 2026-08-14：`dawn build` 5.9s 吃 236% CPU、`dawn test` 38.4s 只吃 41%），串行 154 个 =
  > 130 分钟出头，曾把 `backend` job 顶到 62 分钟上限被取消。分片规格写在 ci.yml 的
  > `mutants.strategy.matrix`，harness 侧的 `--shard I/N` 在 `backend-dawn/scripts/mutant-shard.sh`。
  > 18 个分片加上另外**十七个** job（changes / secrets / backend / native-entry / download-transport×2 /
  > native-acceptance×3 / native-package / download-metadata / python / backup-mutants / frontend / client /
  > remote-e2e / mutants-complete）是 35（按 ci.yml 实数，全量运行时），并发上限 20，多十五个。再加不会失败，但会排队，
  > 也就不再省墙钟时间。上限的具体数字与这笔账记在 ci.yml 里，改分片数以那儿为准。
  > **这个数以前一直少算一个**（`mutants-complete` 没被数进去，两处都写「另外四个」），
  > 2026-08-15 按 GitHub API 逐次核实后改正：`30c7e79` 21、`52879b2` 22、`8c0046b` 23。
  > **新增 harness 不必改覆盖检查器，也不必改 ci.yml**：`mutants_coverage.py` 的期望集合是从
  > `scripts/*/matrix.txt` 问树要的；ci.yml 的 `mutants` 矩阵由 `ci_changes.py` 生成，分片数写在
  > 该 harness 的 `anchors.txt`（`shards=N` + 它依赖的文件，`mutant_anchors.py --check` 与 mutate.py /
  > matrix.txt / run.sh 对账，`--write` 重新生成）。**PR 上只跑锚点有改动的 harness**
  > （锚点 = 被变异的源码、断言所在的测试、run.sh 调的脚本，及它们 `use` 的全部模块；工具链钉、
  > 共享 runner、未知路径、已删除的源文件一律全跑）。push main 与手动触发永远全矩阵，
  > `mutants_coverage.py` 对非 PR 事件拒收选集。
- **按路径裁剪（仅 PR）**：`changes` job 跑 `scripts/ci_changes.py`，由改动文件算出 `dawn` / `py` / `fe` /
  `client` 四个布尔，被裁掉的 job 显示为 skipped（GitHub 视为通过，分支保护目前没有 required checks）。
  push main 与手动触发永远全量：部署产物与变异体对账只信全量运行。**路径没被任何规则认出就全量**，
  `.github/**` 与该脚本自身改动也全量。新增 job 或新目录时，改脚本里的 `RULES` 与 `CASES`；
  `--self-test` 每次在 CI 里跑，并逐条删规则要求某个用例变红。`py` 族范围刻意宽：
  `.py` 任意位置（ruff）、`backend-dawn/{core,app,deploy}`（配置默认值比对、备份测试）都会带上它。
  **`backend-dawn/deploy/deploy_native.py` 按名字核对 CI 的 job**（含矩阵腿的完整名字，如
  `native-acceptance (sqlite-ttl)`），改 job 名或拆腿要同改它、`deploy-native.sh` 里的 blob 钉与
  `tests/test_native_deploy_proxy.py`。同一 PR 的新推送会取消上一轮（`concurrency`），main 与手动触发不取消。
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
- **依赖钉版本**：根 `requirements-dev.txt`（ruff、pytest 钉死；生产不装任何 Python 包）；
  `.dawn-version` 钉编译器；`package-lock.json` 入库并用 `npm ci`。
- **钉版本 ≠ 钉产物**：版本号只是个名字，从网上取回来的字节可以换。所以下载物另有 sha256——
  编译器 jar 见 `.dawn-version.sha256`（`fetch-dawn.sh` 下载后与每次缓存命中都验，
  未记录的 tag 硬失败），gitleaks 二进制的校验和直接钉在 `ci.yml` 里。**升钉 = 两个文件同批改。**
- **覆盖率只报数不设门槛**：backend ~80%、compiler ~88%。门槛会被防守。
