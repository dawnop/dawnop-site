#!/usr/bin/env python3
"""Exercise chat long polling and its admission budgets against an isolated JVM.

What the golden contract cannot own, because it needs real time or real
concurrency: a posted message wakes a parked reader promptly, no wake-up is lost
between a reader's first look and its wait, waiter caps bite and release, and
every budget tier lets through exactly its limit when many requests race; and for
attachments, the slot budget and the stored-bytes ceiling hold under concurrency,
and the cleanup run is idempotent and finishes after being killed half way.
"""

import argparse
import concurrent.futures
import json
import os
import pathlib
import random
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

import contract_fixture
import contract_qiniu
import contract_qiniu_fake
import contract_run
import prepare_k2_sqlite

ROOT = pathlib.Path(__file__).resolve().parents[2]
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# A post must reach a parked reader within this many seconds (design: 1.5 s,
# of which 0.15 s is the deliberate coalescing pause).
WAKE_BUDGET_S = 1.5
RACE_TRIALS = 12


def within(period, seconds):
    """Sleep past the next UTC `period` boundary unless `seconds` still fit before it.

    Minute and day budgets are keyed by the UTC minute or day, so a burst that
    straddles a boundary sees a fresh window and one request too many gets in.
    """
    left = period - time.time() % period
    if left < seconds:
        time.sleep(left + 0.2)


def member(n):
    """A valid 43-character member key for member number n."""
    return f"{n:043d}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--native-binary", type=pathlib.Path)
    opts = parser.parse_args()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", opts.port))
        port = sock.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="chat-contract-") as directory:
        work = pathlib.Path(directory)
        db = work / "test.db"
        contract_fixture.build(str(db))
        # The fake bucket stands in for the object store: slots only sign locally, but the
        # cleanup check has objects to delete.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            fake_port = sock.getsockname()[1]
        fake_base = f"http://127.0.0.1:{fake_port}"
        fake = contract_qiniu_fake.serve(fake_port)
        contract_run.env_file(work / "test.env", db, port, fake_qiniu=fake_base)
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
        if opts.native_binary is not None:
            binary = opts.native_binary.resolve()
            command = [str(binary)]
            sqlite_dir = prepare_k2_sqlite.ensure_sqlite_dir(binary)
            if sqlite_dir is not None:
                existing = env.get("LD_LIBRARY_PATH", "")
                env["LD_LIBRARY_PATH"] = (
                    f"{sqlite_dir}:{existing}" if existing else str(sqlite_dir)
                )
        else:
            command = [
                shutil.which("java"),
                "-jar",
                str(ROOT / "backend-dawn/backend-dawn.jar"),
            ]
        log = (work / "server.log").open("wb")
        base = f"http://127.0.0.1:{port}"
        proc = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            contract_run.wait_health(base, proc)
            Checks(base, db, contract_run.login(base), fake_base, command, env).run()
        except Exception:
            log.flush()
            tail = (work / "server.log").read_text(errors="replace").splitlines()[-60:]
            print("--- server.log tail ---\n" + "\n".join(tail), file=sys.stderr)
            raise
        finally:
            fake.shutdown()
            fake.server_close()
            if proc.poll() is None:
                proc.terminate()
                rc = proc.wait(timeout=15)
                if opts.native_binary is not None and rc != 0:
                    raise AssertionError(f"native daemon exited {rc} on SIGTERM")
            log.close()


class Checks:
    def __init__(self, base, db, token, fake_base, command, env):
        self.base = base
        self.db = db
        self.token = token
        self.fake_base = fake_base
        self.command = command
        self.env = env
        self.seq = 0
        self.lock = threading.Lock()

    # ---- plumbing ----

    def call(self, method, path, body=None, source=None, key=None, headers=None):
        """(status, parsed body, response headers); never raises on an HTTP error."""
        hs = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=True).encode()
            hs["Content-Type"] = "application/json"
        if source is not None:
            hs["X-Real-IP"] = source
        if key is not None:
            hs["X-Chat-Key"] = key
        req = urllib.request.Request(
            self.base + "/api/chat" + path, data=data, headers=hs, method=method
        )
        try:
            with OPENER.open(req, timeout=40) as r:
                code, raw, rh = r.status, r.read(), r.headers
        except urllib.error.HTTPError as r:
            code, raw, rh = r.code, r.read(), r.headers
        return code, json.loads(raw), rh

    def admin(self, method, path, body=None):
        return self.call(
            method,
            "/admin" + path,
            {} if body is None and method != "GET" else body,
            headers={"Authorization": f"Bearer {self.token}"},
        )

    def sql(self, statement, args=()):
        with sqlite3.connect(self.db, timeout=10) as c:
            return c.execute(statement, args).fetchall()

    def setting(self, **changes):
        for k, v in changes.items():
            self.sql(
                "insert into chat_settings(key,value) values(?,?) on conflict(key) do update set value=excluded.value",
                (k, v),
            )

    def fresh(self, **settings):
        """Reset the counters and loosen every budget, then apply `settings`."""
        self.sql("delete from chat_budgets where day>0")
        self.sql("delete from chat_settings")
        self.sql("update chat_rooms set slowmode_s=0, state='open'")
        loose = dict(
            source_minute=120, room_minute=1200, global_minute=3000, source_day=20000
        )
        loose.update(settings)
        self.setting(**loose)

    def unique(self, label):
        with self.lock:
            self.seq += 1
            return f"{label} {self.seq}"

    def post(self, source, who, label="m", room="board"):
        return self.call(
            "POST",
            f"/rooms/{room}/messages",
            {"nick": "t", "body": self.unique(label)},
            source=source,
            key=member(who),
        )

    @staticmethod
    def background(fn, *args):
        """Run fn(*args) on a thread; (thread, holder) where holder["r"] is its result."""
        holder = {}
        t = threading.Thread(target=lambda: holder.update(r=fn(*args)))
        t.start()
        return t, holder

    def cursor(self, room="board", token=None):
        return self.call(
            "GET",
            f"/rooms/{room}/messages?limit=1",
            headers={"X-Room-Token": token} if token else None,
        )[1]["cursor"]

    def poll(self, after, wait, source="192.0.2.200", room="board", token=None):
        t0 = time.time()
        code, body, _ = self.call(
            "GET",
            f"/rooms/{room}/messages?after={after}&wait={wait}",
            source=source,
            headers={"X-Room-Token": token} if token else None,
        )
        return code, body, time.time() - t0

    # ---- scenarios ----

    def run(self):
        # No room is built in: every check below works in the one created here.
        code, body, _ = self.admin(
            "POST", "/rooms", {"slug": "board", "name": "board", "listed": True}
        )
        assert code == 201, body
        self.fresh()
        self.wake_latency()
        self.no_lost_wakeup()
        self.timeout_returns_empty()
        self.waiter_caps()
        self.admin_wakes()
        self.budget_tiers()
        self.password_rooms()
        self.attachment_slot_budget()
        self.attachment_stored_ceiling()
        self.attachment_cleanup_survives_a_kill()
        self.attachment_complete_twins()
        print(
            "PASS: long-poll wake latency and lost-wakeup race, waiter caps, admin changes waking readers, exactly-N admission per budget tier, password rooms (join tiers, eviction wake-ups and the eviction race), and attachments (slot budget, stored ceiling, concurrent complete twins, idempotent and kill-safe cleanup)"
        )

    def wake_latency(self):
        latencies = []
        for _ in range(3):
            after = self.cursor()
            t, out = self.background(self.poll, after, 20)
            time.sleep(0.7)
            sent = time.time()
            code, posted, _ = self.post("192.0.2.10", 1)
            assert code == 201, (code, posted)
            t.join(30)
            code, body, _took = out["r"]
            latency = time.time() - sent
            assert code == 200 and body["waited"] is True, body
            assert [m["id"] for m in body["items"]] == [posted["message"]["id"]], body
            assert body["cursor"] == posted["cursor"]
            assert latency < WAKE_BUDGET_S, f"woke after {latency:.2f}s"
            latencies.append(latency)
            time.sleep(0.2)
        print("wake latency (s):", ", ".join(f"{x:.2f}" for x in latencies))

    def no_lost_wakeup(self):
        """A post racing the reader's first look must still end its wait at once.

        The wait is 5 s: a wake-up lost between the reader's read and its wait
        would show up as a 5 s stall, far above the bound asserted here.
        """
        worst = 0.0
        for i in range(RACE_TRIALS):
            after = self.cursor()
            delay = random.uniform(0, 0.08)
            reader, got = self.background(self.poll, after, 5)
            poster, sent = self.background(self.delayed_post, delay)
            for t in (reader, poster):
                t.join(30)
            out = {"r": got["r"], "p": sent["r"]}
            code, body, took = out["r"]
            assert out["p"][0] == 201, out["p"]
            assert code == 200 and len(body["items"]) == 1, (i, body)
            assert took < WAKE_BUDGET_S + 0.5, f"trial {i} waited {took:.2f}s"
            worst = max(worst, took)
            time.sleep(0.05)
        print(f"race: {RACE_TRIALS} trials, slowest {worst:.2f}s")

    def parked_until(self, act, room="board", wait=20, token=None):
        """Park a reader, run `act()` after a beat, return (reader result, seconds after act)."""
        after = self.cursor(room, token)
        t, out = self.background(self.poll, after, wait, "192.0.2.201", room, token)
        time.sleep(0.6)
        sent = time.time()
        acted = act()
        t.join(30)
        code, body, _took = out["r"]
        latency = time.time() - sent
        assert latency < WAKE_BUDGET_S, f"woke after {latency:.2f}s"
        return code, body, acted

    def admin_wakes(self):
        """Every admin change that alters what readers see ends their wait promptly."""
        self.fresh()
        _, posted, _ = self.post("192.0.2.20", 20, "to delete")
        target = posted["message"]["id"]
        # a recall arrives as a tombstone
        code, body, acted = self.parked_until(
            lambda: self.admin("POST", "/messages/recall", {"ids": [target]})
        )
        assert acted[0] == 200 and acted[1] == {"recalled": 1}, acted
        assert code == 200 and body["waited"] is True, body
        (item,) = body["items"]
        assert item["id"] == target and item["deleted"] is True and item["body"] == ""
        assert "removed_body" not in item, item
        # a deletion arrives as a body-less gone marker
        code, body, acted = self.parked_until(
            lambda: self.admin("POST", "/messages/delete", {"ids": [target]})
        )
        assert acted[0] == 200 and acted[1] == {"deleted": 1}, acted
        assert code == 200 and body["waited"] is True, body
        (item,) = body["items"]
        assert set(item) == {"id", "seq", "gone"} and item["id"] == target, item
        # the administrator speaking
        code, body, acted = self.parked_until(
            lambda: self.admin("POST", "/rooms/1/messages", {"body": "公告"})
        )
        assert acted[0] == 201, acted
        assert [(m["kind"], m["nick"], m["body"]) for m in body["items"]] == [
            ("admin", "站长", "公告")
        ], body
        # locking changes the room object although no row changed
        code, body, acted = self.parked_until(
            lambda: self.admin("POST", "/rooms/1/lock")
        )
        assert acted[0] == 200, acted
        assert body["items"] == [] and body["room"]["state"] == "locked", body
        assert body["cursor"] > 0
        code, body, acted = self.parked_until(
            lambda: self.admin("POST", "/rooms/1/unlock")
        )
        assert body["room"]["state"] == "open", body
        # slow mode edits ride the same answer
        code, body, acted = self.parked_until(
            lambda: self.admin("PUT", "/rooms/1", {"name": "留言板 2"})
        )
        assert body["room"]["name"] == "留言板 2", body
        # a full purge tells readers to reload
        code, body, acted = self.parked_until(
            lambda: self.admin("POST", "/rooms/1/purge", {})
        )
        assert body["reset"] is True and body["items"] == [], body
        # a banned-and-deleted source disappears from the room it was reading
        _, first, _ = self.post("192.0.2.21", 21, "spam")
        code, body, acted = self.parked_until(
            lambda: self.admin(
                "POST",
                "/bans",
                {
                    "message_id": first["message"]["id"],
                    "scope": "source",
                    "room": "all",
                    "delete_recent": True,
                },
            )
        )
        assert acted[0] == 201 and acted[1]["deleted"] == 1, acted
        assert [set(m) for m in body["items"]] == [{"id", "seq", "gone"}], body
        assert self.post("192.0.2.21", 22, "again")[0] == 403
        ban_id = acted[1]["id"]
        assert self.admin("POST", "/bans/delete", {"ids": [ban_id]})[1] == {
            "deleted": 1
        }
        # deleting the room ends the readers' wait with a plain 401
        made = self.admin(
            "POST", "/rooms", {"slug": "scratch-room", "name": "x", "slowmode_s": 0}
        )
        assert made[0] == 201, made
        code, body, acted = self.parked_until(
            lambda: self.admin("POST", f"/rooms/{made[1]['id']}/delete"),
            room="scratch-room",
        )
        assert code == 401, (code, body)
        # settings written through the API take effect on the next request
        assert self.admin("GET", "/settings")[1]["max_waiters"] == 300
        self.admin(
            "PUT", "/settings", {**self.admin("GET", "/settings")[1], "max_waiters": 0}
        )
        assert self.poll(self.cursor(), 3, "192.0.2.202")[1]["retry_ms"] == 5000
        self.admin(
            "PUT",
            "/settings",
            {**self.admin("GET", "/settings")[1], "max_waiters": 300},
        )
        stats = self.admin("GET", "/stats")[1]
        assert stats["rooms"] == 1 and stats["waiters"] == 0, stats

    def delayed_post(self, delay):
        time.sleep(delay)
        return self.post("192.0.2.11", 2)

    def timeout_returns_empty(self):
        after = self.cursor()
        code, body, took = self.poll(after, 2)
        assert code == 200 and body["items"] == [] and body["waited"] is True, body
        assert body["cursor"] == after and body["retry_ms"] == 0
        assert 1.8 <= took < 3.5, took
        # wait is only meaningful for an incremental read.
        code, body, _ = self.call("GET", "/rooms/board/messages?wait=3")
        assert code == 200 and body["waited"] is False and body["retry_ms"] == 0, body

    def parked(self, sources, wait, stagger=0.25):
        """Start one poll per source (staggered so arrival order is known); results in order."""
        after = self.cursor()
        results = [None] * len(sources)

        def go(i, s):
            results[i] = self.poll(after, wait, source=s)

        ts = []
        for i, s in enumerate(sources):
            t = threading.Thread(target=go, args=(i, s))
            t.start()
            ts.append(t)
            time.sleep(stagger)
        for t in ts:
            t.join(60)
        return results

    def waiter_caps(self):
        # Per source: the third waiter from one address is not parked.
        self.fresh(max_waiters=300, max_waiters_per_source=2)
        same = ["192.0.2.50"] * 3
        a, b, c = self.parked(same, 3)
        for r in (a, b):
            assert r[0] == 200 and r[1]["waited"] is True and r[2] >= 2.5, r
        assert c[0] == 200 and c[1]["waited"] is False, c
        assert c[1]["retry_ms"] == 5000 and c[1]["items"] == [] and c[2] < 1.0, c
        # Slots came back: the same source can park again.
        r = self.poll(self.cursor(), 1, source="192.0.2.50")
        assert r[1]["waited"] is True, r
        # Global: two waiters in total, from different addresses.
        self.fresh(max_waiters=2, max_waiters_per_source=6)
        a, b, c = self.parked(["192.0.2.51", "192.0.2.52", "192.0.2.53"], 3)
        assert a[1]["waited"] and b[1]["waited"], (a, b)
        assert c[1]["waited"] is False and c[1]["retry_ms"] == 5000 and c[2] < 1.0, c
        r = self.poll(self.cursor(), 1, source="192.0.2.53")
        assert r[1]["waited"] is True, r
        # Switched off: nobody parks, and the client is told when to come back.
        self.fresh(max_waiters=0)
        r = self.poll(self.cursor(), 3, source="192.0.2.54")
        assert r[1]["waited"] is False and r[1]["retry_ms"] == 5000 and r[2] < 1.0, r
        # A shorter server-side maximum caps the requested wait.
        self.fresh(max_wait_s=1)
        r = self.poll(self.cursor(), 20, source="192.0.2.55")
        assert r[1]["waited"] is True and 0.8 <= r[2] < 2.5, r
        # An immediate answer never takes a slot: with a limit of one, a poll that
        # has news returns at once even while another waiter is parked.
        self.fresh(max_waiters=1, max_waiters_per_source=1)
        after = self.cursor()
        out = {}
        parked = threading.Thread(
            target=lambda: out.update(r=self.poll(after, 5, "192.0.2.56"))
        )
        parked.start()
        time.sleep(0.4)
        r = self.poll(0, 5, source="192.0.2.57")
        assert r[1]["waited"] is False and r[1]["retry_ms"] == 0 and r[2] < 1.0, r
        assert self.post("192.0.2.58", 3)[0] == 201
        parked.join(30)
        assert out["r"][1]["waited"] is True and len(out["r"][1]["items"]) == 1, out

    def race(self, requests, fire):
        """Run `fire(i)` for i in range(requests) at once; count the statuses."""
        with concurrent.futures.ThreadPoolExecutor(max_workers=requests) as pool:
            results = list(pool.map(fire, range(requests)))
        counts = {}
        for code, _body, _ in results:
            counts[code] = counts.get(code, 0) + 1
        return counts, results

    def budget_tiers(self):
        n = 24
        # source per minute: one address, many distinct members and bodies.
        within(60, 6)
        self.fresh(source_minute=5)
        counts, _ = self.race(n, lambda i: self.post("192.0.2.60", 100 + i))
        assert counts == {201: 5, 429: n - 5}, ("source minute", counts)
        # room per minute: many addresses into one room.
        within(60, 6)
        self.fresh(room_minute=7)
        counts, _ = self.race(n, lambda i: self.post(f"192.0.2.{70 + i}", 200 + i))
        assert counts == {201: 7, 429: n - 7}, ("room minute", counts)
        # global per minute: answered 503, not 429.
        within(60, 6)
        self.fresh(global_minute=9)
        counts, _ = self.race(n, lambda i: self.post(f"192.0.2.{100 + i}", 300 + i))
        assert counts == {201: 9, 503: n - 9}, ("global minute", counts)
        # source per day.
        within(86400, 6)
        self.fresh(source_day=4)
        counts, _ = self.race(n, lambda i: self.post("192.0.2.130", 400 + i))
        assert counts == {201: 4, 429: n - 4}, ("source day", counts)
        # slow mode: one member racing itself gets exactly one message through.
        self.fresh()
        self.sql("update chat_rooms set slowmode_s=60 where slug='board'")
        counts, _ = self.race(n, lambda i: self.post("192.0.2.140", 500))
        assert counts == {201: 1, 429: n - 1}, ("slow mode", counts)
        # stored bytes: room for exactly three more ten-byte bodies.
        self.fresh()
        stored = self.sql(
            "select bytes from chat_budgets where day=0 and source='stored'"
        )[0][0]
        self.setting(stored_bytes=stored + 30)

        def ten_bytes(i):
            return self.call(
                "POST",
                "/rooms/board/messages",
                {"nick": "t", "body": f"{i:010d}"},
                source=f"192.0.2.{150 + i}",
                key=member(600 + i),
            )

        counts, _ = self.race(n, ten_bytes)
        assert counts == {201: 3, 503: n - 3}, ("stored bytes", counts)
        after = self.sql(
            "select bytes from chat_budgets where day=0 and source='stored'"
        )[0][0]
        assert after == stored + 30, (stored, after)
        # Every refusal above left no row behind.
        rows = self.sql("select count(*) from chat_messages")[0][0]
        counted = self.sql(
            "select coalesce(sum(length(cast(body as blob))),0) from chat_messages"
        )[0][0]
        assert counted == after, (counted, after, rows)

    # ---- password rooms ----

    PASSWORD = "correct horse"

    def pw(self, slug):
        """A password of its own per room: two rooms may not share one."""
        return f"{self.PASSWORD} {slug}"

    def fresh_join(self, **settings):
        """`fresh`, with every join tier loosened so the one under test is the only limit."""
        loose = dict(
            join_room_source_minute=60,
            join_room_source_day=2000,
            join_source_minute=600,
            join_source_day=20000,
            join_room_fail_hour=1000,
            join_fail_global_minute=6000,
            join_hash_global_minute=2000,
        )
        loose.update(settings)
        self.fresh(**loose)

    def pw_room(self, slug, password=None):
        password = password or self.pw(slug)
        code, room, _ = self.admin(
            "POST",
            "/rooms",
            {
                "slug": slug,
                "name": slug,
                "kind": "password",
                "password": password,
                "slowmode_s": 0,
            },
        )
        assert code == 201 and room["has_password"] is True, (code, room)
        return room

    def join(self, slug, password, source):
        return self.call(
            "POST", f"/rooms/{slug}/join", {"password": password}, source=source
        )

    def token_for(self, slug, password=None, source="192.0.2.230"):
        code, body, _ = self.join(slug, password or self.pw(slug), source)
        assert code == 200, (code, body)
        return body["room_token"]

    def with_token(self, method, path, token, body=None, source="192.0.2.231", who=0):
        return self.call(
            method,
            path,
            body,
            source=source,
            key=member(who) if method == "POST" else None,
            headers={"X-Room-Token": token} if token else None,
        )

    def password_rooms(self):
        self.fresh_join()
        self.eviction_wakes_parked_readers()
        self.password_change_wakes_parked_readers()
        self.new_password_wakes_unauthorised_readers()
        self.eviction_race()
        self.join_tier_one()
        self.join_tier_five()
        self.join_refusals_look_alike()
        self.join_room_failure_tier_by_slug()
        self.join_by_password()
        self.join_by_password_tiers()
        self.join_by_password_look_alike()
        for room in self.admin("GET", "/rooms")[1]["items"]:
            if room["slug"] != "board":
                self.admin("POST", f"/rooms/{room['id']}/delete")

    def eviction_wakes_parked_readers(self):
        room = self.pw_room("evict-room")
        token = self.token_for("evict-room")
        code, body, acted = self.parked_until(
            lambda: self.admin("POST", f"/rooms/{room['id']}/evict"),
            room="evict-room",
            token=token,
        )
        assert acted[0] == 200 and acted[1]["epoch"] == room["epoch"] + 1, acted
        assert code == 401, (code, body)
        # the old token is dead for reads and posts alike; the same password gets a new one
        path = "/rooms/evict-room/messages"
        assert self.with_token("GET", path, token)[0] == 401
        assert (
            self.with_token("POST", path, token, {"nick": "t", "body": "x"})[0] == 401
        )
        fresh = self.token_for("evict-room")
        assert self.with_token("GET", path, fresh)[0] == 200

    def password_change_wakes_parked_readers(self):
        room = self.pw_room("change-room")
        token = self.token_for("change-room")
        code, body, acted = self.parked_until(
            lambda: self.admin(
                "POST", f"/rooms/{room['id']}/password", {"password": "second horse"}
            ),
            room="change-room",
            token=token,
        )
        assert acted[0] == 200, acted
        assert code == 401, (code, body)
        assert self.with_token("GET", "/rooms/change-room", token)[0] == 401
        assert self.join("change-room", self.pw("change-room"), "192.0.2.232")[0] == 403
        fresh = self.token_for("change-room", "second horse")
        assert self.with_token("GET", "/rooms/change-room", fresh)[0] == 200

    def new_password_wakes_unauthorised_readers(self):
        made = self.admin(
            "POST", "/rooms", {"slug": "later-locked", "name": "x", "slowmode_s": 0}
        )
        assert made[0] == 201, made
        room_id = made[1]["id"]
        code, body, acted = self.parked_until(
            lambda: self.admin(
                "POST",
                f"/rooms/{room_id}/password",
                {"password": self.pw("later-locked")},
            ),
            room="later-locked",
        )
        assert acted[0] == 200, acted
        assert code == 401, (code, body)

    def eviction_race(self):
        """Posts that start after an eviction has answered are refused, all of them."""
        room = self.pw_room("race-room")
        token = self.token_for("race-room")
        stop = threading.Event()
        log = []

        def hammer(i):
            while not stop.is_set():
                started = time.time()
                code, _body, _ = self.with_token(
                    "POST",
                    "/rooms/race-room/messages",
                    token,
                    {"nick": "t", "body": self.unique("race")},
                    source=f"192.0.2.{240 + i % 10}",
                    who=700 + i,
                )
                log.append((started, code))

        threads = [threading.Thread(target=hammer, args=(i,)) for i in range(20)]
        for t in threads:
            t.start()
        time.sleep(0.5)
        code, body, _ = self.admin("POST", f"/rooms/{room['id']}/evict")
        done = time.time()
        assert code == 200, (code, body)
        time.sleep(0.6)
        stop.set()
        for t in threads:
            t.join(30)
        before = [c for s, c in log if s < done]
        after = [c for s, c in log if s > done]
        assert 201 in before, (
            "no post landed before the eviction; the race proved nothing"
        )
        assert after, "no post started after the eviction"
        assert set(after) == {401}, sorted(set(after))
        print(
            f"eviction race: {len(before)} posts before, {len(after)} after, all refused"
        )

    def join_tier_one(self):
        self.pw_room("tier-room")
        within(60, 6)
        self.fresh_join(join_room_source_minute=5)
        counts, _ = self.race(
            RACE_TRIALS, lambda i: self.join("tier-room", "wrong guess", "192.0.2.160")
        )
        assert counts == {403: 5, 429: RACE_TRIALS - 5}, (
            "join per room and source",
            counts,
        )
        # a refusal carries a Retry-After, and another source is unaffected
        code, _body, headers = self.join("tier-room", "wrong guess", "192.0.2.160")
        assert code == 429 and 1 <= int(headers["Retry-After"]) <= 60, (code, headers)
        assert self.join("tier-room", self.pw("tier-room"), "192.0.2.161")[0] == 200

    def join_tier_five(self):
        within(60, 6)
        self.fresh_join(join_hash_global_minute=3)
        n = 12

        def guess(i):
            return self.join("tier-room", "wrong guess", f"192.0.2.{170 + i}")

        counts, _ = self.race(n, guess)
        assert counts == {403: 3, 503: n - 3}, ("join hash ceiling", counts)
        # No timing assert: under 12 concurrent requests the 503/403 latency
        # order is scheduler noise. The exact 403/503 split above is what pins
        # the ceiling (only 3 requests reach the hash).

    def join_refusals_look_alike(self):
        self.fresh_join()
        replies = {"unknown": [], "wrong": []}
        took = {"unknown": [], "wrong": []}
        for i in range(7):
            for kind, slug in (("unknown", "no-such-room"), ("wrong", "tier-room")):
                t0 = time.time()
                code, body, headers = self.join(
                    slug, "wrong guess", f"192.0.2.{190 + i}"
                )
                took[kind].append(time.time() - t0)
                replies[kind].append(
                    (code, json.dumps(body, sort_keys=True), headers["Cache-Control"])
                )
        assert len(set(replies["unknown"] + replies["wrong"])) == 1, replies
        assert replies["wrong"][0][0] == 403

        def median(xs):
            return sorted(xs)[len(xs) // 2]

        gap = abs(median(took["unknown"]) - median(took["wrong"]))
        # relative to the slower answer, with a floor for fast runs: a fixed
        # 30 ms flaked on loaded runners
        limit = max(0.03, 0.5 * max(median(took["unknown"]), median(took["wrong"])))
        assert gap < limit, f"unknown and wrong answers differ by {gap * 1000:.0f} ms"
        print(f"join 403 timing gap: {gap * 1000:.1f} ms")

    def join_room_failure_tier_by_slug(self):
        """The per-room failure tier is keyed by the requested slug: a real
        password room and an unknown slug both reach 429 at the same attempt."""
        self.fresh_join(join_room_fail_hour=4)
        self.pw_room("fail-room")
        seen = {}
        for slug in ("fail-room", "no-such-slug"):
            seen[slug] = [
                self.join(slug, "wrong guess", f"192.0.2.{200 + i}")[0]
                for i in range(7)
            ]
        assert seen["fail-room"] == [403] * 4 + [429] * 3, seen
        assert seen["no-such-slug"] == seen["fail-room"], seen
        # the capped answers are byte-identical too (status, body, headers)
        a = self.join("fail-room", "wrong guess", "192.0.2.220")
        b = self.join("no-such-slug", "wrong guess", "192.0.2.220")
        assert a[0] == b[0] == 429 and a[1] == b[1], (a, b)
        assert a[2]["Retry-After"] == b[2]["Retry-After"], (a[2], b[2])

    # ---- entering by password alone (POST /api/chat/join) ----

    def join_pw(self, password, source):
        return self.call("POST", "/join", {"password": password}, source=source)

    def join_by_password(self):
        """A password alone finds its room; the token it gets works like any other."""
        self.fresh_join()
        self.pw_room("pw-only-room")
        code, body, headers = self.join_pw(self.pw("pw-only-room"), "192.0.2.40")
        assert code == 200 and body["slug"] == "pw-only-room", (code, body)
        assert headers["Cache-Control"] == "no-store", headers
        token = body["room_token"]
        assert self.with_token("GET", "/rooms/pw-only-room", token)[0] == 200
        assert (
            self.with_token(
                "POST",
                "/rooms/pw-only-room/messages",
                token,
                {"nick": "路人", "body": "hello"},
                who=5,
            )[0]
            == 201
        )
        # evicting the room kills that token, and the password still gets a new one
        room_id = next(
            r["id"]
            for r in self.admin("GET", "/rooms")[1]["items"]
            if r["slug"] == "pw-only-room"
        )
        assert self.admin("POST", f"/rooms/{room_id}/evict")[0] == 200
        assert self.with_token("GET", "/rooms/pw-only-room", token)[0] == 401
        again = self.join_pw(self.pw("pw-only-room"), "192.0.2.41")
        assert again[0] == 200 and again[1]["room_token"] != token, again
        # a ban from this room is no oracle: the banned source's right password reads
        # as a wrong one (same bytes, still charged), while another source gets in
        code, posted, _ = self.with_token(
            "POST",
            "/rooms/pw-only-room/messages",
            again[1]["room_token"],
            {"nick": "路人", "body": "to be banned"},
            source="192.0.2.45",
            who=6,
        )
        assert code == 201, (code, posted)
        banned = self.admin(
            "POST",
            "/bans",
            {
                "message_id": posted["message"]["id"],
                "scope": "source",
                "room": "this",
            },
        )
        assert banned[0] == 201, banned
        wrong = self.join_pw("never the password", "192.0.2.45")
        right = self.join_pw(self.pw("pw-only-room"), "192.0.2.45")
        assert right[0] == wrong[0] == 403 and right[1] == wrong[1], (right, wrong)
        assert right[1]["detail"] == "密码错误或房间不存在", right
        assert self.join_pw(self.pw("pw-only-room"), "192.0.2.46")[0] == 200
        self.admin("POST", "/bans/delete", {"ids": [banned[1]["id"]]})
        # a second room cannot take the same password; a changed one frees the old
        dup = self.admin(
            "POST",
            "/rooms",
            {
                "slug": "pw-dup",
                "name": "x",
                "kind": "password",
                "password": self.pw("pw-only-room"),
            },
        )
        assert dup[0] == 409, dup
        assert (
            self.admin(
                "POST", f"/rooms/{room_id}/password", {"password": "moved on away"}
            )[0]
            == 200
        )
        assert self.join_pw(self.pw("pw-only-room"), "192.0.2.42")[0] == 403
        assert self.join_pw("moved on away", "192.0.2.43")[0] == 200
        # taking the password away clears the lookup: the old password opens nothing
        assert (
            self.admin("POST", f"/rooms/{room_id}/password", {"password": None})[0]
            == 200
        )
        assert self.join_pw("moved on away", "192.0.2.44")[0] == 403

    def join_by_password_tiers(self):
        """Per-source tiers and the CPU ceiling hold exactly; no per-room tier exists."""
        self.pw_room("pw-tier-room")
        within(60, 6)
        self.fresh_join(join_room_source_minute=5)
        counts, _ = self.race(
            RACE_TRIALS, lambda i: self.join_pw("wrong guess", "192.0.2.80")
        )
        assert counts == {403: 5, 429: RACE_TRIALS - 5}, (
            "password join per source",
            counts,
        )
        code, _body, headers = self.join_pw("wrong guess", "192.0.2.80")
        assert code == 429 and 1 <= int(headers["Retry-After"]) <= 60, (code, headers)
        # no failure tier keyed by room: many sources failing never lock the right password out
        within(60, 6)
        self.fresh_join(join_room_fail_hour=1)
        for i in range(6):
            assert self.join_pw("wrong guess", f"192.0.2.{90 + i}")[0] == 403
        assert self.join_pw(self.pw("pw-tier-room"), "192.0.2.99")[0] == 200
        within(60, 6)
        self.fresh_join(join_hash_global_minute=3)
        n = 12

        def guess(i):
            return self.join_pw("wrong guess", f"192.0.2.{100 + i}")

        counts, _ = self.race(n, guess)
        assert counts == {403: 3, 503: n - 3}, ("password join hash ceiling", counts)

    def join_by_password_look_alike(self):
        """An unknown password and a slug join at nothing answer with the same bytes."""
        self.fresh_join()
        pw_replies, slug_replies = set(), set()
        took = {"pw": [], "slug": []}
        for i in range(7):
            t0 = time.time()
            code, body, headers = self.join_pw("wrong guess", f"192.0.2.{120 + i}")
            took["pw"].append(time.time() - t0)
            pw_replies.add(
                (code, json.dumps(body, sort_keys=True), headers["Cache-Control"])
            )
            t0 = time.time()
            code, body, headers = self.join(
                "no-such-room", "wrong guess", f"192.0.2.{130 + i}"
            )
            took["slug"].append(time.time() - t0)
            slug_replies.add(
                (code, json.dumps(body, sort_keys=True), headers["Cache-Control"])
            )
        assert pw_replies == slug_replies and len(pw_replies) == 1, (
            pw_replies,
            slug_replies,
        )
        # a hit costs a bcrypt like a miss does; compare against the right password
        hit = []
        for i in range(7):
            t0 = time.time()
            assert self.join_pw(self.pw("pw-tier-room"), f"192.0.2.{140 + i}")[0] == 200
            hit.append(time.time() - t0)

        def median(xs):
            return sorted(xs)[len(xs) // 2]

        gap = abs(median(took["pw"]) - median(hit))
        limit = max(0.03, 0.5 * max(median(took["pw"]), median(hit)))
        assert gap < limit, f"unknown and right passwords differ by {gap * 1000:.0f} ms"
        print(f"password join miss/hit timing gap: {gap * 1000:.1f} ms")

    # ---- attachments ----

    def fresh_attachments(self, **settings):
        """Budgets reset, attachments on in the board, no slots or stored bytes left over."""
        self.fresh(att_enabled=1, **settings)
        self.sql("update chat_rooms set attachments=2 where slug='board'")
        self.sql("delete from chat_attachments")
        self.sql("delete from pending_uploads")
        self.sql("delete from files where key like 'chat/%'")
        self.sql("delete from chat_budgets where source='att-stored'")

    def slot(self, source, who, size=1000, name="a.txt"):
        return self.call(
            "POST",
            "/rooms/board/attachments",
            {"name": name, "size": size},
            source=source,
            key=member(who),
        )

    @staticmethod
    def granted(counts):
        return sum(n for code, n in counts.items() if code < 300)

    def attachment_slot_budget(self):
        """20 requests racing the per-minute budget of one address: exactly the limit gets in."""
        n = 20
        within(60, 6)
        self.fresh_attachments(att_source_minute=6)
        counts, _ = self.race(n, lambda i: self.slot("192.0.2.160", 700 + i))
        assert self.granted(counts) == 6, ("attachment source minute", counts)
        assert set(counts) <= {200, 201, 429}, counts
        rows = self.sql("select count(*) from chat_attachments")[0][0]
        assert rows == 6, ("one pending row per granted slot", rows)
        ledger = self.sql(
            "select count(*) from pending_uploads where key like 'chat/%'"
        )[0][0]
        assert ledger == 6, ("one ledger entry per granted slot", ledger)

    def attachment_stored_ceiling(self):
        """Stored bytes near the ceiling: slots are granted while the promise fits, exactly."""
        n = 20
        self.fresh_attachments()
        self.sql(
            "insert into chat_budgets(day,source,count,bytes,minute,minute_count) values(0,'att-stored',0,2000,0,0)"
        )
        self.setting(att_stored_bytes=2000 + 3 * 1000)
        counts, _ = self.race(
            n, lambda i: self.slot(f"192.0.2.{170 + i}", 800 + i, size=1000)
        )
        assert self.granted(counts) == 3, ("attachment stored bytes", counts)
        assert set(counts) <= {200, 201, 429, 503}, counts
        promised = self.sql(
            "select coalesce(sum(declared_size),0) from chat_attachments"
        )[0][0]
        assert promised == 3000, promised

    def finished_attachment(self, who, source, text):
        """A finished upload of `text`, linked to a message; returns (id, key)."""
        code, slot, _ = self.slot(source, who, size=len(text), name=f"k{who}.txt")
        assert code < 300, slot
        status, out = contract_qiniu.spend_upload_token(
            self.fake_base, slot["token"], slot["key"], text.encode()
        )
        assert status == 200, out
        code, done, _ = self.call(
            "POST",
            f"/rooms/board/attachments/{slot['attachment_id']}/complete",
            source=source,
            key=member(who),
        )
        assert code < 300, done
        code, posted, _ = self.call(
            "POST",
            "/rooms/board/messages",
            {
                "nick": "t",
                "body": self.unique("with a file"),
                "attachments": [slot["attachment_id"]],
            },
            source=source,
            key=member(who),
        )
        assert code == 201, posted
        return slot["attachment_id"], slot["key"]

    def cleanup(self, timeout=60):
        return subprocess.run(
            self.command + ["--cleanup-chat"],
            env=self.env,
            capture_output=True,
            timeout=timeout,
        )

    def snapshot(self):
        return (
            self.sql(
                "select id,state,removed_by,purge_after from chat_attachments order by id"
            ),
            self.sql("select path from files where key like 'chat/%' order by path"),
            self.sql(
                "select bytes from chat_budgets where day=0 and source='att-stored'"
            ),
        )

    def fake_get(self, path):
        with OPENER.open(self.fake_base + "/__fake/" + path, timeout=10) as r:
            return json.loads(r.read())

    def fake_post(self, path, body):
        req = urllib.request.Request(
            self.fake_base + "/__fake/" + path,
            data=json.dumps(body).encode(),
            method="POST",
        )
        with OPENER.open(req, timeout=10) as r:
            return r.read()

    def attachment_complete_twins(self):
        """Eight concurrent finishes of one upload (a retry storm): every one answers 200 with
        the same attachment, and the row, its mirror, the ledger and the counter are those of
        exactly one finish, so no twin discards the winner's attachment."""
        n = 8
        text = "twin bytes"
        self.fresh_attachments()
        source = "192.0.2.210"
        code, slot, _ = self.slot(source, 990, size=len(text), name="twin.txt")
        assert code < 300, slot
        status, out = contract_qiniu.spend_upload_token(
            self.fake_base, slot["token"], slot["key"], text.encode()
        )
        assert status == 200, out
        aid = slot["attachment_id"]

        def finish(_i):
            return self.call(
                "POST",
                f"/rooms/board/attachments/{aid}/complete",
                source=source,
                key=member(990),
            )

        counts, results = self.race(n, finish)
        assert counts == {200: n}, ("concurrent complete", counts)
        assert {body["id"] for _c, body, _h in results} == {aid}, results
        assert len({json.dumps(body, sort_keys=True) for _c, body, _h in results}) == 1
        row = self.sql(
            "select state,size,hash from chat_attachments where id=?", (aid,)
        )
        assert len(row) == 1 and row[0][0] == "ready" and row[0][1] == len(text), row
        mirrors = self.sql("select count(*) from files where key=?", (slot["key"],))[0][
            0
        ]
        assert mirrors == 1, ("one mirror row", mirrors)
        assert self.sql("select count(*) from pending_uploads")[0][0] == 0
        stored = self.sql(
            "select bytes from chat_budgets where day=0 and source='att-stored'"
        )[0][0]
        assert stored == len(text), ("counted once", stored)
        # and the object is still there for the finished attachment
        assert slot["key"] in self.fake_get("objects")["keys"], "the object stays"
        # a later retry is the same answer
        code, again, _ = finish(0)
        assert code == 200 and again["id"] == aid, (code, again)

    def attachment_cleanup_survives_a_kill(self):
        """The delete queue is the table itself: a run killed in the middle loses nothing, a
        rerun finishes, and a run after that changes nothing."""
        self.fresh_attachments()
        made = [
            self.finished_attachment(900 + i, f"192.0.2.{190 + i}", f"file number {i}")
            for i in range(4)
        ]
        keys = [k for _id, k in made]
        assert set(keys) <= set(self.fake_get("objects")["keys"]), "uploads landed"
        self.sql("update chat_attachments set state='purging',removed_by='purge'")
        self.sql(
            "insert into chat_budgets(day,source,count,bytes,minute,minute_count) values(0,'att-stored',0,999999,0,0) "
            "on conflict(day,source) do update set bytes=999999"
        )
        # the first delete never answers; the run is killed while it waits
        self.fake_post("pause", {"op": "delete"})
        proc = subprocess.Popen(
            self.command + ["--cleanup-chat"],
            env=self.env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.time() + 30
        while time.time() < deadline:
            if self.fake_get("pauses")["pauses"].get("delete", {}).get("entered", 0):
                break
            time.sleep(0.1)
        else:
            raise AssertionError("the cleanup never reached the object store")
        proc.kill()
        proc.wait(timeout=10)
        self.fake_post("release", {"op": "delete"})
        time.sleep(0.5)
        left = self.sql("select count(*) from chat_attachments where state='purging'")[
            0
        ][0]
        assert left == 4, ("nothing is lost by the kill", left)
        # a rerun finishes the queue
        done = self.cleanup()
        assert done.returncode == 0, done.stderr[-400:]
        states = self.sql("select state from chat_attachments order by id")
        assert states == [("gone",)] * 4, states
        assert not (set(keys) & set(self.fake_get("objects")["keys"])), "objects stay"
        assert self.sql("select count(*) from files where key like 'chat/%'")[0][0] == 0
        stored = self.sql(
            "select bytes from chat_budgets where day=0 and source='att-stored'"
        )[0][0]
        assert stored == 0, ("the counter is recounted from the rows", stored)
        # and another run is a no-op
        before = self.snapshot()
        again = self.cleanup()
        assert again.returncode == 0, again.stderr[-400:]
        assert self.snapshot() == before, "a second run changed something"


if __name__ == "__main__":
    main()
