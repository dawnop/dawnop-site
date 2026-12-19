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
KEY_C = "C" * 43
IP_A = "203.0.113.7"
IP_B = "203.0.113.8"
HEADERS_KEPT = ("cache-control", "retry-after", "content-type")
STAMPS = (
    "created_at",
    "pw_changed_at",
    "last_msg_at",
    "updated_at",
    "deleted_at",
    "hidden_at",
    "expires_at",
)
# Only the JVM arm can count waiters; the native arm answers null.
ARM_DEPENDENT = ("online", "waiters")
# A room created without a slug gets `r-` and eight Crockford base32 characters.
RANDOM_SLUG = re.compile(r"r-[0-9a-hjkmnp-tv-z]{8}")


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
    """Wall-clock stamps and drawn slugs become a marker (or stay null), at any depth."""
    if isinstance(value, list):
        return [scrub(v) for v in value]
    if isinstance(value, dict):
        return {
            k: (
                "<arm>"
                if k in ARM_DEPENDENT
                else "<ts>"
                if k in STAMPS and v is not None
                else "<random-slug>"
                if k == "slug" and isinstance(v, str) and RANDOM_SLUG.fullmatch(v)
                else scrub(v)
            )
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


def seed_board(base, token):
    """The site has no built-in room, so the case list starts by creating the one it reads."""
    status, _, text = raw(
        base,
        "POST",
        "/api/chat/admin/rooms",
        {"Authorization": f"Bearer {token}"},
        {
            "slug": "board",
            "name": "留言板",
            "topic": "留下你想说的话",
            "slowmode_s": 30,
            "listed": True,
            "attachments": 0,
        },
    )
    assert status == 201, text


def chat_cases(g, base, token):
    seed_board(base, token)
    issued = []  # every room token a recorded answer carried, newest last
    drawn = []  # every server-drawn room slug a recorded answer carried, newest last

    def record(name, method, path, headers=None, body=None, extra=(), slow=False):
        status, kept, text = raw(base, method, path, headers, body, extra)
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = text
        drawn.extend(RANDOM_SLUG.findall(text))
        parsed = scrub(parsed)
        if isinstance(parsed, dict) and "room_token" in parsed:
            # The token is keyed by the server secret and the room's creation second, so its
            # bytes differ per run; its shape is the contract. A wrong shape stays visible.
            if re.fullmatch(r"\d{10}\.[0-9a-f]{64}", str(parsed["room_token"])):
                issued.append(parsed["room_token"])
                parsed = {**parsed, "room_token": "<room-token>"}
        if slow:
            kept, parsed = slow_mode_free(kept, parsed)
        g.case(
            name,
            {
                "method": method,
                "path": RANDOM_SLUG.sub("<random-slug>", path),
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
        "chat.post.format_char_reserved_nick",
        "POST",
        msgs,
        post_headers(),
        {"nick": "站\u200e长", "body": "x"},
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

    # ---- administration ----
    admin = "/api/chat/admin"
    auth = {"Authorization": f"Bearer {token}"}
    for name, method, path in [
        ("rooms", "GET", "/rooms"),
        ("create", "POST", "/rooms"),
        ("update", "PUT", "/rooms/1"),
        ("lock", "POST", "/rooms/1/lock"),
        ("purge", "POST", "/rooms/1/purge"),
        ("delete_room", "POST", "/rooms/1/delete"),
        ("say", "POST", "/rooms/1/messages"),
        ("messages", "GET", "/messages"),
        ("delete_messages", "POST", "/messages/delete"),
        ("bans", "GET", "/bans"),
        ("ban", "POST", "/bans"),
        ("unban", "POST", "/bans/delete"),
        ("settings", "GET", "/settings"),
        ("settings_put", "PUT", "/settings"),
        ("stats", "GET", "/stats"),
    ]:
        record(
            f"chat.admin.noauth.{name}",
            method,
            admin + path,
            None,
            {} if method != "GET" else None,
        )

    # The 30 s slow mode of the room made above would only get in the way below.
    record(
        "chat.admin.board.update", "PUT", admin + "/rooms/1", auth, {"slowmode_s": 0}
    )
    record("chat.admin.rooms.list", "GET", admin + "/rooms", auth)

    # room life cycle
    new_room = {
        "slug": "dawn-lang",
        "name": "  Dawn 语言  ",
        "topic": "关于 dawn-lang 的闲聊",
        "slowmode_s": 0,
        "retention_days": 7,
    }
    status, made = record(
        "chat.admin.room.create", "POST", admin + "/rooms", auth, new_room
    )
    room_id = made["id"] if status == 201 else 0
    room = f"{admin}/rooms/{room_id}"
    record("chat.admin.room.create_duplicate", "POST", admin + "/rooms", auth, new_room)
    for name, body in [
        ("bad_slug", {**new_room, "slug": "Bad Slug"}),
        ("short_slug", {**new_room, "slug": "ab"}),
        ("empty_name", {**new_room, "slug": "empty-name", "name": " "}),
        ("zero_width_name", {**new_room, "slug": "zw-room", "name": "a\u200bb"}),
        ("long_topic", {**new_room, "slug": "long-topic", "topic": "题" * 201}),
        ("bad_slowmode", {**new_room, "slug": "slow-bad", "slowmode_s": 3601}),
        ("bad_retention", {**new_room, "slug": "keep-bad", "retention_days": -1}),
        ("password", {**new_room, "slug": "with-pw", "password": "secret123"}),
        ("password_kind", {**new_room, "slug": "pw-kind", "kind": "password"}),
        ("name_type", {**new_room, "slug": "name-type", "name": 5}),
        ("no_slug", {"name": "x"}),
    ]:
        record(f"chat.admin.room.create_{name}", "POST", admin + "/rooms", auth, body)
    record("chat.admin.room.create_not_json", "POST", admin + "/rooms", auth, b"{nope")
    record("chat.rooms.list_with_new", "GET", "/api/chat/rooms")
    record(
        "chat.admin.room.update",
        "PUT",
        room,
        auth,
        {"name": "Dawn", "listed": False, "retention_days": None, "allow_links": False},
    )
    record("chat.rooms.list_unlisted", "GET", "/api/chat/rooms")
    record("chat.room.new_unlisted", "GET", "/api/chat/rooms/dawn-lang")
    record("chat.admin.room.update_state", "PUT", room, auth, {"state": "closed"})
    record("chat.admin.room.update_empty_name", "PUT", room, auth, {"name": ""})
    record("chat.admin.room.update_type", "PUT", room, auth, {"slowmode_s": "x"})
    record("chat.admin.room.update_unknown", "PUT", admin + "/rooms/9999", auth, {})
    record("chat.admin.room.update_bad_id", "PUT", admin + "/rooms/x", auth, {})

    # visitors and the administrator in the new room
    dl = "/api/chat/rooms/dawn-lang/messages"
    record(
        "chat.post.new_room_link_refused",
        "POST",
        dl,
        post_headers(KEY_A, IP_A),
        {"nick": "小明", "body": "see https://dawnop.com"},
    )
    record(
        "chat.post.new_room",
        "POST",
        dl,
        post_headers(KEY_A, IP_A),
        {"nick": "小明", "body": "hello room"},
    )
    record("chat.admin.say", "POST", room + "/messages", auth, {"body": " 欢迎 "})
    record("chat.admin.say_empty", "POST", room + "/messages", auth, {"body": " "})
    record("chat.admin.say_type", "POST", room + "/messages", auth, {"body": 1})
    record(
        "chat.admin.say_unknown",
        "POST",
        admin + "/rooms/9999/messages",
        auth,
        {"body": "x"},
    )
    record("chat.messages.new_room", "GET", dl)

    # locking
    record("chat.admin.room.lock", "POST", room + "/lock", auth, {})
    record(
        "chat.post.locked_room",
        "POST",
        dl,
        post_headers(KEY_B, IP_B),
        {"nick": "小红", "body": "locked?"},
    )
    record(
        "chat.admin.say_while_locked",
        "POST",
        room + "/messages",
        auth,
        {"body": "公告：房间已锁定"},
    )
    record("chat.messages.after_lock", "GET", dl + "?after=2&wait=0")
    record("chat.admin.room.unlock", "POST", room + "/unlock", auth, {})
    record("chat.admin.room.lock_unknown", "POST", admin + "/rooms/9999/lock", auth, {})

    # the message list
    ml = admin + "/messages"
    record("chat.admin.messages.all", "GET", ml, auth)
    record("chat.admin.messages.room", "GET", ml + "?room=dawn-lang", auth)
    record("chat.admin.messages.text", "GET", ml + "?q=hello", auth)
    record("chat.admin.messages.page", "GET", ml + "?size=2&page=2", auth)
    record("chat.admin.messages.unknown_room", "GET", ml + "?room=nope", auth)
    record("chat.admin.messages.bad_source", "GET", ml + "?source=XYZ", auth)
    record("chat.admin.messages.long_query", "GET", ml + "?q=" + "a" * 121, auth)
    record("chat.admin.messages.size_over", "GET", ml + "?size=101", auth)
    record("chat.admin.messages.deleted_bad", "GET", ml + "?deleted=2", auth)

    # deleting keeps the original for the admin only
    record(
        "chat.admin.messages.delete",
        "POST",
        ml + "/delete",
        auth,
        {"ids": [1, 1, 99999]},
    )
    record(
        "chat.admin.messages.delete_again", "POST", ml + "/delete", auth, {"ids": [1]}
    )
    record(
        "chat.admin.messages.delete_empty", "POST", ml + "/delete", auth, {"ids": []}
    )
    record(
        "chat.admin.messages.delete_type", "POST", ml + "/delete", auth, {"ids": ["1"]}
    )
    record(
        "chat.admin.messages.delete_many",
        "POST",
        ml + "/delete",
        auth,
        {"ids": list(range(1000, 1101))},
    )
    record("chat.messages.after_delete", "GET", msgs + "?after=2&wait=0")
    record("chat.messages.recent_after_delete", "GET", msgs)
    record("chat.admin.messages.deleted_only", "GET", ml + "?deleted=1", auth)
    record("chat.admin.messages.hidden_bad", "GET", ml + "?hidden=2", auth)
    record("chat.admin.messages.hidden_only", "GET", ml + "?hidden=1", auth)

    # recall leaves a placeholder in public history; delete removes the row from it
    record(
        "chat.admin.messages.recall",
        "POST",
        ml + "/recall",
        auth,
        {"ids": [3, 3, 99999]},
    )
    record(
        "chat.admin.messages.recall_again", "POST", ml + "/recall", auth, {"ids": [3]}
    )
    record(
        "chat.admin.messages.recall_empty", "POST", ml + "/recall", auth, {"ids": []}
    )
    record(
        "chat.admin.messages.recall_type", "POST", ml + "/recall", auth, {"ids": ["3"]}
    )
    record("chat.messages.recent_after_recall", "GET", dl)
    record("chat.messages.after_recall", "GET", dl + "?after=0&wait=0")
    record("chat.admin.messages.recalled_only", "GET", ml + "?deleted=1&hidden=0", auth)
    record(
        "chat.admin.messages.delete_recalled",
        "POST",
        ml + "/delete",
        auth,
        {"ids": [3]},
    )
    record(
        "chat.admin.messages.recall_deleted", "POST", ml + "/recall", auth, {"ids": [3]}
    )
    record("chat.messages.recent_after_hide", "GET", dl)
    record("chat.messages.after_hide", "GET", dl + "?after=0&wait=0")
    record("chat.messages.before_after_hide", "GET", dl + "?before=1000")
    record("chat.admin.messages.hidden_after", "GET", ml + "?hidden=1", auth)

    # bans
    ban = admin + "/bans"
    record(
        "chat.admin.ban.member",
        "POST",
        ban,
        auth,
        {"message_id": 2, "scope": "member", "room": "this", "reason": " spam "},
    )
    record(
        "chat.post.banned",
        "POST",
        msgs,
        post_headers(KEY_B, IP_B),
        {"nick": "小红", "body": "still here?"},
    )
    record(
        "chat.post.banned_other_room",
        "POST",
        dl,
        post_headers(KEY_B, IP_B),
        {"nick": "小红", "body": "different room"},
    )
    record("chat.admin.bans.list", "GET", ban, auth)
    record("chat.admin.bans.delete", "POST", ban + "/delete", auth, {"ids": [1]})
    record("chat.admin.bans.delete_again", "POST", ban + "/delete", auth, {"ids": [1]})
    record("chat.admin.bans.delete_empty", "POST", ban + "/delete", auth, {"ids": []})
    record(
        "chat.post.unbanned",
        "POST",
        msgs,
        post_headers(KEY_B, IP_B),
        {"nick": "小红", "body": "back again"},
    )
    record(
        "chat.admin.ban.source_delete_recent",
        "POST",
        ban,
        auth,
        {
            "message_id": 2,
            "scope": "source",
            "room": "all",
            "delete_recent": True,
        },
    )
    record(
        "chat.post.banned_everywhere",
        "POST",
        dl,
        post_headers(KEY_C, IP_B),
        {"nick": "小蓝", "body": "same address"},
    )
    record("chat.messages.after_ban_delete", "GET", msgs)
    for name, body in [
        ("scope", {"message_id": 2, "scope": "ip"}),
        ("room", {"message_id": 2, "scope": "source", "room": "some"}),
        ("hours", {"message_id": 2, "scope": "source", "hours": 87601}),
        ("hours_negative", {"message_id": 2, "scope": "source", "hours": -1}),
        ("reason", {"message_id": 2, "scope": "source", "reason": "x" * 201}),
        ("unknown_message", {"message_id": 99999, "scope": "source"}),
        ("no_message", {"scope": "source"}),
        ("message_type", {"message_id": "2", "scope": "source"}),
    ]:
        record(f"chat.admin.ban.bad_{name}", "POST", ban, auth, body)
    status, said = record(
        "chat.admin.say_for_ban", "POST", room + "/messages", auth, {"body": "staff"}
    )
    staff_id = said["message"]["id"] if status == 201 else 0
    record(
        "chat.admin.ban.staff_message",
        "POST",
        ban,
        auth,
        {"message_id": staff_id, "scope": "member"},
    )

    # purge and delete
    record(
        "chat.admin.room.purge_before", "POST", room + "/purge", auth, {"before_id": 5}
    )
    record(
        "chat.admin.room.purge_type", "POST", room + "/purge", auth, {"before_id": "x"}
    )
    record("chat.admin.room.purge", "POST", room + "/purge", auth, {})
    record("chat.messages.after_purge", "GET", dl + "?after=1&wait=0")
    record(
        "chat.admin.room.purge_unknown", "POST", admin + "/rooms/9999/purge", auth, {}
    )
    record("chat.admin.room.delete", "POST", room + "/delete", auth, {})
    record("chat.admin.room.delete_again", "POST", room + "/delete", auth, {})
    record("chat.room.deleted", "GET", "/api/chat/rooms/dawn-lang")
    record("chat.messages.deleted_room", "GET", dl + "?after=0&wait=5")

    # settings
    settings = admin + "/settings"
    _, current = record("chat.admin.settings.get", "GET", settings, auth)
    record("chat.admin.settings.put_same", "PUT", settings, auth, current)
    record("chat.admin.settings.put_partial", "PUT", settings, auth, {"max_chars": 10})
    record(
        "chat.admin.settings.put_max_chars",
        "PUT",
        settings,
        auth,
        {**current, "max_chars": 10},
    )
    record(
        "chat.post.max_chars_setting",
        "POST",
        msgs,
        post_headers(KEY_C, IP_A),
        {"nick": "小蓝", "body": "x" * 11},
    )
    record(
        "chat.admin.settings.put_unknown",
        "PUT",
        settings,
        auth,
        {**current, "bogus": 1},
    )
    record(
        "chat.admin.settings.put_range",
        "PUT",
        settings,
        auth,
        {**current, "max_chars": 0},
    )
    record(
        "chat.admin.settings.put_range_high",
        "PUT",
        settings,
        auth,
        {**current, "source_minute": 121},
    )
    record(
        "chat.admin.settings.put_type",
        "PUT",
        settings,
        auth,
        {**current, "max_chars": "5"},
    )
    record(
        "chat.admin.settings.put_evidence_zero",
        "PUT",
        settings,
        auth,
        {**current, "evidence_days": 0},
    )
    # With waiting switched off a poll that would park is told to come back, on both arms.
    record(
        "chat.admin.settings.waiters_off",
        "PUT",
        settings,
        auth,
        {**current, "max_waiters": 0},
    )
    record(
        "chat.messages.wait_switched_off",
        "GET",
        msgs + "?after=999&wait=5",
        {"X-Real-IP": IP_A},
    )
    record("chat.admin.settings.restore", "PUT", settings, auth, current)
    record("chat.admin.stats", "GET", admin + "/stats", auth)

    # ---- password rooms (P2) ----
    # Every join below comes from its own address: the per-(room, source) tier would
    # otherwise stop the sequence after five guesses, and the budgets are not what is recorded here.
    joiner = iter(range(1, 250))

    def from_new_ip():
        return {"X-Real-IP": f"198.51.100.{next(joiner)}"}

    def join(name, slug, body, headers=None, extra=(), method="POST"):
        return record(
            name,
            method,
            f"/api/chat/rooms/{slug}/join",
            headers if headers is not None else from_new_ip(),
            body,
            extra,
        )

    def join_pw(name, body, headers=None, extra=(), method="POST"):
        """Password-only entry: no slug in the path, so a password alone finds its room."""
        return record(
            name,
            method,
            "/api/chat/join",
            headers if headers is not None else from_new_ip(),
            body,
            extra,
        )

    def seen(token_value):
        h = {"X-Real-IP": IP_A}
        if token_value is not None:
            h["X-Room-Token"] = token_value
        return h

    def noauth(name, method, path):
        record(f"chat.admin.noauth.{name}", method, admin + path, None, {})

    noauth("password", "POST", "/rooms/1/password")
    noauth("evict", "POST", "/rooms/1/evict")
    noauth("token", "POST", "/rooms/1/token")

    # creating
    status, made = record(
        "chat.admin.pw.create",
        "POST",
        admin + "/rooms",
        auth,
        {
            "slug": "night-owls",
            "name": "夜猫子",
            "kind": "password",
            "password": "secret123",
            "slowmode_s": 0,
        },
    )
    owls_id = made["id"] if status == 201 else 0
    owls = f"{admin}/rooms/{owls_id}"
    status, random_room = record(
        "chat.admin.pw.create_random_slug",
        "POST",
        admin + "/rooms",
        auth,
        {"name": "无名", "kind": "password", "password": "another-pass"},
    )
    random_id = random_room["id"] if status == 201 else 0
    random_slug = drawn[-1] if drawn else "no-such-random-room"
    record(
        "chat.admin.pw.create_without_password",
        "POST",
        admin + "/rooms",
        auth,
        {"slug": "no-pass", "name": "x", "kind": "password"},
    )
    record(
        "chat.admin.pw.create_short_password",
        "POST",
        admin + "/rooms",
        auth,
        {"slug": "short-pass", "name": "x", "kind": "password", "password": "12345"},
    )
    # two rooms never share a password: a password alone opens a room
    record(
        "chat.admin.pw.create_duplicate_password",
        "POST",
        admin + "/rooms",
        auth,
        {"slug": "dup-pw", "name": "x", "kind": "password", "password": "secret123"},
    )
    record(
        "chat.admin.pw.change_duplicate_password",
        "POST",
        f"{admin}/rooms/{random_id}/password",
        auth,
        {"password": "secret123"},
    )
    record(
        "chat.admin.pw.update_refuses_password",
        "PUT",
        owls,
        auth,
        {"password": "sneaky-change"},
    )
    record("chat.admin.pw.rooms_list", "GET", admin + "/rooms", auth)

    # the join endpoint's refusals
    join("chat.join.not_json", "night-owls", b"{nope")
    join("chat.join.no_password", "night-owls", {})
    join("chat.join.password_type", "night-owls", {"password": 5})
    join("chat.join.empty", "night-owls", {"password": ""})
    join("chat.join.too_long", "night-owls", {"password": "字" * 129})
    join(
        "chat.join.bad_source",
        "night-owls",
        {"password": "secret123"},
        {"X-Real-IP": "not-an-ip"},
    )
    join(
        "chat.join.source_twice",
        "night-owls",
        {"password": "secret123"},
        {},
        [("X-Real-IP", "198.51.100.250"), ("X-Real-IP", "198.51.100.251")],
    )
    join("chat.join.method_not_allowed", "night-owls", None, {}, method="GET")
    # unknown, public and wrong must be the same bytes; the golden holds them side by side
    join("chat.join.unknown_room", "no-such-pw-room", {"password": "secret123"})
    join("chat.join.public_room", "board", {"password": "secret123"})
    join("chat.join.wrong_password", "night-owls", {"password": "not-the-one"})
    join("chat.join.ok", "night-owls", {"password": "secret123"})
    token1 = issued[-1] if issued else "<none>"

    # entering by password alone: the same refusals, the same bytes for unknown and wrong
    join_pw("chat.joinpw.not_json", b"{nope")
    join_pw("chat.joinpw.no_password", {})
    join_pw("chat.joinpw.password_type", {"password": 5})
    join_pw("chat.joinpw.empty", {"password": ""})
    join_pw("chat.joinpw.too_long", {"password": "字" * 129})
    join_pw(
        "chat.joinpw.bad_source", {"password": "secret123"}, {"X-Real-IP": "not-an-ip"}
    )
    join_pw(
        "chat.joinpw.source_twice",
        {"password": "secret123"},
        {},
        [("X-Real-IP", "198.51.100.252"), ("X-Real-IP", "198.51.100.253")],
    )
    join_pw("chat.joinpw.method_not_allowed", None, {}, method="GET")
    join_pw("chat.joinpw.unknown_password", {"password": "nobody-has-this"})
    join_pw("chat.joinpw.wrong_password", {"password": "secret1234"})
    join_pw("chat.joinpw.ok", {"password": "secret123"})
    token_pw = issued[-1] if issued else "<none>"
    record("chat.joinpw.room_ok", "GET", "/api/chat/rooms/night-owls", seen(token_pw))
    join_pw("chat.joinpw.ok_random_slug", {"password": "another-pass"})

    # what the token opens
    room_path = "/api/chat/rooms/night-owls"
    record("chat.pw.room_no_token", "GET", room_path, seen(None))
    record("chat.pw.room_bad_token", "GET", room_path, seen("1.deadbeef"))
    record(
        "chat.pw.room_token_twice",
        "GET",
        room_path,
        {"X-Real-IP": IP_A},
        extra=[("X-Room-Token", token1), ("X-Room-Token", token1)],
    )
    record("chat.pw.room_ok", "GET", room_path, seen(token1))
    record("chat.pw.messages_no_token", "GET", room_path + "/messages", seen(None))
    record("chat.pw.messages_empty", "GET", room_path + "/messages", seen(token1))
    record(
        "chat.pw.post_no_token",
        "POST",
        room_path + "/messages",
        post_headers(),
        {"nick": "a", "body": "hi"},
    )
    record(
        "chat.pw.post_bad_token",
        "POST",
        room_path + "/messages",
        {**post_headers(), "X-Room-Token": "1.deadbeef"},
        {"nick": "a", "body": "hi"},
    )
    record(
        "chat.pw.post_ok",
        "POST",
        room_path + "/messages",
        {**post_headers(), "X-Room-Token": token1},
        {"nick": "猫头鹰", "body": "夜里好"},
    )
    record("chat.pw.messages_after_post", "GET", room_path + "/messages", seen(token1))
    record(
        "chat.pw.wait_no_token",
        "GET",
        room_path + "/messages?after=0&wait=5",
        seen(None),
    )
    record(
        "chat.pw.wait_with_news",
        "GET",
        room_path + "/messages?after=0&wait=5",
        seen(token1),
    )
    record(
        "chat.pw.token_of_another_room",
        "GET",
        f"/api/chat/rooms/{random_slug}",
        seen(token1),
    )

    # listing: a password room never shows, listed or not
    record("chat.rooms.list_password_unlisted", "GET", "/api/chat/rooms")
    record("chat.admin.pw.list_it", "PUT", owls, auth, {"listed": True})
    record("chat.rooms.list_password_listed", "GET", "/api/chat/rooms")

    # changing the password, evicting, and taking the password away
    record(
        "chat.admin.pw.change_short",
        "POST",
        owls + "/password",
        auth,
        {"password": "12345"},
    )
    record(
        "chat.admin.pw.change_type",
        "POST",
        owls + "/password",
        auth,
        {"password": 12345678},
    )
    record(
        "chat.admin.pw.change",
        "POST",
        owls + "/password",
        auth,
        {"password": "second-secret"},
    )
    record("chat.pw.room_after_change", "GET", room_path, seen(token1))
    join("chat.join.old_password", "night-owls", {"password": "secret123"})
    join("chat.join.new_password", "night-owls", {"password": "second-secret"})
    join_pw("chat.joinpw.old_password", {"password": "secret123"})
    join_pw("chat.joinpw.new_password", {"password": "second-secret"})
    record(
        "chat.admin.pw.change_taken_by_other",
        "POST",
        f"{admin}/rooms/{random_id}/password",
        auth,
        {"password": "second-secret"},
    )
    token2 = issued[-1] if issued else "<none>"
    record("chat.pw.room_new_token", "GET", room_path, seen(token2))
    record("chat.admin.pw.evict", "POST", owls + "/evict", auth, {})
    record("chat.pw.room_after_evict", "GET", room_path, seen(token2))
    record(
        "chat.pw.post_after_evict",
        "POST",
        room_path + "/messages",
        {**post_headers(), "X-Room-Token": token2},
        {"nick": "猫头鹰", "body": "still here?"},
    )
    join("chat.join.after_evict", "night-owls", {"password": "second-secret"})
    token3 = issued[-1] if issued else "<none>"
    record("chat.pw.room_after_rejoin", "GET", room_path, seen(token3))
    record("chat.admin.pw.evict_public", "POST", admin + "/rooms/1/evict", auth, {})
    record(
        "chat.admin.pw.unknown_room",
        "POST",
        admin + "/rooms/9999/password",
        auth,
        {"password": "whatever-pw"},
    )
    record("chat.admin.pw.evict_unknown", "POST", admin + "/rooms/9999/evict", auth, {})
    record("chat.admin.pw.clear", "POST", owls + "/password", auth, {"password": None})
    record("chat.pw.room_cleared_no_token", "GET", room_path, seen(None))
    record(
        "chat.pw.messages_cleared_with_old_token",
        "GET",
        room_path + "/messages",
        seen(token3),
    )
    join("chat.join.cleared_room", "night-owls", {"password": "second-secret"})
    join_pw("chat.joinpw.cleared_room", {"password": "second-secret"})
    record("chat.rooms.list_cleared", "GET", "/api/chat/rooms")
    record(
        "chat.admin.pw.set_again",
        "POST",
        owls + "/password",
        auth,
        {"password": "third-secret"},
    )
    record("chat.pw.room_set_again_old_token", "GET", room_path, seen(token3))
    record(
        "chat.admin.pw.delete_rooms",
        "POST",
        f"{admin}/rooms/{random_id}/delete",
        auth,
        {},
    )

    # ---- attachments with no object store behind them ----
    # The qiniu suite owns everything that needs a bucket; only the refusals that
    # come before one are pinned here.
    att_ask = board + "/attachments"
    att_body = {"name": "a.png", "size": 10}
    record("chat.att.disabled.ask", "POST", att_ask, post_headers(), att_body)
    record(
        "chat.att.disabled.complete", "POST", att_ask + "/1/complete", post_headers()
    )
    record(
        "chat.att.disabled.unknown_room",
        "POST",
        "/api/chat/rooms/no-such-room/attachments",
        post_headers(),
        att_body,
    )
    _, saved = record("chat.att.settings.get", "GET", settings, auth)
    record(
        "chat.att.settings.enable",
        "PUT",
        settings,
        auth,
        {**saved, "att_enabled": 1},
    )
    record("chat.att.room.off", "POST", att_ask, post_headers(), att_body)
    record("chat.att.room.enable", "PUT", admin + "/rooms/1", auth, {"attachments": 1})
    record("chat.att.unconfigured.ask", "POST", att_ask, post_headers(), att_body)
    record(
        "chat.att.unconfigured.complete_unknown",
        "POST",
        att_ask + "/1/complete",
        post_headers(),
    )
    record(
        "chat.att.room.bad_mode", "PUT", admin + "/rooms/1", auth, {"attachments": 3}
    )
    record("chat.att.room.disable", "PUT", admin + "/rooms/1", auth, {"attachments": 0})
    record("chat.att.settings.disable", "PUT", settings, auth, saved)

    # ---- the owner's attachment tools with no object store ----
    record("chat.att.admin.list", "GET", admin + "/attachments", auth)
    record(
        "chat.att.admin.list.no_such_room",
        "GET",
        admin + "/attachments?room=nope",
        auth,
    )
    record("chat.att.admin.blocked_hashes", "GET", admin + "/blocked-hashes", auth)
    record(
        "chat.att.admin.destroy.unconfigured",
        "POST",
        admin + "/attachments/destroy",
        auth,
        {"ids": [1]},
    )
    record(
        "chat.att.admin.destroy.unconfigured_validated_first",
        "POST",
        admin + "/attachments/destroy",
        auth,
        {"ids": []},
    )
    record(
        "chat.att.admin.messages_filter",
        "GET",
        admin + "/messages?has_attachments=1",
        auth,
    )
