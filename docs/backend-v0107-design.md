# 后端升钉 v0.107.0

状态：迁移完成，本机验收通过；完整 CI 由 PR 验收。

## 范围与依据

从 origin/main 的 v0.104.0 升到 v0.107.0，跨度覆盖 v0.105、v0.106、v0.107 三个 release。编译器 JVM/native
校验和与全部 tag 归档依赖同批更新，重新实测归档 d1，复算 JDBC 锁。5 个消费包（web9 9.0.0、web_jvm2
2.0.0、json2 2.0.2、sha2 2.0.1、sqlite 0.1.0）版本号在这一跨度内全部不变，只需同步 tag URL 与归档 d1
摘要；`packages/web/src/exchange.dawn` 唯一的源码差异是私有 `rev` 改调 `list.reverse`，公开 API 零变化。

已逐项核对 v0.105–v0.107 的破坏性与用户可见变化:`std/provenance`、handler 臂 `origin` 子句与
observed 孪生的整体删除（v0.107,`684bd3dd3`/`363af3899`）在本仓零命中：全仓零处导入
`std/provenance`，零处使用 handler 臂 `origin` 子句,全部 `origin` 出现点（CORS `app.origin`、下载源
`origin: String`、注释）都是普通标识符；native `dawnc` 拒绝 `[java-deps]`（v0.105,`c23d3929e`）零命中：
全部 `dawnc` 调用点只对 core/app-native/test-* 等可移植根生效,无一指向 `app/jvm`;源码检出默认
bootstrap 链切 native（v0.107,`424f2faa3`）不影响本仓：`fetch-dawn.sh`/`fetch-dawn-native.sh`
直接下载发布产物,不走 `dawn-lang/bin/dawn` 源码启动器;`dawn fmt` 的效应联合 `!` 空格与锚点规则调整
（v0.107,`68f0a9ace` 等）对 `core`/`app` 零改动,但本次会改 `test/`,须单独跑全量 `dawn fmt --check`
而非只信 dawn-lang 自己的 `ECO_ROOTS` 差分（`test/` 不在那个集合内）。唯一真正命中的是 v0.105.0
（`ab8190a62`）的 `std/mem` 强制作用域绑定:裸 `I64Buf`/`F64Buf` 与无作用域 `!Mem` 被移除,改为
`Mem[@s]`、`I64Buf@s`、`mem.with_mem([@s] () => ...)`。未标注捕获上界默认空捕获 `^{}`（v0.105,
`1b19c19e3`/`abb482d69`）经审计未命中：`backend-dawn/` 没有任何自定义 `trait`/`impl`,没有任何泛型
函数向高阶 runner 传入带作用域的 buffer,但这条结论只有跑过新编译器的量墙才能真正确认,不能只凭静态
审计拍板,所以第二步仍按量墙优先的顺序走。

先用新 pin 的编译器实测量墙,再按真实诊断逐处迁移,不加兼容层、不绕过检查器。

## 验收

本机执行:三条先红负控（JAR 摘要、native 摘要、源码归档 d1 摘要）、改码前量墙、源码迁移后的 JVM
白盒单测与打 jar、JDBC 字节锁核对与 jdbc-init 负控、Core native 闭包门禁与负控、FFI 边界、全量
`dawn fmt backend-dawn --check`、契约 golden、settings/paste 门禁、7 个 native 专项验收脚本、9 套
变异 harness（锚点与 mutate.py 自洽性）、mutants 覆盖自测、仓库级静态门禁（ruff/shellcheck/config
defaults/no-server-identity）。golden 文件与 7 条具名 skip 保持基线,不重录。完整 GitHub CI 的 27 个
job 由 PR 验收。

## 实际迁移

### 三条先红负控

- **JAR 摘要负控**:`.dawn-version.sha256` 的 v0.107.0 行末位改错,`fetch-dawn.sh` 下载后非零退出,
  stderr 报 `expected ec4bdde5...513d / actual ec4bdde5...513e`;回填正确值复验通过,`--version`
  报 `dawn 0.107.0 (selfhost) b1:325c75843328`。
- **native 摘要负控**:`fetch-dawn-native.sh` 的 v0.107.0 case 末位改错,`sha256sum -c` 报
  `FAILED`;回填正确值 `c0c1984e...174b0` 复验通过,`--version` 报
  `dawnc 0.107.0 (native) b1:20e87b4eb31b`。
- **源码归档 d1 摘要负控**:`backend-dawn/core/dawn.toml` 的 `url` 先改到 `v0.107.0.zip`,`hash`
  保留旧 `d1:1c09386a...`,`dawn check backend-dawn/core` 拒绝,报 "url changed but hash did not",
  打出实测 `d1:5762a3b9e8f636d70af949c7725c78222a069e106b73d11122a742bcc06ea739`;另用
  `dawn add <v0.107.0.zip> --subdir packages/web` 在独立临时项目里二次独立实测,两次结果一致。
  四处交叉核对该发布资产的 JAR/native 摘要一致:本机下载实测、release 的 `.sha256` 资产、GitHub
  release API 的 `digest` 字段、dawn-lang 仓 `scripts/seed-checksums.txt`。

### 改码前量墙

```
DAWN="$(scripts/fetch-dawn.sh)"; DAWNC="$(scripts/fetch-dawn-native.sh)"
"$DAWN" check backend-dawn/app/jvm    # 17× cannot infer Scope、6× Mem requires Scope、6× I64Buf requires Scope suffix,全部命中 util/util/bcrypt.dawn
"$DAWNC" check backend-dawn/core      # 同上,bcrypt.dawn
"$DAWNC" check backend-dawn/app/native # 同上,bcrypt.dawn
"$DAWNC" check backend-dawn/test/native # 同类诊断,命中 test/sql/src/fake_clock.dawn
```

四条量墙命中的文件只有 `bcrypt.dawn` 与 `fake_clock.dawn` 两个,与改码前的静态审计结论一致,
没有发现隐藏的捕获/泛型诊断。

### 源码迁移(6 个文件)

- `backend-dawn/core/src/util/bcrypt.dawn`:`feistel`/`encipher`/`xor_p`/`rewrite`/`eks_setup`/
  `digest` 六个函数改签名为 `fn f[@s](s: I64Buf@s, ...) -> T !Mem[s]`,`hash_raw` 内的
  `mem.with_mem(() => ...)` 改 `mem.with_mem([@s] () => ...)`;头部英文注释的 `I64Buf`/`!Mem`
  措辞同步改 `I64Buf@s`/`!Mem[s]`。
- `backend-dawn/test/sql/src/fake_clock.dawn`:`FakeClock` 别名改
  `pub alias FakeClock[@s] = I64Buf@s`;`with_fake` 改签名为
  `pub fn with_fake[^c, !e: fn](wall_ms: Int, body: fn[@s](FakeClock[s]) -> Unit !(Clock | mem.Mem[s] | e) ^{c}) -> Unit !e`,
  内部 `mem.with_mem(() => ...)` 改 `mem.with_mem([@s] () => ...)`;`rewind_wall`/`sleep_count`/
  `slept_ns` 三个读写函数同步加 `[@s]` 与 `FakeClock[s]`/`!mem.Mem[s]`。
- 4 个调用方(`test/clock-fs/src/main.dawn`、`test/jvm/util/ttl.dawn`、
  `test/sql/src/cache_scenarios.dawn`、`test/jvm/svc/monitor.dawn` 5 处)的
  `fake_clock.with_fake(ms, callback)` 回调前补 `[@s]`。回调是裸标识符参数(如 `clock =>`)时编译器
  报语法错误(`expected (, found clock`):任务单原文写的 `[@s] clock => {` 在当前编译器下不是合法
  语法,必须写成 `[@s] (clock) => {`,与既有括号参数箭头 lambda 同形,这条和设计文档的量墙假设有出入,
  已按实测语法改写,不是按原文盲抄。

### 正例

- `backend-dawn/core` 迁移后 `dawnc check` 直接过,其余三个量墙目标迁移后同样全过。
- `./backend-dawn/build.sh`:rc 0,JVM 白盒 469 项全过(含 `svc/monitor` 的快照老化、vault 时钟回拨等
  直接练到 `fake_clock`/`rewind_wall` 的用例),JDBC 字节锁核对与 5 条 jdbc-init 负控全过。
- `dawn lock --check backend-dawn/app/jvm`:up to date,1 artifact,`sqlite-jdbc:3.53.4.0` 坐标与
  锁不变。
- `check_core.py --negative-controls`:core 闭包 4 包 81 源文件零 Java,两条 `use java` 负控正确拒绝。
- `check-ffi-boundaries.py`:11 条边界全过。
- `dawn fmt backend-dawn --check`:rc 0,含全部 6 个迁移文件的新语法。
- `contract_run.py`(本机端口 18001 被这台机器常驻的 nginx 占用,改用 `--port 28001`):
  366 matched、7 个原始 skip,四条契约全过。
- 7 个 native/双臂专项验收脚本(`native-entry`、`native-sqlite`、`ttl-cache`、`auth-cache`、
  `curl-transport`、`monitor-batch`、`clock-fs`)全部 rc 0,其中 `ttl-cache`、`auth-cache`、
  `clock-fs` 直接验了 `fake_clock` 在 jdbc 与 native 两臂下逐观测一致("seven fake-clock schema and
  transaction groups identical"、"auth dual arm ... identical")。`native-sqlite` 首次在默认 locale
  下因 JVM 侧打印中文为 `?` 而 diff 不过;这是本机缺 `en_US.UTF-8` locale 数据的环境问题,不是代码
  回归,加 `LC_ALL=C.UTF-8` 复跑后 "sql dual arm: 30 observations identical" 全过,与 dawn-lang 仓
  `doc-check.py` 必须在 UTF-8 locale 下跑是同一类坑。
- 9 套变异 harness:`auth-header-mutants`(4/4)、`cpu-sampling-mutants`(4/4)、
  `db-connection-boundary-mutants`(7/7)、`http-body-boundary-mutants`(3/3)、
  `http-timeout-mutants`(10/10)、`response-stream-boundary-mutants`(8/8) 六套全量跑完,全部
  mutant PASS;`updated-at-boundary-mutants --preflight-only` 过(13 个锚点、469 项基线断言)。
  `webdav-destination-mutants`(全量)与 `fm-ancestor-contract --preflight-only` 均在 matrix 自洽性、
  mutate.py 自检、基线断言全过之后,卡在同一个与本次迁移无关的环境问题:这两个 harness 的
  qiniu 契约子步骤硬编码默认端口(18001/18003),被这台机器常驻的 nginx 占用。`contract_run.py
  --port 28001` 已独立证明同一套 qiniu 契约机制在迁移后的工具链下完全可过(366 matched),所以这是
  纯环境端口冲突,不是迁移引入的回归;出于范围克制没有去改这两个 harness 脚本本身的硬编码端口。
  `mutants_coverage.py --self-test`:13 个用例全过。
- 仓库级静态门禁:`ruff check .`/`ruff format --check .`(用仓库自己的 `backend/.venv` 固定版本
  0.15.22,与 CI 的 `requirements-dev.txt` 一致)、`check_config_defaults.py` 自测/正常跑/变异体、
  `check-no-server-identity.py`、`shellcheck -x` 全绿。
- 可选追加:`download_preflight.py --self-test`(9/9)绿;`dual-arm/run.sh` 跑到 5 条 PASS(含历史
  诊断映射、三条负控)后同样卡在上面那个端口冲突,不是本次改动引入。

## 不做的(理由)

不改业务行为,不放宽门禁或修改 workflow,不增加兼容层。不修补两个 mutation harness 脚本里硬编码的
contract 端口(环境相关、范围外)。不合并、不部署、不访问服务器,不做生产切流;本任务只交付一个
待审 PR。
