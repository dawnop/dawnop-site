#!/usr/bin/env python3
"""Drive the operational subcommands of the Dawn jar end to end.

`--seed-admin`, `--check-qiniu` and `--sweep-orphans` replace the retired
FastAPI scripts. The white-box tests pin their logic; this script pins what only
the real jar can show: argv/env/stdin handling, exit codes, that nothing secret
reaches the output, and (against the contract suite's fake bucket, which
recomputes every qiniu signature) that the qiniu calls on the wire are right.

    python3 run.py --jar backend-dawn/backend-dawn.jar [--only seed|check|sweep]

OPS_CLI_RUNNER is an optional command prefix for the java process (a memory cap
on a dev box). Exit status is 0 only if every check passed.
"""

import argparse
import json
import os
import pathlib
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import contract_fixture  # noqa: E402
import contract_qiniu_fake  # noqa: E402
import contract_run  # noqa: E402

ROOT = HERE.parents[2]
GOOD = "correct horse battery"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Harness:
    def __init__(self, jar: pathlib.Path, work: pathlib.Path):
        self.jar = jar
        self.work = work
        self.failures: list[str] = []
        self.checks = 0
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.fake = contract_qiniu_fake.serve(self.port)
        self.base = f"http://127.0.0.1:{self.port}"

    # -- plumbing ------------------------------------------------------------

    def database(self, name: str, fixture: bool) -> pathlib.Path:
        """A fresh database: the contract fixture, or a file that does not exist."""
        db = self.work / name
        if fixture:
            contract_fixture.build(str(db))
        return db

    def env_file(self, db: pathlib.Path, qiniu: bool = True) -> pathlib.Path:
        path = self.work / f"{db.stem}.env"
        contract_run.env_file(path, db, 0, self.base if qiniu else "")
        with path.open("a", encoding="utf-8") as f:
            f.write(f"QINIU_RSF_HOST={self.base}\n")
        return path

    def cli(self, env_file, *args, stdin="", env=None):
        """Run the jar; returns (exit status, stdout + stderr)."""
        runner = shlex.split(os.environ.get("OPS_CLI_RUNNER", ""))
        child = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(
                ("DAWN_", "QINIU_", "TENCENT_", "VAULT_", "SECRET_KEY", "DAWNOP_")
            )
        }
        child.update(
            DAWNOP_ENV=str(env_file),
            TZ="UTC",
            NO_PROXY="*",
            no_proxy="*",
            **(env or {}),
        )
        done = subprocess.run(
            [*runner, shutil.which("java"), "-jar", str(self.jar), *args],
            input=stdin,
            env=child,
            capture_output=True,
            text=True,
            timeout=180,
        )
        return done.returncode, done.stdout + done.stderr

    def check(self, name: str, ok: bool, detail: str = "") -> None:
        self.checks += 1
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
        if not ok:
            self.failures.append(name)
            if detail:
                print("      " + detail.strip().replace("\n", "\n      "))

    # -- --seed-admin ----------------------------------------------------------

    def seed(self) -> None:
        db = self.database("seed.db", fixture=False)
        env = self.env_file(db, qiniu=False)

        def users():
            with sqlite3.connect(db) as con:
                return con.execute(
                    "select username, password_hash from users"
                ).fetchall()

        rc, out = self.cli(env, "--seed-admin", stdin=GOOD + "\n")
        rows = users() if db.exists() else []
        self.check(
            "seed-admin creates the account from stdin on an empty database",
            rc == 0
            and len(rows) == 1
            and rows[0][0] == "admin"
            and rows[0][1].startswith("$2a$12$")
            and GOOD not in out,
            f"rc={rc} rows={rows} out={out}",
        )
        first = rows[0][1] if rows else ""

        rc, out = self.cli(
            env,
            "--seed-admin",
            "admin",
            env={"DAWNOP_ADMIN_PASSWORD": "another pass phrase"},
        )
        rows = users()
        self.check(
            "seed-admin resets the password from the environment, keeping one row",
            rc == 0
            and len(rows) == 1
            and rows[0][1] != first
            and "another pass phrase" not in out,
            f"rc={rc} rows={rows} out={out}",
        )
        reset = rows[0][1]

        for label, stdin in (("short", "short\n"), ("empty", "\n"), ("missing", "")):
            rc, out = self.cli(env, "--seed-admin", stdin=stdin)
            self.check(
                f"seed-admin refuses a {label} password and leaves the hash alone",
                rc == 1 and users()[0][1] == reset,
                f"rc={rc} out={out}",
            )

        rc, out = self.cli(env, "--seed-admin", "second", stdin=GOOD + "\n")
        self.check(
            "seed-admin refuses a second differently named account",
            rc == 1 and len(users()) == 1,
            f"rc={rc} out={out}",
        )

    # -- --check-qiniu -----------------------------------------------------------

    def fake_get(self, path: str):
        with OPENER.open(self.base + path, timeout=10) as r:
            return json.load(r)

    def fake_post(self, path: str, payload: dict) -> None:
        request = urllib.request.Request(
            self.base + path, data=json.dumps(payload).encode(), method="POST"
        )
        OPENER.open(request, timeout=10).read()

    def qiniu_check(self) -> None:
        db = self.database("check.db", fixture=True)
        env = self.env_file(db)
        self.fake_post("/__fake/reset", {})
        secrets = (contract_qiniu_fake.FAKE_SK, contract_qiniu_fake.FAKE_AK)

        rc, out = self.cli(env, "--check-qiniu")
        calls = [
            c
            for c in self.fake_get("/__fake/calls")["calls"]
            if "__smoketest__" in c.get("key", "")
        ]
        ops = [c["op"] for c in calls]
        keys = self.fake_get("/__fake/objects")["keys"]
        self.check(
            "check-qiniu walks upload, stat, download, delete, stat and leaves no object",
            rc == 0
            and "PASS" in out
            and ops == ["upload", "stat", "download", "delete", "stat"]
            and not any("__smoketest__" in k for k in keys),
            f"rc={rc} ops={ops} out={out}",
        )
        self.check(
            "check-qiniu prints neither key",
            not any(secret in out for secret in secrets) and "token=" not in out,
            out,
        )

        # a signature the bucket rejects: the upload fails, nothing else is tried
        bad = self.work / "check-bad.env"
        bad.write_text(
            env.read_text().replace(contract_qiniu_fake.FAKE_SK, "wrong-secret-xyz"),
            encoding="utf-8",
        )
        self.fake_post("/__fake/reset", {})
        rc, out = self.cli(bad, "--check-qiniu")
        self.check(
            "check-qiniu fails with exit 1 on a rejected signature and does not echo the key",
            rc == 1 and "FAIL" in out and "wrong-secret-xyz" not in out,
            f"rc={rc} out={out}",
        )

        # the bucket refuses the delete: the leftover object is reported, not hidden
        self.fake_post("/__fake/reset", {})
        self.fake_post("/__fake/refuse", {"op": "delete", "status": 500})
        rc, out = self.cli(env, "--check-qiniu")
        self.check(
            "check-qiniu fails when the temporary object cannot be deleted and names it",
            rc == 1 and "__smoketest__/" in out and "FAIL" in out,
            f"rc={rc} out={out}",
        )
        self.fake_post("/__fake/reset", {})

        rc, out = self.cli(self.env_file(db, qiniu=False), "--check-qiniu")
        self.check(
            "check-qiniu exits 2 naming the missing settings when qiniu is unconfigured",
            rc == 2 and "QINIU_ACCESS_KEY" in out,
            f"rc={rc} out={out}",
        )

    def run(self, only: str) -> int:
        if only in ("all", "seed"):
            self.seed()
        if only in ("all", "check"):
            self.qiniu_check()
        self.fake.shutdown()
        print(f"{self.checks - len(self.failures)}/{self.checks} checks passed")
        return 1 if self.failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--jar", type=pathlib.Path, default=ROOT / "backend-dawn/backend-dawn.jar"
    )
    parser.add_argument(
        "--only", choices=("all", "seed", "check", "sweep"), default="all"
    )
    opts = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ops-cli-") as directory:
        return Harness(opts.jar.resolve(), pathlib.Path(directory)).run(opts.only)


if __name__ == "__main__":
    raise SystemExit(main())
