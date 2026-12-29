#!/usr/bin/env python3
"""服务器上装着的东西，必须等于仓库里写着的东西。

**为什么存在。** 2026-08-14 一天之内查出三处漂移，全是同一个形状：

  1. 服务器上的回滚脚本是 7-16 的 50 行旧版，仓库里那份 414 行；
  2. 装机的单元文件写 `User=dawnop`，仓库副本写 `User=dawn`；
  3. 服务器上的应用目录停在 7-06，后来加的三个文件从来没上过生产。

第 2 条尤其说明问题：那里**有**一道门禁，要求脚本常量等于仓库单元文件的 `User=`，
而且一直是绿的。它的 oracle 是**仓库的**单元文件，于是仓库和脚本一起漂的时候，
它照绿。**没有任何东西比对过「仓库里的」和「装机的」。**
这个脚本就是那个缺失的比对器。（FastAPI 后端退役后，相关的两组已删。）

**为什么不进 CI。** 它要 ssh 上生产。CI 里没有那台机器，也不该有。它是运维工具：
发版后、演练前、以及任何「我以为服务器上是新的」的时刻手动跑。可测的那部分（`compare`）
是纯函数，`tests/test_server_drift.py` 用假的两张表喂它，
`scripts/server_drift_mutants.py` 给每条判词配了能转红的变异体。

    scripts/check_server_drift.py --host <user>@<server> # 比对，有差异就 exit 1
    DAWNOP_DEPLOY_HOST=<user>@<server> scripts/check_server_drift.py
    scripts/check_server_drift.py --print-remote         # 只打印将要在服务器上跑的那段 shell
"""

from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# 每组：(组名, 说明, 仓库侧怎么算, 服务器侧那边是什么)
#
# 组名同时是 remote 脚本里的第一列。加一组要同时改这里和 REMOTE_SCRIPT，
# test_every_manifest_group_is_emitted_by_the_remote_script 会追问。
GROUPS = {
    "unit:dawnop-native": "Native 生产单元、slice 与 cleanup service/timer",
    "unit:dawnop-dawn": "Dawn JVM 回滚单元与 cleanup service/timer",
    "unit:dawnop-backup": "库备份的 service + timer（#263）",
    "backup-engine": "库备份的公开引擎配置",
    "opt-scripts": "/opt/dawnop 下装机的脚本（正本在 deploy/）",
    "stale-scripts": "/opt/dawnop-dawn 下不该有任何 .sh",
}

FROM_DAWN_DEPLOY_DIR = {
    "unit:dawnop-native": [
        "dawnop-native.service",
        "dawnop-native.slice",
        "dawnop-native-cleanup.service",
        "dawnop-native-cleanup.timer",
    ],
    "unit:dawnop-dawn": [
        "dawnop-dawn.service",
        "dawnop-paste-cleanup.service",
        "dawnop-paste-cleanup.timer",
    ],
}

# 服务器上的名字 → 仓库里的正本，正本一律是 `deploy/<同名文件>`。装机时这些文件被
# 摊平到各自的位置（`deploy/backup-db.sh` → `/opt/dawnop/backup-db.sh`，
# `deploy/dawnop-backup.timer` → `/etc/systemd/system/dawnop-backup.timer`），
# 所以键上**不能**留 `deploy/`：留着就两边一个都对不上，报成「全缺 + 全多」。
FROM_DEPLOY_DIR = {
    "unit:dawnop-backup": ["dawnop-backup.service", "dawnop-backup.timer"],
    "opt-scripts": ["backup-db.sh"],
    "backup-engine": ["backup-engine.conf"],
}

# 服务器侧只做一件事：把「有什么、各自的 sha256 是多少」打出来。判断全在本地做，
# 因为判断逻辑要能被测试喂假数据，而 ssh 那头喂不了。
#
# 输出每行三列，tab 分隔：<组名> <相对名字> <sha256>。
# `sha256sum <"$f"` 从 stdin 读，于是输出里没有文件名可以混进第二列。
REMOTE_SCRIPT = r"""
set -u
emit() { printf '%s\t%s\t%s\n' "$1" "$2" "$3"; }
sha() { sha256sum <"$1" | cut -d' ' -f1; }

for f in \
  /etc/systemd/system/dawnop-native.service \
  /etc/systemd/system/dawnop-native.slice \
  /etc/systemd/system/dawnop-native-cleanup.service \
  /etc/systemd/system/dawnop-native-cleanup.timer; do
  [ -f "$f" ] && emit unit:dawnop-native "${f#/etc/systemd/system/}" "$(sha "$f")"
done

for f in \
  /etc/systemd/system/dawnop-dawn.service \
  /etc/systemd/system/dawnop-paste-cleanup.service \
  /etc/systemd/system/dawnop-paste-cleanup.timer; do
  [ -f "$f" ] && emit unit:dawnop-dawn "${f#/etc/systemd/system/}" "$(sha "$f")"
done

# 备份是一个 service 加一个 timer，两个都要盯：只装了 service 而漏装 timer，
# 备份就永远不会自己跑，而这正是「看起来装好了」的那种失败。
for f in /etc/systemd/system/dawnop-backup.service /etc/systemd/system/dawnop-backup.timer; do
  [ -f "$f" ] && emit unit:dawnop-backup "${f#/etc/systemd/system/}" "$(sha "$f")"
done

f=/opt/dawnop/backup-engine.conf
[ -f "$f" ] && emit backup-engine backup-engine.conf "$(sha "$f")"

for f in /opt/dawnop/*.sh; do
  [ -e "$f" ] || continue
  emit opt-scripts "${f#/opt/dawnop/}" "$(sha "$f")"
done

for f in /opt/dawnop-dawn/*.sh; do
  [ -e "$f" ] || continue
  emit stale-scripts "${f#/opt/dawnop-dawn/}" "$(sha "$f")"
done
"""


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def repo_side() -> dict[str, dict[str, str]]:
    """仓库这边**应该**是什么样。键与 REMOTE_SCRIPT 的第二列对齐。"""
    expected: dict[str, dict[str, str]] = {g: {} for g in GROUPS}

    for group, names in FROM_DEPLOY_DIR.items():
        for name in names:
            expected[group][name] = sha256_of(REPO / "deploy" / name)
    for group, units in FROM_DAWN_DEPLOY_DIR.items():
        for unit in units:
            expected[group][unit] = sha256_of(REPO / "backend-dawn" / "deploy" / unit)

    # stale-scripts 故意留空：这一组的期望就是「什么都没有」，
    # 于是服务器上冒出来的任何 .sh 都会走「只在服务器上」那条。
    return expected


def parse_remote(text: str) -> dict[str, dict[str, str]]:
    actual: dict[str, dict[str, str]] = {g: {} for g in GROUPS}
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) != 3:
            raise SystemExit(f"服务器返回的行不是三列：{line!r}")
        group, name, digest = parts
        actual.setdefault(group, {})[name] = digest
    return actual


def compare(
    expected: dict[str, dict[str, str]], actual: dict[str, dict[str, str]]
) -> list[str]:
    """返回差异清单，空列表 = 服务器与仓库一致。

    三个方向都要报，缺一条就有一整类漂移是隐形的：
      * 仓库有服务器没有 → 这次真实故障里 `#236` 那三个文件走的就是这条；
      * 服务器有仓库没有 → 陈旧的 rollback 脚本副本走这条；
      * 两边都有但内容不同 → `User=dawn` vs `User=dawnop` 走这条。
    """
    problems: list[str] = []
    for group in sorted(set(expected) | set(actual)):
        exp = expected.get(group, {})
        act = actual.get(group, {})
        for name in sorted(set(exp) - set(act)):
            problems.append(f"{group}: 服务器上缺 {name}")
        for name in sorted(set(act) - set(exp)):
            problems.append(f"{group}: 服务器上多出 {name}（仓库里没有）")
        for name in sorted(set(exp) & set(act)):
            if exp[name] != act[name]:
                problems.append(
                    f"{group}: {name} 内容不同"
                    f"（仓库 {exp[name][:12]}，服务器 {act[name][:12]}）"
                )
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--host",
        default=os.environ.get("DAWNOP_DEPLOY_HOST", ""),
        help="目标主机（<user>@<server>），也可由环境变量 DAWNOP_DEPLOY_HOST 提供",
    )
    ap.add_argument("--print-remote", action="store_true")
    args = ap.parse_args()

    if args.print_remote:
        print(REMOTE_SCRIPT)
        return 0

    if not args.host:
        raise SystemExit(
            "缺少目标主机：请传 --host <user>@<server> 或设置 DAWNOP_DEPLOY_HOST"
        )

    proc = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", args.host, "sudo bash -s"],
        input=REMOTE_SCRIPT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        raise SystemExit(f"ssh {args.host} 失败（rc={proc.returncode}）")

    problems = compare(repo_side(), parse_remote(proc.stdout))
    if not problems:
        for group, why in GROUPS.items():
            print(f"OK    {group:<24} {why}")
        print("服务器与仓库一致。")
        return 0

    for p in problems:
        print(f"DRIFT {p}")
    print(f"\n共 {len(problems)} 处漂移。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
