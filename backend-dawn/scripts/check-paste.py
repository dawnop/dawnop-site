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


def within(period, seconds):
    """Sleep past the next UTC `period` boundary unless `seconds` still fit before it.

    The throttle windows are keyed by UTC minute, hour or day, so a burst or a
    pin that straddles a boundary sees a fresh window and a 429 turns into a
    403 (or 200).
    """
    left = period - time.time() % period
    if left < seconds:
        time.sleep(left + 0.2)


def within_minute(seconds):
    within(60, seconds)


def within_hour(seconds):
    within(3600, seconds)


def within_day(seconds):
    within(86400, seconds)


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
                "has_password",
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
            # ---- Password protection ----
            import hashlib
            import hmac as hmac_mod

            def fetch(path, method="GET", body=None, headers=None, source=s):
                hs = dict(headers or {}, **{"X-Real-IP": source})
                data = None
                if body is not None:
                    data = json.dumps(body).encode()
                    hs["Content-Type"] = "application/json"
                req = urllib.request.Request(
                    base + "/api/pastes" + path, data=data, headers=hs, method=method
                )
                try:
                    with OPENER.open(req, timeout=20) as resp:
                        code, raw, rh = resp.status, resp.read(), resp.headers
                except urllib.error.HTTPError as err:
                    code, raw, rh = err.code, err.read(), err.headers
                return code, rh, raw.decode()

            def forged(paste_id, exp, secret=contract_run.CONTRACT_JWT_PHRASE):
                """Re-derive an unlock token independently of the Dawn code."""
                created, h = sql(
                    "select created_at,password_hash from pastes where id=?",
                    (paste_id,),
                )[0]
                key = hmac_mod.new(
                    secret.encode(), b"paste-unlock-key-v1", hashlib.sha256
                ).hexdigest()
                fp = hashlib.sha256(h.encode()).hexdigest()[:16]
                mac = hmac_mod.new(
                    key.encode(),
                    f"{paste_id}:{created}:{fp}:{exp}".encode(),
                    hashlib.sha256,
                ).hexdigest()
                return f"{exp}.{mac}"

            pw_text = "# 加密正文\n\nneedle-in-body\n"
            lk = post(pw_text, title="Locked title", password="hunter22 密码", source=s)
            assert lk["has_password"] is True and "password" not in lk
            assert request("/" + t["id"])["has_password"] is False
            stored = sql("select password_hash from pastes where id=?", (lk["id"],))[0][
                0
            ]
            assert stored.startswith("$2a$10$") and len(stored) == 60
            assert "hunter22" not in stored
            # Locked view: metadata only, never the body, never cacheable.
            code, rh, raw = fetch("/" + lk["id"])
            view = json.loads(raw)
            assert code == 200 and rh["Cache-Control"] == "no-store"
            assert view["locked_by_password"] is True and "content" not in view
            assert view["title"] == "Locked title" and view["has_password"] is True
            assert "needle" not in raw
            code, rh, raw = fetch("/" + lk["id"] + "/raw")
            assert code == 403 and rh["Cache-Control"] == "no-store"
            assert "needle" not in raw
            # Listing and search show the title and metadata, never the body or summary.
            found = request("?q=Locked%20title")
            assert found["total"] == 1 and found["items"][0]["has_password"] is True
            assert found["items"][0]["summary"] == ""
            assert request("?q=needle-in-body")["total"] == 0
            assert request("?q=needle")["total"] == 0
            listing_text = json.dumps(request(""))
            assert "needle" not in listing_text
            admin_view = request("/admin/" + lk["id"], admin=True)
            assert (
                admin_view["content"] == pw_text and admin_view["has_password"] is True
            )
            assert request("/admin?q=needle", admin=True)["total"] == 1
            # Wrong password, unknown id and unprotected paste: one identical refusal.
            src = "198.51.100.7"
            refusals = {
                fetch(
                    "/" + i + "/unlock", "POST", {"password": "wrong-guess"}, source=src
                )[::2]
                for i in (lk["id"], "0" * 32, t["id"])
            }
            assert len(refusals) == 1, refusals
            assert next(iter(refusals))[0] == 403
            for body in (
                {},
                {"password": 5},
                {"password": ""},
                {"password": "x" * 129},
            ):
                code, rh, _ = fetch(
                    "/" + lk["id"] + "/unlock", "POST", body, source=src
                )
                assert code == 422 and rh["Cache-Control"] == "no-store"
            # The right password: a short-lived token that opens exactly this paste.
            code, rh, raw = fetch(
                "/" + lk["id"] + "/unlock",
                "POST",
                {"password": "hunter22 密码"},
                source="198.51.100.8",
            )
            grant = json.loads(raw)
            assert code == 200 and rh["Cache-Control"] == "no-store"
            assert set(grant) == {"unlock_token", "expires_at"}
            assert 3590 <= grant["expires_at"] - int(time.time()) <= 3601
            ut = {"X-Paste-Unlock": grant["unlock_token"]}
            code, rh, raw = fetch("/" + lk["id"], headers=ut)
            assert code == 200 and rh["Cache-Control"] == "no-store"
            assert json.loads(raw)["content"] == pw_text
            code, rh, raw = fetch("/" + lk["id"] + "/raw", headers=ut)
            assert code == 200 and raw == pw_text and rh["Cache-Control"] == "no-store"
            # The token travels in a header only: a query parameter does nothing.
            q = urllib.parse.quote(grant["unlock_token"])
            assert json.loads(fetch("/" + lk["id"] + "?unlock=" + q)[2])[
                "locked_by_password"
            ]
            # Not valid for another protected paste, and tampering or expiry is refused.
            other = post("other body", password="another-pass", source=s)
            assert json.loads(fetch("/" + other["id"], headers=ut)[2])[
                "locked_by_password"
            ]
            exp = int(grant["unlock_token"].split(".")[0])
            assert grant["unlock_token"] == forged(lk["id"], exp), "token format"
            for bad in (
                forged(lk["id"], int(time.time()) - 5),
                forged(lk["id"], exp, secret="not the secret"),
                grant["unlock_token"][:-1]
                + ("0" if grant["unlock_token"][-1] != "0" else "1"),
                f"{exp + 1}." + grant["unlock_token"].split(".")[1],
                f"0{exp}." + grant["unlock_token"].split(".")[1],
                f"+{exp}." + grant["unlock_token"].split(".")[1],
                "junk",
                "",
            ):
                code, _, raw = fetch("/" + lk["id"], headers={"X-Paste-Unlock": bad})
                assert code == 200 and json.loads(raw)["locked_by_password"] is True, (
                    bad
                )
            assert (
                fetch(
                    "/" + lk["id"],
                    headers={
                        "X-Paste-Unlock": ut["X-Paste-Unlock"],
                        "X-Paste-Delete-Token": "x",
                    },
                )[0]
                == 200
            )
            # Changing the stored hash (a password change) kills outstanding tokens.
            good = forged(lk["id"], int(time.time()) + 600)
            assert (
                json.loads(fetch("/" + lk["id"], headers={"X-Paste-Unlock": good})[2])[
                    "content"
                ]
                == pw_text
            )
            sql(
                "update pastes set password_hash=? where id=?",
                (stored[:-1] + ("a" if stored[-1] != "a" else "b"), lk["id"]),
            )
            assert json.loads(
                fetch("/" + lk["id"], headers={"X-Paste-Unlock": good})[2]
            )["locked_by_password"]
            sql("update pastes set password_hash=? where id=?", (stored, lk["id"]))
            assert (
                json.loads(fetch("/" + lk["id"], headers={"X-Paste-Unlock": good})[2])[
                    "content"
                ]
                == pw_text
            )
            # The creator reads without a password, and deletes without one.
            creator = {"X-Paste-Delete-Token": lk["delete_token"]}
            assert (
                json.loads(fetch("/" + lk["id"], headers=creator)[2])["content"]
                == pw_text
            )
            assert fetch("/" + lk["id"] + "/raw", headers=creator)[2] == pw_text
            code, _, _ = fetch(
                "/" + other["id"] + "/delete",
                "POST",
                {},
                headers={"X-Paste-Delete-Token": other["delete_token"]},
            )
            assert code == 200
            request("/" + other["id"], 404)
            # Password + unlisted: out of the list, still protected, still unlockable.
            uu = post(
                "unl needle2",
                title="Hidden",
                password="pass-unl",
                visibility="unlisted",
                source=s,
            )
            assert request("?q=Hidden")["total"] == 0
            assert json.loads(fetch("/" + uu["id"])[2])["locked_by_password"]
            assert request("/admin/" + uu["id"], admin=True)["visibility"] == "unlisted"
            # Password + burn after read: unlocking does not consume; the confirmed read does, once.
            pb = post(
                "burn needle3",
                title="PB",
                password="pass-burn",
                burn_after_read=True,
                source=s,
            )
            assert json.loads(fetch("/" + pb["id"] + "?confirm=1")[2])[
                "locked_by_password"
            ]
            assert sql("select count(*) from pastes where id=?", (pb["id"],))[0][0] == 1
            grant = json.loads(
                fetch(
                    "/" + pb["id"] + "/unlock",
                    "POST",
                    {"password": "pass-burn"},
                    source="198.51.100.9",
                )[2]
            )
            ub = {"X-Paste-Unlock": grant["unlock_token"]}
            assert sql("select count(*) from pastes where id=?", (pb["id"],))[0][0] == 1
            held = json.loads(fetch("/" + pb["id"], headers=ub)[2])
            assert held["locked"] is True and "content" not in held
            assert (
                json.loads(
                    fetch(
                        "/" + pb["id"],
                        headers={"X-Paste-Delete-Token": pb["delete_token"]},
                    )[2]
                )["content"]
                == "burn needle3"
            )
            assert sql("select count(*) from pastes where id=?", (pb["id"],))[0][0] == 1
            assert (
                json.loads(fetch("/" + pb["id"] + "?confirm=1", headers=ub)[2])[
                    "content"
                ]
                == "burn needle3"
            )
            assert sql("select count(*) from pastes where id=?", (pb["id"],))[0][0] == 0
            assert fetch("/" + pb["id"] + "?confirm=1", headers=ub)[0] == 404
            assert (
                fetch(
                    "/" + pb["id"] + "/unlock",
                    "POST",
                    {"password": "pass-burn"},
                    source="198.51.100.9",
                )[0]
                == 403
            )
            # Bad passwords at creation.
            for bad in ("abc", "abcde", "x" * 129, "ab\ncd", 5):
                post("x", status=422, password=bad, source=s)
            assert post("x", password=None, source=s)["has_password"] is False
            # Guessing is throttled per (paste, source), before bcrypt, and survives a restart.
            guess_src = "203.0.113.5"
            within_minute(20)
            within_day(30)
            codes = [
                fetch(
                    "/" + lk["id"] + "/unlock",
                    "POST",
                    {"password": f"guess-{i}"},
                    source=guess_src,
                )[0]
                for i in range(7)
            ]
            assert codes == [403] * 5 + [429] * 2, codes
            code, rh, raw = fetch(
                "/" + lk["id"] + "/unlock",
                "POST",
                {"password": "hunter22 密码"},
                source=guess_src,
            )
            assert (
                code == 429
                and 0 < int(rh["Retry-After"]) <= 60
                and rh["Cache-Control"] == "no-store"
            )
            assert (
                fetch(
                    "/" + lk["id"] + "/unlock",
                    "POST",
                    {"password": "hunter22 密码"},
                    source="203.0.113.6",
                )[0]
                == 200
            )
            ghosts = [
                fetch(
                    "/" + "f" * 32 + "/unlock",
                    "POST",
                    {"password": "guess-x"},
                    source="203.0.113.7",
                )[0]
                for _ in range(6)
            ]
            assert ghosts == [403] * 5 + [429], "unknown ids are throttled the same way"
            # The minute window is exact-match: pinning it does not help if the
            # request after the restart lands in the next minute, so leave room
            # for the restart first, then pin.
            within_minute(30)
            sql(
                "update paste_budgets set minute=? where source like 'unlock-p:%' and minute_count>=5",
                (int(time.time()) // 60,),
            )
            proc.terminate()
            proc.wait(timeout=10)
            proc = start()
            code, _rh, raw = fetch(
                "/" + lk["id"] + "/unlock",
                "POST",
                {"password": "hunter22 密码"},
                source=guess_src,
            )
            assert code == 429, (code, raw)
            # The daily ceiling is a separate counter from the minute one.
            sql(
                "update paste_budgets set minute=0,minute_count=0,count=20 where source like 'unlock-p:%'"
            )
            code, rh, _ = fetch(
                "/" + lk["id"] + "/unlock",
                "POST",
                {"password": "hunter22 密码"},
                source=guess_src,
            )
            assert code == 429 and int(rh["Retry-After"]) > 60
            sql("delete from paste_budgets where source like 'unlock-%'")
            # Distributed guessing: wrong guesses on one paste from many sources cool that
            # paste down for the hour, right passwords included, and nothing else.
            within_hour(30)
            cd = post("cooling body", password="cooldown-pw", source=s)
            cd2 = post("other body", password="cooldown-pw", source=s)
            for i in range(5):
                code = fetch(
                    "/" + cd["id"] + "/unlock",
                    "POST",
                    {"password": f"wrong-{i}"},
                    source=f"198.18.0.{i + 1}",
                )[0]
                assert code == 403
            sql("update paste_budgets set count=20 where source like 'unlock-f:%'")
            code, rh, _ = fetch(
                "/" + cd["id"] + "/unlock",
                "POST",
                {"password": "cooldown-pw"},
                source="198.18.0.200",
            )
            assert code == 429 and 0 < int(rh["Retry-After"]) <= 3600, (code, rh)
            assert rh["Cache-Control"] == "no-store"
            assert (
                fetch(
                    "/" + cd2["id"] + "/unlock",
                    "POST",
                    {"password": "cooldown-pw"},
                    source="198.18.0.200",
                )[0]
                == 200
            )
            creator_cd = {"X-Paste-Delete-Token": cd["delete_token"]}
            assert json.loads(fetch("/" + cd["id"], headers=creator_cd)[2])[
                "content"
            ] == ("cooling body")
            sql("delete from paste_budgets where source like 'unlock-%'")
            # Right passwords do not use up the failure budgets.
            for i in range(30):
                assert (
                    fetch(
                        "/" + cd2["id"] + "/unlock",
                        "POST",
                        {"password": "cooldown-pw"},
                        source=f"198.19.0.{i + 1}",
                    )[0]
                    == 200
                )
            assert (
                sql(
                    "select coalesce(sum(count),0) from paste_budgets where source like 'unlock-f:%' or source='unlock-g'"
                )[0][0]
                == 0
            )
            # A tripped global fuse never refuses a right password: guesses at nothing get
            # the usual 403, honest readers of a paste that is not itself cooling get in.
            within_day(30)
            sql("delete from paste_budgets where source='unlock-g'")
            sql(
                "insert into paste_budgets(day,source,count,bytes,minute,minute_count) values(?,?,?,?,?,?)",
                (
                    int(time.time()) // 86400,
                    "unlock-g",
                    600,
                    0,
                    int(time.time()) // 60,
                    600,
                ),
            )
            assert (
                fetch(
                    "/" + "e" * 32 + "/unlock",
                    "POST",
                    {"password": "x-guess"},
                    source="203.0.113.99",
                )[0]
                == 403
            )
            assert (
                fetch(
                    "/" + lk["id"] + "/unlock",
                    "POST",
                    {"password": "hunter22 密码"},
                    source="203.0.113.98",
                )[0]
                == 200
            )
            sql("delete from paste_budgets where source like 'unlock-%'")
            # Admin deletes a protected paste without any password.
            request(
                "/admin/delete",
                method="POST",
                body={"ids": [lk["id"], uu["id"]]},
                admin=True,
            )
            request("/" + lk["id"], 404)
            assert (
                fetch(
                    "/" + lk["id"] + "/unlock",
                    "POST",
                    {"password": "hunter22 密码"},
                    source="203.0.113.10",
                )[0]
                == 403
            )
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
                    "select format,language,visibility,burn_after_read,delete_token_hash,password_hash from pastes where id='legacy'"
                ).fetchone()
            assert row == ("markdown", None, "public", 0, None, None), row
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
