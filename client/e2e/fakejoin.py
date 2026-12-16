"""A minimal stand-in for POST /api/net/join, for the dawnnet end-to-end test.

It checks the X-Net-Token header and answers with the next prepared credential.
Wrong code: 404. No credential left: 410. Same status codes as the real service.
"""

import argparse
import json
from http.server import BaseHTTPRequestHandler, HTTPServer


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--token", default="ABCDEFGH")
    ap.add_argument("--network", required=True)
    ap.add_argument("--peer", action="append", required=True)
    ap.add_argument("--cred", action="append", required=True)
    ap.add_argument("--pubkey-file", required=True)
    args = ap.parse_args()

    with open(args.pubkey_file) as f:
        pubkey = f.read().strip()
    creds = list(args.cred)

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: dict) -> None:
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            if self.path != "/api/net/join":
                self._send(404, {"detail": "not found"})
            elif self.headers.get("X-Net-Token") != args.token:
                self._send(404, {"detail": "unknown join code"})
            elif not creds:
                self._send(410, {"detail": "join code used up"})
            else:
                self._send(
                    201,
                    {
                        "device_id": f"E2E{len(creds):04d}",
                        "network_name": args.network,
                        "credential": creds.pop(0),
                        "peers": args.peer,
                        "ssh_authorized_keys": [pubkey],
                        "expires_at": 4102444800,
                        "echo_name": body.get("name"),
                    },
                )

        def log_message(self, fmt: str, *a: object) -> None:
            print("fakejoin:", fmt % a, flush=True)

    HTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
