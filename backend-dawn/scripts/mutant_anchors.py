#!/usr/bin/env python3
"""Anchor files of the mutation harnesses, so a PR can run only the harnesses it touches.

Each scripts/<harness>/anchors.txt declares, next to matrix.txt:

    shards=N              how many CI shards the harness is split into
    <repo-relative path>  one file whose change can change the harness's verdict

`--check` re-derives the file list from the harness itself and requires the
declaration to match exactly, so neither a stale entry nor a missing one
survives. Derived from:

  * the source modules mutate.py rewrites (every "src/....dawn" literal),
  * the test files holding the assertions its matrix.txt expects to go red
    (matched by `test "<title>"`),
  * the helper scripts its run.sh calls (e.g. check-ffi-boundaries.py).

The harness's own directory and the shared infrastructure (GLOBAL) are implicit.
`select()` is what ci_changes.py asks: a changed path selects a harness when it
is an anchor, lies in the harness directory, is global, or is a source module
anywhere in the `use` closure of the anchors (a change to something an anchor
imports can change what a mutant does). A source file that no longer exists
selects everything, since its old importers cannot be recovered.

    mutant_anchors.py [--check] | --write | --self-test
"""

import argparse
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = "backend-dawn"
SCRIPTS = f"{BACKEND}/scripts"
SRC_ROOTS = (f"{BACKEND}/app/jvm/src", f"{BACKEND}/core/src")

# Anything here can change every harness: the toolchain, the staged test image,
# the shared runners. Prefixes end in "/".
GLOBAL = (
    ".dawn-version",
    ".dawn-version.sha256",
    "scripts/fetch-dawn.sh",
    "scripts/fetch-dawn-native.sh",
    "scripts/ci-prefetch-java-deps.sh",
    f"{SCRIPTS}/test_project.py",
    f"{SCRIPTS}/mutant_workdir.py",
    f"{SCRIPTS}/mutant-shard.sh",
    f"{SCRIPTS}/mutant_anchors.py",
    f"{SCRIPTS}/mutants_coverage.py",
    f"{BACKEND}/test/support.dawn",
    f"{BACKEND}/test/representation_support.dawn",
    f"{BACKEND}/test/sql/src/",
    f"{BACKEND}/core/dawn.toml",
    f"{BACKEND}/app/jvm/dawn.toml",
    f"{BACKEND}/app/jvm/dawn.lock",
)
# The helpers a run.sh may call without owning them.
SHARED_SCRIPTS = {Path(p).name for p in GLOBAL}

CONTRACT_RUN = f"{SCRIPTS}/contract_run.py"
USE = re.compile(r"^\s*use\s+([A-Za-z0-9_/]+)", re.M)
TITLE = re.compile(r'^\s*test\s+"((?:[^"\\]|\\.)*)"', re.M)
PY_IMPORT = re.compile(r"^\s*(?:import|from)\s+([A-Za-z_][A-Za-z0-9_]*)", re.M)
SRC_LITERAL = re.compile(r'"(src/[A-Za-z0-9_/]+\.dawn)"')


def harnesses(root=ROOT):
    return sorted(p.parent.name for p in (root / SCRIPTS).glob("*/matrix.txt"))


def module_file(mod, root=ROOT):
    mod = mod.removeprefix("site_core/")
    for base in SRC_ROOTS:
        if (root / base / f"{mod}.dawn").is_file():
            return f"{base}/{mod}.dawn"
    return None


def resolve_src(literal, root=ROOT):
    """mutate.py names modules the way test_project.source_path does."""
    hit = module_file(literal.removeprefix("src/").removesuffix(".dawn"), root)
    if hit is None:
        raise SystemExit(f"mutate.py names {literal}, which resolves to no module")
    return hit


def py_closure(seeds, root=ROOT):
    """Python files reachable from `seeds` through imports of sibling modules.

    A sibling is a module found next to the importing file or in
    backend-dawn/scripts. When contract_run.py is reached, the whole contract
    suite is too: it launches the contract_*.py scripts by name and compares
    against golden/*.json, neither of which is an import.
    """
    seen, todo = set(), list(seeds)
    while todo:
        f = todo.pop()
        if f in seen or not (root / f).is_file():
            continue
        seen.add(f)
        text = (root / f).read_text()
        for mod in PY_IMPORT.findall(text):
            for base in (str(Path(f).parent), SCRIPTS):
                cand = f"{base}/{mod}.py"
                if (root / cand).is_file():
                    todo.append(cand)
                    break
        if f == CONTRACT_RUN:
            todo += [
                p.relative_to(root).as_posix()
                for p in (root / SCRIPTS).glob("contract_*.py")
            ]
    out = {f for f in seen if Path(f).name not in SHARED_SCRIPTS}
    if CONTRACT_RUN in seen:
        out |= {
            p.relative_to(root).as_posix()
            for p in (root / SCRIPTS / "golden").glob("*.json")
        }
    return out


def derive(h, root=ROOT):
    d = root / SCRIPTS / h
    found = {
        resolve_src(m, root) for m in SRC_LITERAL.findall((d / "mutate.py").read_text())
    }
    matrix = (d / "matrix.txt").read_text()
    for path in sorted((root / BACKEND / "test").rglob("*.dawn")):
        titles = TITLE.findall(path.read_text())
        if any(t and t in matrix for t in titles):
            found.add(path.relative_to(root).as_posix())
    run = (d / "run.sh").read_text() if (d / "run.sh").is_file() else ""
    for rel in re.findall(r"\$BACKEND/(scripts/[A-Za-z0-9_./-]+)", run):
        p = f"{BACKEND}/{rel}"
        if (root / p).is_file() and Path(p).name not in SHARED_SCRIPTS:
            if not p.startswith(f"{SCRIPTS}/{h}/"):
                found.add(p)
    own = f"{SCRIPTS}/{h}/"
    seeds = {f for f in found if f.endswith(".py")}
    seeds |= {p.relative_to(root).as_posix() for p in (root / SCRIPTS / h).glob("*.py")}
    found |= {f for f in py_closure(seeds, root) if not f.startswith(own)}
    return sorted(found)


def declared(h, root=ROOT):
    shards, paths = None, []
    for raw in (root / SCRIPTS / h / "anchors.txt").read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("shards="):
            shards = int(line.partition("=")[2])
        else:
            paths.append(line)
    if shards is None or shards < 1:
        raise SystemExit(f"{h}/anchors.txt: missing shards=N")
    return shards, paths


def render(h, root=ROOT):
    f = root / SCRIPTS / h / "anchors.txt"
    shards = declared(h, root)[0] if f.is_file() else 1
    lines = [
        "# Files whose change can change this harness's verdict. Derived, then",
        "# checked by `mutant_anchors.py --check`; regenerate with `--write`.",
        f"shards={shards}",
    ]
    return "\n".join(lines + derive(h, root)) + "\n"


def check(root=ROOT):
    problems = []
    for h in harnesses(root):
        f = root / SCRIPTS / h / "anchors.txt"
        if not f.is_file():
            problems.append(f"{h}: no anchors.txt")
            continue
        _shards, paths = declared(h, root)
        want = derive(h, root)
        for p in sorted(set(want) - set(paths)):
            problems.append(f"{h}: anchors.txt lacks {p}")
        for p in sorted(set(paths) - set(want)):
            problems.append(
                f"{h}: anchors.txt lists {p}, which the harness does not use"
            )
        if len(paths) != len(set(paths)):
            problems.append(f"{h}: anchors.txt has a duplicate entry")
    return problems


def closure(files, root=ROOT):
    """Source files reachable from `files` through `use`, the files included."""
    seen, todo = set(), list(files)
    while todo:
        f = todo.pop()
        if f in seen or not (root / f).is_file():
            continue
        seen.add(f)
        for mod in USE.findall((root / f).read_text()):
            if not mod.startswith("std/"):
                nxt = module_file(mod, root)
                if nxt:
                    todo.append(nxt)
    return seen


def is_global(path):
    return any(path == g or (g.endswith("/") and path.startswith(g)) for g in GLOBAL)


def select(paths, root=ROOT):
    """Harnesses a set of changed paths must re-run."""
    names = harnesses(root)
    chosen = set()
    reach = {}
    for path in paths:
        if is_global(path):
            return set(names)
        if path.startswith(tuple(f"{b}/" for b in SRC_ROOTS)):
            if path.endswith(".dawn") and not (root / path).is_file():
                return set(names)
        for h in names:
            if path.startswith(f"{SCRIPTS}/{h}/"):
                chosen.add(h)
                continue
            if h not in reach:
                reach[h] = closure(declared(h, root)[1], root)
            if path in reach[h]:
                chosen.add(h)
    return chosen


def self_test():
    problems = check()
    if problems:
        raise SystemExit("\n".join(problems))
    names = harnesses()
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        for h in names:
            shutil.copytree(ROOT / SCRIPTS / h, t / SCRIPTS / h)
        shutil.copytree(ROOT / BACKEND / "core/src", t / BACKEND / "core/src")
        shutil.copytree(ROOT / BACKEND / "app/jvm/src", t / BACKEND / "app/jvm/src")
        shutil.copytree(ROOT / BACKEND / "test", t / BACKEND / "test")
        shutil.copytree(ROOT / SCRIPTS / "golden", t / SCRIPTS / "golden")
        for p in (ROOT / SCRIPTS).glob("*.*"):
            shutil.copy(p, t / SCRIPTS / p.name)
        if check(t):
            raise SystemExit("copied tree should check clean")
        victim = t / SCRIPTS / "chat-boundary-mutants/anchors.txt"
        original = victim.read_text()
        victim.write_text("\n".join(original.splitlines()[:-1]) + "\n")
        if not check(t):
            raise SystemExit("control: a missing anchor went unnoticed")
        victim.write_text(original + f"{BACKEND}/core/src/svc/paste.dawn\n")
        if not check(t):
            raise SystemExit("control: a stale anchor went unnoticed")
        victim.write_text(original)
        mutate = t / SCRIPTS / "chat-boundary-mutants/mutate.py"
        mutate.write_text(mutate.read_text() + '\n_X = "src/svc/paste.dawn"\n')
        if not check(t):
            raise SystemExit("control: a new mutated file went unnoticed")
    for changed in (
        f"{SCRIPTS}/contract_qiniu_fake.py",
        f"{SCRIPTS}/golden/qiniu.json",
    ):
        got = select([changed])
        if not {"fm-ancestor-contract", "webdav-destination-mutants"} <= got:
            raise SystemExit(f"{changed} must select both contract harnesses: {got}")
    print(
        f"ok: anchors match mutate.py/matrix.txt/run.sh for {len(names)} harnesses; "
        "3 controls red"
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        self_test()
    elif args.write:
        for h in harnesses():
            (ROOT / SCRIPTS / h / "anchors.txt").write_text(render(h))
    else:
        problems = check()
        for p in problems:
            print(f"FAIL  {p}")
        if problems:
            sys.exit(1)
        print(f"ok: anchors.txt matches the harnesses ({len(harnesses())})")


if __name__ == "__main__":
    main()
