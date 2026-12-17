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


def _exec(db_path, statement, params=()):
    con = sqlite3.connect(db_path)
    try:
        con.execute(statement, params)
        con.commit()
    finally:
        con.close()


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

    # ---- remote sessions (/api/net/remote/*, /api/net/remotes*) ----
    # The relay settings are in the harness's .env (TAILCAT_DERP_*), so these
    # routes are configured here; the plain suites pin their 503 answers.
    print("\n== net remote: the admin door is the admin JWT ==")
    statuses = {}
    for method, path, body in (
        ("GET", "/api/net/remotes", None),
        ("POST", "/api/net/remotes/close", {"id": 1}),
    ):
        st, out, _ = _call(base, method, path, None, body)
        statuses[f"{method} {path}"] = {"status": st, "body": out}
    g.case("net.remote.admin.requires-jwt", statuses)

    addr = "tc" + "AbC-_" * 12
    ssh_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIContractRemote contract-key"
    host_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIContractHostKey"

    def remote_call(method, path, code, body=None):
        return _call(base, method, path, None, body, code)

    def publish(code, name="pe-box", address=addr, host_key=None):
        body = {"name": name, "address": address}
        if host_key is not None:
            body["host_key"] = host_key
        return remote_call("POST", "/api/net/remote/register", code, body)

    def used_of(tid):
        return sql("select used from net_tokens where id = ?", (tid,))[0][0]

    admin("PUT", "/api/settings", {"net_authorized_keys": ""})
    _, t_nokeys = issue(max_uses=2)
    st, out, _ = publish(t_nokeys["token"])
    st_cfg, out_cfg, _ = remote_call("GET", "/api/net/remote/config", t_nokeys["token"])
    g.case(
        "net.remote.register.no-keys-configured",
        {
            "status": st,
            "body": out,
            "use_spent": used_of(t_nokeys["id"]) != 0,
            "config": {"status": st_cfg, "body": out_cfg},
        },
    )

    admin("PUT", "/api/settings", {"net_authorized_keys": f"# admin\n{ssh_key}\n"})
    _, t_rem = issue(max_uses=3, note="remote")
    code = t_rem["token"]

    print("\n== net remote: the code is read from its header only ==")
    st, out, _ = _call(
        base, "POST", "/api/net/remote/register", None, {"name": "x", "address": addr}
    )
    g.case("net.remote.register.no-header", {"status": st, "body": out})
    st, out, _ = _call(
        base, "POST", "/api/net/remote/register", token, {"name": "x", "address": addr}
    )
    g.case("net.remote.register.admin-jwt-is-not-a-code", {"status": st, "body": out})
    st, out, _ = _call(
        base,
        "POST",
        "/api/net/remote/register?token=" + code,
        None,
        {"name": "x", "address": addr},
    )
    g.case(
        "net.remote.register.query-string-is-not-a-code", {"status": st, "body": out}
    )
    unknown = {}
    for label, c in (
        ("unknown", "ZZZZ-ZZZZ"),
        ("short", "ABC"),
        ("garbage", "!!!!-!!!!"),
    ):
        out_all = {}
        st, out, _ = publish(c)
        out_all["register"] = {"status": st, "body": out}
        st, out, _ = remote_call(
            "POST", "/api/net/remote/heartbeat", c, {"remote_id": "x"}
        )
        out_all["heartbeat"] = {"status": st, "body": out}
        st, out, _ = remote_call("POST", "/api/net/remote/close", c, {"remote_id": "x"})
        out_all["close"] = {"status": st, "body": out}
        st, out, _ = remote_call("GET", "/api/net/remote/config", c)
        out_all["config"] = {"status": st, "body": out}
        st, out, _ = remote_call("GET", "/api/net/remote/lookup", c)
        out_all["lookup"] = {"status": st, "body": out}
        unknown[label] = out_all
    g.case("net.remote.unknown-code", unknown)

    print("\n== net remote: what a publisher may send ==")
    before = used_of(t_rem["id"])
    refused = {}
    for label, args in (
        ("blank-name", {"name": "   "}),
        ("long-name", {"name": "x" * 65}),
        ("control-name", {"name": "a\u0007b"}),
        ("short-address", {"address": "tcshort"}),
        ("not-tc", {"address": "xx" + "A" * 40}),
        ("bad-char", {"address": "tc" + "A" * 20 + " " + "A" * 20}),
        ("slash", {"address": "tc" + "A" * 20 + "/../" + "A" * 20}),
        ("too-long", {"address": "tc" + "A" * 1100}),
        ("host-key-not-ed25519", {"host_key": "ssh-rsa AAAAB3NzaC1yc2E"}),
        ("host-key-bad-char", {"host_key": host_key + " x;y"}),
        ("host-key-too-long", {"host_key": "ssh-ed25519 " + "A" * 300}),
        ("host-key-number", {"host_key": 5}),
    ):
        st, out, _ = publish(code, **args)
        refused[label] = {"status": st, "body": out}
    st, out, _ = remote_call(
        "POST", "/api/net/remote/register", code, {"address": addr}
    )
    refused["missing-name"] = {"status": st, "body": out}
    st, out, _ = remote_call("POST", "/api/net/remote/register", code, {"name": "x"})
    refused["missing-address"] = {"status": st, "body": out}
    st, out, _ = remote_call(
        "POST", "/api/net/remote/register", code, {"name": 5, "address": addr}
    )
    refused["name-number"] = {"status": st, "body": out}
    g.case("net.remote.register.refused", refused)
    g.case(
        "net.remote.register.refused-spent-nothing",
        {
            "use_unchanged": used_of(t_rem["id"]) == before,
            "rows": sql("select count(*) from net_remotes")[0][0],
        },
    )

    print("\n== net remote: publish, look up, heartbeat ==")
    st, out, hdrs = remote_call("GET", "/api/net/remote/config", code)
    g.case(
        "net.remote.config.ok",
        {
            "status": st,
            "keys": sorted(out) if isinstance(out, dict) else out,
            "ssh_authorized_keys": out.get("ssh_authorized_keys"),
            "derp": out.get("derp"),
            "heartbeat_s": out.get("heartbeat_s"),
            "cache_control": hdrs.get("cache-control"),
        },
    )
    g.case(
        "net.remote.config.spends-nothing",
        {"use_unchanged": used_of(t_rem["id"]) == before},
    )
    st, out, hdrs = publish(code.replace("-", "").lower(), "我的电脑")
    first = out.get("remote_id") if isinstance(out, dict) else None
    g.case(
        "net.remote.register.ok",
        {
            "status": st,
            "keys": sorted(out) if isinstance(out, dict) else out,
            "remote_id_is_32_hex": bool(re.fullmatch(r"[0-9a-f]{32}", first or "")),
            "ssh_authorized_keys": out.get("ssh_authorized_keys"),
            "derp": out.get("derp"),
            "heartbeat_s": out.get("heartbeat_s"),
            "expires_in_twelve_hours": abs(
                out.get("expires_at", 0) - int(time.time()) - 43200
            )
            < 120,
            "cache_control": hdrs.get("cache-control"),
        },
    )
    g.case(
        "net.remote.register.spends-one-use",
        {"used": used_of(t_rem["id"]), "before": before},
    )
    st, out, hdrs = remote_call("GET", "/api/net/remote/lookup", code)
    g.case(
        "net.remote.lookup.ok",
        {
            "status": st,
            "count": len(out.get("items", [])),
            "item_keys": sorted(out["items"][0]) if out.get("items") else None,
            "name": out["items"][0]["name"] if out.get("items") else None,
            "address_is_the_published_one": bool(out.get("items"))
            and out["items"][0]["address"] == addr,
            "last_seen_is_now": bool(out.get("items"))
            and abs(out["items"][0]["last_seen"] - int(time.time())) < 120,
            "cache_control": hdrs.get("cache-control"),
        },
    )
    used_now = used_of(t_rem["id"])
    for _ in range(3):
        remote_call("GET", "/api/net/remote/lookup", code)
    g.case(
        "net.remote.lookup.spends-nothing",
        {"use_unchanged": used_of(t_rem["id"]) == used_now},
    )
    st, out = admin("GET", "/api/net/remotes")
    item = out["items"][0] if st == 200 and out.get("items") else {}
    g.case(
        "net.remote.admin.list",
        {
            "status": st,
            "count": len(out["items"]) if st == 200 else out,
            "keys": sorted(item),
            "name": item.get("name"),
            "token_prefix_is_the_codes": item.get("token_prefix")
            == code.replace("-", "")[:4],
            "status_field": item.get("status"),
            "address_not_leaked": addr not in json.dumps(out),
            "created_at_shape": bool(
                re.fullmatch(
                    r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d.*", item.get("created_at", "")
                )
            ),
        },
    )
    rid = sql("select remote_id from net_remotes order by id desc limit 1")[0][0]
    st, out, _ = remote_call(
        "POST", "/api/net/remote/heartbeat", code, {"remote_id": rid}
    )
    g.case("net.remote.heartbeat.ok", {"status": st, "body": out})
    g.case(
        "net.remote.heartbeat.refreshes-last-seen",
        {
            "last_seen_is_now": abs(
                sql("select last_seen from net_remotes where remote_id = ?", (rid,))[0][
                    0
                ]
                - int(time.time())
            )
            < 120
        },
    )
    bad = {}
    for label, body in (
        ("unknown-session", {"remote_id": "nope"}),
        ("missing-id", {}),
        ("id-number", {"remote_id": 5}),
    ):
        st, out, _ = remote_call("POST", "/api/net/remote/heartbeat", code, body)
        bad[label] = {"status": st, "body": out}
    _, t_other = issue(max_uses=1)
    st, out, _ = remote_call(
        "POST", "/api/net/remote/heartbeat", t_other["token"], {"remote_id": rid}
    )
    bad["another-codes-session"] = {"status": st, "body": out}
    g.case("net.remote.heartbeat.refused", bad)

    print("\n== net remote: silence drops a session from lookup ==")

    def lookup_names():
        st, out, _ = remote_call("GET", "/api/net/remote/lookup", code)
        return [st, [i["name"] for i in out.get("items", [])]]

    fresh = int(time.time())
    set_seen = lambda ts: _exec(  # noqa: E731
        db_path, "update net_remotes set last_seen = ? where remote_id = ?", (ts, rid)
    )
    set_seen(fresh - 40)
    near = lookup_names()
    set_seen(fresh - 90)
    quiet = lookup_names()
    st, adm = admin("GET", "/api/net/remotes")
    quiet_status = adm["items"][0]["status"]
    remote_call("POST", "/api/net/remote/heartbeat", code, {"remote_id": rid})
    back = lookup_names()
    g.case(
        "net.remote.lookup.heartbeat-timeout",
        {
            "just_inside_the_window": near,
            "after_three_missed_beats": quiet,
            "admin_sees_it_stale": quiet_status,
            "a_heartbeat_brings_it_back": back,
        },
    )

    print("\n== net remote: the last uses, then the code is spent ==")
    st, out, _ = publish(code, "second")
    second = out.get("remote_id") if isinstance(out, dict) else None
    st3, out3, _ = publish(code, "third")
    st4, out4, _ = publish(code, "fourth")
    g.case(
        "net.remote.register.exhausts",
        {"statuses": [st, st3, st4], "body": out4},
    )
    st, items = lookup_names()
    g.case("net.remote.lookup.spent-code-still-answers", {"status": st, "names": items})
    st, out, _ = remote_call("GET", "/api/net/remote/config", code)
    g.case("net.remote.config.spent-code", {"status": st, "body": out})
    st, out, _ = remote_call(
        "POST", "/api/net/remote/heartbeat", code, {"remote_id": second}
    )
    g.case("net.remote.heartbeat.spent-code-still-answers", {"status": st})

    print("\n== net remote: close ==")
    st, out, _ = remote_call(
        "POST", "/api/net/remote/close", t_other["token"], {"remote_id": second}
    )
    g.case(
        "net.remote.close.another-code-cannot",
        {
            "status": st,
            "row_kept": sql(
                "select count(*) from net_remotes where remote_id = ?", (second,)
            )[0][0]
            == 1,
        },
    )
    st, out, _ = remote_call(
        "POST", "/api/net/remote/close", code, {"remote_id": second}
    )
    g.case(
        "net.remote.close.ok",
        {
            "status": st,
            "body": out,
            "row_gone": sql(
                "select count(*) from net_remotes where remote_id = ?", (second,)
            )[0][0]
            == 0,
        },
    )
    st, out, _ = remote_call(
        "POST", "/api/net/remote/close", code, {"remote_id": second}
    )
    g.case("net.remote.close.again-is-fine", {"status": st, "body": out})
    st, out, _ = remote_call(
        "POST", "/api/net/remote/heartbeat", code, {"remote_id": second}
    )
    g.case("net.remote.heartbeat.after-close", {"status": st, "body": out})
    st, items = lookup_names()
    g.case("net.remote.lookup.after-close", {"names": items})

    print("\n== net remote: an admin forces a session closed ==")
    st, adm = admin("GET", "/api/net/remotes")
    victim = next(i for i in adm["items"] if i["name"] == "我的电脑")
    st, body = admin("POST", "/api/net/remotes/close", {"id": victim["id"]})
    g.case("net.remote.admin.force-close", {"status": st, "body": body})
    st, out, _ = remote_call(
        "POST", "/api/net/remote/heartbeat", code, {"remote_id": rid}
    )
    g.case("net.remote.heartbeat.after-force-close", {"status": st, "body": out})
    st, items = lookup_names()
    g.case("net.remote.lookup.after-force-close", {"names": items})
    st, body = admin("POST", "/api/net/remotes/close", {"id": victim["id"]})
    g.case("net.remote.admin.force-close.unknown", {"status": st, "body": body})
    st, body = admin("POST", "/api/net/remotes/close", {"id": "1"})
    g.case("net.remote.admin.force-close.bad-id", {"status": st})

    print("\n== net remote: a same-name registration supersedes the old session ==")
    _, t_sup = issue(max_uses=3)
    st, out, _ = publish(t_sup["token"], "win")
    old_id = out["remote_id"]
    st, out, _ = publish(t_sup["token"], "win")
    new_id = out["remote_id"]
    st, out, _ = publish(t_sup["token"], "mac")
    mac_id = out["remote_id"]
    st_old, body_old, _ = remote_call(
        "POST", "/api/net/remote/heartbeat", t_sup["token"], {"remote_id": old_id}
    )
    st_new, _, _ = remote_call(
        "POST", "/api/net/remote/heartbeat", t_sup["token"], {"remote_id": new_id}
    )
    st_mac, _, _ = remote_call(
        "POST", "/api/net/remote/heartbeat", t_sup["token"], {"remote_id": mac_id}
    )
    st_lk, out_lk, _ = remote_call("GET", "/api/net/remote/lookup", t_sup["token"])
    g.case(
        "net.remote.register.supersedes-same-name",
        {
            "old_heartbeat": {"status": st_old, "body": body_old},
            "new_heartbeat": st_new,
            "other_name_heartbeat": st_mac,
            "lookup_names": sorted(i["name"] for i in out_lk.get("items", [])),
        },
    )

    print("\n== net remote: expiry and revocation end sessions ==")
    _, t_end = issue(max_uses=3)
    _, t_end_b = issue(max_uses=1)
    st, out, _ = publish(t_end["token"], "ends")
    end_id = out["remote_id"]
    _exec(
        db_path,
        "update net_remotes set expires_at = ? where remote_id = ?",
        (int(time.time()) - 1, end_id),
    )
    st1, out1, _ = remote_call(
        "POST", "/api/net/remote/heartbeat", t_end["token"], {"remote_id": end_id}
    )
    st2, names = (lambda r: (r[0], [i["name"] for i in r[1].get("items", [])]))(
        remote_call("GET", "/api/net/remote/lookup", t_end["token"])
    )
    st, adm = admin("GET", "/api/net/remotes")
    ended = next(i for i in adm["items"] if i["name"] == "ends")
    g.case(
        "net.remote.session-expiry",
        {
            "heartbeat": {"status": st1, "body": out1},
            "lookup": {"status": st2, "names": names},
            "admin_status": ended["status"],
        },
    )
    st, out, _ = publish(t_end_b["token"], "doomed")
    doomed = out["remote_id"]
    admin("POST", "/api/net/tokens/revoke", {"id": t_end_b["id"]})
    r_hb = remote_call(
        "POST", "/api/net/remote/heartbeat", t_end_b["token"], {"remote_id": doomed}
    )
    r_lk = remote_call("GET", "/api/net/remote/lookup", t_end_b["token"])
    r_rg = publish(t_end_b["token"])
    r_cl = remote_call(
        "POST", "/api/net/remote/close", t_end_b["token"], {"remote_id": doomed}
    )
    g.case(
        "net.remote.revoked-code",
        {
            "heartbeat": {"status": r_hb[0], "body": r_hb[1]},
            "lookup": {"status": r_lk[0], "body": r_lk[1]},
            "register": {"status": r_rg[0], "body": r_rg[1]},
            "close_is_still_allowed": r_cl[0],
        },
    )
    _, t_old = issue()
    _exec(
        db_path,
        "update net_tokens set expires_at = ? where id = ?",
        (int(time.time()) - 1, t_old["id"]),
    )
    r_lk = remote_call("GET", "/api/net/remote/lookup", t_old["token"])
    r_rg = publish(t_old["token"])
    g.case(
        "net.remote.expired-code",
        {
            "lookup": {"status": r_lk[0], "body": r_lk[1]},
            "register": {"status": r_rg[0], "body": r_rg[1]},
        },
    )

    print("\n== net remote: a session never outlives the code ==")
    _, t_short = issue(expires_in_s=600)
    st, out, _ = publish(t_short["token"], "short")
    g.case(
        "net.remote.session-capped-by-code-expiry",
        {
            "status": st,
            "ends_with_the_code": out.get("expires_at") == t_short["expires_at"],
        },
    )

    print("\n== net remote: the host key travels with the address ==")
    _, t_hk = issue(max_uses=2)
    st_hk, out_hk, _ = publish(t_hk["token"], "with-key", host_key=host_key)
    st_nk, out_nk, _ = publish(t_hk["token"], "without-key")
    st_l, out_l, _ = remote_call("GET", "/api/net/remote/lookup", t_hk["token"])
    g.case(
        "net.remote.host-key.roundtrip",
        {
            "registered": [st_hk, st_nk],
            "lookup": sorted(
                [i["name"], i["host_key"]] for i in out_l.get("items", [])
            ),
            "stored": sorted(
                [
                    list(r)
                    for r in sql(
                        "select name, host_key from net_remotes where token_id = ?",
                        (t_hk["id"],),
                    )
                ]
            ),
            "admin_list_has_no_host_key_field": all(
                "host_key" not in i
                for i in admin("GET", "/api/net/remotes")[1].get("items", [])
            ),
        },
    )

    print("\n== net remote: refusals are no-store too ==")
    errs = {}
    for label, (method, path, c, body) in {
        "unknown-code-lookup": ("GET", "/api/net/remote/lookup", "ZZZZZZZZ", None),
        "unknown-code-config": ("GET", "/api/net/remote/config", "ZZZZZZZZ", None),
        "bad-body-register": ("POST", "/api/net/remote/register", code, {"name": 5}),
        "spent-code-register": (
            "POST",
            "/api/net/remote/register",
            t_hk["token"],
            {"name": "x", "address": addr},
        ),
        "gone-heartbeat": (
            "POST",
            "/api/net/remote/heartbeat",
            code,
            {"remote_id": "nope"},
        ),
    }.items():
        st, _, hdrs = remote_call(method, path, c, body)
        errs[label] = {"status": st, "cache_control": hdrs.get("cache-control")}
    g.case("net.remote.errors.no-store", errs)

    print("\n== net remote: the last uses go to exactly that many publishers ==")
    _, t_race = issue(max_uses=3)
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        results = list(
            pool.map(lambda i: publish(t_race["token"], f"racer-{i}")[0], range(10))
        )
    g.case(
        "net.remote.register.race",
        {
            "statuses": sorted(results),
            "used": used_of(t_race["id"]),
            "sessions": sql(
                "select count(*) from net_remotes where token_id = ?", (t_race["id"],)
            )[0][0],
        },
    )

    print("\n== net remote: the table never holds more than it needs ==")
    dump = " ".join(str(r) for r in sql("select * from net_remotes"))
    g.case(
        "net.remote.table-has-no-secret-column",
        {
            "columns": [r[1] for r in sql("pragma table_info(net_remotes)")],
            "code_not_stored_here": code.replace("-", "") not in dump,
        },
    )
    admin(
        "PUT",
        "/api/settings",
        {"net_authorized_keys": "", "net_token_uses": 1, "net_token_expiry_hours": 24},
    )
