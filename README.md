# dawnop-site

简洁、干净的个人博客网站，内置需登录的后台文件管理（网盘）模块。线上：[dawnop.com](https://dawnop.com)。

- **博客前台**：首页、文章页（Markdown + 内嵌 LaTeX + 可交互可视化）、内容页/分类页、标签聚合，以及 ⌘K 全站搜索（支持中文、拼音）。
- **后台**（需登录）：文章/页面管理（含 Markdown 上传/下载）、自建文件管理器（图片/文本上传下载与在线预览，文件存于七牛云 Kodo）、站点监控。
- **WebDAV**：`dav.dawnop.com` 可挂载读写，供 Finder / rclone / RaiDrive 等直接访问网盘。
- **前后端分离**：后端为纯 JSON API，便于后续接入其他客户端。

公开 Markdown 入口为 `/paste`（列表、搜索、匿名发布与 `.md` 导入），管理员在 `/admin/pastes` 管理记录，提交额度在 `/admin/pastes?tab=settings`。私人记录在文件管理中“新建文件”，统一为 `.md`，仍存放在私有空间。详见 [功能与部署说明](docs/paste.md)。

后台 UI 与分组全局配置见 [后台设置](docs/admin-settings.md)。

## 技术栈

| 层 | 选型 |
|----|------|
| 后端 | **[Dawn](https://github.com/dawnop/dawn-lang)**（自制语言，生产为独立 Native ELF，JVM 字节码保留用于回滚） |
| DB | SQLite（WAL 模式） |
| 鉴权 | OAuth2 Password + JWT |
| 对象存储 | 七牛云 Kodo |
| 前端 | Vue 3 + Vite + Element Plus |
| Markdown / LaTeX | markdown-it + KaTeX + highlight.js |
| 搜索 | SQLite FTS5 + wangfenjin/simple 扩展（中文字级 + 拼音） |
| 部署 | Nginx + systemd |

> **后端跑在 Dawn Native 上。** 站点最初是 FastAPI + SQLAlchemy 写的；M6 用 strangler-fig 的方式
> 逐个路由迁到 [dawn-lang](https://github.com/dawnop/dawn-lang)（同作者的自制语言），
> 2026-07 全量切流至 Dawn JVM，2026-12 切换至独立纯 Dawn Native 守护进程并移除 FastAPI 实现
> （保留 JVM 单元作回滚）。`backend-dawn/scripts/contract_*.py` 加 `golden/*.json` 钉住线上 JSON/XML 形状。

## 目录结构

```
backend-dawn/   Dawn 后端。core/src 共享全部路由、业务与可移植 Db/Upstream 接口（零 Java）
                app/native/src/main.dawn 是生产独立常驻 TCP 守护进程（合作式 WakeHub 聊天长轮询、纯 Dawn tls/outbound、K2 下载交接）
                app/jvm/src 保存 JVM 回滚入口（listener/JDBC/JDK HTTP）；core/backup.dawn 是双臂备份维护逻辑
                scripts/native-package 与 deploy/native-package.md 提供私有 SQLite 生产发布包、真单元验收与部署/撤回
config/         .env 模板（`.env.example`）与本地开发的默认配置/分词扩展位置
tests/          部署、备份、服务器漂移的 Python 测试（pytest）
frontend/       Vue 3 + Vite
client/         dawnnet 远程控制客户端（Go，MIT；remote / connect）。构建与端到端见 client/README.md
deploy/         备份脚本/单元 / 证书 / fail2ban / vaultwarden（nginx 配置在私有 ops 仓）
docs/           设计文档、文章、viz 组件
scripts/        工具链解析（fetch-dawn.sh / fetch-dawn-native.sh）+ 门禁：服务器身份 / Claude 署名 / 服务器
                配置漂移 / 配置默认值 / 前端文件名判词；负控脚本验证门禁真能转红
.dawn-version   钉住的 Dawn 编译器版本（单一事实源，CI 与本地共用）
.dawn-version.sha256  每个 tag 的编译器 jar sha256（升钉时同批更新 fetch-dawn-native.sh 摘要）
```

## 本地开发

### 后端（Dawn，生产用的这套）

```bash
./backend-dawn/build.sh          # 按 .dawn-version 取编译器 → 跑 test/ 白盒测试 → 打 jar
java -jar backend-dawn/backend-dawn.jar
backend-dawn/scripts/curl-transport/run.sh --work /tmp/site-curl-check # 本地假上游双臂、摘要、内存、TTFB 与负控
backend-dawn/scripts/native-sqlite/run.sh  # native handler、SQL 双臂、真实 FTS、BUSY 与 sanitizers
```

编译器由 `scripts/fetch-dawn.sh` 按根目录 `.dawn-version` 自动下载并缓存到 `.dawn/`，
无需本地装 dawn-lang。下载后与每次缓存命中时都按 `.dawn-version.sha256` 校验——
`--version` 只能问出 jar 自称是谁，问不出它是不是当初那个。**升钉 = 改 `.dawn-version`
＋ 在 `.dawn-version.sha256` 补一行**，忘了会直接失败（并把实测 sha256 打出来照抄）。

同时改语言和后端时，把 `.dawn-version` 写成 `main`（克隆现编），
或 `DAWN_BIN=~/workspace/dawn-lang/bin/dawn ./backend-dawn/build.sh`——两条都跳过校验，
脚本会明说。

### 前端

```bash
cd frontend
npm install
npm run dev           # Vite 开发服务器
npm run build         # 产出 dist/
npm run lint          # eslint
npm run format        # prettier
```

### 质量检查（CI 跑的就是这些）

```bash
cd "$(git rev-parse --show-toplevel)"   # ★ 必须在仓库根跑：根 pyproject.toml 管着
                                        #   backend-dawn/scripts/、deploy/、tests/、scripts/
pip install -r requirements-dev.txt     # ruff、pytest、xdist，版本钉死
ruff check . && ruff format --check .   # Python，配置见 pyproject.toml，target 钉 3.10
pytest -n auto --dist loadfile         # 根 tests/：部署、备份、服务器漂移（备份测试会编译 JVM/native 引擎，较慢）
cd frontend && npm run lint && npm run format:check
```

## 配置与安全

- 敏感信息（七牛 AccessKey/SecretKey、Bucket、JWT secret、管理员密码等）放在 `config/.env`（生产在服务器 `/opt/dawnop/backend/.env`，由 systemd 单元的 `DAWNOP_ENV` 指定），**不提交**。
- 仓库仅提交 `config/.env.example` 模板。

## 部署

CI 在每次 push 到 main 时构建并验收全部门禁，产出独立 Native 发布包 `backend-native-<sha>`
（以及供回滚使用的 JVM 包 `backend-dawn-<sha>`）：

- 生产发布：`backend-dawn/deploy/deploy-native.sh <full-sha>` 拉取并校验 `backend-native-<sha>`，
  切换 `dawnop-native.service` 与 `dawnop-native-cleanup.timer`，完成回环健康与 PID 校验（失败自动回滚）。
- JVM 回滚：`backend-dawn/deploy/deploy.sh` 与 `dawnop-dawn.service` 作为回滚通道保留。
- 前端：`npm run build` 后把 `dist/` 传到服务器。细节见 [`deploy/README.md`](./deploy/README.md)。

K2 下载交接（`DAWN_DOWNLOAD_HANDOFF=on` + Nginx 内部 `/_dawn_object`）已在 `dawnop.com` 与
`dav.dawnop.com` 生产上线；表示合同与维护细节见 [设计](docs/download-k2-design.md) 和
[维护清单](docs/download-k2-maintenance.md)。

## 更多

- 开发约定与架构细节：[CLAUDE.md](./CLAUDE.md)
- 全站搜索的选型与设计：[docs/search.md](./docs/search.md)

## 许可证

[MIT](./LICENSE)。
