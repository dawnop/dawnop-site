"""Exercise the standalone native TCP daemon over real sockets and controls."""

import argparse
import base64
import concurrent.futures
import email.utils
import hashlib
import json
import os
import shutil
import signal
import socket
import sqlite3
import statistics
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BACKEND = ROOT / "backend-dawn"
sys.path.insert(0, str(HERE.parent))
import check_core  # noqa: E402
import contract_fixture  # noqa: E402
import contract_run  # noqa: E402
import prepare_k2_sqlite  # noqa: E402
from fake import Peer  # noqa: E402
from mutant_workdir import require_workdir  # noqa: E402

BLOCK = bytes(range(256)) * 256
HEALTH = b'{"status":"ok","app":"dawnop-site"}'
AUTH = base64.b64encode(
    f"{contract_fixture.FIXTURE_USER}:{contract_fixture.FIXTURE_PW}".encode()
).decode()
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def check(condition, label, detail=""):
    if not condition:
        raise AssertionError(f"{label}: {detail}")


def passed(label):
    print("PASS  " + label, flush=True)


def command(argv, timeout=300):
    result = subprocess.run(list(map(str, argv)), capture_output=True, timeout=timeout)
    check(result.returncode == 0, "command", result.stderr.decode(errors="replace"))
    return result


def with_sqlite_env(binary, env):
    out = dict(env)
    sqlite_dir = prepare_k2_sqlite.ensure_sqlite_dir(binary)
    if sqlite_dir is not None:
        existing = out.get("LD_LIBRARY_PATH", "")
        out["LD_LIBRARY_PATH"] = (
            f"{sqlite_dir}:{existing}" if existing else str(sqlite_dir)
        )
    return out


def request(method, path, headers=(), body=b"", *, close=True):
    extra = list(headers)
    if close and not any(k.lower() == "connection" for k, _ in extra):
        extra.append(("Connection", "close"))
    return (
        f"{method} {path} HTTP/1.1\r\nHost: local\r\n".encode()
        + b"".join(f"{key}: {value}\r\n".encode() for key, value in extra)
        + b"\r\n"
        + body
    )


def error_body(message):
    return json.dumps(
        {"detail": message}, ensure_ascii=False, separators=(",", ":")
    ).encode()


def checked_content_length(wire):
    head = wire.partition(b"\r\n\r\n")[0]
    lengths = [
        line
        for line in head.split(b"\r\n")[1:]
        if line.split(b":", 1)[0].lower() == b"content-length"
    ]
    check(len(lengths) <= 1, "single-response-content-length", repr(lengths))
    return lengths


def checked_date(wire):
    head, sep, body = wire.partition(b"\r\n\r\n")
    lines = head.split(b"\r\n")
    checked_content_length(wire)
    dates = [line for line in lines if line.lower().startswith(b"date:")]
    check(len(dates) == 1, "one-valid-date", repr(dates))
    date = email.utils.parsedate_to_datetime(
        dates[0].split(b":", 1)[1].decode().strip()
    )
    check(abs(date.timestamp() - time.time()) < 10, "current-http-date")
    return b"\r\n".join(line for line in lines if line not in dates) + sep + body


def parse_wire(wire):
    head, sep, body = wire.partition(b"\r\n\r\n")
    check(bool(sep), "complete-http-head", repr(wire[:200]))
    lines = head.split(b"\r\n")
    status_line = lines[0].decode("latin-1")
    parts = status_line.split(" ", 2)
    status = int(parts[1])
    headers = []
    for line in lines[1:]:
        name, _, value = line.decode("latin-1").partition(":")
        headers.append((name.strip().lower(), value.strip()))
    return status, status_line, headers, body


def receive(client):
    chunks = []
    while True:
        chunk = client.recv(65536)
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)


def receive_one_http(client):
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = client.recv(65536)
        if not chunk:
            return buf
        buf += chunk
    head, sep, rest = buf.partition(b"\r\n\r\n")
    cl = 0
    for line in head.split(b"\r\n")[1:]:
        name, _, val = line.partition(b":")
        if name.strip().lower() == b"content-length":
            cl = int(val.strip())
    while len(rest) < cl:
        chunk = client.recv(65536)
        if not chunk:
            break
        rest += chunk
    return head + sep + rest[:cl], rest[cl:]


class Daemon:
    def __init__(self, binary, env, work, label="daemon"):
        self.binary = Path(binary).resolve()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.stdout_path = work / f"{label}.stdout"
        self.stderr_path = work / f"{label}.stderr"
        empty_path = work / f"{label}-empty-path"
        empty_path.mkdir(exist_ok=True)
        daemon_env_file = work / f"{label}.env"
        base_env_lines = [
            line
            for line in Path(env["DAWNOP_ENV"]).read_text().splitlines()
            if not line.startswith("DAWN_PORT=")
        ]
        base_env_lines.append(f"DAWN_PORT={self.port}")
        daemon_env_file.write_text("\n".join(base_env_lines) + "\n")
        child_env = with_sqlite_env(
            self.binary,
            {
                **env,
                "DAWNOP_ENV": str(daemon_env_file),
                "PATH": str(empty_path),
                "JAVA_HOME": "",
                "DAWN_PORT": str(self.port),
            },
        )
        self.stdout_file = self.stdout_path.open("wb")
        self.stderr_file = self.stderr_path.open("wb")
        self.started_ns = time.monotonic_ns()
        self.proc = subprocess.Popen(
            [str(self.binary)],
            stdin=subprocess.DEVNULL,
            stdout=self.stdout_file,
            stderr=self.stderr_file,
            env=child_env,
        )
        self.ready_ms = self._wait_ready()

    def _wait_ready(self, timeout=20.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                self.stderr_file.flush()
                raise AssertionError(
                    f"daemon exited early ({self.proc.returncode}): "
                    + self.stderr_path.read_text(errors="replace")
                )
            try:
                wire = self.exchange(request("GET", "/api/health"), timeout=1.0)
                if wire.startswith(b"HTTP/1.1 200 OK"):
                    return (time.monotonic_ns() - self.started_ns) / 1_000_000
            except OSError:
                time.sleep(0.02)
        raise AssertionError("daemon startup timed out")

    def connect(self, timeout=10.0):
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=timeout)
        sock.settimeout(timeout)
        return sock

    def exchange(self, data, *, timeout=10.0):
        with self.connect(timeout=timeout) as client:
            client.sendall(data)
            wire = receive(client)
        if wire.startswith(b"HTTP/"):
            checked_content_length(wire)
        return wire

    def stop(self, *, expect_clean=True, timeout=15.0):
        rc = self.proc.poll()
        if rc is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                rc = self.proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
                raise AssertionError("graceful-sigterm-drain: timed out") from None
        self.stdout_file.close()
        self.stderr_file.close()
        if expect_clean:
            check(
                rc == 0,
                "graceful-sigterm-exit",
                f"rc={rc} stderr={self.stderr_path.read_text(errors='replace')[-500:]}",
            )
            check(
                self.stdout_path.stat().st_size == 0,
                "stdout-is-quiet",
                repr(self.stdout_path.read_bytes()[:200]),
            )
        return rc


def cli_run(binary, env, argv):
    child_env = with_sqlite_env(binary, env)
    return subprocess.run(
        [str(binary), *argv],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        env=child_env,
        timeout=30,
    )


def raw_cases(daemon, env):
    cases = [
        ("options-root", request("OPTIONS", "/dav/"), 200, b""),
        ("options-missing", request("OPTIONS", "/dav/__missing__"), 200, b""),
        ("health", request("GET", "/api/health"), 200, HEALTH),
        ("head", request("HEAD", "/api/health"), 200, b""),
        (
            "empty-204",
            request(
                "UNLOCK", "/dav/docs/notes.txt", [("Authorization", "Basic " + AUTH)]
            ),
            204,
            b"",
        ),
        ("head-error", request("HEAD", "/missing"), 404, b""),
        ("not-found", request("GET", "/missing"), 404, error_body("Not Found")),
        (
            "wrong-method",
            request("POST", "/api/health"),
            405,
            error_body("Method Not Allowed"),
        ),
        (
            "bearer",
            request("GET", "/api/auth/me"),
            401,
            error_body("无效或过期的凭证"),
        ),
        (
            "chunked",
            request(
                "GET",
                "/api/health",
                [("Transfer-Encoding", "chunked")],
                b"3\r\na\x00z\r\n2\r\n\x80\xff\r\n0\r\n\r\n",
            ),
            200,
            HEALTH,
        ),
        (
            "duplicate-length",
            request(
                "POST",
                "/api/auth/login",
                [("Content-Length", "0"), ("Content-Length", "0")],
            ),
            400,
            error_body("duplicate Content-Length"),
        ),
        (
            "cl-and-te",
            request(
                "POST",
                "/api/auth/login",
                [("Content-Length", "0"), ("Transfer-Encoding", "chunked")],
            ),
            400,
            error_body("Content-Length together with Transfer-Encoding"),
        ),
        (
            "body-ceiling",
            request("POST", "/api/auth/login", [("Content-Length", "9000000")]),
            413,
            error_body("request body exceeds 8388608 bytes"),
        ),
        ("http10", b"GET /api/health HTTP/1.0\r\n\r\n", 200, HEALTH),
    ]
    for label, data, want_status, want_body in cases:
        wire = daemon.exchange(data)
        status, _, headers, body = parse_wire(wire)
        check(status == want_status, f"raw-{label}-status", (status, wire[:200]))
        check(body == want_body, f"raw-{label}-body", (body, want_body))
        if want_status not in (400,) or label not in ("duplicate-length", "cl-and-te"):
            checked_date(wire)
        if label.startswith("options-"):
            hdict = dict(headers)
            check(hdict.get("dav") == "1, 2", "dav-header", hdict)
        passed(f"raw {label}: status={status} bytes={len(body)}")

    # Keep-Alive reuse: two consecutive requests on one TCP connection.
    with daemon.connect() as client:
        client.sendall(request("GET", "/api/health", close=False))
        r1, leftover = receive_one_http(client)
        check(
            not leftover and parse_wire(r1)[0] == 200 and parse_wire(r1)[3] == HEALTH,
            "keep-alive-1",
            r1,
        )
        client.sendall(request("GET", "/api/health", close=True))
        r2 = receive(client)
        check(
            parse_wire(r2)[0] == 200 and parse_wire(r2)[3] == HEALTH, "keep-alive-2", r2
        )
    passed("keep-alive connection reuse across multiple requests")

    # Truncated body returns 400 when peer closes early.
    with daemon.connect() as client:
        client.sendall(
            request("POST", "/api/auth/login", [("Content-Length", "10")], b"x")
        )
        client.shutdown(socket.SHUT_WR)
        wire = receive(client)
    check(parse_wire(wire)[0] == 400, "truncated-body", wire)
    passed("raw truncated-body: 400")

    # Pre-body guard zero-spill: 100 MiB declared body, only 4 bytes sent,
    # connection held open -> immediate 401 and zero temp files.
    with daemon.connect(timeout=3.0) as client:
        client.sendall(
            request(
                "PUT",
                "/dav/untrusted.bin",
                [("Content-Length", "104857600")],
                b"abcd",
            )
        )
        try:
            wire, _ = receive_one_http(client)
        except (OSError, TimeoutError) as error:
            raise AssertionError(f"guard-cancel-propagates: {error}") from error
    status, _, headers, body = parse_wire(wire)
    check(
        status == 401 and body == error_body("需要认证"),
        "guard-cancel-propagates",
        wire,
    )
    check(not list(Path(env["TMPDIR"]).iterdir()), "early-reject-no-temp-body")
    passed("pre-body guard rejects 100 MiB unread PUT immediately with zero temp spill")


def concurrent_requests(daemon, count=32):
    def hit(i):
        wire = daemon.exchange(request("GET", "/api/health"), timeout=15.0)
        status, _, _, body = parse_wire(wire)
        return status == 200 and body == HEALTH

    with concurrent.futures.ThreadPoolExecutor(max_workers=count) as pool:
        results = list(pool.map(hit, range(count)))
    check(all(results), "concurrent-requests", results)
    passed(f"{count} concurrent TCP requests served cleanly on one standalone daemon")


def file_cases(binary, env, db, work):
    with sqlite3.connect(db) as connection:
        original = connection.execute(
            "select size,representation_kind,representation_key,representation_profile,representation_etag,representation_last_modified_s from files where path='docs/notes.txt'"
        ).fetchone()
    daemon = Daemon(binary, env, work, "file-plain")
    try:
        wire = daemon.exchange(
            request("HEAD", "/dav/docs/notes.txt", [("Authorization", "Basic " + AUTH)])
        )
        status, _, _, body = parse_wire(wire)
        check(status == 503 and not body, "plain-head-capability-unavailable", wire)
    finally:
        daemon.stop()

    local_env = {
        **env,
        "DAWN_DOWNLOAD_HANDOFF": "on",
        "DAWN_DOWNLOAD_ORIGIN": "https://objects.invalid",
        "QINIU_DOMAIN": "https://objects.invalid",
        "QINIU_ACCESS_KEY": "fixture-ak",
        "QINIU_SECRET_KEY": "fixture-sk",
    }
    try:
        with sqlite3.connect(db) as connection:
            connection.execute(
                "update files set size=0,representation_kind='local-empty-v1',representation_key=key,representation_profile=?,representation_etag=?,representation_last_modified_s=1767225600 where path='docs/notes.txt'",
                (
                    "identity-v1:"
                    + hashlib.sha256(b"https://objects.invalid").hexdigest(),
                    '"dawn-empty-v1"',
                ),
            )
        local_daemon = Daemon(binary, local_env, work, "file-empty")
        try:
            for method in ("GET", "HEAD"):
                wire = local_daemon.exchange(
                    request(
                        method,
                        "/dav/docs/notes.txt",
                        [("Authorization", "Basic " + AUTH)],
                    )
                )
                status, _, headers, body = parse_wire(wire)
                check(status == 200 and not body, "file-framing-empty-body", wire)
                check(
                    dict(headers).get("content-length") == "0",
                    "file-representation-length",
                    headers,
                )
                passed(f"raw local empty {method}: one length and empty body")
        finally:
            local_daemon.stop()
    finally:
        with sqlite3.connect(db) as connection:
            connection.execute(
                "update files set size=?,representation_kind=?,representation_key=?,representation_profile=?,representation_etag=?,representation_last_modified_s=? where path='docs/notes.txt'",
                original,
            )


def descendants(pid):
    seen, todo = set(), [pid]
    while todo:
        current = todo.pop()
        if current in seen:
            continue
        seen.add(current)
        try:
            for task in (Path("/proc") / str(current) / "task").iterdir():
                todo.extend(map(int, (task / "children").read_text().split()))
        except (OSError, ProcessLookupError):
            pass
    return seen


def rss(pid):
    total = 0
    for child in descendants(pid):
        try:
            for line in (
                (Path("/proc") / str(child) / "status").read_text().splitlines()
            ):
                if line.startswith("VmRSS:"):
                    total += int(line.split()[1])
        except OSError:
            pass
    return total


def streamed(daemon, head, body_path, output):
    errors = []
    peak = 0
    samples = []
    stop = threading.Event()

    def sample():
        while not stop.is_set():
            samples.append(rss(daemon.proc.pid))
            stop.wait(0.01)

    sampler = threading.Thread(target=sample)
    sampler.start()
    try:
        with daemon.connect(timeout=60.0) as client, output.open("wb") as out:

            def send():
                try:
                    client.sendall(head)
                    if body_path:
                        with body_path.open("rb") as body:
                            while chunk := body.read(65536):
                                client.sendall(chunk)
                    client.shutdown(socket.SHUT_WR)
                except OSError as error:
                    errors.append(error)

            worker = threading.Thread(target=send)
            worker.start()
            while True:
                peak = max(peak, rss(daemon.proc.pid))
                chunk = client.recv(65536)
                if not chunk:
                    break
                out.write(chunk)
            worker.join(timeout=10)
            check(not worker.is_alive() and not errors, "stream-writer", errors)
    finally:
        stop.set()
        sampler.join(timeout=5)
    peak = max([peak, *samples])
    check(len(samples) >= 3, "resource-sampling-window", len(samples))
    return peak


def download_digest(path):
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as stream:
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            byte = stream.read(1)
            check(bool(byte) and len(head) < 16384, "download-header")
            head += byte
        check(b"Transfer-Encoding: chunked\r\n" in head, "download-framing", head)
        checked_content_length(head)
        while True:
            line = stream.readline(64)
            check(line.endswith(b"\r\n"), "download-chunk-line")
            size = int(line.strip(), 16)
            if size == 0:
                check(stream.read() == b"\r\n", "download-final-chunk")
                break
            data = stream.read(size)
            check(
                len(data) == size and stream.read(2) == b"\r\n", "download-chunk-bytes"
            )
            digest.update(data)
            total += size
    return head, total, digest.hexdigest()


def broken_socket(daemon, env, data, *, read_head=False):
    with daemon.connect(timeout=30.0) as client:
        client.sendall(data)
        if read_head:
            head = b""
            while not head.endswith(b"\r\n\r\n"):
                byte = client.recv(1)
                check(bool(byte), "disconnect-response-head")
                head += byte
            check(
                head.startswith(b"HTTP/1.1 200 OK"), "disconnect-response-status", head
            )
        client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    # Give the daemon a beat to observe RST and run bracket cleanup.
    deadline = time.monotonic() + 5.0
    while list(Path(env["TMPDIR"]).iterdir()) and time.monotonic() < deadline:
        time.sleep(0.05)
    check(not list(Path(env["TMPDIR"]).iterdir()), "disconnect-temp-cleanup")
    check(
        parse_wire(daemon.exchange(request("GET", "/api/health")))[0] == 200,
        "alive-after-rst",
    )


def login_token(daemon):
    form = f"username={contract_fixture.FIXTURE_USER}&password={contract_fixture.FIXTURE_PW}".encode()
    wire = daemon.exchange(
        request(
            "POST",
            "/api/auth/login",
            [
                ("Content-Length", str(len(form))),
                ("Content-Type", "application/x-www-form-urlencoded"),
            ],
            form,
        )
    )
    status, _, _, body = parse_wire(wire)
    check(status == 200, "login", wire)
    return json.loads(body)["access_token"]


def memory(daemon, env, work, peer):
    token = login_token(daemon)
    peaks = {"upload": [], "download": []}
    for mib in (256, 512):
        data = work / "payload"
        digest = hashlib.sha256()
        with data.open("wb") as stream:
            for _ in range(mib * 16):
                stream.write(BLOCK)
                digest.update(BLOCK)
        size = data.stat().st_size
        peer.payload = data
        upload = work / "upload.wire"
        peaks["upload"].append(
            streamed(
                daemon,
                request(
                    "PUT",
                    f"/dav/native-{mib}.bin",
                    [("Authorization", "Basic " + AUTH), ("Content-Length", str(size))],
                ),
                data,
                upload,
            )
        )
        check(
            upload.read_bytes().startswith(b"HTTP/1.1 201 Created\r\n"),
            "upload-status",
            upload.read_bytes()[:200],
        )
        checked_content_length(upload.read_bytes())
        check(
            peer.last_upload[1:] == (size, digest.hexdigest()),
            "upload-full-binary-digest",
            peer.last_upload,
        )
        download = work / "download.wire"
        peaks["download"].append(
            streamed(
                daemon,
                request(
                    "GET",
                    f"/api/fm/content?path=native-{mib}.bin",
                    [("Authorization", "Bearer " + token)],
                ),
                None,
                download,
            )
        )
        header, received_size, received_hash = download_digest(download)
        check(header.startswith(b"HTTP/1.1 200 OK\r\n"), "download-status", header)
        check(
            received_size == size and received_hash == digest.hexdigest(),
            "download-full-binary-digest",
        )
        if mib == 512:
            broken_socket(
                daemon,
                env,
                request(
                    "GET",
                    f"/api/fm/content?path=native-{mib}.bin",
                    [("Authorization", "Bearer " + token)],
                ),
                read_head=True,
            )
            passed(
                "actual TCP reset during 512 MiB download closes the response source and removes staging"
            )
        check(not list(Path(env["TMPDIR"]).iterdir()), "stream-temp-cleanup")
        upload.unlink()
        download.unlink()
        data.unlink()
    for direction, values in peaks.items():
        check(
            max(values) < 64 * 1024 and values[1] - values[0] < 16 * 1024,
            "entry-constant-memory",
            (direction, values),
        )
    passed(
        "256/512 MiB full binary upload/download, process tree RSS KiB=" + str(peaks)
    )
    return peaks


def disconnect(daemon, env):
    data = request(
        "PUT",
        "/dav/incomplete.bin",
        [("Authorization", "Basic " + AUTH), ("Content-Length", "1048576")],
        BLOCK[:100],
    )
    broken_socket(daemon, env, data)
    with daemon.connect() as client:
        client.sendall(request("GET", "/api/health"))
    check(
        parse_wire(daemon.exchange(request("GET", "/api/health")))[0] == 200,
        "alive-after-close",
    )
    passed("partial upload and downstream disconnect leave no body temp leak")


def graceful_sigterm_drain(binary, env, work):
    daemon = Daemon(binary, env, work, "graceful-drain")
    token = login_token(daemon)
    base = f"http://127.0.0.1:{daemon.port}"
    # Create a chat room and park a 20s long-poll reader on it.
    req = urllib.request.Request(
        base + "/api/chat/admin/rooms",
        data=json.dumps(
            {"slug": "drain-room", "name": "drain", "listed": True}
        ).encode(),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with OPENER.open(req, timeout=5) as resp:
            check(resp.status == 201, "drain-create-room")
    except urllib.error.HTTPError as err:
        check(err.code == 409, "drain-create-room", err.code)
    result = {}

    def reader():
        try:
            r = urllib.request.Request(
                base + "/api/chat/rooms/drain-room/messages?after=0&wait=20",
                headers={"X-Real-IP": "192.0.2.99"},
            )
            with OPENER.open(r, timeout=10) as resp:
                result["status"] = resp.status
                result["body"] = json.loads(resp.read())
        except Exception as err:  # noqa: BLE001
            result["error"] = repr(err)

    t = threading.Thread(target=reader)
    t.start()
    time.sleep(0.4)
    t_sig = time.monotonic()
    daemon.stop(expect_clean=True, timeout=8.0)
    elapsed = time.monotonic() - t_sig
    t.join(timeout=5.0)
    check(not t.is_alive(), "drain-reader-joined")
    check(result.get("status") == 200, "graceful-sigterm-drain-response", result)
    check(elapsed < 3.0, "graceful-sigterm-drain-fast", f"elapsed={elapsed:.2f}s")
    passed(
        f"in-flight 20s chat long-poll drained cleanly on SIGTERM in {elapsed:.3f}s with exit 0"
    )


def cold_and_warm(binary, env, db, work):
    daemon = Daemon(binary, env, work, "latency")
    try:
        samples = []
        for _ in range(100):
            t0 = time.monotonic_ns()
            wire = daemon.exchange(request("GET", "/api/health"))
            samples.append((time.monotonic_ns() - t0) / 1_000_000)
            check(
                parse_wire(wire)[0] == 200 and parse_wire(wire)[3] == HEALTH,
                "warm-wire",
            )
        token = login_token(daemon)
        monitor = request("GET", "/api/monitor", [("Authorization", "Bearer " + token)])
        with sqlite3.connect(db) as connection:
            connection.execute("delete from runtime_cache where namespace='cpu.v1'")
        t0 = time.monotonic_ns()
        first = daemon.exchange(monitor, timeout=15.0)
        cold_ms = (time.monotonic_ns() - t0) / 1_000_000
        t1 = time.monotonic_ns()
        warm = daemon.exchange(monitor, timeout=15.0)
        warm_ms = (time.monotonic_ns() - t1) / 1_000_000
        check(
            parse_wire(first)[0] == 200 and parse_wire(warm)[0] == 200,
            "monitor-cold",
        )
        check(cold_ms >= 300, "cpu-cold-window-included", cold_ms)
        ordered = sorted(samples)
        numbers = {
            "daemon_ready_ms": round(daemon.ready_ms, 2),
            "health_n": len(samples),
            "health_p50_ms": round(statistics.median(samples), 3),
            "health_p95_ms": round(ordered[94], 3),
            "health_max_ms": round(max(samples), 3),
            "monitor_cpu_cold_ms": round(cold_ms, 2),
            "monitor_cpu_warm_ms": round(warm_ms, 2),
        }
        passed("standalone daemon latency " + json.dumps(numbers, sort_keys=True))
        return numbers
    finally:
        daemon.stop()


def copy_mutant(work, name, relative, old, new):
    root = work / name
    root.mkdir()
    (root / ".mutant-workdir").write_text(name)
    require_workdir(root, root=ROOT)
    for part in ("core", "app/native"):
        shutil.copytree(BACKEND / part, root / "backend-dawn" / part)
    path = root / "backend-dawn" / relative
    text = path.read_text()
    check(text.count(old) == 1, "negative-anchor", (name, old))
    path.write_text(text.replace(old, new))
    return root / "backend-dawn/app/native"


def controls(work, dawnc, env):
    def probe_raw(binary, mwork):
        d = Daemon(binary, env, mwork, "mutant")
        try:
            raw_cases(d, env)
        finally:
            d.stop(expect_clean=False)

    def probe_stdout(binary, mwork):
        d = Daemon(binary, env, mwork, "mutant")
        d.stop(expect_clean=True)

    def probe_guard(binary, mwork):
        d = Daemon(binary, env, mwork, "mutant")
        try:
            with d.connect(timeout=2.0) as client:
                client.sendall(
                    request(
                        "PUT",
                        "/dav/untrusted.bin",
                        [("Content-Length", "104857600")],
                        b"abcd",
                    )
                )
                try:
                    wire, _ = receive_one_http(client)
                except (OSError, TimeoutError) as error:
                    raise AssertionError(f"guard-cancel-propagates: {error}") from error
            check(parse_wire(wire)[0] == 401, "guard-cancel-propagates", wire)
        finally:
            d.stop(expect_clean=False)

    def probe_drain(binary, mwork):
        graceful_sigterm_drain(binary, env, mwork)

    variants = [
        (
            "application-content-length",
            "core/src/api/webdav.dawn",
            '[("DAV", "1, 2"), ("Allow", ALLOW), ("MS-Author-Via", "DAV")]',
            '[("DAV", "1, 2"), ("Allow", ALLOW), ("MS-Author-Via", "DAV"), ("Content-Length", "0")]',
            probe_raw,
            "single-response-content-length",
        ),
        (
            "startup-println",
            "app/native/src/main.dawn",
            '  io.eprintln("backend-dawn native starting: db=${db_path} port=${app.port}")',
            '  io.println("starting")\n  io.eprintln("backend-dawn native starting: db=${db_path} port=${app.port}")',
            probe_stdout,
            "stdout-is-quiet",
        ),
        (
            "swallowed-guard",
            "core/src/api/webdav.dawn",
            "  req => dav_auth(a, req)",
            "  req => {\n    let _ignored = dav_auth(a, req)\n    Ok(())\n  }",
            probe_guard,
            "guard-cancel-propagates",
        ),
        (
            "skip-hub-shutdown",
            "app/native/src/main.dawn",
            "        on_shutdown = _sig => hub_shutdown_sync(hub),",
            "        on_shutdown = _sig => { if false { hub_shutdown_sync(hub) } },",
            probe_drain,
            "graceful-sigterm-drain",
        ),
    ]
    for name, relative, old, new, probe, reason in variants:
        project = copy_mutant(work, name, relative, old, new)
        mwork = project.parent.parent.parent
        binary = mwork / "mutant"
        command([dawnc, "build", project, "-o", binary])
        try:
            probe(binary, mwork)
        except AssertionError as error:
            check(reason in str(error), "negative-owner", (name, error))
            (work / f"{name}.log").write_text(str(error))
            passed(f"negative {name}: built, red by {reason}")
            for artifact in Path(env["TMPDIR"]).iterdir():
                if artifact.is_dir():
                    shutil.rmtree(artifact)
                else:
                    artifact.unlink()
        else:
            raise AssertionError("negative survived: " + name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--skip-memory", action="store_true")
    args = parser.parse_args()
    work = args.work or Path(tempfile.mkdtemp(prefix="dawnop-native-entry-"))
    work.mkdir(parents=True, exist_ok=True)
    check(not any(work.iterdir()), "empty-workdir")
    started = time.monotonic()
    dawnc = Path(
        command([ROOT / "scripts/fetch-dawn-native.sh"]).stdout.decode().strip()
    )
    binary = work / "dawnop-native"
    command([dawnc, "check", BACKEND / "app/native"])
    errors, packages, files = check_core.closure_errors(
        BACKEND / "app/native", (BACKEND / "core",)
    )
    check(not errors, "native-zero-java-closure", errors)
    command([dawnc, "build", BACKEND / "app/native", "-o", binary])
    tests = command([dawnc, "test", BACKEND / "app/native"])
    (work / "native-tests.log").write_bytes(tests.stdout + tests.stderr)
    passed(
        f"native check/build/test and zero Java closure: {packages} packages, {files} sources"
    )
    db = work / "contract.db"
    contract_fixture.build(str(db))
    temp = work / "tmp"
    temp.mkdir()
    peer = Peer(work)
    try:
        envfile = work / "entry.env"
        contract_run.env_file(envfile, db, 1, peer.base)
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(
                ("DAWN_", "QINIU_", "TENCENT_", "VAULT_", "LIGHTHOUSE_")
            )
            and key not in {"SECRET_KEY", "DAWNOP_ENV", "LIGHTHOUSE_INSTANCE_ID"}
        }
        env.update(
            DAWNOP_ENV=str(envfile),
            TMPDIR=str(temp),
            TZ="UTC",
            NO_PROXY="*",
            no_proxy="*",
        )
        engine = cli_run(binary, env, ["--engine-info"])
        check(
            engine.returncode == 0
            and not engine.stdout
            and b"sqlite_version=" in engine.stderr,
            "engine-info",
            engine.stderr,
        )
        prepared = cli_run(binary, env, ["--migrate"])
        check(
            prepared.returncode == 0 and not prepared.stdout,
            "migration-is-separate",
            prepared.stderr,
        )
        controls(work, dawnc, env)
        daemon = Daemon(binary, env, work, "main")
        try:
            raw_cases(daemon, env)
            concurrent_requests(daemon, count=32)
            disconnect(daemon, env)
            peaks = {} if args.skip_memory else memory(daemon, env, work, peer)
        finally:
            daemon.stop()
        file_cases(binary, env, db, work)
        graceful_sigterm_drain(binary, env, work)
        numbers = cold_and_warm(binary, env, db, work)
        cleaned = cli_run(binary, env, ["--cleanup-pastes"])
        check(
            cleaned.returncode == 0 and not cleaned.stdout,
            "cleanup-is-separate",
            cleaned.stderr,
        )
        check(not peer.errors, "fake-peer", peer.errors)
        summary = {
            "latency": numbers,
            "rss_kib": peaks,
            "native_packages": packages,
            "native_sources": files,
            "wall_s": time.monotonic() - started,
        }
        (work / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        passed(f"native entry acceptance wall_s={summary['wall_s']:.3f}")
    finally:
        peer.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
