#!/usr/bin/env python3
"""Negative controls for run.py: each mutant breaks one safety rule of an
operational subcommand, and the end-to-end checks must go red on exactly it.

A mutant is a one-line source edit applied to a scratch copy of core/ and
app/jvm/, built into its own jar. The harness then expects `run.py --only <area>`
to fail, and to name the check in `red`. A mutant that stays green means the
check beside it would not have noticed the bug, so the check is the thing to fix.
The clean tree is run first: a harness that is red on clean source proves nothing.

    python3 mutants.py [--jar clean.jar] [--only seed|check|sweep]

OPS_CLI_RUNNER prefixes the dawn build and the java runs (a memory cap).
"""

import argparse
import os
import pathlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BACKEND = ROOT / "backend-dawn"

# (name, area, file under backend-dawn, anchor, replacement, check that must go red)
MUTANTS = [
    (
        "seed-second-account-allowed",
        "seed",
        "core/src/svc/seed_admin.dawn",
        'scalar_int("select count(*) from users", [])? > 0',
        'scalar_int("select count(*) from users", [])? > 999999',
        "seed-admin refuses a second differently named account",
    ),
    (
        "seed-short-password-allowed",
        "seed",
        "core/src/svc/seed_admin.dawn",
        "n < MIN_PASSWORD_LEN",
        "n < 0",
        "seed-admin refuses a short password",
    ),
    (
        "seed-reset-is-a-noop",
        "seed",
        "core/src/svc/seed_admin.dawn",
        '"update users set password_hash = ? where id = ?"',
        '"update users set password_hash = ? where id = ? and 0"',
        "seed-admin resets the password from the environment",
    ),
    (
        "check-leaves-temp-object",
        "check",
        "core/src/svc/qiniu_check.dawn",
        "let gone = cleanup(q, key)",
        "let gone: List[Step] = []",
        "check-qiniu walks upload, stat, download, delete, stat",
    ),
    (
        "check-prints-secret-key",
        "check",
        "app/jvm/src/main.dawn",
        'io.eprintln("bucket = ${q.bucket}")',
        'io.eprintln("bucket = ${q.bucket} ${q.sk}")',
        "check-qiniu prints neither key",
    ),
    (
        "check-ignores-missing-config",
        "check",
        "app/jvm/src/main.dawn",
        'if len(missing) > 0 { return fail(2, "check-qiniu',
        'if len(missing) > 99 { return fail(2, "check-qiniu',
        "check-qiniu exits 2 naming the missing settings",
    ),
]

MUTANTS += [
    (
        "sweep-dry-run-deletes",
        "sweep",
        "app/jvm/src/main.dawn",
        "  if not apply {",
        "  if false {",
        "sweep-orphans (no flags) lists orphans and deletes nothing",
    ),
    (
        "sweep-ignores-grace-period",
        "sweep",
        "core/src/svc/orphans.dawn",
        "p.created_at <= datetime('now', ?)",
        "(1 = 1 or p.created_at <= datetime('now', ?))",
        "sweep-orphans (no flags) lists orphans and deletes nothing",
    ),
    (
        "sweep-full-lists-registered-objects",
        "sweep",
        "core/src/svc/orphans.dawn",
        "not set.has(registered, o.key) &&",
        "true &&",
        "sweep-orphans --full defaults to a dry run too",
    ),
    (
        "sweep-full-ignores-recent-uploads",
        "sweep",
        "core/src/svc/orphans.dawn",
        "o.put_s <= now_s - grace_s",
        "true",
        "sweep-orphans --full defaults to a dry run too",
    ),
    (
        "sweep-full-treats-missing-put-time-as-old",
        "sweep",
        "core/src/svc/orphans.dawn",
        "o.put_s > 0 &&",
        "",
        "sweep-orphans --full defaults to a dry run too",
    ),
    (
        "sweep-full-accepts-empty-registry",
        "sweep",
        "core/src/svc/orphans.dawn",
        "if len(known) == 0 {",
        "if len(known) < 0 {",
        "sweep-orphans --full refuses a database that registers nothing",
    ),
    (
        "sweep-keeps-ledger-row-after-delete",
        "sweep",
        "core/src/svc/orphans.dawn",
        'exec("delete from pending_uploads where key = ?", [PStr(key)])?',
        'exec("delete from pending_uploads where key = ? and 0", [PStr(key)])?',
        "sweep-orphans --apply deletes the old unregistered ledger keys and their rows",
    ),
    (
        "sweep-rejects-nothing-on-grace-below-credential-life",
        "sweep",
        "core/src/svc/orphans.dawn",
        "if grace_s < q.expires {",
        "if grace_s < 0 {",
        "sweep-orphans refuses a grace period shorter than the upload credentials",
    ),
]

# Mutants only the white-box tests can see: the end-to-end run cannot make a key
# become registered between planning and applying. The scratch copy of the tree
# runs its own scripts/test_project.py; `red` is a substring of the failing test.
UNIT_MUTANTS = [
    (
        "sweep-deletes-a-key-registered-after-planning",
        "sweep",
        "core/src/svc/orphans.dawn",
        'scalar_int("select count(*) from files where key = ?", [PStr(key)])? > 0',
        'scalar_int("select count(*) from files where key = ?", [PStr(key)])? > 999',
        "a key registered between planning and applying is skipped",
    ),
    (
        "sweep-ledger-mode-deletes-registered-key",
        "sweep",
        "core/src/svc/orphans.dawn",
        "and not exists (select 1 from files f where f.key = p.key) order by p.key",
        "order by p.key",
        "ledger mode plans only old, signed and still unregistered keys",
    ),
]


def runner() -> list[str]:
    return shlex.split(os.environ.get("OPS_CLI_RUNNER", ""))


def build(scratch: pathlib.Path, jar: pathlib.Path) -> None:
    dawn = subprocess.check_output([ROOT / "scripts/fetch-dawn.sh"], text=True).strip()
    subprocess.run(
        [*runner(), dawn, "build", scratch / "app/jvm", "-o", jar],
        check=True,
        capture_output=True,
    )


def run_unit(scratch: pathlib.Path) -> tuple[int, str]:
    dawn = subprocess.check_output([ROOT / "scripts/fetch-dawn.sh"], text=True).strip()
    done = subprocess.run(
        [
            *runner(),
            sys.executable,
            scratch / "scripts/test_project.py",
            "--dawn",
            dawn,
        ],
        capture_output=True,
        text=True,
    )
    return done.returncode, done.stdout + done.stderr


def run_checks(jar: pathlib.Path, area: str) -> tuple[int, str]:
    done = subprocess.run(
        [sys.executable, HERE / "run.py", "--jar", jar, "--only", area],
        capture_output=True,
        text=True,
    )
    return done.returncode, done.stdout + done.stderr


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--jar", type=pathlib.Path, help="the clean jar (built if absent)"
    )
    parser.add_argument("--only", choices=("seed", "check", "sweep"))
    opts = parser.parse_args()
    bad = 0
    with tempfile.TemporaryDirectory(prefix="ops-cli-mutants-") as directory:
        work = pathlib.Path(directory)
        scratch = work / "backend-dawn"
        # The whole tree (4 MB): the unit-test mutants stage test/ and
        # scripts/test_project.py from their own copy, the others only build.
        shutil.copytree(
            BACKEND,
            scratch,
            ignore=shutil.ignore_patterns("lib", "*.jar", "target", "__pycache__"),
        )
        clean = opts.jar
        if clean is None:
            clean = work / "clean" / "backend-dawn.jar"
            build(scratch, clean)
        for area in ("seed", "check", "sweep"):
            if opts.only in (None, area) and any(m[1] == area for m in MUTANTS):
                rc, out = run_checks(clean, area)
                print(f"{'PASS' if rc == 0 else 'FAIL'}  clean tree is green ({area})")
                if rc != 0:
                    print(out)
                    bad += 1
        for unit, table in ((False, MUTANTS), (True, UNIT_MUTANTS)):
            for name, area, rel, anchor, replacement, red in table:
                if opts.only not in (None, area):
                    continue
                started = time.monotonic()
                path = scratch / rel
                original = path.read_text(encoding="utf-8")
                if original.count(anchor) != 1:
                    print(
                        f"FAIL  {name}: anchor found {original.count(anchor)} times in {rel}"
                    )
                    bad += 1
                    continue
                path.write_text(original.replace(anchor, replacement), encoding="utf-8")
                try:
                    if unit:
                        rc, out = run_unit(scratch)
                    else:
                        jar = work / name / "backend-dawn.jar"
                        build(scratch, jar)
                        rc, out = run_checks(jar, area)
                finally:
                    path.write_text(original, encoding="utf-8")
                caught = rc != 0 and any(
                    line.startswith(("FAIL", "error")) and red in line
                    for line in out.splitlines()
                )
                print(
                    f"{'PASS' if caught else 'FAIL'}  mutant {name} is caught"
                    f" ({time.monotonic() - started:.0f}s)"
                )
                if not caught:
                    print(out)
                    bad += 1
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
