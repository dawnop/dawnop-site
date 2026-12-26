"""Launch the standalone native Dawn TCP daemon with zero Java and zero curl."""

import os
import re
import shutil
import signal
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

import prepare_k2_sqlite

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def audit_execs(directory):
    attempts = []
    for path in sorted(directory.glob("exec-*.log")):
        for line in path.read_text(errors="replace").splitlines():
            if "execve(" not in line:
                continue
            attempts.append(line)
            # Inspect every exec attempt (including failed ones) so absolute paths
            # cannot evade the empty PATH.
            if re.search(
                r'"[^"\n]*/(?:java|javaw|jshell)"|"-jar"|"[^"\n]*\.jar"', line
            ):
                raise AssertionError("native-no-jvm: " + line)
            if re.search(r'"[^"\n]*/curl"|"curl"', line):
                raise AssertionError("native-no-curl: " + line)
    if not attempts:
        raise AssertionError("native-no-jvm: missing exec trace")
    return len(attempts)


class NativeServer:
    def __init__(self, binary, env, port, work):
        self.binary = Path(binary).resolve()
        if self.binary.read_bytes()[:4] != b"\x7fELF":
            raise AssertionError("native launcher requires an ELF executable")
        self.work = Path(work)
        self.work.mkdir(parents=True)
        self.strace = shutil.which("strace")
        if not self.strace:
            raise AssertionError("native-no-jvm: strace is required")
        # Empty PATH: the standalone pure-Dawn daemon needs neither java nor curl.
        private = self.work / "path"
        private.mkdir()
        if port == 0:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
        self.port = port
        self.env = {
            **env,
            "PATH": str(private),
            "JAVA_HOME": "",
            "DAWN_PORT": str(self.port),
        }
        sqlite_dir = prepare_k2_sqlite.ensure_sqlite_dir(self.binary)
        if sqlite_dir is not None:
            existing = self.env.get("LD_LIBRARY_PATH", "")
            self.env["LD_LIBRARY_PATH"] = (
                f"{sqlite_dir}:{existing}" if existing else str(sqlite_dir)
            )
        self.sequence = 0
        self.proc = None
        self.log = None

    def execute(self, *args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE):
        index = self.sequence
        self.sequence += 1
        trace = self.work / f"exec-{index}.log"
        with (self.work / f"stderr-{index}.log").open("wb") as log:
            child = subprocess.Popen(
                [
                    self.strace,
                    "-f",
                    "-s",
                    "4096",
                    "-e",
                    "trace=execve",
                    "-o",
                    str(trace),
                    str(self.binary),
                    *args,
                ],
                stdin=stdin,
                stdout=stdout,
                stderr=log,
                env=self.env,
                start_new_session=True,
            )
            try:
                output, _ = child.communicate(timeout=45)
            except BaseException:
                os.killpg(child.pid, signal.SIGKILL)
                child.communicate()
                raise
            result = subprocess.CompletedProcess(child.args, child.returncode, output)
        if result.returncode:
            raise AssertionError(
                f"native command {index} ({args}): exit {result.returncode}; see {log.name}"
            )
        return result

    def start(self):
        index = self.sequence
        self.sequence += 1
        trace = self.work / f"exec-daemon-{index}.log"
        self.stderr_path = self.work / f"stderr-daemon-{index}.log"
        self.log = self.stderr_path.open("wb")
        self.proc = subprocess.Popen(
            [
                self.strace,
                "-f",
                "-s",
                "4096",
                "-e",
                "trace=execve",
                "-o",
                str(trace),
                str(self.binary),
            ],
            stdin=subprocess.DEVNULL,
            stdout=self.log,
            stderr=subprocess.STDOUT,
            env=self.env,
            start_new_session=True,
        )
        base = f"http://127.0.0.1:{self.port}"
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                self.log.flush()
                detail = self.stderr_path.read_text(errors="replace")
                raise AssertionError(
                    f"native daemon exited early with {self.proc.returncode}:\n{detail}"
                )
            try:
                with OPENER.open(base + "/api/health", timeout=2) as response:
                    if response.status == 200:
                        return
            except OSError:
                time.sleep(0.05)
        raise AssertionError(f"native daemon did not become healthy on {base}")

    def _stop_daemon(self):
        if self.proc is None:
            return None
        try:
            if self.proc.poll() is None:
                self._signal_daemon(signal.SIGTERM)
            exit_code = self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            os.killpg(self.proc.pid, signal.SIGKILL)
            self.proc.wait(timeout=5)
            raise AssertionError(
                "native daemon did not exit cleanly within 15s of SIGTERM"
            ) from None
        finally:
            if self.log is not None:
                self.log.close()
                self.log = None
            self.proc = None
        if exit_code != 0:
            detail = self.stderr_path.read_text(errors="replace")
            raise AssertionError(
                f"native daemon exited {exit_code} on SIGTERM (expected 0):\n{detail}"
            )
        return exit_code

    def restart(self):
        self._stop_daemon()
        self.start()

    def quiesce(self):
        if self.proc is not None and self.proc.poll() is not None:
            raise AssertionError(
                f"native daemon exited unexpectedly with {self.proc.returncode}"
            )

    def _signal_daemon(self, sig):
        children = []
        for path in Path(f"/proc/{self.proc.pid}/task").glob("*/children"):
            try:
                children.extend(int(p) for p in path.read_text().split())
            except OSError:
                pass
        if children:
            for pid in children:
                try:
                    os.kill(pid, sig)
                except ProcessLookupError:
                    pass
        else:
            self.proc.send_signal(sig)

    def close(self):
        exit_code = self._stop_daemon()
        count = audit_execs(self.work)
        return {
            "processes": self.sequence,
            "exec_attempts": count,
            "jvm": 0,
            "curl": 0,
            "path": "empty (no java, no curl)",
            "sigterm_exit": exit_code,
        }
