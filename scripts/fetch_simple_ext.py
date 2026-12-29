"""下载 wangfenjin/simple 中文分词扩展到 config/extensions/。

用法（仓库根）：
    python3 scripts/fetch_simple_ext.py

按当前系统/架构选对应的预编译库，只取共享库本体（不含 jieba 词典，本项目仅用
simple_query，字级 + 拼音，不启用 jieba）。Linux x86_64 产物与压缩包均按
backend-dawn/scripts/native-sqlite/fixtures.lock.json 校验 SHA-256。
生产环境连不上 GitHub releases：native 发布包已自带验过摘要的 libsimple.so，
若 JVM 回滚环境需要，请在本地下载后 scp 到服务器（详见 deploy/README.md）。
"""

import hashlib
import io
import json
import platform
import sys
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FIXTURES_LOCK = (
    REPO / "backend-dawn" / "scripts" / "native-sqlite" / "fixtures.lock.json"
)
VERSION = "v0.7.1"
BASE = f"https://github.com/wangfenjin/simple/releases/download/{VERSION}"
NETWORK_TIMEOUT_S = 60

# (system, machine 前缀) -> 发布包名
_ASSETS = {
    ("Linux", "x86_64"): "libsimple-linux-ubuntu-22.04.zip",
    ("Linux", "aarch64"): "libsimple-linux-ubuntu-24.04-arm.zip",
    ("Linux", "arm64"): "libsimple-linux-ubuntu-24.04-arm.zip",
    ("Darwin", "arm64"): "libsimple-osx-arm64.zip",
    ("Darwin", "x86_64"): "libsimple-osx-x64.zip",
    ("Windows", "amd64"): "libsimple-windows-x64.zip",
    ("Windows", "x86_64"): "libsimple-windows-x64.zip",
}

DEST = REPO / "config" / "extensions"


def _pinned_linux_x86_64() -> tuple[str, str]:
    lock = json.loads(FIXTURES_LOCK.read_text(encoding="utf-8"))["simple"]
    pinned_version = f"v{lock['version']}"
    if pinned_version != VERSION:
        raise SystemExit(
            f"版本钉不一致：fetch_simple_ext.py 为 {VERSION}，"
            f"fixtures.lock.json 为 {pinned_version}"
        )
    return lock["sha256"], lock["library_sha256"]


def _verify_sha256(data: bytes, expected: str, label: str) -> None:
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected:
        raise SystemExit(f"{label} SHA-256 校验失败：期望 {expected}，实测 {actual}")


def main() -> None:
    system = platform.system()
    machine = platform.machine().lower()
    asset = _ASSETS.get((system, machine))
    if asset is None:
        print(f"未找到匹配的预编译包：{system}/{machine}。", file=sys.stderr)
        print(
            "请到 https://github.com/wangfenjin/simple/releases 手动下载，",
            file=sys.stderr,
        )
        print(f"把 libsimple.(so|dylib|dll) 放到 {DEST}/。", file=sys.stderr)
        sys.exit(1)

    pinned = (
        _pinned_linux_x86_64() if (system, machine) == ("Linux", "x86_64") else None
    )
    url = f"{BASE}/{asset}"
    print(f"下载 {url} …")
    with urllib.request.urlopen(url, timeout=NETWORK_TIMEOUT_S) as resp:  # noqa: S310  官方发布地址
        blob = resp.read()

    if pinned is not None:
        _verify_sha256(blob, pinned[0], asset)
    else:
        print(
            f"提示：{system}/{machine} 无 fixtures.lock.json 摘要钉，跳过 SHA-256 校验。",
            file=sys.stderr,
        )

    DEST.mkdir(parents=True, exist_ok=True)
    extracted = None
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        for name in zf.namelist():
            base = name.rsplit("/", 1)[-1]
            if base.startswith("libsimple.") and base.rsplit(".", 1)[-1] in {
                "so",
                "dylib",
                "dll",
            }:
                lib_bytes = zf.read(name)
                if pinned is not None:
                    _verify_sha256(lib_bytes, pinned[1], base)
                target = DEST / base
                target.write_bytes(lib_bytes)
                extracted = target
                break

    if extracted is None:
        print("压缩包里没找到 libsimple 共享库。", file=sys.stderr)
        sys.exit(1)
    print(f"已写入 {extracted}")
    print("后端启动会自动加载它；搜索将使用 simple 分词（字级 + 拼音）。")


if __name__ == "__main__":
    main()
