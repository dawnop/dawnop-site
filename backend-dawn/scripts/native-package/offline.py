"""Exercise real local standalone systemd units against disposable fixtures."""

import argparse
import concurrent.futures
import hashlib
import importlib.util
import json
import os
import pwd
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
import contract_download  # noqa: E402
import contract_fixture  # noqa: E402
import contract_qiniu_fake  # noqa: E402
import contract_run  # noqa: E402


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


sys.path.insert(0, str(HERE.parent / "native-entry"))
entry = module("entry", HERE.parent / "native-entry/run.py")
package = module("native_package", HERE / "package.py")
deploy = module("native_install", ROOT / "backend-dawn/deploy/deploy_native.py")
Progress = module("unit_progress", HERE / "progress.py").Progress


def command(argv, *, good=True):
    result = subprocess.run(
        list(map(str, argv)), capture_output=True, text=True, timeout=60
    )
    if good and result.returncode:
        raise AssertionError(f"command failed: {argv}\n{result.stdout}{result.stderr}")
    if argv[0] == "systemd-analyze":
        requested = {Path(p).name for p in argv[2:]}
        for line in result.stderr.splitlines():
            if any(name in line for name in requested) and re.search(
                r"Unknown (key|lvalue)|not executable|Invalid", line
            ):
                raise AssertionError("invalid unit settings: " + line)
        return (result.stdout + result.stderr).strip()
    return result.stdout.strip()


def demand(value, label):
    if not value:
        raise AssertionError(label)


def negative(name, body, label):
    try:
        body()
    except (AssertionError, ValueError) as error:
        demand(label in str(error), f"wrong negative failure {name}: {error}")
        print(f"PASS negative {name}: red by {label}", flush=True)
        return
    raise AssertionError("negative survived: " + name)


class Units:
    def __init__(self, release, work):
        self.name = f"dawnop-s12-{os.getpid()}"
        self.base = Path("/run") / self.name
        self.base.mkdir(mode=0o755)
        self.release = self.base / "release"
        shutil.copytree(release, self.release)
        (self.release / "dawnop-native").chmod(0o755)
        self.data = self.base / "data"
        self.data.mkdir(mode=0o777)
        self.db = self.data / "fixture.db"
        contract_fixture.build(str(self.db))
        account = pwd.getpwnam("nobody")
        self.uid, self.gid = account.pw_uid, account.pw_gid
        self.peer = entry.Peer(work)
        cert, _, _ = contract_qiniu_fake.tls_material()
        self.fake_ca = self.base / "fake-ca.pem"
        shutil.copy2(cert, self.fake_ca)
        self.fake_ca.chmod(0o644)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.envfile = self.base / "fixture.env"
        contract_run.env_file(self.envfile, self.db, self.port, self.peer.base)
        self.envfile.chmod(0o644)
        self.env = {
            "DAWNOP_ENV": str(self.envfile),
            "DAWN_DB_PATH": str(self.db),
            "DAWN_SIMPLE_EXT": str(self.release / "extensions/libsimple.so"),
        }
        prepared = subprocess.run(
            [str(self.release / "dawnop-native"), "--migrate"],
            env={**os.environ, **self.env},
            capture_output=True,
            timeout=30,
        )
        demand(prepared.returncode == 0, "prepare: " + repr(prepared.stderr))
        for path in self.data.iterdir():
            os.chown(path, self.uid, self.gid)
            path.chmod(0o600)
        os.chown(self.data, self.uid, self.gid)
        self.paths = []
        self.original = {}
        for path in (release / "deploy").iterdir():
            if path.suffix not in {".service", ".slice", ".timer"}:
                continue
            name = path.name.replace("dawnop-native", self.name)
            text = path.read_text().replace("dawnop-native", self.name)
            if path.name == "dawnop-native.service":
                text = text.replace(
                    "[Service]\n",
                    f"[Service]\nEnvironment=DAWN_EXTRA_CA_FILE={self.fake_ca}\n",
                )
                text = text.replace("DAWN_PORT=8001", f"DAWN_PORT={self.port}")
            text = text.replace("/opt/dawnop-dawn/native/current", str(self.release))
            text = text.replace("/opt/dawnop/backend/.env", str(self.envfile))
            text = text.replace("/opt/dawnop/data/dawnop.db", str(self.db))
            text = text.replace(
                "ReadWritePaths=/opt/dawnop/data", f"ReadWritePaths={self.data}"
            )
            text = text.replace("User=dawnop", f"User={self.uid}").replace(
                "Group=dawnop", f"Group={self.gid}"
            )
            text = text.replace("dawnop-paste-cleanup", self.name + "-jvm-cleanup")
            text = text.replace("dawnop-dawn.service", self.name + "-jvm.service")
            text = text.replace(
                str(self.release / self.name), str(self.release / "dawnop-native")
            )
            target = Path("/run/systemd/system") / name
            demand(not target.exists(), "unique test unit")
            target.write_text(text)
            self.original[name] = text
            self.paths.append(target)
        self.service_unit = Path("/run/systemd/system") / (self.name + ".service")
        command(["systemctl", "daemon-reload"])
        verified = command(["systemd-analyze", "verify", *self.paths])
        (work / "systemd-verify.txt").write_text(verified + "\n")

    def main_pid(self):
        return int(
            command(
                [
                    "systemctl",
                    "show",
                    "-p",
                    "MainPID",
                    "--value",
                    self.service_unit.name,
                ]
            )
        )

    def start(self):
        command(["systemctl", "start", self.service_unit.name])
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                self.health()
                return
            except (OSError, AssertionError):
                time.sleep(0.05)
        raise AssertionError("standalone service did not become healthy")

    def stop(self):
        command(["systemctl", "stop", self.service_unit.name], good=False)

    def rewrite(self, path, old=None, new=None, *, start_after=True):
        self.stop()
        text = self.original[path.name]
        if old:
            demand(old in text, "unit mutation anchor")
            text = text.replace(old, new)
        path.write_text(text)
        command(["systemctl", "daemon-reload"])
        if start_after:
            self.start()

    def connect(self):
        client = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        client.settimeout(10)
        return client

    def exchange(self, data, body=None, output=None, progress=None):
        with self.connect() as client:
            if progress:
                return progress.exchange(client, data, body, output)
            client.sendall(data)
            if body:
                with body.open("rb") as stream:
                    while block := stream.read(65536):
                        client.sendall(block)
            client.shutdown(socket.SHUT_WR)
            if output:
                with output.open("wb") as stream:
                    while block := client.recv(65536):
                        stream.write(block)
                with output.open("rb") as stream:
                    return stream.read(100)
            return entry.receive(client)

    def health(self):
        wire = self.exchange(entry.request("GET", "/api/health"))
        demand(
            wire.startswith(b"HTTP/1.1 200 OK") and wire.endswith(entry.HEALTH),
            "standalone-health",
        )

    def verify_private_maps(self):
        pid = self.main_pid()
        demand(pid > 0, "service-running-pid")
        maps = Path(f"/proc/{pid}/maps").read_text()
        sqlite = {
            line.split()[-1] for line in maps.splitlines() if "libsqlite3.so" in line
        }
        demand(
            sqlite == {str(self.release / "lib/libsqlite3.so.0")},
            "actual-private-SQLite-maps: " + repr(sqlite),
        )
        return pid

    def concurrent(self, count=64):
        self.verify_private_maps()

        def hit(_i):
            wire = self.exchange(entry.request("GET", "/api/health"))
            return wire.startswith(b"HTTP/1.1 200 OK") and wire.endswith(entry.HEALTH)

        with concurrent.futures.ThreadPoolExecutor(max_workers=count) as pool:
            results = list(pool.map(hit, range(count)))
        demand(all(results), "64-health-responses")
        print(
            f"PASS {count} real simultaneous connections on standalone systemd daemon with private SQLite maps",
            flush=True,
        )

    def close(self, work):
        for unit in [
            self.service_unit.name,
            self.name + "-cleanup.timer",
            self.name + ".slice",
        ]:
            command(["systemctl", "stop", unit], good=False)
        logs = command(
            ["journalctl", "--no-pager", "-o", "cat", "-u", self.name + "*"], good=False
        )
        (work / "journal.txt").write_text(logs)
        for path in self.paths:
            if path.suffix == ".timer":
                command(["systemctl", "disable", "--runtime", path.name], good=False)
            path.unlink(missing_ok=True)
        self.peer.close()
        shutil.rmtree(self.base)
        command(["systemctl", "daemon-reload"])
        command(["systemctl", "reset-failed", self.name + "*"], good=False)


def artifact_controls(release, work):
    copy = work / "corrupt"
    shutil.copytree(release, copy)
    expected = json.loads((copy / "manifest.json").read_text())["commit"]
    deploy.verifier(copy, expected)
    demand(
        not (copy / "tools/__pycache__").exists(),
        "deployed verifier does not mutate the release",
    )
    print(
        "PASS deployed verifier: complete clean artifact, no bytecode writes",
        flush=True,
    )
    library = copy / "extensions/libsimple.so"
    original = library.read_bytes()
    library.write_bytes(original + b"bad")
    negative(
        "wrong so digest", lambda: package.verify(copy), "artifact file digest mismatch"
    )
    shutil.rmtree(copy)
    shutil.copytree(release, copy)
    (copy / "lib/libsqlite3.so.0").unlink()
    result = subprocess.run(
        [str(copy / "dawnop-native"), "--engine-info"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    demand(
        result.returncode == 78
        and "private SQLite missing" in result.stderr
        and not result.stdout,
        "missing-private-library-rejects-before-fallback",
    )
    print(
        "PASS negative missing private SQLite: exit 78 before system fallback",
        flush=True,
    )
    shutil.rmtree(copy)
    fake_run = {
        "head_sha": "a" * 40,
        "head_branch": "main",
        "event": "push",
        "path": ".github/workflows/ci.yml",
        "status": "in_progress",
        "conclusion": None,
    }
    negative(
        "unfinished CI",
        lambda: deploy.successful_run(fake_run, "a" * 40),
        "entire main CI",
    )
    negative("missing CI job", lambda: deploy.successful_jobs([]), "full CI jobs")
    archive = work / "bad.zip"
    archive.write_bytes(b"unverified")
    negative(
        "ZIP digest",
        lambda: deploy.check_zip(archive, "sha256:" + "0" * 64),
        "ZIP digest mismatch",
    )


def unit_controls(units):
    original = units.service_unit.read_text()
    units.service_unit.write_text(
        original.replace("[Service]\n", "[Service]\nBogusUnknownKey=yes\n")
    )
    try:
        negative(
            "unknown service setting",
            lambda: command(["systemd-analyze", "verify", units.service_unit]),
            "invalid unit settings",
        )
    finally:
        units.service_unit.write_text(original)
    # Writable db file alone without its parent directory cannot create WAL/SHM.
    units.rewrite(
        units.service_unit,
        f"ReadWritePaths={units.data}",
        f"ReadWritePaths={units.db}",
        start_after=False,
    )
    command(["systemctl", "start", units.service_unit.name], good=False)
    time.sleep(0.5)
    try:
        denied = units.exchange(
            entry.request(
                "MKCOL", "/dav/wal-denied", [("Authorization", "Basic " + entry.AUTH)]
            )
        )
    except OSError:
        denied = b""
    demand(not denied.startswith(b"HTTP/1.1 201"), "WAL-directory-negative")
    print(
        "PASS negative WAL directory: writable db alone cannot create WAL/SHM",
        flush=True,
    )
    units.rewrite(units.service_unit)
    good = units.exchange(
        entry.request(
            "MKCOL", "/dav/wal-allowed", [("Authorization", "Basic " + entry.AUTH)]
        )
    )
    demand(good.startswith(b"HTTP/1.1 201"), "WAL-directory-positive")


def sigterm_and_kill_recovery(units):
    # Clean SIGTERM stop must exit with status 0 / result=success.
    pid_before = units.verify_private_maps()
    command(["systemctl", "stop", units.service_unit.name])
    result = command(
        ["systemctl", "show", "-p", "Result", "--value", units.service_unit.name]
    )
    exec_status = command(
        [
            "systemctl",
            "show",
            "-p",
            "ExecMainStatus",
            "--value",
            units.service_unit.name,
        ]
    )
    demand(
        result == "success" and exec_status == "0",
        f"clean-sigterm-stop: Result={result} ExecMainStatus={exec_status}",
    )
    units.start()
    pid_after = units.verify_private_maps()
    demand(pid_after != pid_before, "restarted-new-pid")
    # SIGKILL triggers Restart=always recovery automatically.
    command(
        [
            "systemctl",
            "kill",
            "--signal=KILL",
            "--kill-who=main",
            units.service_unit.name,
        ]
    )
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            pid_recovered = units.main_pid()
            if pid_recovered > 0 and pid_recovered != pid_after:
                units.health()
                break
        except (OSError, AssertionError):
            pass
        time.sleep(0.2)
    else:
        raise AssertionError("service did not recover after SIGKILL")
    units.verify_private_maps()
    print(
        "PASS clean SIGTERM exit 0 and Restart=always recovery after SIGKILL",
        flush=True,
    )


def cleanup_timers(units):
    jvm_service = Path("/run/systemd/system") / (units.name + "-jvm-cleanup.service")
    jvm_timer = jvm_service.with_suffix(".timer")
    jvm_service.write_text("[Service]\nType=oneshot\nExecStart=/usr/bin/true\n")
    text = (ROOT / "backend-dawn/deploy/dawnop-paste-cleanup.timer").read_text()
    jvm_timer.write_text(
        text.replace("dawnop-paste-cleanup", units.name + "-jvm-cleanup")
    )
    units.paths.extend([jvm_service, jvm_timer])
    command(["systemctl", "daemon-reload"])
    native = units.name + "-cleanup.timer"
    command(["systemctl", "start", jvm_timer.name])
    command(["systemctl", "start", native])
    demand(
        command(["systemctl", "is-active", jvm_timer.name], good=False) == "inactive",
        "native timer excludes JVM",
    )
    demand(
        command(["systemctl", "is-active", native]) == "active", "native timer active"
    )
    command(["systemctl", "start", jvm_timer.name])
    demand(
        command(["systemctl", "is-active", native], good=False) == "inactive",
        "JVM timer excludes native",
    )
    command(["systemctl", "stop", jvm_timer.name])
    print(
        "PASS real timer conflict in both directions; same binary native cleanup ready",
        flush=True,
    )


def transfers(units, work, label="shipped"):
    form = f"username={contract_fixture.FIXTURE_USER}&password={contract_fixture.FIXTURE_PW}".encode()
    login = units.exchange(
        entry.request(
            "POST",
            "/api/auth/login",
            [
                ("Content-Length", str(len(form))),
                ("Content-Type", "application/x-www-form-urlencoded"),
            ],
            form,
        )
    )
    token = json.loads(login.split(b"\r\n\r\n", 1)[1])["access_token"]
    payload = work / "payload.bin"
    digest = hashlib.sha256()
    with payload.open("wb") as stream:
        for _ in range(512 * 16):
            stream.write(entry.BLOCK)
            digest.update(entry.BLOCK)
    units.peer.payload = payload
    results = {}
    remote = f"/dav/offline-{label}-512.bin"
    try:
        progress = Progress(units, work, label + "-upload")
        try:
            upload = units.exchange(
                entry.request(
                    "PUT",
                    remote,
                    [
                        ("Authorization", "Basic " + entry.AUTH),
                        ("Content-Length", str(payload.stat().st_size)),
                    ],
                ),
                payload,
                progress=progress,
            )
        finally:
            results["upload"] = progress.close()
        demand(
            upload.startswith(b"HTTP/1.1 201"),
            "512 MiB upload status: " + repr(upload[:200]),
        )
        demand(
            units.peer.last_upload[1:] == (512 * 1024**2, digest.hexdigest()),
            "512 MiB upload full digest",
        )
        download = work / "download.wire"
        progress = Progress(units, work, label + "-download")
        try:
            units.exchange(
                entry.request(
                    "GET",
                    f"/api/fm/content?path=offline-{label}-512.bin",
                    [("Authorization", "Bearer " + token)],
                ),
                output=download,
                progress=progress,
            )
        finally:
            results["download"] = progress.close()
        _, size, actual = entry.download_digest(download)
        demand(
            size == 512 * 1024**2 and actual == digest.hexdigest(),
            "512 MiB download full digest",
        )
        download.unlink()
        for result in results.values():
            demand(
                not result["errors"],
                "transfer sampler errors: " + repr(result["errors"]),
            )
            demand(not result["curl_pids"], "zero curl subprocesses")
            demand(result["cgroups"], "real transfer cgroup evidence")
            demand(
                result["max_gap_s"] < result["idle_s"], "transfer steady byte progress"
            )
            for group in result["cgroups"].values():
                events = dict(
                    line.split() for line in group["memory.events"].splitlines()
                )
                demand(events["oom"] == events["oom_kill"] == "0", "transfer no OOM")
                demand(
                    group["memory.max"].strip() == str(256 * 1024**2)
                    and group["memory.high"].strip() == str(192 * 1024**2),
                    "shipped MemoryHigh=192M MemoryMax=256M",
                )
        print(
            f"PASS {label} standalone service 512 MiB upload/download full digest, zero curl, 192M/256M cgroup bounds",
            flush=True,
        )
        return {"bytes": size, "sha256": actual, "progress": results}
    finally:
        payload.unlink()


def rollback(units, work):
    wire = units.exchange(
        entry.request(
            "MKCOL",
            "/dav/native-before-rollback",
            [("Authorization", "Basic " + entry.AUTH)],
        )
    )
    demand(wire.startswith(b"HTTP/1.1 201"), "native rollback write")
    units.stop()
    jvm = units.base / "jvm"
    jvm.mkdir()
    shutil.copy2(ROOT / "backend-dawn/backend-dawn.jar", jvm)
    shutil.copytree(ROOT / "backend-dawn/lib", jvm / "lib")
    (jvm / "extensions").mkdir()
    shutil.copy2(
        units.release / "extensions/libsimple.so", jvm / "extensions/libsimple.so"
    )
    probe_socket = socket.socket()
    probe_socket.bind(("127.0.0.1", 0))
    port = probe_socket.getsockname()[1]
    probe_socket.close()
    java = shutil.which("java")
    java_home = Path(java).resolve().parents[1]
    shutil.copytree(java_home, units.base / "jdk")
    java = units.base / "jdk/bin/java"
    unit = Path("/run/systemd/system") / (units.name + "-jvm.service")
    text = (ROOT / "backend-dawn/deploy/dawnop-dawn.service").read_text()
    text = text.replace("dawnop-native.service", units.service_unit.name)
    text = text.replace("User=dawnop", f"User={units.uid}").replace(
        "Group=dawnop", f"Group={units.gid}"
    )
    text = text.replace("/opt/dawnop-dawn", str(jvm)).replace(
        "/opt/dawnop/backend/.env", str(units.envfile)
    )
    text = text.replace("/opt/dawnop/data/dawnop.db", str(units.db)).replace(
        "/opt/dawnop/data", str(units.data)
    )
    text = text.replace(
        "/opt/dawnop/backend/extensions/libsimple",
        str(jvm / "extensions/libsimple.so"),
    )
    text = text.replace("/usr/bin/java", str(java)).replace(
        "DAWN_PORT=8001", f"DAWN_PORT={port}"
    )
    unit.write_text(text)
    units.paths.append(unit)
    command(["systemctl", "daemon-reload"])
    try:
        command(["systemctl", "start", unit.name])
        deadline = time.monotonic() + 20
        while True:
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/api/health", timeout=1
                ) as response:
                    demand(response.status == 200, "JVM rollback health")
                break
            except OSError:
                demand(time.monotonic() < deadline, "JVM rollback startup")
                threading.Event().wait(0.05)
        token = contract_run.login(f"http://127.0.0.1:{port}")
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/fm?path=",
            headers={"Authorization": "Bearer " + token},
        )
        with urllib.request.urlopen(req, timeout=5) as response:
            demand(
                b"native-before-rollback" in response.read(),
                "JVM reads native committed data",
            )
        shutil.rmtree(units.release)
        with urllib.request.urlopen(req, timeout=5) as response:
            demand(
                b"native-before-rollback" in response.read(),
                "JVM reads same DB after native uninstall",
            )
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/health", timeout=2
        ) as response:
            demand(response.status == 200, "JVM remains after native uninstall")
        print(
            "PASS real JVM rollback reads native committed data and survives native uninstall",
            flush=True,
        )
    finally:
        command(["systemctl", "stop", unit.name], good=False)


def download_handoff(units):
    # Default off: DAV PROPFIND fails closed with 503 when DAWN_DOWNLOAD_HANDOFF is off.
    off_prop = units.exchange(
        entry.request(
            "PROPFIND",
            "/dav/docs/notes.txt",
            [("Authorization", "Basic " + entry.AUTH), ("Depth", "0")],
        )
    )
    demand(
        off_prop.startswith(b"HTTP/1.1 503"),
        "download-handoff-off-propfind-503: " + repr(off_prop[:200]),
    )
    origin = units.peer.base.replace("http://127.0.0.1", "https://localhost")
    original_env = units.envfile.read_text()
    units.stop()
    try:
        contract_download.prepare_rows(units.db, origin)
        for path in units.data.iterdir():
            os.chown(path, units.uid, units.gid)
            path.chmod(0o600)
        units.envfile.write_text(
            original_env.rstrip("\n")
            + f"\nDAWN_DOWNLOAD_HANDOFF=on\nDAWN_DOWNLOAD_ORIGIN={origin}\n"
        )
        units.envfile.chmod(0o644)
        units.start()
        prop = units.exchange(
            entry.request(
                "PROPFIND",
                "/dav/docs/notes.txt",
                [("Authorization", "Basic " + entry.AUTH), ("Depth", "0")],
            )
        )
        demand(
            prop.startswith(b"HTTP/1.1 207") and b"notes.txt" in prop,
            "download-handoff-on-propfind-207: " + repr(prop[:300]),
        )
        dav_get = units.exchange(
            entry.request(
                "GET",
                "/dav/docs/notes.txt",
                [
                    ("Authorization", "Basic " + entry.AUTH),
                    ("User-Agent", "WebDAVFS/3.0"),
                ],
            )
        )
        status, _, headers, body = entry.parse_wire(dav_get)
        hdrs = dict(headers)
        demand(
            status == 200
            and not body
            and hdrs.get("x-accel-redirect") == "/_dawn_object"
            and hdrs.get("x-dawn-download-target", "").startswith("/")
            and "token=" in hdrs.get("x-dawn-download-target", "")
            and bool(hdrs.get("x-dawn-download-type")),
            "download-handoff-dav-headers: " + repr((status, hdrs, body[:100])),
        )
        form = (
            f"username={contract_fixture.FIXTURE_USER}&"
            f"password={contract_fixture.FIXTURE_PW}"
        ).encode()
        login = units.exchange(
            entry.request(
                "POST",
                "/api/auth/login",
                [
                    ("Content-Length", str(len(form))),
                    ("Content-Type", "application/x-www-form-urlencoded"),
                ],
                form,
            )
        )
        token = json.loads(login.split(b"\r\n\r\n", 1)[1])["access_token"]
        fm_get = units.exchange(
            entry.request(
                "GET",
                "/api/fm/content?path=docs/notes.txt",
                [("Authorization", "Bearer " + token)],
            )
        )
        fm_status, _, fm_headers, fm_body = entry.parse_wire(fm_get)
        fm_hdrs = dict(fm_headers)
        demand(
            fm_status == 200
            and not fm_body
            and fm_hdrs.get("x-accel-redirect") == "/_dawn_object"
            and fm_hdrs.get("x-dawn-download-target", "").startswith("/")
            and "token=" in fm_hdrs.get("x-dawn-download-target", ""),
            "download-handoff-fm-headers: " + repr((fm_status, fm_hdrs, fm_body[:100])),
        )
        print(
            "PASS packaged systemd K2 download handoff (PROPFIND 207 + DAV/FM X-Accel-Redirect)",
            flush=True,
        )
    finally:
        units.stop()
        units.envfile.write_text(original_env)
        units.envfile.chmod(0o644)
        units.start()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    release = args.release.resolve()
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    package.verify(release)
    artifact_controls(release, work)
    units = Units(release, work)
    try:
        unit_controls(units)
        units.concurrent(64)
        sigterm_and_kill_recovery(units)
        cleanup_timers(units)
        shipped = transfers(units, work, "shipped")
        download_handoff(units)
        rollback(units, work)
        summary = {
            "wall_s": round(time.monotonic() - started, 3),
            "shipped": shipped,
        }
        (work / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        print(
            f"PASS offline standalone unit acceptance; wall_s={summary['wall_s']}",
            flush=True,
        )
    finally:
        units.close(work)


if __name__ == "__main__":
    main()
