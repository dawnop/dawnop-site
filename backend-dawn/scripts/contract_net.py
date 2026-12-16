"""Contract cases for the network join routes (/api/net/*), run inside the
qiniu suite's backend, which is the one configured with a (fake) easytier-cli.
The plain suites run without EasyTier and pin the 503 answers instead.

Everything the join flow promises is observable here: the token judgements, the
use count under a real race, the rollback when the node refuses a mint, the
revoke call the delete makes, and that the credential secret is never stored.
The fake CLI (fake_easytier_cli.sh) logs each call to `<cli>.log` and takes its
behaviour from `<cli>.mode`.
"""

import concurrent.futures
import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.request

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
JOIN_HEADER = "X-Net-Token"
SECRET_MARK = "FAKESECRET"


def _call(base, method, path, token=None, body=None, net_token=None):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if net_token is not None:
        headers[JOIN_HEADER] = net_token
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with OPENER.open(req, timeout=30) as resp:
            status, raw, hdrs = (
                resp.status,
                resp.read(),
                {k.lower(): v for k, v in resp.headers.items()},
            )
    except urllib.error.HTTPError as e:
        status, raw, hdrs = (
            e.code,
            e.read(),
            {k.lower(): v for k, v in e.headers.items()},
        )
    try:
        value = json.loads(raw)
    except ValueError:
        value = raw.decode("utf-8", "replace")
    return status, value, hdrs


def run(g, base, token, db_path, cli):  # noqa: C901 - a case list
    mode_file = cli + ".mode"
    log_file = cli + ".log"

    def set_mode(mode):
        if mode is None:
            if os.path.exists(mode_file):
                os.remove(mode_file)
        else:
            with open(mode_file, "w") as f:
                f.write(mode)

    def calls():
        try:
            with open(log_file) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def sql(statement, params=()):
        with sqlite3.connect(db_path) as con:
            return con.execute(statement, params).fetchall()

    def admin(method, path, body=None):
        st, out, _ = _call(base, method, path, token, body)
        return st, out

    def join(code, name="laptop"):
        st, out, hdrs = _call(base, "POST", "/api/net/join", None, {"name": name}, code)
        return st, out, hdrs

    def issue(**fields):
        st, out = admin("POST", "/api/net/tokens", fields)
        return st, out

    def shown_token(t):
        """A token item with the per-run values replaced by facts."""
        out = dict(t)
        out["token"] = (
            "<XXXX-XXXX>"
            if re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}", t["token"])
            else t["token"]
        )
        out["created_at"] = "WALL-CLOCK"
        out["expires_at"] = "WALL-CLOCK"
        return out

    print("\n== net: the admin door is the admin JWT ==")
    set_mode(None)
    statuses = {}
    for method, path, body in (
        ("POST", "/api/net/tokens", {}),
        ("GET", "/api/net/tokens", None),
        ("POST", "/api/net/tokens/revoke", {"id": 1}),
        ("GET", "/api/net/devices", None),
        ("POST", "/api/net/devices/delete", {"id": 1}),
    ):
        st, out, _ = _call(base, method, path, None, body)
        statuses[f"{method} {path}"] = {"status": st, "body": out}
    g.case("net.admin.requires-jwt", statuses)

    print("\n== net: issue ==")
    st, made = issue(note="合同 token")
    code = made["token"] if isinstance(made, dict) else ""
    g.case(
        "net.token.create.defaults",
        {
            "status": st,
            "body": shown_token(made) if isinstance(made, dict) else made,
            "ttl_is_a_day": isinstance(made, dict)
            and abs(made["expires_at"] - int(time.time()) - 86400) < 120,
        },
    )
    rows = sql(
        "select token, token_hash, max_uses, used from net_tokens where id = ?",
        (made.get("id"),),
    )
    g.case(
        "net.token.stored",
        {
            "plain_matches_shown": rows[0][0] == code.replace("-", ""),
            "hash_is_sha256_of_plain": bool(re.fullmatch(r"[0-9a-f]{64}", rows[0][1])),
            "max_uses": rows[0][2],
        },
    )
    bad = {}
    for name, body in (
        ("expires-low", {"expires_in_s": 59}),
        ("expires-high", {"expires_in_s": 2592001}),
        ("uses-zero", {"max_uses": 0}),
        ("uses-high", {"max_uses": 1001}),
        ("uses-float", {"max_uses": 1.5}),
        ("note-long", {"note": "x" * 101}),
        ("note-number", {"note": 5}),
    ):
        st, out = issue(**body)
        bad[name] = {"status": st, "body": out}
    g.case("net.token.create.refused", bad)

    print("\n== net: join ==")
    st, out, _ = _call(base, "POST", "/api/net/join", None, {"name": "x"})
    g.case("net.join.no-header", {"status": st, "body": out})
    st, out, _ = _call(base, "POST", "/api/net/join", token, {"name": "x"})
    g.case("net.join.admin-jwt-is-not-a-code", {"status": st, "body": out})
    st, out, _ = _call(base, "POST", "/api/net/join?token=" + code, None, {"name": "x"})
    g.case("net.join.query-string-is-not-a-code", {"status": st, "body": out})
    unknown = {}
    for label, c in (
        ("unknown", "ZZZZ-ZZZZ"),
        ("short", "ABC"),
        ("garbage", "!!!!-!!!!"),
    ):
        st, out, _ = join(c)
        unknown[label] = {"status": st, "body": out}
    g.case("net.join.unknown-code", unknown)

    before = len(calls())
    st, out, _ = join(code, "   ")
    g.case("net.join.blank-name", {"status": st, "body": out})
    st, out, _ = _call(base, "POST", "/api/net/join", None, {}, code)
    g.case("net.join.missing-name", {"status": st, "body": out})
    st, out, _ = join(code, "x" * 65)
    g.case("net.join.long-name", {"status": st, "body": out})
    g.case(
        "net.join.refused-name-never-reached-node", {"new_calls": len(calls()) - before}
    )

    # typed sloppily: lower case, no dash, I and O for 1 and 0
    sloppy = code.replace("-", "").lower().replace("1", "i").replace("0", "o")
    st, out, hdrs = join(sloppy, "我的笔记本")
    first_device = out.get("device_id") if isinstance(out, dict) else None
    g.case(
        "net.join.ok",
        {
            "status": st,
            "keys": sorted(out) if isinstance(out, dict) else out,
            "network_name": out.get("network_name"),
            "peers": out.get("peers"),
            "ssh_authorized_keys": out.get("ssh_authorized_keys"),
            "credential_is_the_minted_secret": out.get("credential", "").startswith(
                SECRET_MARK + str(first_device)
            ),
            "device_id_is_32_hex": bool(
                re.fullmatch(r"[0-9a-f]{32}", first_device or "")
            ),
            "expires_in_30_days": abs(
                out.get("expires_at", 0) - int(time.time()) - 30 * 86400
            )
            < 120,
            "cache_control": hdrs.get("cache-control"),
        },
    )
    st, out, _ = join(code)
    g.case("net.join.second-use-of-single-use-code", {"status": st, "body": out})
    g.case(
        "net.join.node-calls",
        {
            "generate_calls": [
                re.sub(r"--credential-id \S+", "--credential-id <id>", c)
                for c in calls()
                if " credential generate " in c
            ],
        },
    )
    dump = " ".join(str(r) for r in sql("select * from net_devices")) + " ".join(
        str(r) for r in sql("select * from net_tokens")
    )
    g.case("net.join.secret-never-stored", {"found_in_tables": SECRET_MARK in dump})

    print("\n== net: list ==")
    st, out = admin("GET", "/api/net/tokens")
    g.case(
        "net.token.list",
        {
            "status": st,
            "items": [shown_token(t) for t in out["items"]] if st == 200 else out,
        },
    )
    st, out = admin("GET", "/api/net/devices")
    g.case(
        "net.device.list",
        {
            "status": st,
            "count": len(out["items"]) if st == 200 else out,
            "first": {
                k: (
                    "<per-run>"
                    if k in ("id", "device_id", "created_at", "expires_at", "token_id")
                    else v
                )
                for k, v in out["items"][0].items()
            }
            if st == 200 and out["items"]
            else None,
        },
    )

    print("\n== net: states ==")
    _, t_rev = issue(max_uses=2)
    st, out = admin("POST", "/api/net/tokens/revoke", {"id": t_rev["id"]})
    g.case("net.token.revoke", {"status": st, "body": out})
    st, out, _ = join(t_rev["token"])
    g.case("net.join.revoked", {"status": st, "body": out})
    st, out = admin("POST", "/api/net/tokens/revoke", {"id": 99999})
    g.case("net.token.revoke.unknown", {"status": st, "body": out})
    _, t_exp = issue()
    sql_exec = sqlite3.connect(db_path)
    sql_exec.execute(
        "update net_tokens set expires_at = ? where id = ?",
        (int(time.time()) - 1, t_exp["id"]),
    )
    sql_exec.commit()
    sql_exec.close()
    st, out, _ = join(t_exp["token"])
    g.case("net.join.expired", {"status": st, "body": out})

    print("\n== net: the last uses go to exactly that many joiners ==")
    _, t_race = issue(max_uses=3)
    log_before = len(calls())
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        results = list(
            pool.map(lambda i: join(t_race["token"], f"racer-{i}")[0], range(10))
        )
    row = sql("select used from net_tokens where id = ?", (t_race["id"],))[0][0]
    devices = sql(
        "select count(*) from net_devices where token_id = ?", (t_race["id"],)
    )[0][0]
    g.case(
        "net.join.race",
        {
            "statuses": sorted(results),
            "used": row,
            "devices": devices,
            # every loser that got as far as minting had its credential revoked
            "losers_revoked": (
                lambda new: (
                    len([c for c in new if " credential revoke " in c])
                    == len([c for c in new if " credential generate " in c]) - 3
                )
            )(calls()[log_before:]),
        },
    )

    print("\n== net: losers whose compensating revoke fails are still refused ==")
    _, t_rf = issue(max_uses=1)
    set_mode("revokefail")
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        rf = list(pool.map(lambda i: join(t_rf["token"], f"rf-{i}")[0], range(6)))
    set_mode(None)
    g.case(
        "net.join.race.revoke-fails",
        {
            "statuses": sorted(rf),
            "devices": sql(
                "select count(*) from net_devices where token_id = ?", (t_rf["id"],)
            )[0][0],
        },
    )

    print("\n== net: a node that is slow to mint does not block other writers ==")
    _, t_slow = issue(max_uses=1)
    set_mode("slow")
    started = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        slow_join = pool.submit(join, t_slow["token"], "slow-one")
        time.sleep(1)
        writes = []
        for _ in range(5):
            t0 = time.time()
            st, _ = admin("PUT", "/api/settings", {"net_token_uses": 1})
            writes.append((st, time.time() - t0))
        slow_status = slow_join.result()[0]
    took = time.time() - started
    set_mode(None)
    g.case(
        "net.join.slow-node-does-not-block-writers",
        {
            "join_status": slow_status,
            "join_waited_for_the_node": took >= 3.5,
            "writes_during_the_mint": [w[0] for w in writes],
            # The fake node holds the mint for 4 s and the writes start 1 s in, so a
            # write stuck behind the mint waits about 3 s. 2.5 s leaves room for a
            # loaded CI runner (1.0 s flaked on a mutants shard).
            "no_write_waited_for_the_mint": max(w[1] for w in writes) < 2.5,
        },
    )

    print("\n== net: a node that refuses the mint leaves nothing behind ==")
    _, t_fail = issue(max_uses=2)
    used_before = sql("select used from net_tokens where id = ?", (t_fail["id"],))[0][0]
    devices_before = sql("select count(*) from net_devices")[0][0]
    for mode in ("fail", "junk", "mismatch", "badsecret"):
        set_mode(mode)
        st, out, _ = join(t_fail["token"])
        g.case(f"net.join.node-{mode}", {"status": st, "body": out})
    set_mode(None)
    g.case(
        "net.join.rolled-back",
        {
            "used_unchanged": sql(
                "select used from net_tokens where id = ?", (t_fail["id"],)
            )[0][0]
            == used_before,
            "no_device_added": sql("select count(*) from net_devices")[0][0]
            == devices_before,
        },
    )
    st, out, _ = join(t_fail["token"])
    g.case(
        "net.join.after-node-recovers",
        {"status": st, "keys_ok": isinstance(out, dict) and "credential" in out},
    )

    print("\n== net: devices ==")
    st, out = admin("GET", "/api/net/devices")
    victim = out["items"][0]
    revokes_before = len([c for c in calls() if " credential revoke " in c])
    st, body = admin("POST", "/api/net/devices/delete", {"id": victim["id"]})
    revoked = [c for c in calls() if " credential revoke " in c][revokes_before:]
    g.case(
        "net.device.delete",
        {
            "status": st,
            "body": body,
            "revoked_its_credential": revoked
            == [f"-p 127.0.0.1:15888 credential revoke {victim['device_id']}"],
            "row_gone": sql(
                "select count(*) from net_devices where id = ?", (victim["id"],)
            )[0][0]
            == 0,
        },
    )
    st, body = admin("POST", "/api/net/devices/delete", {"id": victim["id"]})
    g.case("net.device.delete.unknown", {"status": st, "body": body})
    st, body = admin("POST", "/api/net/devices/delete", {"id": "1"})
    g.case("net.device.delete.bad-id", {"status": st})

    _, out = admin("GET", "/api/net/devices")
    stubborn = out["items"][0]
    set_mode("fail")
    st, body = admin("POST", "/api/net/devices/delete", {"id": stubborn["id"]})
    kept = sql("select count(*) from net_devices where id = ?", (stubborn["id"],))[0][0]
    g.case("net.device.delete.node-down", {"status": st, "row_kept": kept == 1})
    st, body = admin(
        "POST", "/api/net/devices/delete", {"id": stubborn["id"], "force": True}
    )
    g.case(
        "net.device.delete.forced",
        {
            "status": st,
            "row_gone": sql(
                "select count(*) from net_devices where id = ?", (stubborn["id"],)
            )[0][0]
            == 0,
        },
    )
    set_mode(None)

    _, out = admin("GET", "/api/net/devices")
    lapsed = out["items"][0]
    conn = sqlite3.connect(db_path)
    conn.execute(
        "update net_devices set expires_at = ? where id = ?",
        (int(time.time()) - 1, lapsed["id"]),
    )
    conn.commit()
    conn.close()
    revokes_before = len([c for c in calls() if " credential revoke " in c])
    st, body = admin("POST", "/api/net/devices/delete", {"id": lapsed["id"]})
    g.case(
        "net.device.delete.lapsed",
        {
            "status": st,
            "node_not_asked": len([c for c in calls() if " credential revoke " in c])
            == revokes_before,
        },
    )

    print("\n== net: the authorized keys setting ==")
    key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIContract contract-key"
    st, out = admin(
        "PUT", "/api/settings", {"net_authorized_keys": f"# admin\n{key}\n"}
    )
    g.case(
        "net.settings.keys.put",
        {"status": st, "stored": out.get("net_authorized_keys") if st == 200 else out},
    )
    for label, value in (
        ("option-prefix", 'command="id" ssh-ed25519 AAAA'),
        ("not-a-key", "hello"),
        ("not-a-string", 5),
    ):
        st, out = admin("PUT", "/api/settings", {"net_authorized_keys": value})
        g.case(f"net.settings.keys.refused.{label}", {"status": st, "body": out})
    st, out = admin("PUT", "/api/settings", {"net_token_uses": 0})
    g.case("net.settings.uses.refused", {"status": st, "body": out})
    st, out = admin(
        "PUT", "/api/settings", {"net_token_uses": 2, "net_token_expiry_hours": 1}
    )
    g.case(
        "net.settings.defaults.put",
        {
            "status": st,
            "uses": out.get("net_token_uses"),
            "hours": out.get("net_token_expiry_hours"),
        },
    )
    st, made = issue()
    g.case(
        "net.token.create.settings-defaults",
        {
            "status": st,
            "max_uses": made.get("max_uses"),
            "ttl_is_an_hour": abs(made["expires_at"] - int(time.time()) - 3600) < 120,
        },
    )
    st, out, _ = join(made["token"])
    g.case(
        "net.join.sends-the-keys",
        {"status": st, "ssh_authorized_keys": out.get("ssh_authorized_keys")},
    )
    admin(
        "PUT",
        "/api/settings",
        {"net_authorized_keys": "", "net_token_uses": 1, "net_token_expiry_hours": 24},
    )
