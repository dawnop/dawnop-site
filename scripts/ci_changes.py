#!/usr/bin/env python3
"""Decide which CI job families a pull request has to run.

Every job in ci.yml used to run on every push: a one-line frontend change
burned the same 148 minutes of runner time as a compiler bump. This maps the
changed paths of a pull request to four booleans that the workflow reads:

    dawn    backend-dawn and everything its jobs build or compare against
    py      python, backup-mutants (ruff over every .py, tooling tests)
    fe      frontend
    client  dawnnet (Go)

Rules are conservative on purpose. A path that no rule names is "unknown" and
turns everything on; so does any change under .github/ or to this file. Pushes
to main and manual runs always run everything: the deploy artifact and the
mutation matrix are only trusted when the whole workflow ran.

Usage:
    ci_changes.py --event EVENT [--base REF]   # prints name=true|false lines
    ci_changes.py --self-test                  # cases + in-memory mutants
"""

import argparse
import re
import subprocess
import sys

FLAGS = ("dawn", "py", "fe", "client")
ALL = frozenset(FLAGS)
NONE = frozenset()

# (regex, flags). A path takes the union of every rule that matches it. NONE
# marks a path as known to need none of the families (docs, hooks).
RULES = [
    # The workflow and this selector decide what runs: re-prove everything.
    (r"^\.github/", ALL),
    (r"^scripts/ci_changes\.py$", ALL),
    # Dawn backend. Its jobs also read docs/dual-arm-*.json.
    (r"^backend-dawn/", {"dawn"}),
    (r"^docs/dual-arm-[^/]*\.json$", {"dawn"}),
    (r"^\.dawn-version", {"dawn", "py"}),
    (r"^scripts/fetch-dawn(-native)?\.sh$", {"dawn", "py"}),
    # python: ruff over every .py in the repo, the
    # config-defaults check that parses the Dawn sources, and the backup tests
    # that build and run real Dawn code and read the deploy scripts.
    (r"^requirements-dev\.txt$", {"py"}),
    (r"^deploy/", {"py"}),
    (r"^config/", {"py"}),
    (r"^pyproject\.toml$", {"py"}),
    (r"\.py$", {"py"}),
    (r"^backend-dawn/(core|app|deploy)/", {"py"}),
    (r"^backend-dawn/test/core/backup\.dawn$", {"py"}),
    (r"^backend-dawn/scripts/backup-engine/", {"py"}),
    # Frontend. dawnnet.js is also the page half of the client version check.
    (r"^frontend/", {"fe"}),
    (r"^scripts/check-fm-path\.mjs$", {"fe"}),
    (r"^frontend/src/utils/dawnnet\.js$", {"client"}),
    (r"^client/", {"client"}),
    (r"^scripts/check-client-version\.sh$", {"client"}),
    # Looked at by no job family (the always-on `secrets` job still runs).
    (r"^docs/", NONE),
    (r"^[^/]+\.md$", NONE),
    (r"^(\.gitignore|\.gitleaks\.toml|LICENSE)$", NONE),
    (r"^\.githooks/", NONE),
]


def classify(paths, rules=RULES, unknown_is_all=True):
    """Return the set of families that must run for these changed paths."""
    if not paths:
        return set(ALL)
    flags = set()
    for path in paths:
        hit = False
        for pattern, rule_flags in rules:
            if re.search(pattern, path):
                hit = True
                flags |= set(rule_flags)
        if not hit and unknown_is_all:
            flags |= ALL
    return flags


# path -> exact expected families. Every rule must be needed by some case.
CASES = [
    (".github/workflows/ci.yml", ALL),
    ("scripts/ci_changes.py", ALL),
    ("frontend/src/App.vue", {"fe"}),
    ("scripts/check-fm-path.mjs", {"fe"}),
    ("frontend/src/utils/dawnnet.js", {"fe", "client"}),
    ("client/main.go", {"client"}),
    ("scripts/check-client-version.sh", {"client"}),
    ("backend-dawn/core/src/svc/paste.dawn", {"dawn", "py"}),
    ("backend-dawn/scripts/native-entry/run.sh", {"dawn"}),
    ("backend-dawn/scripts/contract_fixture.py", {"dawn", "py"}),
    ("backend-dawn/test/core/backup.dawn", {"dawn", "py"}),
    ("backend-dawn/test/core/paste.dawn", {"dawn"}),
    ("backend-dawn/scripts/backup-engine/fixtures.lock.json", {"dawn", "py"}),
    ("backend-dawn/deploy/deploy.sh", {"dawn", "py"}),
    ("docs/dual-arm-diagnostics.json", {"dawn"}),
    (".dawn-version", {"dawn", "py"}),
    ("scripts/fetch-dawn.sh", {"dawn", "py"}),
    ("tests/test_server_drift.py", {"py"}),
    ("requirements-dev.txt", {"py"}),
    ("deploy/README.md", {"py"}),
    ("config/.env.example", {"py"}),
    ("pyproject.toml", {"py"}),
    ("scripts/check_config_defaults.py", {"py"}),
    ("client/scripts/third_party.py", {"client", "py"}),
    ("docs/search.md", NONE),
    ("README.md", NONE),
    (".gitignore", NONE),
    (".githooks/pre-push", NONE),
    # unknown paths run everything rather than nothing
    ("something/new/thing.txt", ALL),
    ("package.json", ALL),
]


def self_test():
    failures = 0
    for path, want in CASES:
        got = classify([path])
        if got != set(want):
            failures += 1
            print(f"FAIL {path}: got {sorted(got)} want {sorted(want)}")
    # Several paths: union, and one unknown path poisons the lot.
    if classify(["frontend/a.js", "client/b.go"]) != {"fe", "client"}:
        failures += 1
        print("FAIL union of two families")
    if classify(["frontend/a.js", "mystery"]) != set(ALL):
        failures += 1
        print("FAIL unknown path next to a known one")
    if classify([]) != set(ALL):
        failures += 1
        print("FAIL empty diff must run everything")
    if failures:
        raise SystemExit(f"{failures} self-test failure(s)")
    print(f"ok: {len(CASES)} cases")

    # Negative controls: break the table in memory and require a case to go
    # red. A selector whose cases all pass for any table proves nothing.
    def red(rules, unknown_is_all=True):
        return any(classify([p], rules, unknown_is_all) != set(w) for p, w in CASES)

    controls = 0
    for i, (pattern, _) in enumerate(RULES):
        if not red(RULES[:i] + RULES[i + 1 :], unknown_is_all=False):
            raise SystemExit(f"control: dropping rule {pattern!r} stayed green")
        controls += 1
    if not red(RULES, unknown_is_all=False):
        raise SystemExit("control: unknown paths no longer run everything")
    controls += 1
    print(f"ok: {controls} negative controls went red")


def changed_paths(base):
    out = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", f"origin/{base}...HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [line for line in out.splitlines() if line]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--event")
    ap.add_argument("--base")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        self_test()
        return
    if args.event != "pull_request":
        flags = set(ALL)
        print("event is not pull_request: everything runs", file=sys.stderr)
    else:
        paths = changed_paths(args.base)
        flags = classify(paths)
        print(f"{len(paths)} changed path(s) -> {sorted(flags)}", file=sys.stderr)
    for name in FLAGS:
        print(f"{name}={'true' if name in flags else 'false'}")


if __name__ == "__main__":
    main()
