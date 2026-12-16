#!/usr/bin/env python3
"""Exercise public Markdown, durable limits and management against an isolated JVM."""

import argparse
import concurrent.futures
import json
import os
import pathlib
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

import contract_fixture
import contract_run

ROOT = pathlib.Path(__file__).resolve().parents[2]
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0)
    opts = parser.parse_args()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", opts.port))
        port = sock.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="paste-contract-") as directory:
        work = pathlib.Path(directory)
        db = work / "test.db"
        contract_fixture.build(str(db))
        contract_run.env_file(work / "test.env", db, port)
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(
                ("DAWN_", "QINIU_", "TENCENT_", "VAULT_", "SECRET_KEY", "ACCESS_TOKEN_")
            )
        }
        env.update(
            DAWNOP_ENV=str(work / "test.env"), TZ="UTC", NO_PROXY="*", no_proxy="*"
        )
        java = shutil.which("java")
        command = [java, "-jar", str(ROOT / "backend-dawn/backend-dawn.jar")]
        log = (work / "server.log").open("wb")
        proc = None
        base = f"http://127.0.0.1:{port}"

        def start():
            p = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT)
            contract_run.wait_health(base, p)
            return p

        def request(
            path="",
            status=200,
            method="GET",
            body=None,
            source=None,
            admin=False,
            data=None,
            headers=None,
        ):
            headers = dict(headers or {})
            if body is not None:
                data = json.dumps(body, ensure_ascii=True).encode()
            if data is not None:
                headers["Content-Type"] = "application/json"
            if source is not None:
                headers["X-Real-IP"] = source
            if admin:
                headers["Authorization"] = f"Bearer {token}"
            req = urllib.request.Request(
                base + "/api/pastes" + urllib.parse.quote(path, safe="/?=&%"),
                data=data,
                headers=headers,
                method=method,
            )
            try:
                with OPENER.open(req, timeout=15) as r:
                    code, raw, hs = r.status, r.read(), r.headers
            except urllib.error.HTTPError as r:
                code, raw, hs = r.code, r.read(), r.headers
            assert code == status, (path, method, code, status, raw[:200])
            parsed = raw.decode() if path.endswith("/raw") else json.loads(raw)
            if code in (429, 503):
                assert int(hs["Retry-After"]) > 0
            return parsed

        def sql(statement, args=()):
            with sqlite3.connect(db, timeout=10) as c:
                return c.execute(statement, args).fetchall()

        def setting(**changes):
            values = request("/admin/settings", admin=True)
            values.update(changes)
            request("/admin/settings", method="PUT", body=values, admin=True)

        def post(text="正文", status=201, source="192.0.2.1", **extra):
            return request(
                status=status,
                method="POST",
                body={"content": text, **extra},
                source=source,
            )

        try:
            proc = start()
            token = contract_run.login(base)
            request("/config")
            for path, method, body in [
                ("/admin", "GET", None),
                ("/admin/settings", "GET", None),
                ("/admin/settings", "PUT", {}),
                ("/admin/stats", "GET", None),
                ("/admin/delete", "POST", {"ids": ["x"]}),
                ("/admin/cleanup", "POST", {}),
                ("/admin/x", "GET", None),
                ("/admin/x/retain", "POST", {}),
            ]:
                request(path, 401, method, body)
            source_text = "# 中文\n\n```viz\nalert(1)\n```\n<script>x</script>\n"
            p = post(source_text, title="Markdown")
            assert len(p["id"]) == 32 and p["content"] == source_text
            assert p["size_bytes"] == len(source_text.encode())
            assert p["expires_at"] - p["created_at"] == 7 * 86400
            public_view = {k: v for k, v in p.items() if k != "delete_token"}
            assert len(p["delete_token"]) == 32
            assert request("/" + p["id"]) == public_view
            assert request("/" + p["id"] + "/raw") == source_text
            listing = request("?q=中文")
            assert request("?q=script")["total"] == 1
            assert request("?q=viz")["total"] == 1
            assert request("?q=%22%20OR%20script")["total"] == 0
            assert listing["total"] == 1 and "content" not in listing["items"][0]
            assert set(p) == {
                "id",
                "title",
                "content",
                "created_at",
                "expires_at",
                "size_bytes",
                "format",
                "language",
                "visibility",
                "burn_after_read",
                "delete_token",
            }
            assert (p["format"], p["language"], p["visibility"]) == (
                "markdown",
                None,
                "public",
            )
            assert p["burn_after_read"] is False
            for body in (
                {},
                {"content": "  \n"},
                {"content": "a\x00b"},
                {"content": "x", "days": 0},
                {"content": "x", "days": 8},
                {"content": "x", "title": "😀" * 121},
                {"content": False},
                {"content": "x", "days": 1.0},
            ):
                request(status=422, method="POST", body=body)
            post("x", status=400, source="localhost")
            post("x", status=400, source="127.1")
            request(status=400, method="POST", data=b'{"content":"\xff"}')
            setting(max_bytes=6)
            post("你好", source="192.0.2.2")
            post("你好a", 413, "192.0.2.2")
            setting(max_bytes=262144)
            post("x" * 262144, source="192.0.2.3")
            post("x" * 262145, 413, "192.0.2.3")
            for _ in range(5):
                post(source="192.0.2.10")
            # Keep this boundary check deterministic if the run straddles a UTC minute.
            sql(
                "update paste_budgets set minute=?,minute_count=5 where source!='global' and count=5",
                (int(time.time()) // 60,),
            )
            post(status=429, source="192.0.2.10")
            # Persisted minute window is pinned, not dependent on crossing a wall-clock minute.
            setting(source_minute=60, source_day=2)
            d = post(source="192.0.2.20")
            post(source="192.0.2.20")
            request("/admin/delete", method="POST", body={"ids": [d["id"]]}, admin=True)
            post(status=429, source="192.0.2.20")
            proc.terminate()
            proc.wait(timeout=10)
            proc = start()
            post(status=429, source="192.0.2.20")
            # IPv6 /64 and IPv4 mapped literals share each respective budget.
            post(source="2001:db8:1:2::1")
            post(source="2001:0db8:1:2::ffff")
            post(status=429, source="2001:db8:1:2::2")
            post(source="192.0.2.21")
            post(source="::ffff:192.0.2.21")
            post(status=429, source="192.0.2.21")
            setting(source_day=30, source_day_bytes=6)
            post("你好", source="192.0.2.22")
            post("a", 429, "192.0.2.22")
            setting(source_day_bytes=2097152, global_day=1)
            post(status=503, source="192.0.2.99")
            setting(global_day=1000, global_day_bytes=1)
            post(status=503, source="192.0.2.99")
            setting(global_day_bytes=10485760, stored_count=1)
            post(status=503, source="192.0.2.99")
            setting(stored_count=20000, stored_bytes=1)
            post(status=503, source="192.0.2.99")
            assert request("/" + p["id"])["content"] == source_text
            setting(stored_bytes=104857600, source_day=3)

            def concurrent_post(_):
                try:
                    return post(source="192.0.2.30")["id"]
                except AssertionError as e:
                    assert e.args[0][2] == 429, e
                    return None

            with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
                accepted = list(pool.map(concurrent_post, range(10)))
            assert sum(v is not None for v in accepted) == 3, accepted
            counters = sql(
                "select source,count,bytes from paste_budgets where source!='global'"
            )
            assert all(len(row[0]) == 64 for row in counters)
            # Public expiry applies before physical cleanup; admin can inspect and retain.
            sql("update pastes set expires_at=0 where id=?", (p["id"],))
            request("/" + p["id"], 404)
            request("/" + p["id"] + "/raw", 404)
            assert request("?q=中文")["total"] == 0
            assert request("/admin/" + p["id"], admin=True)["content"] == source_text
            request("/admin/" + p["id"] + "/retain", method="POST", admin=True)
            assert request("/" + p["id"])["expires_at"] is None
            request("/admin/delete", method="POST", body={"ids": [p["id"]]}, admin=True)
            request("/" + p["id"], 404)
            bad = request("/admin/settings", admin=True)
            bad["global_day"] = False
            request("/admin/settings", 422, "PUT", bad, admin=True)
            assert request("/admin/settings", admin=True)["global_day"] == 1000
            bad = request("/admin/settings", admin=True)
            del bad["max_bytes"]
            bad["unknown"] = 1
            request("/admin/settings", 422, "PUT", bad, admin=True)
            request("/admin/delete", 422, "POST", {"ids": []}, admin=True)
            request("/admin/delete", 422, "POST", {"ids": ["missing", 1]}, admin=True)
            assert request("/admin?status=expired", admin=True)["total"] == 0
            assert request("/admin?status=permanent", admin=True)["total"] == 0
            # The timer CLI has no HTTP dependency and must preserve live records and daily quotas.
            sql(
                "update pastes set expires_at=0 where id=?",
                (accepted[0] or next(v for v in accepted if v),),
            )
            before = len(sql("select * from paste_budgets"))
            result = subprocess.run(
                command + ["--cleanup-pastes"], env=env, capture_output=True, timeout=20
            )
            assert result.returncode == 0, result.stderr.decode()
            assert not sql("select id from pastes where expires_at<=0")
            assert len(sql("select * from paste_budgets")) == before
            post(status=429, source="192.0.2.30")
            setting(source_day=100, source_minute=60)
            s = "192.0.2.50"
            # Formats, languages, visibility, lifetimes.
            c = post(
                "print(1)\n",
                format="code",
                language="python",
                visibility="unlisted",
                expires_in=3600,
                source=s,
            )
            assert (c["format"], c["language"], c["visibility"]) == (
                "code",
                "python",
                "unlisted",
            )
            assert c["expires_at"] - c["created_at"] == 3600
            assert request("/" + c["id"])["content"] == "print(1)\n"
            assert request("?q=print")["total"] == 0, "unlisted must not be searchable"
            assert request("?format=code")["total"] == 0
            assert request("/admin?visibility=unlisted", admin=True)["total"] == 1
            assert request("/admin?format=code&burn=0", admin=True)["total"] == 1
            t = post(
                "plain\n", format="text", language=None, expires_in=2592000, source=s
            )
            assert t["language"] is None and request("?format=text")["total"] == 1
            assert request("?format=markdown")["total"] >= 1
            request("?format=pdf", 422)
            request("/admin?visibility=x", 422, admin=True)
            request("/admin?burn=2", 422, admin=True)
            for body in (
                {"format": "pdf"},
                {"format": 1},
                {"format": "text", "language": "python"},
                {"format": "code", "language": "cobol"},
                {"format": "code", "language": 3},
                {"visibility": "secret"},
                {"burn_after_read": "yes"},
                {"expires_in": 5},
                {"expires_in": 3600.0},
                {"expires_in": 3600, "days": 1},
                {"expires_in": 0},
            ):
                request(
                    status=422, method="POST", body={"content": "x", **body}, source=s
                )
            assert request("/config") == {"max_bytes": 262144, "allow_permanent": False}
            setting(allow_permanent=1)
            assert request("/config")["allow_permanent"] is True
            forever = post("keep", expires_in=0, source=s)
            assert forever["expires_at"] is None
            setting(allow_permanent=0)
            request(
                "/admin/settings",
                422,
                "PUT",
                {**request("/admin/settings", admin=True), "max_bytes": 0},
                admin=True,
            )
            # Delete tokens: wrong, missing and unknown ids answer identically.
            d = post("bye", source=s)
            tok = {"X-Paste-Delete-Token": d["delete_token"]}
            nope = request("/" + "0" * 32 + "/delete", 404, "POST", {})
            assert request("/" + d["id"] + "/delete", 404, "POST", {}) == nope
            assert (
                request(
                    "/" + d["id"] + "/delete",
                    404,
                    "POST",
                    {},
                    headers={"X-Paste-Delete-Token": "wrong"},
                )
                == nope
            )
            assert (
                request(
                    "/" + d["id"] + "/delete",
                    404,
                    "POST",
                    {},
                    headers={"X-Paste-Delete-Token": d["delete_token"][::-1]},
                )
                == nope
            )
            request("/" + t["id"] + "/delete", 404, "POST", {}, headers=tok)
            assert request("/" + d["id"] + "/delete", 200, "POST", {}, headers=tok) == {
                "ok": True
            }
            request("/" + d["id"], 404)
            request("/" + d["id"] + "/delete", 404, "POST", {}, headers=tok)
            stored = sql("select delete_token_hash from pastes where id=?", (t["id"],))[
                0
            ][0]
            assert len(stored) == 64 and stored != t["delete_token"]

            def cache_control(path, method="GET", body=None, headers=None):
                hs = dict(headers or {}, **{"X-Real-IP": s})
                data = None
                if body is not None:
                    data = json.dumps(body).encode()
                    hs["Content-Type"] = "application/json"
                req = urllib.request.Request(
                    base + "/api/pastes" + path, data=data, headers=hs, method=method
                )
                with OPENER.open(req, timeout=15) as resp:
                    return resp.headers.get("Cache-Control")

            # Burn after read: hidden from the public list; locked until confirmed; one winner.
            b = post("secret", burn_after_read=True, source=s)
            # One-shot material is never cacheable: the 201 with the delete token, the
            # locked view, the creator's view and raw; ordinary pastes are untouched.
            assert cache_control("", "POST", {"content": "x"}) == "no-store"
            assert cache_control("/" + b["id"]) == "no-store"
            creator = {"X-Paste-Delete-Token": b["delete_token"]}
            assert cache_control("/" + b["id"], headers=creator) == "no-store"
            assert cache_control("/" + b["id"] + "/raw", headers=creator) == "no-store"
            assert cache_control("/" + t["id"]) is None
            assert b["burn_after_read"] is True
            assert request("?q=secret")["total"] == 0
            assert request("/admin?burn=1", admin=True)["total"] == 1
            locked = request("/" + b["id"])
            assert locked["locked"] is True and "content" not in locked
            assert (
                request(
                    "/" + b["id"], headers={"X-Paste-Delete-Token": b["delete_token"]}
                )["content"]
                == "secret"
            )
            assert (
                request(
                    "/" + b["id"] + "?confirm=1",
                    headers={"X-Paste-Delete-Token": b["delete_token"]},
                )["content"]
                == "secret"
            )
            assert request("/admin/" + b["id"], admin=True)["burn_after_read"] is True
            assert sql("select count(*) from pastes where id=?", (b["id"],))[0][0] == 1

            def read_burn(_):
                try:
                    return request("/" + b["id"] + "?confirm=1")["content"]
                except AssertionError as e:
                    assert e.args[0][2] == 404, e
                    return None

            with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
                winners = [v for v in pool.map(read_burn, range(10)) if v]
            assert winners == ["secret"], winners
            request("/" + b["id"] + "?confirm=1", 404)
            assert sql("select count(*) from pastes where id=?", (b["id"],))[0][0] == 0
            # Raw consumes too; the creator's raw read does not.
            r = post("rawburn", burn_after_read=True, source=s)
            assert (
                request(
                    "/" + r["id"] + "/raw",
                    headers={"X-Paste-Delete-Token": r["delete_token"]},
                )
                == "rawburn"
            )
            assert request("/" + r["id"] + "/raw") == "rawburn"
            request("/" + r["id"] + "/raw", 404)
            # An old database gains the columns through --migrate and keeps its rows.
            old = work / "old.db"
            shutil.copy(db, old)
            with sqlite3.connect(old) as oc:
                oc.execute("drop table paste_fts")
                oc.execute("drop table pastes")
                oc.execute(
                    "create table pastes (id text primary key, title text not null, content text not null, created_at integer not null, expires_at integer, size_bytes integer not null)"
                )
                oc.execute(
                    "insert into pastes values ('legacy','L','old body',1,null,8)"
                )
            contract_run.env_file(work / "old.env", old, port)
            old_env = dict(env, DAWNOP_ENV=str(work / "old.env"))
            result = subprocess.run(
                command + ["--migrate"], env=old_env, capture_output=True, timeout=60
            )
            assert result.returncode == 0, result.stderr.decode()
            with sqlite3.connect(old) as oc:
                row = oc.execute(
                    "select format,language,visibility,burn_after_read,delete_token_hash from pastes where id='legacy'"
                ).fetchone()
            assert row == ("markdown", None, "public", 0, None), row
            print(
                "PASS: public Markdown, auth, UTF-8, byte/title/expiry limits, source/global/capacity quotas, IPv6, concurrency, restart, deletion and timer"
            )
        finally:
            if proc is not None and proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)
            log.close()


if __name__ == "__main__":
    main()
