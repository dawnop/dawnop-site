# 部署指南

线上形态：Nginx 托管前端静态产物，把 `/api` 与 `dav.dawnop.com` 反代到 **Dawn 独立 Native 后端
`127.0.0.1:8001`**（systemd `dawnop-native.service`，配 `dawnop-native-cleanup.timer`），
并通过 Nginx 内部 `/_dawn_object` 承接 K2 下载交接（`DAWN_DOWNLOAD_HANDOFF=on`）。
Dawn JVM 后端（`dawnop-dawn.service` + `backend-dawn.jar`）保留作为回滚单元，与
`dawnop-native.service` 双向声明 `Conflicts=`，同一时刻只能运行其一。
原先的 FastAPI/uvicorn 后端（`:8000`）已从仓库退役。

> ## ⚠️ nginx 配置不在这个仓库
>
> nginx 的所有配置在 `~/workspace/dawnop-ops/`（私有，不推送）：站点 vhost、443 接入、`/api` 反代、
> 真实 IP 恢复手册都在那儿。**改 nginx 看那份笔记**（含它开头的几条警告）。CI 守卫 + pre-push hook
> （`scripts/check-no-server-identity.py`）挡住服务器身份信息进公开仓库。
>
> 本文件只讲后端、前端、数据库、systemd 那部分。

下文用占位符，按实际替换：`<user>` 登录用户（需 sudo）、`<server>` 服务器地址、`dawnop.com` 域名。

## 服务器上的东西在哪

| 路径 | 是什么 |
|---|---|
| `/opt/dawnop-dawn/native/current/` | **生产后端（Native）**：`dawnop-native`、`lib/libsqlite3.so.0`、`extensions/libsimple.so`（CI `backend-native-<sha>` artifact），root 只读 |
| `/opt/dawnop-dawn/` | **JVM 回滚后端**：`backend-dawn.jar` + `lib/`（CI `backend-dawn-<sha>` artifact），root 所有 |
| `/opt/dawnop/data/dawnop.db` | **数据库**（WAL 模式强制，旁含 `-wal`/`-shm`；不在 `/opt/dawnop/backend/`） |
| `/opt/dawnop/backend/` | **`.env`**（共享密钥与 `DAWN_DOWNLOAD_*` 配置）+ JVM 回滚用 `extensions/libsimple.so` |
| `/var/www/dawnop/dist/` | 前端静态产物 |

`.env` 住在 `/opt/dawnop/backend/` 是历史原因（FastAPI 时代建的，仓库不再有那个目录），
Native 与 JVM 单元均通过 `DAWNOP_ENV` 指过去。所以那个目录**不是遗迹，删了生产会挂**。

---

## 一、日常更新（常态）

**后端（生产 Native）**（改了 `backend-dawn/`）：push 到 main，等全部 CI 绿，然后
```bash
ssh <user>@<server> 'sudo bash -s' < backend-dawn/deploy/deploy-native.sh <full-sha>
```
脚本核对同 SHA 全量 main CI 成功与 ZIP/manifest 完整摘要，原子切换 `/opt/dawnop-dawn/native/current`，
启用 `dawnop-native.service` 与 `dawnop-native-cleanup.timer`（并停用旧 JVM 服务与定时器），
验证回环 `/api/health` 与 `MainPID` 稳定；失败自动回滚到先前状态。详见
[`backend-dawn/deploy/native-package.md`](../backend-dawn/deploy/native-package.md)。

**同步刷新 JVM 回滚包**（可选）：
```bash
ssh <user>@<server> 'sudo bash -s' < backend-dawn/deploy/deploy.sh          # 最新的绿 main
ssh <user>@<server> 'sudo bash -s' < backend-dawn/deploy/deploy.sh <sha>    # 指定提交
```
上述脚本均需要服务器上有 `/opt/dawnop-dawn/.github-token`（fine-grained PAT，Actions 只读，chmod 600）
和 `/opt/dawnop-dawn/.deploy-proxy`（见下）。

> **不要在调用前加 `https_proxy=` 之类的前缀**——脚本自己处理代理，而那个前缀会坑你，
> 见下一段。

**关于代理**：artifact 的**字节**不来自 `api.github.com`，它 302 到 Azure blob，而那一段从
本机直连**慢到不可用**——同一个 10MB artifact 实测：直连 11.7 KB/s（10MB 要 ~15 分钟，还未必
能跑完），走本机正向代理 290 KB/s（35 秒）。GitHub **API 本身直连是好的**（~1.8s），脚本
**只代理下载那一次 curl**。代理地址写在 `/opt/dawnop-dawn/.deploy-proxy`（一行 `host:port`，
不入库——同 `.github-token` 的理由，机器的旁路配置在 `~/workspace/dawnop-ops/`）；文件不在也能
部署，只是慢，脚本会明说。

> ⚠️ **为什么不能自己 `export http_proxy`**：脚本第 6 步的健康检查是
> `http://127.0.0.1:8001/api/health`，`http_proxy` 会把它一起收走，代理接下连接然后**挂住**，
> 40 次重试全超时——于是脚本**把一次完全正常的部署回滚掉**。实测确认：只设 `https_proxy`
> 不会触发（curl 按 URL scheme 选代理变量，健康检查是 http），设 `http_proxy` 才会。
> 脚本现在用 `curl --proxy` 只作用于下载那一次，并且**主动 unset 继承来的代理变量**，
> 所以这个坑现在按不出来了。

**前端**：
```bash
cd frontend && npm run build
rsync -az --delete frontend/dist/ <user>@<server>:/var/www/dawnop/dist/
# 静态资源带哈希、index.html 不缓存，发完即时生效
```

**404 与 SPA 路由**：私有运维仓的主站配置只给已知前端路由回退 `index.html`；未知路径
以 HTTP 404 加载前端壳。文章、内容页和标签页通过 `/api/site-route/{kind}/{slug}` 做只读存在性检查，
缺失资源同样返回 404，后端故障保留 5xx。上线顺序：先部署含存在性接口的 Dawn 后端，再上传前端，
最后更新 Nginx 配置。旧的仅摘要上传链接按用户要求在后端启动升级时清除，已上传文件保留。

**改了 Nginx/gzip 配置**：`sudo nginx -t && sudo systemctl reload nginx`。

**紧急回滚**：还原 `.prev` 的上一个 jar，见「[四、回滚](#四回滚)」。

---

## 二、首次部署 / 重建服务器

> 顺序有讲究：先把 `/opt/dawnop/backend`（`.env` + libsimple）立起来，
> 再建库目录，最后才是 Dawn 服务——后者依赖前两者。

### 0. 装依赖、建目录
```bash
sudo apt-get update
sudo apt-get install -y nginx rsync openjdk-21-jre-headless
# Dawn 服务以 dawnop 身份跑（dawnop-dawn.service 的 User=/Group=），这个账号要先存在
id dawnop || sudo useradd --system --no-create-home --shell /usr/sbin/nologin dawnop
sudo mkdir -p /opt/dawnop/backend/extensions /opt/dawnop/data /opt/dawnop-dawn /var/www/dawnop/dist
sudo chown -R <user>:<user> /opt/dawnop /var/www/dawnop
```

### 1. `.env` 与 libsimple
`.env`（**不进仓库**，以 `config/.env.example` 为模板）：
```bash
scp config/.env.example <user>@<server>:/opt/dawnop/backend/.env.example
# 服务器上
cd /opt/dawnop/backend
cp .env.example .env
python3 -c "import secrets;print('SECRET_KEY='+secrets.token_urlsafe(48))"   # 别用示例里的弱默认
vi .env      # 填 SECRET_KEY / QINIU_* 等
chmod 600 .env
```

> ⚠️ **这份 `.env` 只被 Dawn 的 `config.dawn` 读**，它只做 trim 与剥成对引号；行内注释 `#`、
> `${VAR}` 插值、`\n` 转义、`export ` 前缀都不处理（python-dotenv、shell 等其他读法会处理）。
> 所以**值里不要出现 `#`、`$`、`\`、引号、`export `，`=` 两侧也不要留空白**，免得同一行被不同
> 工具读成两个值。`SECRET_KEY` 是 `token_urlsafe`（只有 `A-Za-z0-9_-`），七牛 AK/SK 是 base64url，
> 都不含危险字符。约束落在模板上，`scripts/check_config_defaults.py` 在 CI 里逐行守着
> `config/.env.example`。
>
> 生产库路径、端口、libsimple 路径由 `dawnop-native.service`（以及 JVM 回滚单元 `dawnop-dawn.service`）
> 的 `Environment=` 提供，进程环境优先于 `.env`，所以在 `.env` 里改它们不生效。
>
> **K2 下载交接配置**（生产已在 `dawnop.com` 与 `dav.dawnop.com` 启用）：在 `/opt/dawnop/backend/.env`
> 中设置 `DAWN_DOWNLOAD_HANDOFF=on` 与 `DAWN_DOWNLOAD_ORIGIN=https://<你的七牛域名>`（须与 `QINIU_DOMAIN` 一致，
> 纯 HTTPS 源站无路径）。开启前须先完成 K2 表示回填（`--representation-backfill`，见 `docs/download-k2-maintenance.md`）
> 并在私有 ops 仓的 Nginx vhost 中配好内部 `location = /_dawn_object` 代理块。

**libsimple**（中文分词，写 `articles` 必须有它，FTS 触发器用 `tokenize='simple'`）：
Native 发布包已自带验过 SHA-256 的 `/opt/dawnop-dawn/native/current/extensions/libsimple.so`。
若本地开发或 JVM 回滚环境需要单独放置：
```bash
# 服务器连不上 GitHub releases，fetch_simple_ext.py 在上面跑不通，需本地下好再传
python3 scripts/fetch_simple_ext.py        # 本地（Linux x86_64 自动按 fixtures.lock.json 校验 SHA-256）
scp config/extensions/libsimple.so <user>@<server>:/opt/dawnop/backend/extensions/
```

### 2. 初始化库
库由 Dawn 自己建表（`java -jar /opt/dawnop-dawn/backend-dawn.jar --migrate`，或首次启动）。
管理员账号（`users` 表）用 `--seed-admin` 建或重置，密码只走环境变量或 stdin，不进 argv（`ps` 看得见）：
```bash
# 在 /opt/dawnop-dawn 下，环境同服务（DAWNOP_ENV 指向 .env）；用户名可选，默认 admin
read -rs DAWNOP_ADMIN_PASSWORD && export DAWNOP_ADMIN_PASSWORD
java -jar backend-dawn.jar --seed-admin [username]
# 或者：printf '%s\n' "$PW" | java -jar backend-dawn.jar --seed-admin
```
库里没有这个用户就新建，有就重置密码（同时把被禁用的账号重新启用）；库里已有别的账号则拒绝（站点只有一个管理员）。
密码至少 8 字节、至多 72 字节（bcrypt 上限），空串与 `change-me` 一律拒绝；成功退出 0，被拒或失败退出 1。
表结构（`--migrate`）仍需在完整库上跑；空库想完整重建，请还原备份（见「五、库备份」）。
```bash
ls -l /opt/dawnop/data/dawnop.db            # 确认库在这里

sudo chown -R dawnop:dawnop /opt/dawnop/data
sudo chmod 750 /opt/dawnop/data
sudo chmod 644 /opt/dawnop/data/dawnop.db
```
> `/opt/dawnop/data` = `drwxr-x--- dawnop:dawnop`，库文件归属 `dawnop:dawnop`，
> **必须处于 `journal_mode=wal`**（旁含 `-wal`/`-shm`；Native 与 JVM 启动均会拒绝非 WAL 库）。
> 单元文件、备份配置与脚本一致性由 `scripts/check_server_drift.py` 核对。

### 2b. 七牛连通性自检
改了 `.env` 里的七牛密钥、换了空间或域名之后，在服务器上（环境同服务）跑：
```bash
java -jar /opt/dawnop-dawn/backend-dawn.jar --check-qiniu
```
它用配置里的真密钥上传一个临时对象（`__smoketest__/<随机>.txt`），stat、用签名私有 URL 下载并逐字节比对，
再删除并确认已不存在；某步失败时仍会尝试删除。每步一行 `ok` / `FAIL`，**不打印 AK/SK 与签名 URL**。
退出码：0 全部通过；1 某一步失败（失败行说明是哪一步）；2 七牛配置不全（列出缺的键）。

### 2c. 七牛孤儿清理
孤儿 = 直传成功却没登记的对象（页面中途关掉、断网），或库还原到旧时点后「库里没有记录」的对象。
环境同服务，**默认只看不删**：
```bash
java -jar backend-dawn.jar --sweep-orphans                  # 账本模式干跑：列出清单，不删
java -jar backend-dawn.jar --sweep-orphans --apply          # 核对清单后真删
java -jar backend-dawn.jar --sweep-orphans --full           # 全量比对干跑
java -jar backend-dawn.jar --sweep-orphans --full --apply
```
- **账本模式（默认）**：只处理 `pending_uploads` 里本库亲自签发、超过宽限期（`--grace-hours N`，默认 24，
  且不得短于 `QINIU_TOKEN_EXPIRES`）仍未登记的 key，所以与共用空间里别的环境登记的对象无关。
  已登记却残留的账本行在 `--apply` 时一并清掉（不动七牛对象）。
- **`--full`（危险）**：列举整个空间，减去 `files` 登记的全部 key。**只在确认本库是该空间唯一权威库时用**
  （本地开发库与生产共用空间时，别在本地跑）。只删上传时间早于宽限期的对象（刚传的可能还没登记）；
  库里一个登记 key 都没有时拒绝执行（多半是库错了）。用于清账本机制上线前的历史孤儿，以及库还原到旧时点之后。
  **注意**：库还原到旧时点后，还原点之后合法登记过的文件在库里没有记录，`--full` 会把它们当孤儿，
  先看干跑清单，确认再 `--apply`。
- 真删时每个 key 在一个写事务里先再查一遍是否已被登记、消耗账本行（之后 `/register` 就认不了它），
  再删七牛对象；删除失败则回滚，key 留给下次。清单里的 key 在干跑与真删之间被登记了就跳过。
- 列举走 `rsf` 域名，默认 `https://rsf.qiniu.com`（`QINIU_RSF_HOST` 仅给测试假桶用，不写进模板）。
- 退出码：0 完成（含干跑）；1 有删除失败或列举失败；2 用法错误 / 宽限期过短 / 七牛配置不全。
- 原 `wipe_qiniu.py`（清空整个空间）没有移植，故意的：它没有「安全规则」可言。

### 3. Dawn Native 后端（生产）与定时清理
```bash
# 放 GitHub token 供 deploy-native.sh / deploy.sh 拉 artifact
sudo install -m 600 /dev/stdin /opt/dawnop-dawn/.github-token   # 粘贴 PAT，Ctrl-D

# 代理地址（artifact 下载那一段直连慢到不可用，理由见「一、日常更新」）
sudo install -m 600 /dev/stdin /opt/dawnop-dawn/.deploy-proxy   # 一行 host:port，Ctrl-D

# 首次部署生产 Native（安装 dawnop-native.service / slice / dawnop-native-cleanup.{service,timer} 并启动校验）
ssh <user>@<server> 'sudo bash -s' < backend-dawn/deploy/deploy-native.sh <full-sha>

# 以下在服务器上跑
curl -s http://127.0.0.1:8001/api/health          # 期望 {"status":"ok",...}
systemctl is-enabled dawnop-native.service        # 期望 enabled
systemctl is-active dawnop-native-cleanup.timer   # 期望 active
```

> `dawnop-native.service` 与回滚单元 `dawnop-dawn.service` 均开启 `ProtectSystem=strict` +
> `ReadWritePaths=/opt/dawnop/data`：**服务只能写库那一个目录**（包含 WAL/SHM 旁文件）。
> 改库路径必须同步改 `ReadWritePaths`，否则服务写库时报只读文件系统。
> 如需部署 JVM 回滚包，先拷 `dawnop-dawn.service` 与 `dawnop-paste-cleanup.{service,timer}`
> 到 `/etc/systemd/system/` 并保持禁用状态，需要切回时再停用 Native 单元并启动 JVM 单元。

### 4. 前端
```bash
cd frontend && npm run build
rsync -az --delete frontend/dist/ <user>@<server>:/var/www/dawnop/dist/
```

### 4b. Nginx
nginx 的所有配置在 `~/workspace/dawnop-ops/`（私有，不推送）。按那份笔记的「部署 / 改动」一节操作，
`nginx -t` 过了再 `reload`；**改 nginx 前必读它开头的警告**。`deploy/gzip.conf` 是仓库里唯一留下的
nginx 片段（`gzip_static` 直发预压缩 `.gz`，与 443 接入无关），放 `/etc/nginx/conf.d/`。

**上传链接（`/api/drop*`）是匿名端点**，建议在 nginx 上给它单独加 `limit_req`。

**一步式 `PUT /api/drop/files/{name}` 与 WebDAV `PUT` 的拒绝都发生在读请求体之前**（web 5.1 的路由
guard 与 `body_limit`，dawn v0.81.0 起；修的是
[dawn-lang#310](https://github.com/dawnop/dawn-lang/issues/310)，此前框架先把整包落盘才进处理函数）：
- drop：token、链接状态（未吊销/未过期/未用尽/目录在）、名字、`Content-Length`（必须有、不许 chunked，
  否则 411）、声明长度不超过单文件上限与剩余总额（否则 413），全部在后端读第一个字节之前判完，被拒的
  请求不建临时文件。后端自己的落盘上限是 5GiB（任何链接可设的单文件上限的最大值），流中途超过即 413
  并删残文件。
- WebDAV：除 `OPTIONS` 外所有动词先过 Basic 鉴权再读体（匿名直接 401），`PUT` 后端上限 512MiB，
  与 dav vhost 的 `client_max_body_size 512m` 对齐。

于是 nginx 的 `client_max_body_size` 不再是挡匿名落盘的那道闸，而是**生产上一步式 PUT 的实际单文件
上限**：后端上限（drop 5GiB、dav 512MiB）只在 nginx 放行之后才起作用。有一条依赖要随 nginx 一起配：
nginx 默认**先把整个请求体缓冲到它自己的临时文件**再转发（`proxy_request_buffering on`），这时后端的
guard 虽然不读体，nginx 已经替匿名请求把体收完了。所以 `/api/drop` 的 location 要
`proxy_request_buffering off`（边收边转，后端 guard 一拒，连接即断），再把 `client_max_body_size`
放宽到想给 curl 一步式的上限（不必超过 5GiB）。dav vhost 同理（它的 PUT 本来就流式落盘）。
配置写在私有 ops 仓，不在本仓库。

### 5. 验证
```bash
curl -s http://127.0.0.1/api/health
curl -s https://dawnop.com/api/health
curl -sI https://dawnop.com/assets/<某个js> -H 'Accept-Encoding: gzip' | grep -i content-encoding  # 期望 gzip
```
浏览器过一遍：首页、文章页（公式/代码高亮/viz）、`/admin/login`、文件管理、⌘K 搜索。

HTTPS 与证书（含 `storage.` / `cdn.` / `dav.` 子域名的通配符证书与自动续期）见
[`https-ssl-setup.md`](./https-ssl-setup.md)。

---

## 三、注意事项

- **数据库**：SQLite 在 **`/opt/dawnop/data/dawnop.db`**，强制 **`journal_mode=wal`**
  （目录内伴随 `dawnop.db-wal` / `dawnop.db-shm`，Native 与 JVM 均在启动时校验 WAL 模式）。
  - 权威来源：`dawnop-native.service`（及回滚单元 `dawnop-dawn.service`）的 `DAWN_DB_PATH`。
  - **备份的就是这个库**，每天由 `dawnop-backup.timer` 经站点的 `--backup`（`VACUUM INTO` + 完整完整性与 FTS 校验）自动产出压缩快照，见「五、库备份」。切勿直接 `cp` 正在写的 WAL 库，也不要用旧系统 `sqlite3` CLI 写或 checkpoint 共享库。
  - 不在任何 rsync 范围内（`*.db` 已 exclude），更新代码不会动它。
  - 表结构由 Dawn 的 `--migrate` 维护，不要手改。
  - 裸 `sqlite3` 打开这个库后**改 `articles` 会报 `no such tokenizer: simple`**（FTS 触发器要 libsimple）。
- **密钥/账号**：只在服务器的 `/opt/dawnop/backend/.env`（权限 600），仓库只有 `config/.env.example`。
- **端口**：对外只有 80/443（443 的接入方式见 `~/workspace/dawnop-ops/`）。后端本机端口：
  `:8001` = Dawn Native 守护进程（`dawnop-native.service`，回滚时为 `dawnop-dawn.service`），`:8087` = Dawn playground，
  `:8222` = Vaultwarden 容器。这些全部只监听 `127.0.0.1`。
- **CDN**：`cdn.dawnop.com` 回源分发 `/assets`，前端 `VITE_CDN_BASE` 在 `.env.local` 配（不入库）。
- **fail2ban**：两个 jail 在跑——`sshd` 与 `dawnop-dav-auth`（封 `dav.dawnop.com` 的 WebDAV 鉴权爆破——
  Basic 鉴权每次都烧 bcrypt，是 CPU 耗尽面）。后者**已于 2026-07-18 上线**（`enabled = true`，读
  `/var/log/nginx/dav.access.log`）：真实客户端 IP 已恢复（做法见 `~/workspace/dawnop-ops/`），封的才是
  真来源。它依赖 dav vhost 的 `dawnop_dav` 日志格式（尾巴的 `auth=` 标记），
  **改/关 nginx 那个日志格式会静默停用它**。重装/验证/把自己封了怎么解，见
  [`fail2ban/README.md`](./fail2ban/README.md)。

---

## 四、回滚

回滚 = 还原上一个构建。`deploy.sh` 每次部署前把在跑的 jar 与 `lib/` 存进
`/opt/dawnop-dawn/.prev`；新构建起不来时它自己还原。构建健康但行为不对时，手工还原，
命令就是部署结束时脚本打印的那一行：

```bash
APP=/opt/dawnop-dawn
sudo cp -a $APP/.prev/backend-dawn.jar $APP/backend-dawn.jar.new \
  && sudo mv -f $APP/backend-dawn.jar.new $APP/backend-dawn.jar \
  && sudo rm -rf $APP/lib && sudo cp -a $APP/.prev/lib $APP/ \
  && sudo systemctl restart dawnop-dawn
curl -s http://127.0.0.1:8001/api/health
```

注意：

- `.prev` 只有**一代**，下一次部署会把它覆盖。出事后先别再部署，先还原。
- 还原的只是代码。库是共用的，新版本若做过加列、建表之类的迁移，旧 jar 照样要能容忍它们
  （Dawn 的迁移都是 `create table if not exists` 与加列，向后兼容是写迁移时的约束）。
  真要回到某个时点的数据，走「五、库备份」的恢复，不要靠回滚。
- native 包有自己独立的 `.prev`，见 `backend-dawn/deploy/native-package.md`。
- 以前存在的跨语言回滚（拉起 FastAPI/uvicorn 并改 nginx）已于本仓库退役：它回滚到的是一个
  缺少 drop、net、paste、chat 四族端点的后端，不再是等价替身。服务器上遗留的
  `/opt/dawnop/backend` 应用代码与 `dawnop-backend.service` 可择机清理（本仓库不动服务器）。

---

## 五、库备份

`/opt/dawnop/data/dawnop.db` 每天存一份压缩快照到 `/opt/dawnop/backups`，保留 14 份。
脚本 [`backup-db.sh`](./backup-db.sh) 调站点的 `--backup <dest>`，默认运行生产 Native 发布包
（`/opt/dawnop-dawn/native/current/dawnop-native` + 包内 `libsimple.so`），不依赖系统 SQLite CLI；
回滚 JVM 时可将 `BACKUP_ENGINE` 切回 `jvm`（使用正式 jar 及旁边完整 `lib/`）。维护命令对实际引擎执行 >=3.51.3 版本门，
用 `VACUUM INTO` 取一致快照，再由同一连接 attach 副本，检查完整的
`PRAGMA integrity_check` 结果与所有 FTS5 的 `integrity-check`（rank=1，同时验证外部正文）。
任何失败都不压缩、不发布、不轮转；不运行 migrate，不修改源库日志模式。

判词在 `tests/test_backup_db.py`，同一组真库判词运行 JVM/native 两臂；
负控在 `scripts/backup_db_mutants.py`，只改带哨兵的隔离副本。
方案比较见 [`backup-engine-design.md`](../docs/backup-engine-design.md)。

### 安装或更新（由协调者在获批后执行）

先确认目标 main 完整 SHA 的 CI 全绿，并安装该版本的正式 jar 与完整依赖闭包；
旧 jar 没有 `--backup`，只替换脚本无法工作。JRE 21、gzip、sha256sum 必须可用。
**无需安装 sqlite3 CLI**。不要为备份升级或替换系统共享库。

```bash
# 更新期间暂停计划任务，并确认已有 oneshot 已退出；不杀正在产出快照的进程。
sudo systemctl stop dawnop-backup.timer
systemctl is-active dawnop-backup.service  # 应为 inactive

sudo mkdir -p /opt/dawnop/backups
sudo chown dawnop:dawnop /opt/dawnop/backups
sudo chmod 700 /opt/dawnop/backups
sudo install -m 755 -o root -g root deploy/backup-db.sh /opt/dawnop/backup-db.sh
sudo install -m 644 -o root -g root deploy/backup-engine.conf /opt/dawnop/backup-engine.conf
sudo install -m 644 -o root -g root deploy/dawnop-backup.service deploy/dawnop-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
```

公开配置 [`backup-engine.conf`](./backup-engine.conf) 由 systemd `EnvironmentFile` 读取，
默认包含 `BACKUP_ENGINE=native`、`BACKUP_NATIVE=/opt/dawnop-dawn/native/current/dawnop-native`、
`DAWN_SIMPLE_EXT=/opt/dawnop-dawn/native/current/extensions/libsimple.so`（同时保留
`BACKUP_JAR`、`JAVA_HOME`/`PATH` 供回滚切回 `BACKUP_ENGINE=jvm`），不放任何密钥。
脚本用 argv 数组执行引擎，不接受一整串 shell 命令。单元仍以 dawnop 运行，只允许库目录及备份目录写入；
`ReadOnlyPaths=/opt/dawnop-dawn -/opt/dawnop/backend/extensions` 使用 `-` 前缀保证旧扩展目录后续移除时单元仍可正常启动。
更改该文件后下一次 oneshot 直接读取，无需重启后端。

### 自检

```bash
sudo -u dawnop /opt/dawnop-dawn/native/current/dawnop-native --engine-info
# 应输出固定私有 SQLite 3.54.1 路径、实际版本与 source id，且不打开业务库。
sudo systemctl start dawnop-backup
journalctl -u dawnop-backup -n 30 --no-pager
# 必须出现 database backup verified 和 backup-db: 写入...；退出状态必须成功。
systemctl show dawnop-backup -p Result -p ExecMainStatus
sudo -u dawnop sh -c 'cd /opt/dawnop/backups && sha256sum -c ./*.sha256 && gzip -t ./*.db.gz'
sudo systemctl enable --now dawnop-backup.timer
systemctl list-timers dawnop-backup.timer dawnop-paste-cleanup.timer dawnop-native-cleanup.timer
```

库目录为 WAL/SHM 仍需可写；不能因“备份只读”把它改成只读。定时为本地 00:20，
再抖动 0..5 分钟；JVM/native cleanup 都是整点 + 0..60 秒，正常计划无冲突。
重启后 Persistent 补跑或超长任务仍可能相遇，修复版引擎与 SQLite 锁负责并发安全。
`check_server_drift.py` 同时核对脚本、service、timer 与公开引擎配置；它需要服务器
访问，只由协调者在获批后运行，本任务不运行。

### 恢复

恢复须另行获批。先在私有临时目录解压并用**同一修复版引擎**产生已完整验证的副本：

```bash
sudo -u dawnop mkdir -m 700 /opt/dawnop/backups/restore-check
sudo -u dawnop sh -c 'gzip -dc /opt/dawnop/backups/dawnop-<UTC时间戳>.db.gz > /opt/dawnop/backups/restore-check/input.db'
sudo -u dawnop env DAWNOP_ENV=/dev/null DAWN_DB_PATH=/opt/dawnop/backups/restore-check/input.db DAWN_SIMPLE_EXT=/opt/dawnop/backend/extensions/libsimple.so \
  /usr/lib/jvm/java-21-openjdk-amd64/bin/java -jar /opt/dawnop-dawn/backend-dawn.jar --backup /opt/dawnop/backups/restore-check/verified.db
```

确认命令成功及摘要后，停备份 timer、两个 cleanup timer，停实际启用的 JVM 服务或
native socket/实例，确认没有打开者；保留当前 DB/WAL/SHM 整套事故现场，再换入
`verified.db` 并设置 dawnop 属主。**不能**把旧 WAL/SHM 留在恢复库旁边，也不能在
仍有连接时删除它们。恢复后显式执行当前版本要求的 prepare/migrate，验证 health、
文章及两种 FTS；按先前记录只恢复一种 cleanup 执行者和备份 timer。完整恢复演练
尚未在生产执行，不能把这里的步骤当成已验收结果。

### 保留策略

每天本地 00:20–00:25 一份，留最近 14 份。文件名为 UTC，字典序即时间序。
份数在 service 的 `Environment=KEEP=`；脚本支持 `DB`、`DEST`、`KEEP` 或同名 CLI 参数。
轮转只删完整匹配 `dawnop-<UTC时间戳>.db.gz` 的文件与对应 `.sha256`，外来文件不动。
KEEP 必须至少为 1；单引号与空格路径按 SQL 参数绑定，不经点命令解析。

完成全客户端盘点后，若没有其他管理员工具依赖，可以另行卸载 `sqlite3` **CLI 包**，
以免旧引擎再碰共享库；卸载不是本任务动作，也不代表系统所有 SQLite 客户端已整改。
保留系统 `libsqlite3-0`，不做 autoremove；native 仍使用包内固定私有库，JVM 使用固定 JDBC。

### 这个方案没覆盖的

- **只防误删误改，不防机器丢失。** 备份和库在同一块盘上。盘坏了、服务器没了、
  文件系统烂了，两份一起没。异地或离线副本是待办，不在这一批里。
- **`.env` 不在备份范围内。** 七牛 AK/SK、`SECRET_KEY`、腾讯云密钥都在
  `/opt/dawnop/backend/.env`，那份丢了库还原出来也登不上、连不上对象存储。
  它现在只存在于服务器和本地私有记录里。
- **七牛上的文件本体不在备份范围内。** 库里存的是 path 到 key 的映射，
  对象在七牛私有空间。库还原到旧时点后，之后新传的对象会变成没有元数据的孤儿，
  用 `--sweep-orphans`（见「2c」）清理：账本模式干跑看清单，历史孤儿或还原后的残留再用 `--full`。
- **没有恢复演练。** 上面那套恢复步骤是写出来的，没在生产上走过一遍。
  第一次跑它的时候就是出事的时候，这一点和回滚脚本一样（见「四、回滚安全链」）。

---

## 六、远程控制与客户端发布

### 远程控制（`dawnnet remote` / `connect`，Tailcat 传输）

持码机器公布自己的 Tailcat 地址，管理员侧用同一个码取回地址并经 ssh/sftp 控制。
后端只存地址与心跳（表 `net_remotes`，由 `--migrate` 建），不碰流量；流量走自建 derper 中继。
后端配置键（写在后端 `.env`，**缺主机或端口则 `/api/net/remote/*` 与 `/api/net/remotes*` 回 503**，
其它功能不受影响；入网码的签发/吊销也依赖它）：

- `TAILCAT_DERP_HOST` 中继主机名或 IP，`TAILCAT_DERP_PORT` 中继 TLS 端口（必须配置）；
- `TAILCAT_DERP_CERT_PIN` 自签证书时的 `sha256-raw:<hex>`（derper 启动日志里的 `CertName`），中继用
  客户端系统信任的证书时留空；
- `TAILCAT_DERP_STUN_PORT` 中继的 UDP STUN 端口，默认 3478，`-1` 表示没有。**STUN 必须开**：关闭时强制
  经中继的握手选不出 home DERP。

授权公钥复用全局设置的 `net_authorized_keys`（为空则 register/config 回 503，不扣次数）。会话最长
12 小时（并不超过入网码的过期时间），心跳 20 秒一次，3 个周期（60 秒）没有心跳即不再被 lookup 返回。
新端点：`GET /api/net/remote/config`、`POST /api/net/remote/{register,heartbeat,close}`、
`GET /api/net/remote/lookup`，全部匿名、只认 `X-Net-Token`。**nginx 建议**：给 `/api/net/remote/` 一个独立的按 IP 限流 zone（码只有 40 位，lookup/config 是猜码的探针；
heartbeat 每台 3 次/分钟，故 burst 要留余量，建议 `rate=30r/m burst=20` 量级），响应（含 404/410/503 等错误）都带
`Cache-Control: no-store`，不要在 nginx 里缓存。register 另收一个可选的 `host_key`（`ssh-ed25519` 公钥行，
会话行里存 `host_key` 列），lookup 原样返回，供 `connect` 钉住 ssh 主机密钥；后端不解析地址，地址内中继
是否为本站由客户端校验（见 `client/README.md` 的 Trust model）derper 的部署（独立进程、非 443 端口、systemd 限额、
STUN 端口放行）见 Tailcat 调研与原型报告；它不能放在普通 HTTP 反代后面。

### 发布 dawnnet 客户端

`/net` 页的版本号与下载地址集中在 `frontend/src/utils/dawnnet.js`。二进制由 CI 的 `client` job
交叉编译并作为 artifact `dawnnet` 上传。发版步骤：

1. 取某个绿 main 提交的 artifact：`gh run download <run-id> -n dawnnet -D <空目录>`，逐个
   `--version`（本机能跑的平台至少跑一个）和 `licenses`。
2. 只为页面会展示下载的平台生成 `SHA256SUMS`（标准 `sha256sum` 输出，文件名即
   `dawnnet-<os>-<arch>[.exe]`）。五个平台（含 `dawnnet-windows-amd64.exe`）页面都提供下载，
   都要放进去。
3. 传到服务器的 `/var/www/dawnop/dawnnet/<版本>/`（二进制 + `SHA256SUMS`）。**这个目录在
   `dist/` 之外**，前端部署的 `rsync --delete` 碰不到它；nginx 用 `location ^~ /dawnnet/`
   的 `alias` 同时在主站（同源提供 `SHA256SUMS`）和 `cdn.dawnop.com`（提供二进制，路径含版本号、
   内容不可变）暴露它。这两处 nginx 配置在私有运维笔记里。
4. 页面上的链接是 `https://cdn.dawnop.com/dawnnet/<版本>/<文件>`，校验和从
   `https://dawnop.com/dawnnet/<版本>/SHA256SUMS` 读：校验值与二进制刻意走不同的源。
   逐个下载并与 `SHA256SUMS` 核对。
5. 升版本时放新的版本目录并改 `DAWNNET_VERSION`（走前端部署）；旧版本目录保留即可回滚。同一版本号
   下覆盖文件前要刷新 CDN 对应目录（七牛刷新目录接口），否则边缘节点仍给旧字节；新建版本目录无需刷新。

### 0.2.1

0.2.1 是 0.2.0 的小修：`connect` 遇到同名会话时取最近一次心跳的那个；同一入网码下重复注册同名
会话会替换旧的（后端）；连上 10 秒后仍走中继时提示一次；
不再向系统查代理（Windows 上去掉 WinHTTP/WPAD 自动探测，只认 `HTTPS_PROXY` 等环境变量）。发布步骤同下，把版本号换成 `0.2.1`。

### 0.2.0 发布步骤

0.2.0 的内容：Tailcat 远程控制（`remote` / `connect`）、`connect` 不再静默选中唯一的 remote
（须 `--name` 或交互确认）、Windows 版上线下载（只含远程控制）。先部署后端与前端，再传二进制，
最后才让用户用页面上的链接。

1. 后端 `.env` 配好 `TAILCAT_DERP_HOST`、`TAILCAT_DERP_PORT`（必需），按需配
   `TAILCAT_DERP_CERT_PIN`（`sha256-raw:<hex>`，自签证书时）与 `TAILCAT_DERP_STUN_PORT`（默认 3478），
   并在全局设置里填好 `net_authorized_keys`；值都是占位，按本站 derper 的实际情况填，不入库：

   ```
   TAILCAT_DERP_HOST=<relay-host>
   TAILCAT_DERP_PORT=<relay-tls-port>
   TAILCAT_DERP_CERT_PIN=sha256-raw:<hex>
   TAILCAT_DERP_STUN_PORT=3478
   ```

   重启后端后 `GET /api/net/remote/config`（带有效入网码）应回中继信息而不是 503；`--migrate`
   会建 `net_remotes` 表。
2. 取绿 main 提交的 CI artifact `dawnnet`（`gh run download <run-id> -n dawnnet -D <空目录>`），
   在能跑的平台上 `--version` 应输出 `0.2.0`，并 `sha256sum -c SHA256SUMS`。
3. 传到服务器 `/var/www/dawnop/dawnnet/0.2.0/`：五个二进制加 `SHA256SUMS`（与 0.1.0 的位置与权限相同，
   旧的 `0.1.0/` 目录保留以便回滚）。新版本目录无需刷新 CDN。
4. 部署前端（`DAWNNET_VERSION` 已是 `0.2.0`）。核对同源校验：`curl https://dawnop.com/dawnnet/0.2.0/SHA256SUMS`
   应是 `sha256sum` 格式而不是 `index.html`；再从 `https://cdn.dawnop.com/dawnnet/0.2.0/` 逐个下载，
   与 SHA256SUMS 核对，`/net` 页五行下载与校验值都应出现。
5. nginx 为 `/api/net/remote/` 配独立限流 zone（见上节）；该配置在私有运维笔记里。

---

## 七、聊天室（`/api/chat`）

聊天室是 Dawn 后端的一组路由：回滚到不含聊天的旧 jar 后 `/api/chat/*` 回 404，
前端自己显示「暂不可用」。表由 `--migrate` 建（五张 `chat_*` 表，不预置房间）。

### 后端与单元

- 生产由 `dawnop-native.service` 承接全部聊天室接口（含基于合作式 `WakeHub` 的 `GET /api/chat/rooms/{slug}/messages` 长轮询，
  等待期间不占连接，关机前自动唤醒排空）；启动前自动执行 `maintenance.migrate` 建齐 `chat_*` 表。
- 两个 cleanup 单元（`dawnop-native-cleanup.service` 生产、`dawnop-paste-cleanup.service` JVM 回滚）各有两行
  `ExecStart=`，依次执行 `--cleanup-pastes` 与 `--cleanup-chat`，按每房保留期与条数上限清聊天消息、过期封禁与已删原文。
  `deploy-native.sh` 自动安装并启用 `dawnop-native-cleanup.timer`（同时停用旧 `dawnop-paste-cleanup.timer`），
  `scripts/check_server_drift.py` 现已一并核对 Native 单元与两套 cleanup 单元。
- **`--cleanup-chat` 现在会调七牛**：聊天附件的清理要删对象（`/delete`）并请 CDN 刷新（`/v2/tune/refresh`，主机 `QINIU_FUSION_HOST`，
  默认 `fusion.qiniuapi.com`，缺省可不配）。两个 cleanup 单元已经带 `DAWNOP_ENV=/opt/dawnop/backend/.env`，里面的 `QINIU_ACCESS_KEY`、
  `QINIU_SECRET_KEY`、`QINIU_BUCKET`、`QINIU_DOMAIN` 就是所需凭据，单元不用改，**但出站网络要通**（单元没有 `IPAddressDeny`；
  native 单元有 `MemoryMax=96M`，附件清理一次只持有一批行，不会碰线）。没有凭据时清理只做数据库部分、`purging` 队列原样留着，
  队列非空时日志里有一行说明，补上凭据后的下一次运行会收完。CDN 刷新失败只记日志，对象已经删了。
  验证：造一条已销毁的附件后 `systemctl start dawnop-paste-cleanup`，看日志里没有 `object not deleted`，七牛里对象已消失。
- 站长在后台「销毁」附件是同步删对象，凭据缺失时回 503 且不改任何东西。
- **CDN 刷新与残留上限**：对象删掉后，后端按每张图 4 条、每个文件 2 条 URL（原对象，加上读链接用过的缩略图、预览图、
  下载的 `imageView2` 与 `attname` 变体）请 CDN 刷新，**每条都带 `e`/`token`**，写法与签给读者的链接一致（`e=0`，值无所谓）。
  原因是实测出来的：`storage.dawnop.com` 的缓存配置是「忽略指定参数 `e`、`token`」，CDN 用去掉这两个参数后的 URL 当缓存键，
  提交的刷新 URL 也走同样的归一；不带它们时，只有一个无值参数的 `?imageView2/...` 形式对不上缓存键，刷新任务照样报
  `success`、`invalidUrls` 为空，副本却一直命中（2026-12-18 生产域名实测：不带签名的缩略图、预览图 15 分钟后仍 `Hit`，
  `Age` 905；原对象与带 `&attname=` 的下载形式能清掉）。带上签名后四种形式在两个不同边缘节点上都在 1 分钟内回 404。
  七牛限制每次请求最多 20 条、每日 500 条（可在控制台提额），后端按 20 条分批；返回 200 但 `invalidUrls` 非空时，被拒的 URL
  会写进日志（`CDN refused to refresh`）。CDN 刷新失败只记日志，对象已经删了。
- **兜底：`/chat` 路径缓存 5 分钟**。刷新失败、额度用完或七牛改了归一规则时，靠 CDN 域名的缓存规则兜底：`storage.dawnop.com`
  的缓存配置是 `path /chat` 5 分钟、其余 `all` 1 年（2026-12-18 改，前后配置记在私有运维仓 `qiniu-cdn/`）。「遵循源站」不能和
  路径规则并存（API 回 400091），所以全局规则从「遵循源站」改成了 1 年，与源站对所有对象一直下发的 `max-age=31536000` 相同。
  对象级 `Cache-Control`（`chgm`）管不住这件事：`imageView2` 的产物不继承它，仍是一年。过期后边缘节点回源校验，对象已删就回 404。
  于是销毁后的残留上限是：刷新生效时约 1 分钟；刷新没生效时不超过 5 分钟。浏览器本地缓存不在此列，读链接本身最多存活
  `urls_expire_at` 那么久。验收：销毁后 5 分钟请求缩略图、预览图、下载三种形式，应全部 404。
- 运维开关：设置 `max_waiters=0` 关长轮询（全部退化为短轮询）；后台把房间全部锁定则只读。

### nginx（私有运维笔记里）

- **长轮询**：公开读最多挂 `min(wait, max_wait_s)` 秒（请求参数 `wait` 硬上限 25，设置值超过 25 也不生效；再加 150 ms 合并等待），`proxy_read_timeout` 必须明显更大（通用
  snippet 的 120 s 够用；不要在聊天 location 里再写一次，会重复定义）。响应是完整 JSON，`proxy_buffering off`
  沿用 snippet 即可，不需要 SSE 那套。
- **限流**：写（POST）按 IP 30 r/m、读（GET，含长轮询）120 r/m，各一个 `limit_req_zone`（用 `map` 按方法
  置空 key，同一 location 里两个 zone 互不消耗）；另加每 IP 并发 `limit_conn` 8。超限回 429，带 `Retry-After`。
- **location 结构**：`^~ /api/chat/admin/` 单独一条且不限流；公开的 `/api/chat/` 挂限流。同登录与 drop 的教训：
  **不要把 `limit_req` 挂到 `location /api/`**，也不要让管理端吃公开限流。
- SPA 路由：`/chat`、`/chat/<slug>` 与后台 `/admin/chat` 要回 `index.html`（加进对应的路由正则，
  并更新 `check-site-routes.py` 的用例）。
