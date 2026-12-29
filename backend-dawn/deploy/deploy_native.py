"""Install or roll back the standalone native Dawn release."""

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

APP = Path("/opt/dawnop-dawn/native")
SYSTEMD_DIR = Path("/etc/systemd/system")
REPO = "dawnop/dawnop-site"
PROXY_KEYS = "http_proxy https_proxy all_proxy HTTP_PROXY HTTPS_PROXY ALL_PROXY".split()
LEGACY_FILES = (
    Path("/etc/systemd/system/dawnop-native.socket"),
    Path("/etc/systemd/system/dawnop-native@.service"),
    Path("/etc/tmpfiles.d/dawnop-native.conf"),
)


def download_proxy():
    # Match deploy.sh without publishing the host's private endpoint.
    proxy_file = APP.parent / ".deploy-proxy"
    proxy = os.environ.get("DEPLOY_PROXY")
    if proxy is None:
        proxy = proxy_file.read_text() if proxy_file.exists() else ""
    proxy = re.sub(r"[ \t\n\r]", "", proxy)
    if not proxy:
        print(
            "no proxy configured; direct GitHub downloads may be slow", file=sys.stderr
        )
        return ""
    try:
        host, port = proxy.rsplit(":", 1)
        with socket.create_connection((host, int(port)), timeout=2):
            return proxy
    except (OSError, ValueError):
        print("proxy unreachable; direct GitHub downloads may be slow", file=sys.stderr)
        return ""


def download(url, destination, token, proxy, *, max_time=60):
    # curl's own deadline covers each transfer, including redirects and body reads.
    # The subprocess deadline is a backstop, not the old 120s artifact truncation.
    argv = [
        "curl",
        "-qfsSL",
        "--proxy",
        proxy,
        "--noproxy",
        "",
        "--connect-timeout",
        "10",
        "--max-time",
        str(max_time),
        "-H",
        f"Authorization: Bearer {token}",
        "-H",
        "Accept: application/vnd.github+json",
    ]
    if max_time == 600:
        argv += ["--speed-limit", "1024", "--speed-time", "60"]
    for attempt in range(1, 4):
        try:
            result = subprocess.run(
                [*argv, url, "-o", str(destination)],
                timeout=max_time + 10,
            )
        except subprocess.TimeoutExpired:
            destination.unlink(missing_ok=True)
            print("GitHub download subprocess deadline exceeded", file=sys.stderr)
            raise SystemExit(124) from None
        if result.returncode == 0:
            return
        print(
            f"GitHub download attempt {attempt}/3: curl exit {result.returncode}",
            file=sys.stderr,
        )
        if attempt < 3:
            time.sleep(attempt)
    destination.unlink(missing_ok=True)
    # Do not include authenticated argv in an exception or traceback.
    raise SystemExit(result.returncode)


def command(argv):
    result = subprocess.run(
        list(map(str, argv)), check=True, capture_output=True, text=True, timeout=120
    )
    if argv[0] == "systemd-analyze":
        requested = {Path(p).name for p in argv[2:]}
        for line in result.stderr.splitlines():
            if any(name in line for name in requested) and re.search(
                r"Unknown (key|lvalue)|not executable|Invalid", line
            ):
                raise ValueError("invalid unit settings: " + line)
        return (result.stdout + result.stderr).strip()
    return result.stdout.strip()


def successful_run(run, sha):
    if (
        run.get("head_sha") != sha
        or run.get("head_branch") != "main"
        or run.get("event") != "push"
        or run.get("path") != ".github/workflows/ci.yml"
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
    ):
        raise ValueError("entire main CI has not succeeded for the exact SHA")


def successful_jobs(jobs):
    required = {
        "changes",
        "backend",
        "download-metadata",
        "native-entry",
        "download-transport (stock)",
        "download-transport (pinned)",
        "native-acceptance (sqlite-ttl)",
        "native-acceptance (auth-clock)",
        "native-acceptance (curl-monitor)",
        "native-package",
        "mutants-complete",
        "secrets",
        "frontend",
        "python",
        "backup-mutants",
        "client",
        "remote-e2e",
    }
    names = {job["name"] for job in jobs}
    if (
        not required <= names
        or len(jobs) < 35
        or any(j["status"] != "completed" or j["conclusion"] != "success" for j in jobs)
    ):
        raise ValueError("full CI jobs are incomplete or unsuccessful")


def check_zip(archive, expected):
    actual = "sha256:" + hashlib.sha256(archive.read_bytes()).hexdigest()
    if not expected or actual != expected:
        raise ValueError("GitHub artifact ZIP digest mismatch")


def extract(archive, directory):
    with zipfile.ZipFile(archive) as z:
        for member in z.infolist():
            path = Path(member.filename)
            if (
                path.is_absolute()
                or ".." in path.parts
                or stat.S_ISLNK(member.external_attr >> 16)
            ):
                raise ValueError("unsafe artifact member")
        z.extractall(directory)


def verifier(release, sha):
    spec = importlib.util.spec_from_file_location(
        "native_package", release / "tools/package.py"
    )
    module = importlib.util.module_from_spec(spec)
    # Importing a verifier must not add an unmanifested __pycache__ to its input.
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
        return module.verify(release, sha)
    finally:
        sys.dont_write_bytecode = previous


def atomic_link(target, destination):
    pending = destination.with_name(destination.name + ".new")
    pending.unlink(missing_ok=True)
    pending.symlink_to(target)
    pending.replace(destination)


def service_port(unit_path):
    text = unit_path.read_text()
    match = re.search(r"(?m)^Environment=DAWN_PORT=(\d+)\s*$", text)
    return int(match.group(1)) if match else 8001


def unit_is_active(unit):
    return (
        subprocess.run(
            ["systemctl", "is-active", "--quiet", unit],
            capture_output=True,
            timeout=30,
        ).returncode
        == 0
    )


def unit_is_enabled(unit):
    return (
        subprocess.run(
            ["systemctl", "is-enabled", "--quiet", unit],
            capture_output=True,
            timeout=30,
        ).returncode
        == 0
    )


def service_main_pid(unit="dawnop-native.service"):
    raw = command(["systemctl", "show", "-p", "MainPID", "--value", unit])
    try:
        return int(raw)
    except ValueError:
        return 0


def restore_timer_state(unit, was_enabled, was_active):
    if was_enabled and was_active:
        subprocess.run(
            ["systemctl", "enable", "--now", unit],
            capture_output=True,
            timeout=30,
        )
    elif was_enabled:
        subprocess.run(
            ["systemctl", "enable", unit],
            capture_output=True,
            timeout=30,
        )
        subprocess.run(
            ["systemctl", "stop", unit],
            capture_output=True,
            timeout=30,
        )
    elif was_active:
        subprocess.run(
            ["systemctl", "disable", unit],
            capture_output=True,
            timeout=30,
        )
        subprocess.run(
            ["systemctl", "start", unit],
            capture_output=True,
            timeout=30,
        )
    else:
        subprocess.run(
            ["systemctl", "disable", "--now", unit],
            capture_output=True,
            timeout=30,
        )


def wait_local_health(port, timeout_s=15.0):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    url = f"http://127.0.0.1:{port}/api/health"
    deadline = time.monotonic() + timeout_s
    last_error = "no response"
    while time.monotonic() < deadline:
        try:
            with opener.open(url, timeout=2) as response:
                if response.status == 200:
                    return
                last_error = f"HTTP {response.status}"
        except OSError as error:
            last_error = str(error)
        time.sleep(0.25)
    raise ValueError(
        f"native daemon failed loopback health check on :{port}: {last_error}"
    )


def install(release, sha):
    verifier(release, sha)
    if not command(["systemctl", "--version"]).startswith("systemd "):
        raise ValueError("missing platform dependencies")
    version = int(command(["systemctl", "--version"]).split()[1])
    if version < 249:
        raise ValueError("systemd 249 or newer required")
    if shutil.disk_usage("/tmp").free < 8 * 1024**3:
        raise ValueError("at least 8 GiB staging space required")
    APP.mkdir(parents=True, exist_ok=True)
    dest = APP / "releases" / sha
    dest.parent.mkdir(exist_ok=True)
    if not dest.exists():
        pending = dest.with_name(sha + ".new")
        if pending.exists():
            shutil.rmtree(pending)
        shutil.copytree(release, pending)
        for path in pending.rglob("*"):
            os.chown(path, 0, 0)
            path.chmod(
                0o755
                if path.is_dir()
                or path.name.endswith(".sh")
                or path.name == "dawnop-native"
                else 0o644
            )
        os.chown(pending, 0, 0)
        pending.chmod(0o755)
        pending.replace(dest)
    verifier(dest, sha)
    command([dest / "dawnop-native", "--engine-info"])
    current = APP / "current"
    old = current.resolve() if current.exists() else None
    was_active = unit_is_active("dawnop-native.service")
    was_enabled = unit_is_enabled("dawnop-native.service")
    native_timer_was_active = unit_is_active("dawnop-native-cleanup.timer")
    native_timer_was_enabled = unit_is_enabled("dawnop-native-cleanup.timer")
    jvm_timer_was_active = unit_is_active("dawnop-paste-cleanup.timer")
    jvm_timer_was_enabled = unit_is_enabled("dawnop-paste-cleanup.timer")
    jvm_service_was_active = unit_is_active("dawnop-dawn.service")
    units = [
        p
        for p in (dest / "deploy").iterdir()
        if p.suffix in {".service", ".timer", ".slice"}
    ]
    system_files = [SYSTEMD_DIR / p.name for p in units]
    saved = {
        p: p.read_bytes() if p.exists() else None
        for p in (*system_files, *LEGACY_FILES)
    }
    port = service_port(dest / "deploy/dawnop-native.service")
    try:
        # Stop any legacy socket activation unit left from earlier candidates.
        subprocess.run(
            ["systemctl", "disable", "--now", "dawnop-native.socket"],
            capture_output=True,
            timeout=30,
        )
        for legacy in LEGACY_FILES:
            legacy.unlink(missing_ok=True)
        atomic_link(dest, current)
        command(["systemd-analyze", "verify", *units])
        for unit in units:
            shutil.copy2(unit, SYSTEMD_DIR / unit.name)
        command(["systemctl", "daemon-reload"])
        # Production native mode owns hourly cleanup. Disable the legacy JVM
        # cleanup timer only when present/active so native-only hosts succeed.
        if jvm_timer_was_active or jvm_timer_was_enabled:
            command(["systemctl", "disable", "--now", "dawnop-paste-cleanup.timer"])
        command(["systemctl", "enable", "--now", "dawnop-native-cleanup.timer"])
        # Stop the mutually exclusive JVM daemon before binding :8001.
        if jvm_service_was_active:
            command(["systemctl", "stop", "dawnop-dawn.service"])
        command(["systemctl", "enable", "dawnop-native.service"])
        command(["systemctl", "restart", "dawnop-native.service"])
        pid_before = service_main_pid("dawnop-native.service")
        wait_local_health(port)
        if not unit_is_active("dawnop-native.service"):
            raise ValueError("dawnop-native.service is not active after health check")
        pid_after = service_main_pid("dawnop-native.service")
        if pid_after <= 0 or (pid_before > 0 and pid_after != pid_before):
            raise ValueError(
                "dawnop-native.service MainPID unstable across health check "
                f"({pid_before} -> {pid_after})"
            )
    except BaseException:
        subprocess.run(
            ["systemctl", "stop", "dawnop-native.service"],
            capture_output=True,
            timeout=30,
        )
        if not was_enabled:
            subprocess.run(
                ["systemctl", "disable", "dawnop-native.service"],
                capture_output=True,
                timeout=30,
            )
        if old:
            atomic_link(old, current)
        else:
            current.unlink(missing_ok=True)
        for path, content in saved.items():
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(content)
        command(["systemctl", "daemon-reload"])
        restore_timer_state(
            "dawnop-native-cleanup.timer",
            native_timer_was_enabled,
            native_timer_was_active,
        )
        if jvm_timer_was_enabled or jvm_timer_was_active:
            restore_timer_state(
                "dawnop-paste-cleanup.timer",
                jvm_timer_was_enabled,
                jvm_timer_was_active,
            )
        if was_active:
            command(["systemctl", "restart", "dawnop-native.service"])
        elif jvm_service_was_active:
            command(["systemctl", "start", "dawnop-dawn.service"])
        raise
    if old and old != dest:
        atomic_link(old, APP / ".prev")
    print(f"Installed standalone native release {sha}; loopback :{port}/api/health OK")
    print(f"Undo: python3 {dest}/deploy/deploy_native.py --sha {sha} --undo")


def main():
    for key in PROXY_KEYS:
        os.environ.pop(key, None)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--undo", action="store_true")
    args = parser.parse_args()
    if os.geteuid() or not re.fullmatch(r"[0-9a-f]{40}", args.sha):
        raise ValueError("root and an explicit complete SHA required")
    if args.undo:
        previous = APP / ".prev"
        if not previous.exists():
            command(
                [
                    "systemctl",
                    "disable",
                    "--now",
                    "dawnop-native.service",
                    "dawnop-native-cleanup.timer",
                ]
            )
            print("Native release disabled; previous traffic owner unchanged")
            return
        release = previous.resolve()
        sha = json.loads((release / "manifest.json").read_text())["commit"]
        install(release, sha)
        return
    token = (APP.parent / ".github-token").read_text().strip()
    proxy = download_proxy()

    def api(path):
        with tempfile.TemporaryDirectory(prefix="native-api-") as temp:
            response = Path(temp) / "response.json"
            download(
                f"https://api.github.com/repos/{REPO}/{path}", response, token, proxy
            )
            return json.loads(response.read_text())

    runs = api(
        f"actions/workflows/ci.yml/runs?head_sha={args.sha}&event=push&per_page=100"
    )["workflow_runs"]
    candidates = [
        r for r in runs if r["head_sha"] == args.sha and r["head_branch"] == "main"
    ]
    if not candidates:
        raise ValueError("no main CI run for SHA")
    run = candidates[0]
    successful_run(run, args.sha)
    jobs = api(f"actions/runs/{run['id']}/jobs?per_page=100")["jobs"]
    successful_jobs(jobs)
    artifacts = api(f"actions/runs/{run['id']}/artifacts?per_page=100")["artifacts"]
    artifact = next(
        a
        for a in artifacts
        if a["name"] == "backend-native-" + args.sha and not a["expired"]
    )
    with tempfile.TemporaryDirectory(prefix="native-deploy-") as temp:
        archive = Path(temp) / "artifact.zip"
        download(artifact["archive_download_url"], archive, token, proxy, max_time=600)
        check_zip(archive, artifact.get("digest"))
        release = Path(temp) / "release"
        extract(archive, release)
        install(release, args.sha)


if __name__ == "__main__":
    main()
