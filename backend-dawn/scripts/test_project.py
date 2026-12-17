"""Assemble module-local white-box tests in a disposable project."""

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def combine(source: str, fragment: str) -> str:
    """Merge selective imports because Dawn permits each module path only once.

    Line counts are preserved on both halves (anything removed leaves a blank
    line, a merged multi-line import is padded back), so the source map in
    `stage_project` stays a plain offset.
    """
    pattern = r"(?m)^use ([a-z_][a-z0-9_/]*)\.\{([^}]+)\}"
    imports = {match[1]: match[2] for match in re.finditer(pattern, source)}

    def merge(match: re.Match[str]) -> str:
        nonlocal source
        module, names = match[1], match[2]
        if module not in imports:
            return match[0]
        old = imports[module]
        merged = ", ".join(
            dict.fromkeys(name.strip() for name in (old + ", " + names).split(","))
        )
        source = source.replace(
            f"use {module}.{{{old}}}",
            f"use {module}.{{{merged}}}" + "\n" * old.count("\n"),
        )
        imports[module] = merged
        return "\n" * match[0].count("\n")

    fragment = re.sub(pattern, merge, fragment)
    # Namespace imports may appear in both halves after a standard effect move.
    for line in source.splitlines():
        if re.fullmatch(r"use [a-z_][a-z0-9_/]*(?: as [a-z_][a-z0-9_]*)?", line):
            fragment = re.sub(r"(?m)^" + re.escape(line) + r"\n", "\n", fragment)
    return source + "\n" + fragment


def source_path(project: Path, legacy: str) -> Path:
    """Resolve existing mutation anchors by module across the two source roots."""
    app = project / legacy
    core = project / "core" / legacy
    if app.is_file():
        return app
    if core.is_file():
        return core
    raise FileNotFoundError(f"missing module: {legacy}")


class SourceMap:
    """Maps lines of the staged image back to the repository files they came from.

    Keys are paths relative to the image root (`src/svc/net.dawn`). Each file is a
    list of segments `(first, last, origin, origin_first)`: image lines
    first..last are lines origin_first.. of the repository file `origin`.
    """

    def __init__(self, backend: Path = BACKEND) -> None:
        self.backend = backend
        self.files: dict[str, list[tuple[int, int, Path, int]]] = {}

    def add(
        self, rel: str, first: int, last: int, origin: Path, origin_first: int
    ) -> None:
        if last >= first:
            self.files.setdefault(rel, []).append((first, last, origin, origin_first))

    def add_file(self, rel: str, origin: Path, shift: int = 0) -> None:
        """The image file is `origin` with `shift` lines prepended."""
        count = len(origin.read_text().splitlines())
        self.add(rel, 1 + shift, count + shift, origin, 1)

    def lookup(self, rel: str, line: int) -> tuple[Path, int] | None:
        for first, last, origin, origin_first in self.files.get(rel, ()):
            if first <= line <= last:
                return origin, origin_first + line - first
        return None

    def display(self, origin: Path) -> str:
        try:
            return str(origin.relative_to(self.backend.parent))
        except ValueError:
            return str(origin)


def stage_project(
    destination: Path, backend: Path = BACKEND, sourcemap: SourceMap | None = None
) -> None:
    sourcemap = sourcemap if sourcemap is not None else SourceMap(backend)
    destination.mkdir(parents=True, exist_ok=True)
    if any(destination.iterdir()):
        raise ValueError(f"test destination must be empty: {destination}")
    # The disposable JVM mirror reunites modules so core white-box tests can
    # import the adapter without introducing a production package cycle.
    shutil.copytree(backend / "app/jvm/src", destination / "src")
    shutil.copytree(backend / "core/src", destination / "src", dirs_exist_ok=True)
    # Core overlays app, so a module present in both comes from core. The
    # `use site_core/` rewrite below keeps every line in place.
    for root in (backend / "app/jvm/src", backend / "core/src"):
        for origin in root.rglob("*.dawn"):
            rel = "src/" + origin.relative_to(root).as_posix()
            sourcemap.files.pop(rel, None)
            sourcemap.add_file(rel, origin)
    manifest = (backend / "app/jvm/dawn.toml").read_text()
    manifest = manifest.replace('[deps]\nsite_core = "../../core"', "")
    (destination / "dawn.toml").write_text(manifest)
    shutil.copy2(backend / "app/jvm/dawn.lock", destination / "dawn.lock")
    for source in (destination / "src").rglob("*.dawn"):
        source.write_text(source.read_text().replace("use site_core/", "use "))
    scratch = destination / "fixture-state"
    scratch.mkdir()
    support = (backend / "test/support.dawn").read_text()
    support = (
        "const SCRATCH: String = "
        + json.dumps(str(scratch))
        + "\n"
        + "const PEER: String = "
        + json.dumps(str(backend / "scripts/test_peer.py"))
        + "\n"
        + "const PYTHON: String = "
        + json.dumps(sys.executable)
        + "\n"
        + support
    )
    (destination / "src/test_support.dawn").write_text(support)
    sourcemap.add_file("src/test_support.dawn", backend / "test/support.dawn", shift=3)
    shutil.copy2(
        backend / "test/representation_support.dawn",
        destination / "src/rep_support.dawn",
    )
    sourcemap.add_file(
        "src/rep_support.dawn", backend / "test/representation_support.dawn"
    )
    cache_cases = (backend / "test/sql/src/cache_scenarios.dawn").read_text()
    cache_cases = cache_cases.replace("use site_core/", "use ").replace(
        "use scenarios.{check}",
        'fn check(ok: Bool, name: String) -> Unit = if not ok { panic("assertion: ${name}") }',
    )
    (destination / "src/cache_scenarios.dawn").write_text(cache_cases)
    sourcemap.add_file(
        "src/cache_scenarios.dawn", backend / "test/sql/src/cache_scenarios.dawn"
    )
    shutil.copy2(
        backend / "test/sql/src/fake_clock.dawn", destination / "src/fake_clock.dawn"
    )
    sourcemap.add_file("src/fake_clock.dawn", backend / "test/sql/src/fake_clock.dawn")
    for kind in ("jvm", "core"):
        fragments = backend / "test" / kind
        for fragment in sorted(fragments.rglob("*.dawn")):
            rel = fragment.relative_to(fragments)
            source = destination / "src" / rel
            if not source.is_file():
                raise ValueError(f"test fragment has no production module: {fragment}")
            before = source.read_text()
            text = fragment.read_text()
            source.write_text(combine(before, text.replace("use site_core/", "use ")))
            # combine() yields before + "\n" + fragment, line for line.
            offset = (before + "\n").count("\n")
            sourcemap.add(
                f"src/{rel.as_posix()}",
                offset + 1,
                offset + len(text.splitlines()),
                fragment,
                1,
            )


_LOCATION = re.compile(
    r"(?P<dir>[^\s:()'\"]*?/)?(?P<rel>src/[\w/]+\.dawn):(?P<line>\d+)"
)
_GUTTER = re.compile(r"^(\s*)(\d+)( \|)")


class Remapper:
    """Rewrites image locations in compiler and test output to repository ones."""

    def __init__(self, sourcemap: SourceMap, image: Path) -> None:
        self.sourcemap = sourcemap
        self.image = str(image.resolve())
        self.current: str | None = None  # image file of the diagnostic in progress

    def _location(self, match: re.Match[str]) -> str:
        directory = match["dir"]
        if directory and not str(Path(directory).resolve()).startswith(self.image):
            return match[0]
        found = self.sourcemap.lookup(match["rel"], int(match["line"]))
        if found is None:
            return match[0]
        origin, line = found
        self.current = match["rel"]
        return f"{self.sourcemap.display(origin)}:{line}"

    def line(self, text: str) -> str:
        """Map one output line; the gutter of a quoted source line follows its header."""
        if _LOCATION.search(text):
            self.current = None
            return _LOCATION.sub(self._location, text)
        gutter = _GUTTER.match(text)
        if self.current is not None and gutter:
            found = self.sourcemap.lookup(self.current, int(gutter[2]))
            if found is not None:
                number = str(found[1]).rjust(len(gutter[2]))
                return text[: gutter.start(2)] + number + text[gutter.end(2) :]
        return text


def run_mapped(command: list, sourcemap: SourceMap, image: Path) -> int:
    """Run a command, rewriting image locations in both of its output streams."""
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
    )

    def pump(source, sink) -> None:
        remapper = Remapper(sourcemap, image)
        for text in source:
            sink.write(remapper.line(text))
            sink.flush()

    threads = [
        threading.Thread(target=pump, args=(process.stdout, sys.stdout)),
        threading.Thread(target=pump, args=(process.stderr, sys.stderr)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return process.wait()


def self_test() -> int:
    """Check the line map against the real image, and the rewriter on known text."""
    sourcemap = SourceMap()
    with tempfile.TemporaryDirectory(prefix="dawnop-tests-selftest-") as temporary:
        image = Path(temporary) / "backend-dawn"
        stage_project(image, sourcemap=sourcemap)
        checked = 0
        for rel, segments in sourcemap.files.items():
            staged = (image / rel).read_text().splitlines()
            for first, last, origin, origin_first in segments:
                original = origin.read_text().splitlines()
                for step in range(last - first + 1):
                    got = staged[first - 1 + step].replace("use site_core/", "use ")
                    want = original[origin_first - 1 + step].replace(
                        "use site_core/", "use "
                    )
                    # The image may only change imports (merged or dropped) and
                    # the one check() stand-in; every other line must match.
                    changed = want.startswith("use ") or "fn check(" in got
                    if got != want and not changed and got.strip() != "":
                        raise AssertionError(
                            f"{rel}:{first + step} is not {origin}:{origin_first + step}\n"
                            f"  image:  {got}\n  origin: {want}"
                        )
                    checked += 1
        assert checked > 1000, checked

        # A known error in the appended test region of a real module.
        tests = BACKEND / "test/jvm/svc/net.dawn"
        production = BACKEND / "core/src/svc/net.dawn"
        rows = tests.read_text().splitlines()
        wanted = next(i for i, text in enumerate(rows, 1) if text.startswith("test "))
        shown = next(
            n
            for n in range(1, 200000)
            if sourcemap.lookup("src/svc/net.dawn", n) == (tests, wanted)
        )
        assert shown > wanted, (shown, wanted)
        report = (
            "error: mismatched types\n"
            f"  --> {image}/src/svc/net.dawn:{shown}:5\n"
            "   |\n"
            f"{shown} | {rows[wanted - 1]}\n"
            "   |     ^^^^\n"
        )
        remapper = Remapper(sourcemap, image)
        mapped = "".join(remapper.line(row + "\n") for row in report.splitlines())
        assert f"--> backend-dawn/test/jvm/svc/net.dawn:{wanted}:5" in mapped, mapped
        assert mapped.splitlines()[3].lstrip().startswith(f"{wanted} | test "), mapped
        assert str(image) not in mapped, mapped
        # A production line maps to the production file; foreign paths stay.
        assert sourcemap.lookup("src/svc/net.dawn", 380) == (production, 380)
        foreign = "  --> /elsewhere/src/svc/net.dawn:380:1\n"
        assert Remapper(sourcemap, image).line(foreign) == foreign
        bare = Remapper(sourcemap, image).line("src/svc/net.dawn:380:9 boom\n")
        assert bare == "backend-dawn/core/src/svc/net.dawn:380:9 boom\n", bare
    print(f"test_project self-test ok ({checked} image lines mapped)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path)
    parser.add_argument("--dawn", type=Path)
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="type-check the white-box image (unused imports included) and stop",
    )
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    if args.stage is not None:
        stage_project(args.stage)
        return 0
    dawn = args.dawn
    if dawn is None:
        dawn = Path(
            subprocess.check_output(
                [BACKEND.parent / "scripts/fetch-dawn.sh"], text=True
            ).strip()
        )
    sourcemap = SourceMap()
    with tempfile.TemporaryDirectory(prefix="dawnop-tests-") as temporary:
        project = Path(temporary) / "backend-dawn"
        stage_project(project, sourcemap=sourcemap)
        # `check` sees test blocks and merged imports, so it reports in seconds
        # what `test` would report after its full compile.
        status = run_mapped([dawn, "check", project], sourcemap, project)
        if status != 0 or args.check_only:
            return status
        return run_mapped([dawn, "test", project], sourcemap, project)


if __name__ == "__main__":
    raise SystemExit(main())
