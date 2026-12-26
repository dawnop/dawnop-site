"""Build the checksum-pinned synthetic SQLite engine without installing it."""

import argparse
import hashlib
import importlib.util
import json
import os
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def build_sqlite_library(work: Path) -> Path:
    work.mkdir(mode=0o700, parents=True, exist_ok=True)
    script = HERE / "native-sqlite/run.py"
    spec = importlib.util.spec_from_file_location("sqlite_acceptance", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.fixtures(work)
    output = work / "libsqlite3.so.0"
    subprocess.run(
        [
            "cc",
            "-shared",
            "-fPIC",
            "-O2",
            "-DSQLITE_ENABLE_FTS5",
            "-DSQLITE_THREADSAFE=1",
            "-Wl,-soname,libsqlite3.so.0",
            str(work / "sqlite3.c"),
            "-o",
            str(output),
            "-lm",
            "-ldl",
            "-pthread",
        ],
        check=True,
    )
    return output


def ensure_sqlite_dir(binary=None) -> Path | None:
    """Return a directory containing pinned libsqlite3.so.0 (3.54.1) when needed.

    Packaged releases ship their own private lib/libsqlite3.so.0 loaded by
    guard.c, so return None for them. Unpackaged development/CI binaries need
    LD_LIBRARY_PATH when the host system SQLite is below 3.51.3.
    """
    if binary is not None:
        if (Path(binary).resolve().parent / "lib/libsqlite3.so.0").is_file():
            return None
    pins = json.loads((HERE / "native-sqlite/fixtures.lock.json").read_text())
    key = hashlib.sha256(
        json.dumps(pins["sqlite"], sort_keys=True).encode()
    ).hexdigest()[:16]
    cache_dir = Path.home() / ".cache/dawn/sqlite-contract/lib3541" / key
    lib_path = cache_dir / "libsqlite3.so.0"
    if lib_path.is_file():
        return cache_dir
    cache_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="build-sqlite-", dir=cache_dir.parent
    ) as tmp:
        built = build_sqlite_library(Path(tmp) / "work")
        cache_dir.mkdir(parents=True, exist_ok=True)
        staged = cache_dir / f"libsqlite3.so.0.{os.getpid()}.tmp"
        staged.write_bytes(built.read_bytes())
        staged.chmod(0o755)
        staged.replace(lib_path)
    return cache_dir


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path)
    args = parser.parse_args()
    build_sqlite_library(args.work)


if __name__ == "__main__":
    main()
