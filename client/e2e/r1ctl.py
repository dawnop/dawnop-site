#!/usr/bin/env python3
"""Backend side of client/e2e/remote-r1.sh: prepare a disposable site, then act
as its administrator.

  r1ctl.py prepare WORK PORT DERP_HOST DERP_PORT DERP_PIN STUN_PORT JAR
      builds the contract fixture database, writes the .env (relay settings
      included, no object store) and runs the schema migration. Prints the path
      of the .env.
  r1ctl.py admin BASE keys FILE          set net_authorized_keys from FILE
  r1ctl.py admin BASE issue [USES]       issue a join code, print it
  r1ctl.py admin BASE remotes            print the remote sessions as JSON
  r1ctl.py admin BASE close ID           force a session closed
  r1ctl.py admin BASE revoke ID          revoke a join code

The fixture comes from backend-dawn/scripts (the same one the contract suites
use), so the admin account is its FIXTURE_USER.
"""

import json
import os
import pathlib
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

SCRIPTS = pathlib.Path(__file__).resolve().parents[2] / "backend-dawn" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import contract_fixture  # noqa: E402
import contract_run  # noqa: E402

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def prepare(work, port, host, derp_port, pin, stun, jar):
    work = pathlib.Path(work)
    db = work / "site.db"
    envf = work / "site.env"
    contract_fixture.build(str(db))
    contract_run.env_file(envf, db, int(port))
    with envf.open("a") as f:
        f.write(
            f"TAILCAT_DERP_HOST={host}\nTAILCAT_DERP_PORT={derp_port}\n"
            f"TAILCAT_DERP_CERT_PIN={pin}\nTAILCAT_DERP_STUN_PORT={stun}\n"
        )

    subprocess.run(
        ["java", "-jar", jar, "--migrate"],
        env={**os.environ, "DAWNOP_ENV": str(envf)},
        check=True,
        capture_output=True,
        timeout=120,
    )
    print(envf)


def call(base, token, method, path, body=None):
    data = None
    headers = {"Authorization": f"Bearer {token}"}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with OPENER.open(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        sys.exit(f"{method} {path}: {e.code} {e.read().decode()}")


def admin(base, action, args):
    token = contract_run.login(base)
    if action == "keys":
        text = pathlib.Path(args[0]).read_text()
        call(base, token, "PUT", "/api/settings", {"net_authorized_keys": text})
    elif action == "issue":
        uses = int(args[0]) if args else 1
        out = call(base, token, "POST", "/api/net/tokens", {"max_uses": uses})
        print(out["token"])
    elif action == "used":
        want = args[0].replace("-", "").upper()
        for t in call(base, token, "GET", "/api/net/tokens")["items"]:
            if t["token"].replace("-", "").upper() == want:
                print(t["used"])
                break
        else:
            sys.exit("no such code in the admin list")
    elif action == "remotes":
        print(json.dumps(call(base, token, "GET", "/api/net/remotes")))
    elif action == "close":
        call(base, token, "POST", "/api/net/remotes/close", {"id": int(args[0])})
    elif action == "revoke":
        call(base, token, "POST", "/api/net/tokens/revoke", {"id": int(args[0])})
    else:
        sys.exit(f"unknown admin action {action!r}")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd = sys.argv[1]
    if cmd == "prepare":
        prepare(*sys.argv[2:9])
    elif cmd == "admin":
        admin(sys.argv[2], sys.argv[3], sys.argv[4:])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
