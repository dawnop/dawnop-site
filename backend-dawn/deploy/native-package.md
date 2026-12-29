# Native 生产发布包与离线验收

本目录交付生产环境的独立常驻 Native 后端（`dawnop-native.service`，纯 Dawn 编译 ELF，
监听 `127.0.0.1:8001`）。生产流量（含 WebDAV / 文件管理 K2 下载交接与合作式 `WakeHub`
聊天长轮询）均由 native 守护进程承载；`dawnop-dawn.service`（JVM）与 `backend-dawn.jar`
仅作为回滚单元保留（与 `dawnop-native.service` 双向声明 `Conflicts=`，同一时刻只能运行其一）。

## 产物与身份

CI `native-package` 固定 Ubuntu 22.04，20 分钟上限。`backend-native-<完整 SHA>` 包含
`dawnop-native`、`lib/libsqlite3.so.0`、`extensions/libsimple.so`、四份单元配置
（`dawnop-native.service`、`dawnop-native.slice`、`dawnop-native-cleanup.service`、
`dawnop-native-cleanup.timer`）、安装脚本与自包含校验器。manifest 记录每项 SHA-256/大小、源码 ZIP/源文件 SHA、
SQLite source id、编译参数、平台、编译器、工具链版本（动态读取根目录 `.dawn-version`）和各 ELF
实际要求的 glibc 版本（不得超过 2.35）。
SQLite 3.54.1 使用 `-O2 -shared -fPIC -DSQLITE_ENABLE_FTS5 -DSQLITE_THREADSAFE=1
-Wl,-soname,libsqlite3.so.0`，链接 `-lm -ldl -pthread`。simple 0.7.1 ZIP 与 `.so` 均固定摘要。

打包构建在独立应用副本中加入 constructor，不改业务源码或语言包。
constructor 以 `/proc/self/exe` 找到 release，相邻私有库必须是普通路径；绝对路径 `dlopen`，
再核对 `dladdr`、SONAME 重开和 inode。实际版本低于 3.51.3、非固定 3.54.1/source id、
FTS5/线程/扩展功能不符或 simple 无法加载均拒绝启动。
`dawnop-native --engine-info` 仅用内存库向 stderr 输出实际路径与 SQL 版本/source id；
stdout 为空。不设服务或全局 `LD_LIBRARY_PATH`，子进程不继承私有搜索路径。

## 单元预算与运行能力

| 项 | 参数与理由 |
|---|---|
| 服务形态 | 独立常驻 TCP 守护进程（`Type=simple`，监听 `127.0.0.1:8001`），与 `dawnop-dawn.service` 互斥（`Conflicts=`），`StandardOutput=journal`、`StandardError=journal` |
| 生命周期 | `KillSignal=SIGTERM`、`TimeoutStopSec=15s`（进程内 `drain_timeout_ms=10000` 排空连接与聊天长轮询后以 0 退出）、`Restart=always`、`RestartSec=3` |
| 出站与下载 | 纯 Dawn `tls/outbound` 与 `outbound_batch` 并发出站（零 curl 子进程）；生产在 `/opt/dawnop/backend/.env` 配置 `DAWN_DOWNLOAD_HANDOFF=on` 与 `DAWN_DOWNLOAD_ORIGIN` 配合 Nginx 内部 `/_dawn_object` 交接 |
| 聊天长轮询 | 进程内合作式 `WakeHub`（`app/native/src/main.dawn`），支持 `GET /api/chat/rooms/{slug}/messages` 长轮询与关机唤醒排空 |
| 内存 | `MemoryHigh=192M` 开始回收，`MemoryMax=256M` 作硬保护；包含后代和页缓存，总 slice 2G |
| 任务/CPU | `TasksMax=256`、`CPUQuota=100%`；总 slice `1024 tasks`、`200%` |
| 沙箱 | `NoNewPrivileges`、`ProtectSystem=strict`、`ProtectHome`、`PrivateTmp`、`UMask=0077`；`ReadWritePaths` 指向 DB 整个目录（WAL 模式必需） |
| cleanup | 同 ELF 执行 `--cleanup-pastes` 与 `--cleanup-chat`，`TimeoutStartSec=300`；与 JVM cleanup service/timer 互斥 |

以上服务、资源与时限指令均已在目标 systemd 249 上实测验证。
参考 [v249 service](https://github.com/systemd/systemd/blob/v249/man/systemd.service.xml)、
[v249 resource control](https://github.com/systemd/systemd/blob/v249/man/systemd.resource-control.xml)。

## 安装与撤回

只接受显式 40 位 main SHA。安装器要求同 SHA 的整个 main/push CI `completed`/`success`，
`ci.yml` 里的全部 job（含 `download-metadata`、`client`、`remote-e2e` 与全部变异分片，至少 35 项）全部成功；
仍在跑、跳过或失败均拒绝。独立核对 GitHub ZIP digest，再核对 manifest 完整文件集合和各项摘要。
artifact 上传成功本身不构成部署许可。PR merge SHA 的包仅供验收，部署取合入后 main SHA。

调用方式（不要加代理环境前缀）：

```sh
ssh <user>@<server> 'sudo bash -s' < backend-dawn/deploy/deploy-native.sh <full-sha>
```

下载沿用 `/opt/dawnop-dawn/.deploy-proxy`（一行 `host:port`），
支持相同的 `DEPLOY_PROXY` 显式覆盖并去掉空白。helper、GitHub API 查询及 artifact ZIP
都只在各次 curl 参数中传 `--proxy`；不导出代理变量，且入口与离线 helper 会清除
继承的大小写 http/https/all_proxy。文件缺失、为空或端口不可达时警告并直连；
代理探测成功后传输失败仍重试该代理，不静默切换。
本地健康检查、`--engine-info`、systemd 命令不带代理；无需额外配置 `NO_PROXY`。

每个下载最多三次，失败后分别退避 1、2 秒，原样保留 curl 错误并打印每次退出码；
第三次仍失败时以原退出码结束。每次连接上限 10 秒，helper/API 总传输上限 60 秒，
ZIP 上限 600 秒并保留 60 秒低于 1 KiB/s 的截止。Python 等待留 10 秒余量。

helper 仍以完整提交 SHA 寻址，执行前由入口内固定 Git blob SHA 校验字节。
预期摘要来自本地受信任的入口，不经代理另取；必须使用目标提交中的入口，
`deploy_native.py` 更新须同批更新 `deploy-native.sh` 里的 `EXPECTED_HELPER_BLOB`；
不匹配直接拒绝，不会加载或执行下载的 Python。后续 ZIP SHA-256、manifest 完整集合与逐项摘要检查保持生效。
测试命令为 `python3 tests/test_native_deploy_proxy.py`，只访问本地假服务，
由 Python 3.10 CI job 收集，含全局代理、摘要绕过、定时器切换、冲突/PID 校验与回滚用例。
设计与边界见 [下载代理设计](../../docs/native-deploy-proxy-design.md)。

安装在 `/opt/dawnop-dawn/native/releases/<sha>`，root 只读；`current` 原子链接切换，
`.prev` 保留上一 native release，和 JVM 的 `.prev` 完全独立。安装流程：

1. 清理早年遗留的旧 socket 激活文件（如存在），原子切换 `current`，执行 `systemd-analyze verify`，安装四份单元并 `daemon-reload`。
2. 切换定时清理归属：若 legacy JVM `dawnop-paste-cleanup.timer` 存在且处于 active/enabled，则 `disable --now` 停用它（纯 native 主机缺失该单元时不报错），并 `enable --now dawnop-native-cleanup.timer`。
3. 若互斥的 `dawnop-dawn.service` 仍在运行，先停止它以释放 `:8001`。
4. `enable` 并 `restart dawnop-native.service`，执行回环 `/api/health` 探测，并校验 `dawnop-native.service` 处于 active 且 `MainPID` 有效且稳定（避免 `:8001` 被外来进程占用时 `EADDRINUSE` 崩溃循环误判通过）。
5. 任一步失败即完整回滚：停止（若此前未启用则 `disable`）`dawnop-native.service`，还原 `current` 链接与单元文件、`daemon-reload`，恢复先前两个 cleanup timer 的启用与运行状态，并恢复先前活跃的服务（native 或 `dawnop-dawn.service`）。

撤回命令由安装器打印，调用已安装的 Python helper，无需网络。第一次撤回停用
`dawnop-native.service` 与 `dawnop-native-cleanup.timer`（如需回滚至 JVM，再按 `deploy/README.md` 启动 `dawnop-dawn.service` 与 `dawnop-paste-cleanup.timer`）；
后续撤回可恢复经过校验的 `.prev`，保留数据库和 WAL/SHM。

## 复现与离线验收

```sh
python3 backend-dawn/scripts/native-package/package.py build <release> --work <new-work>
sudo env "PATH=$PATH" "JAVA_HOME=$JAVA_HOME" python3 backend-dawn/scripts/native-package/offline.py --release <release> --work <new-evidence>
python3 backend-dawn/scripts/native-package/stress.py --release <release> --source <new-work> --work <new-stress-evidence>
```

真单元验收只写本机唯一前缀的 `/run` 单元、隔离 DB/配置和假上游，结束清理。
依次验证：artifact 负控与私有库校验、单元沙箱负控（仅库文件可写无法建 WAL/SHM）、64 并发请求与私有 SQLite maps、
`SIGTERM` 优雅退出 0 与 `SIGKILL` 自动拉起、cleanup timer 双向互斥、512 MiB 双向传输全摘要与零 curl / 192M/256M cgroup 边界、
K2 下载交接（`DAWN_DOWNLOAD_HANDOFF=off` 回 503，开启 `DAWN_DOWNLOAD_HANDOFF=on` + `DAWN_DOWNLOAD_ORIGIN` 后 DAV `PROPFIND` 回 207 且 DAV/FM `GET` 输出 `X-Accel-Redirect: /_dawn_object` 与签名 `X-Dawn-Download-Target`），以及同库 JVM 回滚读取验证。
压力测试验证并发混合读写与 WAL 稳定性。`*-upload.jsonl`、`*-download.jsonl` 及 `summary.json` 随 `native-package-evidence` 保留。
根因与进度门设计见 [进度门设计](../../docs/native-package-upload-design.md)。
