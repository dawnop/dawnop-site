"""Public chat cases, run as the last block of contract_edge.

They live in the edge suite (and golden/edge.json) because they write: the
suite runs against a freshly seeded database, so ids, seqs and tags are the same
on every run. Wall-clock fields are scrubbed from bodies; what a golden cannot
own is replaced by a fixed marker, never dropped, so a missing field still
shows up as a diff.

Every case records status, the headers that carry meaning here (Cache-Control,
Retry-After, Content-Type) and the body.
"""

import http.client
import json
import re
import urllib.parse

from contract_golden import TRANSPORT_STATUS, transport_error

KEY_A = "A" * 43
KEY_B = "B" * 43
IP_A = "203.0.113.7"
IP_B = "203.0.113.8"
HEADERS_KEPT = ("cache-control", "retry-after", "content-type")
STAMPS = ("created_at", "last_msg_at")


def raw(base, method, path, headers=None, body=None, extra_pairs=()):
    """(status, kept response headers, text). `extra_pairs` may repeat a header."""
    parts = urllib.parse.urlsplit(base)
    conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=30)
    try:
        conn.putrequest(method, path)
        data = None
        hdrs = dict(headers or {})
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            hdrs.setdefault("Content-Type", "application/json")
            hdrs["Content-Length"] = str(len(data))
        for k, v in hdrs.items():
            conn.putheader(k, v)
        for k, v in extra_pairs:
            conn.putheader(k, v)
        conn.endheaders(data)
        resp = conn.getresponse()
        text = resp.read().decode("utf-8", "replace")
        kept = {k.lower(): v for k, v in resp.getheaders() if k.lower() in HEADERS_KEPT}
        return resp.status, kept, text
    except Exception as e:  # noqa: BLE001 - transport failure is a case failure
        return TRANSPORT_STATUS, {}, transport_error(e)
    finally:
        conn.close()


def scrub(value):
    """Wall-clock stamps become a marker (or stay null), at any depth."""
    if isinstance(value, list):
        return [scrub(v) for v in value]
    if isinstance(value, dict):
        return {
            k: ("<ts>" if k in STAMPS and v is not None else scrub(v))
            for k, v in value.items()
        }
    return value


def slow_mode_free(headers, body):
    """Slow-mode's wait depends on how many wall-clock seconds the previous
    post took to land (29 or 30), so only its range is recorded."""
    wait = headers.get("retry-after")
    if wait is not None and wait.isdigit() and 1 <= int(wait) <= 30:
        headers = {**headers, "retry-after": "<=30"}
    if isinstance(body, dict) and isinstance(body.get("detail"), str):
        body = {**body, "detail": re.sub(r"\d+ 秒", "N 秒", body["detail"])}
    return headers, body


def post_headers(key=KEY_A, ip=IP_A):
    return {"X-Chat-Key": key, "X-Real-IP": ip}


def chat_cases(g, base):
    def record(name, method, path, headers=None, body=None, extra=(), slow=False):
        status, kept, text = raw(base, method, path, headers, body, extra)
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = text
        parsed = scrub(parsed)
        if slow:
            kept, parsed = slow_mode_free(kept, parsed)
        g.case(
            name,
            {
                "method": method,
                "path": path,
                "status": status,
                "headers": kept,
                "body": parsed,
            },
        )
        return status, parsed

    board = "/api/chat/rooms/board"
    msgs = board + "/messages"

    # ---- reads before anything is posted ----
    record("chat.rooms.list", "GET", "/api/chat/rooms")
    record("chat.room.board", "GET", board)
    record("chat.room.unknown", "GET", "/api/chat/rooms/no-such-room")
    record("chat.messages.empty", "GET", msgs)
    record("chat.messages.unknown_room", "GET", "/api/chat/rooms/no-such-room/messages")
    for name, query in [
        ("limit_zero", "limit=0"),
        ("limit_over", "limit=101"),
        ("limit_text", "limit=x"),
        ("before_zero", "before=0"),
        ("after_negative", "after=-1"),
        ("wait_over", "wait=26"),
        ("after_and_before", "after=1&before=2"),
    ]:
        record(f"chat.messages.bad_{name}", "GET", f"{msgs}?{query}")

    # ---- posting refusals that must write nothing ----
    record(
        "chat.post.no_key",
        "POST",
        msgs,
        {"X-Real-IP": IP_A},
        {"nick": "a", "body": "x"},
    )
    record(
        "chat.post.bad_key",
        "POST",
        msgs,
        post_headers(key="short"),
        {"nick": "a", "body": "x"},
    )
    record(
        "chat.post.key_twice",
        "POST",
        msgs,
        {"X-Real-IP": IP_A},
        {"nick": "a", "body": "x"},
        extra=[("X-Chat-Key", KEY_A), ("X-Chat-Key", KEY_B)],
    )
    record(
        "chat.post.bad_source",
        "POST",
        msgs,
        {"X-Chat-Key": KEY_A, "X-Real-IP": "not-an-ip"},
        {"nick": "a", "body": "x"},
    )
    record("chat.post.not_json", "POST", msgs, post_headers(), b"{nope")
    record(
        "chat.post.nick_type", "POST", msgs, post_headers(), {"nick": 5, "body": "x"}
    )
    record(
        "chat.post.empty_nick", "POST", msgs, post_headers(), {"nick": " ", "body": "x"}
    )
    record(
        "chat.post.reserved_nick",
        "POST",
        msgs,
        post_headers(),
        {"nick": "Admin", "body": "x"},
    )
    record(
        "chat.post.invisible_nick",
        "POST",
        msgs,
        post_headers(),
        {"nick": "站\u200b长", "body": "x"},
    )
    record(
        "chat.post.bidi_nick",
        "POST",
        msgs,
        post_headers(),
        {"nick": "a\u202eb", "body": "x"},
    )
    record(
        "chat.post.bidi_body",
        "POST",
        msgs,
        post_headers(),
        {"nick": "a", "body": "x\u202ey"},
    )
    record(
        "chat.post.empty_body",
        "POST",
        msgs,
        post_headers(),
        {"nick": "a", "body": "  \n "},
    )
    record(
        "chat.post.control_char",
        "POST",
        msgs,
        post_headers(),
        {"nick": "a", "body": "x\u0007y"},
    )
    record(
        "chat.post.too_long",
        "POST",
        msgs,
        post_headers(),
        {"nick": "a", "body": "字" * 1001},
    )
    record(
        "chat.post.too_many_links",
        "POST",
        msgs,
        post_headers(),
        {"nick": "a", "body": "http://a http://b http://c http://d"},
    )
    record(
        "chat.post.bad_client_id",
        "POST",
        msgs,
        post_headers(),
        {"nick": "a", "body": "x", "client_id": "has space"},
    )
    record(
        "chat.post.oversized_body",
        "POST",
        msgs,
        post_headers(),
        {"nick": "a", "body": "x" * 9000},
    )
    record(
        "chat.post.unknown_room",
        "POST",
        "/api/chat/rooms/no-such-room/messages",
        post_headers(),
        {"nick": "a", "body": "x"},
    )
    record("chat.messages.still_empty", "GET", msgs)

    # ---- posting ----
    record(
        "chat.post.ok_a",
        "POST",
        msgs,
        post_headers(KEY_A, IP_A),
        {"nick": "  小明  ", "body": "  你好 https://dawnop.com  ", "client_id": "c-1"},
    )
    record(
        "chat.post.replay",
        "POST",
        msgs,
        post_headers(KEY_A, IP_A),
        {"nick": "小明", "body": "你好 https://dawnop.com", "client_id": "c-1"},
    )
    record(
        "chat.post.slow_mode",
        "POST",
        msgs,
        post_headers(KEY_A, IP_A),
        {"nick": "小明", "body": "第二条"},
        slow=True,
    )
    record(
        "chat.post.ok_b",
        "POST",
        msgs,
        post_headers(KEY_B, IP_B),
        {"nick": "小红", "body": "line one\nline two"},
    )

    # ---- reads after ----
    record("chat.rooms.list_after", "GET", "/api/chat/rooms")
    record("chat.room.board_after", "GET", board)
    record("chat.messages.recent", "GET", msgs)
    record("chat.messages.limit_one", "GET", msgs + "?limit=1")
    record("chat.messages.before", "GET", msgs + "?before=2")
    record("chat.messages.before_first", "GET", msgs + "?before=1")
    record("chat.messages.after_zero", "GET", msgs + "?after=0")
    record("chat.messages.after_one", "GET", msgs + "?after=1")
    record("chat.messages.after_current", "GET", msgs + "?after=2")
    # A poll that already has news answers at once on both arms, whatever the hub does;
    # one that would park is timing and lives in check-chat.py.
    record(
        "chat.messages.wait_with_news",
        "GET",
        msgs + "?after=0&wait=5",
        {"X-Real-IP": IP_A},
    )
    record(
        "chat.messages.wait_bad_source",
        "GET",
        msgs + "?after=2&wait=5",
        {"X-Real-IP": "not-an-ip"},
    )
    record(
        "chat.messages.wait_unknown_room",
        "GET",
        "/api/chat/rooms/no-such-room/messages?after=0&wait=5",
        {"X-Real-IP": IP_A},
    )
    record("chat.messages.method_not_allowed", "PUT", msgs, post_headers(), {})
