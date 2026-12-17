#!/usr/bin/env python3
"""Exercise chat long polling and its admission budgets against an isolated JVM.

What the golden contract cannot own, because it needs real time or real
concurrency: a posted message wakes a parked reader promptly, no wake-up is lost
between a reader's first look and its wait, waiter caps bite and release, and
every budget tier lets through exactly its limit when many requests race.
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
import tempfile
import threading
import time
import urllib.error
import urllib.request

import contract_fixture
import contract_run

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
    opts = parser.parse_args()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", opts.port))
        port = sock.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="chat-contract-") as directory:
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
            Checks(base, db, contract_run.login(base)).run()
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)
            log.close()


class Checks:
    def __init__(self, base, db, token):
        self.base = base
        self.db = db
        self.token = token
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

    def cursor(self, room="board"):
        return self.call("GET", f"/rooms/{room}/messages?limit=1")[1]["cursor"]

    def poll(self, after, wait, source="192.0.2.200", room="board"):
        t0 = time.time()
        code, body, _ = self.call(
            "GET", f"/rooms/{room}/messages?after={after}&wait={wait}", source=source
        )
        return code, body, time.time() - t0

    # ---- scenarios ----

    def run(self):
        self.fresh()
        self.wake_latency()
        self.no_lost_wakeup()
        self.timeout_returns_empty()
        self.waiter_caps()
        self.admin_wakes()
        self.budget_tiers()
        print(
            "PASS: long-poll wake latency and lost-wakeup race, waiter caps, admin changes waking readers, and exactly-N admission per budget tier"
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

    def parked_until(self, act, room="board", wait=20):
        """Park a reader, run `act()` after a beat, return (reader result, seconds after act)."""
        after = self.cursor(room)
        t, out = self.background(self.poll, after, wait, "192.0.2.201", room)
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
        # a deletion arrives as a tombstone
        code, body, acted = self.parked_until(
            lambda: self.admin("POST", "/messages/delete", {"ids": [target]})
        )
        assert acted[0] == 200 and acted[1] == {"deleted": 1}, acted
        assert code == 200 and body["waited"] is True, body
        (item,) = body["items"]
        assert item["id"] == target and item["deleted"] is True and item["body"] == ""
        assert "removed_body" not in item, item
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
        assert [m["deleted"] for m in body["items"]] == [True], body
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


if __name__ == "__main__":
    main()
