"""Chat attachment cases, run inside the qiniu suite's backend (the one wired to
the fake bucket). The plain suites have no object store, so they can only pin the
refusals that come before it; everything that needs a bucket is here: the slot and
its credential, the upload spent against the fake, the server's own judgement of
what arrived (stat + imageInfo), the file-manager mirror, the orphan ledger.

What the golden pins is what a client can observe. The things a golden cannot
hold (keys, tokens, deadlines, ids' order across runs) are replaced by a fixed
marker, never dropped, so a missing field still shows up as a diff.
"""

import base64
import hashlib
import json
import mimetypes
import re
import sqlite3
import struct
import threading
import time
import urllib.error
import urllib.request
import zlib

import contract_chat

KEY_A = contract_chat.KEY_A
KEY_B = contract_chat.KEY_B
KEY_C = contract_chat.KEY_C
IP_A = contract_chat.IP_A
IP_B = contract_chat.IP_B

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# Object keys the backend mints for attachments: chat/<32 hex>[.ext]
CHAT_KEY = re.compile(r"chat/[0-9a-f]{32}(?:\.[0-9a-z]+)?")
# A signed read URL's tail; both parts move every run.
SIGNED = re.compile(r"e=\d+&token=[^&\s\"<]+")
HOSTS = re.compile(r"https?://(?:localhost|127\.0\.0\.1):\d+")


def png(width=16, height=8):
    """A real, tiny PNG of the given size."""

    def chunk(kind, data):
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data))
        )

    rows = b"".join(b"\x00" + b"\x10\x20\x30\xff" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def heic(width=16, height=8):
    """Header-only HEIC: the ftyp brand and an ispe box, which is all imageInfo reads."""
    return (
        b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00heicmif1"
        + b"\x00\x00\x00\x14ispe\x00\x00\x00\x00"
        + struct.pack(">II", width, height)
    )


def jpeg(width=20, height=10):
    """Header-only JPEG: enough for a decoder that reads the frame header."""
    return (
        b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
        + b"\xff\xc0\x00\x11\x08"
        + struct.pack(">HH", height, width)
        + b"\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01"
        + b"\xff\xd9"
    )


SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><script>1</script></svg>'
HTML = b"<!doctype html><script>alert(1)</script>"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def norm(value):
    """Replace what moves between runs with fixed markers, at any depth."""
    if isinstance(value, list):
        return [norm(v) for v in value]
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k in ("urls_expire_at", "expires_at") and isinstance(v, int):
                out[k] = "<deadline>"
            elif k == "token" and isinstance(v, str):
                out[k] = "<upload-token>"
            elif k == "key" and isinstance(v, str):
                out[k] = "<key>"
            else:
                out[k] = norm(v)
        return out
    if isinstance(value, str):
        text = HOSTS.sub("<fake-qiniu>", value)
        text = CHAT_KEY.sub("chat/<key>", text)
        return SIGNED.sub("e=<deadline>&token=<signature>", text)
    return value


def put_policy(token):
    parts = token.split(":")
    pad = "=" * (-len(parts[2]) % 4)
    return json.loads(base64.urlsafe_b64decode(parts[2] + pad))


def run(g, base, token, fake, db_path, fake_base, spend):  # noqa: C901 - a case list
    contract_chat.seed_board(base, token)
    board = "/api/chat/rooms/board"
    vault = "/api/chat/rooms/vault"
    made = {}

    def sql(statement, params=()):
        with sqlite3.connect(db_path) as con:
            return con.execute(statement, params).fetchall()

    def execute(statement, params=()):
        with sqlite3.connect(db_path) as con:
            con.execute(statement, params)

    def call(method, path, headers=None, body=None, extra=()):
        status, kept, text = contract_chat.raw(base, method, path, headers, body, extra)
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = text
        return status, kept, parsed

    def admin(method, path, body=None):
        status, _, out = call(method, path, {"Authorization": f"Bearer {token}"}, body)
        return status, out

    def member(key=KEY_A, ip=IP_A, room_token=None):
        h = {"X-Chat-Key": key, "X-Real-IP": ip}
        if room_token:
            h["X-Room-Token"] = room_token
        return h

    def record(name, method, path, headers=None, body=None, extra=()):
        status, kept, parsed = call(method, path, headers, body, extra)
        g.case(
            name,
            {
                "method": method,
                "path": path,
                "status": status,
                "headers": kept,
                "body": norm(parsed),
            },
        )
        return status, parsed

    def settings(**changes):
        status, current = admin("GET", "/api/chat/admin/settings")
        assert status == 200, current
        status, out = admin("PUT", "/api/chat/admin/settings", {**current, **changes})
        assert status == 200, out
        return out

    declared = {}

    def ask(room, name, size, hint=None, key=KEY_A, ip=IP_A, room_token=None):
        body = {"name": name, "size": size}
        if hint:
            body["kind_hint"] = hint
        out = call(
            "POST",
            f"{room}/attachments",
            member(key, ip, room_token),
            body,
        )
        if isinstance(out[2], dict) and "key" in out[2]:
            # what a browser puts on the form part: the type of the file's extension
            declared[out[2]["key"]] = (
                mimetypes.guess_type(name)[0] or "application/octet-stream"
            )
        return out

    def upload(slot, content):
        status, out = spend(
            fake_base,
            slot["token"],
            slot["key"],
            content,
            declared.get(slot["key"], "application/octet-stream"),
        )
        return status, out

    def finish(room, att_id, key=KEY_A, ip=IP_A, room_token=None):
        return call(
            "POST",
            f"{room}/attachments/{att_id}/complete",
            member(key, ip, room_token),
        )

    def get_url(url):
        """Fetch a signed URL from the fake over plain HTTP, as a browser would from the CDN."""
        plain = HOSTS.sub(fake_base, url, count=1)
        req = urllib.request.Request(plain)
        try:
            with OPENER.open(req, timeout=10) as resp:
                return resp.status, dict(resp.headers.items()), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers.items()), e.read()

    made["get_url"] = get_url
    made["ask"] = ask
    made["upload"] = upload
    made["finish"] = finish
    made["member"] = member
    made["call"] = call
    made["admin"] = admin
    made["record"] = record
    made["sql"] = sql
    made["execute"] = execute
    made["settings"] = settings

    print("\n== chat attachments: dark by default ==")
    fake.clear_calls()
    record(
        "chat.att.off.by_default",
        "POST",
        f"{board}/attachments",
        member(),
        {"name": "a.png", "size": 10},
    )
    record(
        "chat.att.off.complete",
        "POST",
        f"{board}/attachments/1/complete",
        member(),
    )
    record("chat.att.off.room_shows_none", "GET", board)

    print("\n== chat attachments: switching on ==")
    settings(att_enabled=1)
    # fixed sums the cases below depend on, whatever the defaults are
    settings(
        att_enabled=1,
        att_source_minute=60,
        att_source_day=2000,
        att_pending_per_member=50,
        att_max_image_bytes=100000,
        att_max_file_bytes=200000,
    )
    record(
        "chat.att.room_off",
        "POST",
        f"{board}/attachments",
        member(),
        {"name": "a.png", "size": 10},
    )
    status, out = admin("PUT", "/api/chat/admin/rooms/1", {"attachments": 1})
    g.case(
        "chat.att.setup.board_images",
        {"status": status, "attachments": out.get("attachments")},
    )
    status, out = admin("PUT", "/api/chat/admin/rooms/1", {"attachments": 3})
    g.case("chat.att.setup.mode_range", {"status": status})
    status, out = admin(
        "POST",
        "/api/chat/admin/rooms",
        {
            "slug": "vault",
            "name": "密室",
            "kind": "password",
            "password": "contract-vault-pass",
            "slowmode_s": 0,
        },
    )
    g.case(
        "chat.att.setup.vault",
        {
            "status": status,
            "attachments": out.get("attachments"),
            "kind": out.get("kind"),
        },
    )
    status, _, joined = call(
        "POST",
        f"{vault}/join",
        {"X-Real-IP": IP_B},
        {"password": "contract-vault-pass"},
    )
    room_token = joined.get("room_token", "") if isinstance(joined, dict) else ""
    made["room_token"] = room_token
    record("chat.att.room_shows_mode", "GET", board)

    print("\n== chat attachments: refusals that write nothing ==")
    before = sql("select count(*) from chat_attachments")[0][0]
    ok_body = {"name": "a.png", "size": 10}
    h = member()
    record(
        "chat.att.ask.unknown_room",
        "POST",
        "/api/chat/rooms/no-such/attachments",
        h,
        ok_body,
    )
    record(
        "chat.att.ask.password_room_no_token",
        "POST",
        f"{vault}/attachments",
        h,
        ok_body,
    )
    record(
        "chat.att.ask.no_key",
        "POST",
        f"{board}/attachments",
        {"X-Real-IP": IP_A},
        ok_body,
    )
    record(
        "chat.att.ask.bad_key",
        "POST",
        f"{board}/attachments",
        member(key="short"),
        ok_body,
    )
    record(
        "chat.att.ask.key_twice",
        "POST",
        f"{board}/attachments",
        {"X-Real-IP": IP_A},
        ok_body,
        extra=[("X-Chat-Key", KEY_A), ("X-Chat-Key", KEY_B)],
    )
    record("chat.att.ask.not_json", "POST", f"{board}/attachments", h, b"{nope")
    record(
        "chat.att.ask.size_type",
        "POST",
        f"{board}/attachments",
        h,
        {"name": "a.png", "size": "10"},
    )
    record("chat.att.ask.no_size", "POST", f"{board}/attachments", h, {"name": "a.png"})
    record(
        "chat.att.ask.size_zero",
        "POST",
        f"{board}/attachments",
        h,
        {"name": "a.png", "size": 0},
    )
    record(
        "chat.att.ask.body_too_big",
        "POST",
        f"{board}/attachments",
        h,
        {"name": "a" * 3000, "size": 1},
    )
    for label, name in [
        ("path", "../a.png"),
        ("blank", " a.png"),
        ("svg", "a.svg"),
        ("html", "a.html"),
        ("exe", "a.EXE"),
        ("bidi", "a‮gpj.png"),
        ("empty", ""),
    ]:
        record(
            f"chat.att.ask.name_{label}",
            "POST",
            f"{board}/attachments",
            h,
            {"name": name, "size": 10},
        )
    record(
        "chat.att.ask.hint_bad",
        "POST",
        f"{board}/attachments",
        h,
        {"name": "a.png", "size": 10, "kind_hint": "video"},
    )
    record(
        "chat.att.ask.file_in_image_room",
        "POST",
        f"{board}/attachments",
        h,
        {"name": "a.pdf", "size": 10, "kind_hint": "file"},
    )
    record(
        "chat.att.ask.too_big",
        "POST",
        f"{board}/attachments",
        h,
        {"name": "a.png", "size": 100001},
    )
    g.case(
        "chat.att.ask.refusals_wrote_nothing",
        {"rows_added": sql("select count(*) from chat_attachments")[0][0] - before},
    )

    print("\n== chat attachments: a picture, end to end ==")
    pic = png(16, 8)
    status, kept, slot = ask(board, "截图 1.png", len(pic))
    g.case(
        "chat.att.ask.ok",
        {
            "status": status,
            "headers": kept,
            "body": norm(slot),
            "body_fields": sorted(slot),
        },
    )
    policy = put_policy(slot["token"])
    g.case(
        "chat.att.credential",
        {
            "scope_is_the_key": policy["scope"].endswith(":" + slot["key"]),
            "key_under_chat": bool(
                re.fullmatch(r"chat/[0-9a-f]{32}\.png", slot["key"])
            ),
            "insert_only": policy.get("insertOnly"),
            "fsize_limit_is_the_declared_size": policy.get("fsizeLimit") == len(pic),
            "images_only": policy.get("mimeLimit"),
            "lives_ten_minutes": 590 <= policy["deadline"] - int(time.time()) <= 601,
            "expires_at_is_the_deadline": slot["expires_at"] == policy["deadline"],
        },
    )
    row = sql(
        "select state,kind,declared_size,mirror_path,member_digest != '', source_digest != '' from chat_attachments where id=?",
        (slot["attachment_id"],),
    )[0]
    ledger = sql("select path from pending_uploads where key=?", (slot["key"],))
    g.case(
        "chat.att.ask.rows",
        {
            "attachment_row": [
                row[0],
                row[1],
                row[2],
                re.sub(r"\d{4}-\d\d", "<yyyy-mm>", row[3]).replace(
                    f"/{slot['attachment_id']}-", "/<id>-"
                ),
                row[4],
                row[5],
            ],
            "ledger_path_is_the_mirror_path": [
                re.sub(r"\d{4}-\d\d", "<yyyy-mm>", p[0]).replace(
                    f"/{slot['attachment_id']}-", "/<id>-"
                )
                for p in ledger
            ],
            "mirror_row_yet": sql(
                "select count(*) from files where key=?", (slot["key"],)
            )[0][0],
        },
    )
    status, _, out = finish(board, slot["attachment_id"])
    g.case("chat.att.complete.before_upload", {"status": status, "body": norm(out)})
    status, _ = upload(slot, pic + b"x")
    g.case("chat.att.upload.over_the_declared_size", {"status": status})
    status, _ = upload(slot, pic)
    g.case("chat.att.upload.ok", {"status": status})
    status, _ = upload(slot, pic)
    g.case("chat.att.upload.twice", {"status": status})
    status, _, out = finish(board, slot["attachment_id"], key=KEY_B, ip=IP_B)
    g.case("chat.att.complete.other_member", {"status": status, "body": norm(out)})
    status, _, out = finish(vault, slot["attachment_id"], room_token=room_token)
    g.case("chat.att.complete.other_room", {"status": status, "body": norm(out)})
    status, _, out = finish(board, 999999)
    g.case("chat.att.complete.no_such_id", {"status": status, "body": norm(out)})
    fake.clear_calls()
    status, kept, done = finish(board, slot["attachment_id"])
    g.case(
        "chat.att.complete.image",
        {"status": status, "headers": kept, "body": norm(done)},
    )
    g.case(
        "chat.att.complete.what_the_bucket_was_asked",
        {
            "calls": norm(
                [
                    {k: v for k, v in c.items() if k != "key"} | {"key": "<key>"}
                    for c in fake.calls()
                    if c.get("op") in ("stat", "imageInfo", "head")
                ]
            )
        },
    )
    made["picture"] = (slot, done)
    mirror = sql(
        "select path,size,content_type,is_dir from files where key=?", (slot["key"],)
    )
    g.case(
        "chat.att.complete.mirror",
        {
            "files_row": [
                [
                    re.sub(r"\d{4}-\d\d", "<yyyy-mm>", m[0]).replace(
                        f"/{slot['attachment_id']}-", "/<id>-"
                    ),
                    m[1],
                    m[2],
                    m[3],
                ]
                for m in mirror
            ],
            "ledger_rows_left": sql(
                "select count(*) from pending_uploads where key=?", (slot["key"],)
            )[0][0],
            "state": list(
                sql(
                    "select state,kind,size,width,height from chat_attachments where id=?",
                    (slot["attachment_id"],),
                )[0]
            ),
            "hash_is_the_buckets": sql(
                "select hash from chat_attachments where id=?", (slot["attachment_id"],)
            )[0][0]
            == hashlib.sha1(pic).hexdigest(),
            "directories": [
                re.sub(r"\d{4}-\d\d", "<yyyy-mm>", d[0])
                for d in sql(
                    "select path from files where is_dir=1 and path like 'chat%' order by path"
                )
            ],
        },
    )
    status, _, out = finish(board, slot["attachment_id"])
    g.case("chat.att.complete.twice", {"status": status, "body": norm(out)})

    # the URLs a client gets are the three re-encoded forms; fetch each as a browser would
    fetched = {}
    for name in ("thumb_url", "view_url", "download_url"):
        st, headers, body = get_url(done[name])
        fetched[name] = {
            "status": st,
            "content_type": headers.get("Content-Type"),
            "disposition": headers.get("Content-Disposition"),
            "is_the_original": body == pic,
        }
    fake_ops = [
        [c["op"], c.get("ok")] for c in fake.calls() if c.get("op") == "imageView2"
    ]
    g.case("chat.att.read.urls_work", {"fetched": fetched, "fops_served": fake_ops})
    original_url = re.sub(
        r"\?imageView2[^&]*(&attname=[^&]*)?&", "?", done["thumb_url"]
    )
    st, _, _ = get_url(original_url)
    g.case("chat.att.read.original_url_is_not_signed_for_anyone", {"status": st})
    forged = done["thumb_url"].replace("/w/480/h/480", "/w/9999/h/9999")
    st, _, _ = get_url(forged)
    g.case("chat.att.read.edited_fop_is_refused", {"status": st})
    fake.clear_calls()

    # an iPhone picture: qiniu's sniffer calls HEIC octet-stream, so a sniffing credential would
    # refuse it in a picture-only room; the declared type and imageInfo accept it
    mimetypes.add_type("image/heic", ".heic")
    shot = heic(40, 30)
    status, _, slot = ask(board, "IMG_0001.heic", len(shot))
    st_up, _ = upload(slot, shot)
    status_c, _, out_c = finish(board, slot["attachment_id"])
    g.case(
        "chat.att.complete.heic_picture_room",
        {
            "policy_detects_mime": put_policy(slot["token"]).get("detectMime"),
            "upload_status": st_up,
            "complete_status": status_c,
            "kind": out_c.get("kind") if isinstance(out_c, dict) else None,
            "width": out_c.get("width") if isinstance(out_c, dict) else None,
        },
    )

    print("\n== chat attachments: what is not a picture ==")
    # mimeLimit: a picture-only room's credential refuses non-pictures at upload time
    status, _, slot = ask(board, "page.jpg", len(HTML))
    st_up, _ = upload(slot, HTML)
    status_c, _, out_c = finish(board, slot["attachment_id"])
    g.case(
        "chat.att.html_as_jpg.picture_room",
        {
            "upload_status": st_up,
            "complete_status": status_c,
            "complete_body": norm(out_c),
            "policy_images_only": put_policy(slot["token"]).get("mimeLimit"),
            "object_in_bucket": slot["key"] in fake.keys(),
        },
    )
    execute("update chat_rooms set attachments=2 where slug='board'")
    # no mimeLimit in a files room: the bytes land, and the server's own check refuses them
    status, _, slot = ask(board, "page.jpg", len(HTML))
    st_up, _ = upload(slot, HTML)
    fake.clear_calls()
    status_c, _, out_c = finish(board, slot["attachment_id"])
    g.case(
        "chat.att.html_as_jpg.files_room",
        {
            "policy_images_only": put_policy(slot["token"]).get("mimeLimit"),
            "upload_status": st_up,
            "complete_status": status_c,
            "complete_body": norm(out_c),
            "image_service_asked": [
                c.get("ok") for c in fake.calls() if c.get("op") == "imageInfo"
            ],
            "row_gone": sql(
                "select count(*) from chat_attachments where id=?",
                (slot["attachment_id"],),
            )[0][0],
            "ledger_gone": sql(
                "select count(*) from pending_uploads where key=?", (slot["key"],)
            )[0][0],
            "object_deleted": slot["key"] not in fake.keys(),
            "no_mirror_row": sql(
                "select count(*) from files where key=?", (slot["key"],)
            )[0][0],
        },
    )
    # SVG: never an image, however it is named; named as a pdf it is a file, offered as a download only
    status, _, slot = ask(board, "diagram.pdf", len(SVG), hint="file")
    upload(slot, SVG)
    status_c, _, svg_out = finish(board, slot["attachment_id"])
    g.case(
        "chat.att.svg.is_never_an_image",
        {
            "complete_status": status_c,
            "kind": svg_out.get("kind") if isinstance(svg_out, dict) else None,
            "has_view_url": "view_url" in svg_out
            if isinstance(svg_out, dict)
            else None,
            "has_thumb_url": "thumb_url" in svg_out
            if isinstance(svg_out, dict)
            else None,
            "download_has_attname": "attname=" in svg_out.get("download_url", ""),
            "download_has_no_fop": "imageView2" not in svg_out.get("download_url", ""),
        },
    )
    made["svg_att"] = (slot, svg_out)
    # an honest document
    status, _, slot = ask(board, "讲义.pdf", len(PDF), hint="file")
    upload(slot, PDF)
    status_c, kept, pdf_out = finish(board, slot["attachment_id"])
    g.case(
        "chat.att.complete.file",
        {"status": status_c, "headers": kept, "body": norm(pdf_out)},
    )
    st, headers, body = get_url(pdf_out["download_url"])
    g.case(
        "chat.att.read.file_download",
        {
            "status": st,
            "disposition": headers.get("Content-Disposition"),
            "bytes_match": body == PDF,
        },
    )
    made["pdf_att"] = (slot, pdf_out)
    # text and json: the bucket answers them with Vary: Accept-Encoding, which must not stop
    # the upload from finishing (the object is fetched with identity encoding)
    for name, content in (("notes.txt", b"hello chat\n"), ("data.json", b'{"a": 1}\n')):
        status, _, slot = ask(board, name, len(content), hint="file")
        upload(slot, content)
        status_c, _, out = finish(board, slot["attachment_id"])
        g.case(
            "chat.att.complete.text_" + name.split(".")[1],
            {
                "status": status_c,
                "kind": out.get("kind") if isinstance(out, dict) else None,
            },
        )
    # a file with a type nobody allowed
    status, _, slot = ask(board, "run.zip", 10, hint="file")
    g.case("chat.att.ask.allowed_file", {"status": status})
    # the declared size is the contract: fewer bytes than promised is refused at complete
    status, _, slot = ask(board, "short.png", len(pic) + 50)
    upload(slot, pic)
    status_c, _, out_c = finish(board, slot["attachment_id"])
    g.case(
        "chat.att.complete.size_mismatch",
        {
            "status": status_c,
            "body": norm(out_c),
            "object_deleted": slot["key"] not in fake.keys(),
            "row_gone": sql(
                "select count(*) from chat_attachments where id=?",
                (slot["attachment_id"],),
            )[0][0],
        },
    )
    # a refused byte string is refused for good: its hash joins the block list
    blocked_png = png(7, 7)
    execute(
        "insert into chat_blocked_hashes(hash,reason,created_at) values(?,?,?)",
        (hashlib.sha1(blocked_png).hexdigest(), "contract", int(time.time())),
    )
    status, _, slot = ask(board, "again.png", len(blocked_png))
    upload(slot, blocked_png)
    status_c, _, out_c = finish(board, slot["attachment_id"])
    g.case(
        "chat.att.complete.blocked_hash",
        {
            "status": status_c,
            "body": norm(out_c),
            "object_deleted": slot["key"] not in fake.keys(),
        },
    )
    # a quiet bucket is a retry, not a verdict
    status, _, slot = ask(board, "later.png", len(pic))
    upload(slot, pic)
    fake.refuse("stat", 500)
    status_c, _, out_c = finish(board, slot["attachment_id"])
    fake.allow("stat")
    g.case(
        "chat.att.complete.bucket_down_keeps_the_slot",
        {
            "status": status_c,
            "body": norm(out_c),
            "still_pending": sql(
                "select state from chat_attachments where id=?",
                (slot["attachment_id"],),
            )[0][0],
            "ledger_kept": sql(
                "select count(*) from pending_uploads where key=?", (slot["key"],)
            )[0][0],
        },
    )
    status_c, _, out_c = finish(board, slot["attachment_id"])
    g.case(
        "chat.att.complete.retry_succeeds",
        {"status": status_c, "kind": out_c.get("kind")},
    )

    print("\n== chat attachments: a password room ==")
    record(
        "chat.att.vault.ask_without_token",
        "POST",
        f"{vault}/attachments",
        member(),
        {"name": "a.pdf", "size": 10},
    )
    status, _, slot = ask(vault, "vault.pdf", len(PDF), room_token=room_token)
    g.case(
        "chat.att.vault.ask_with_token",
        {"status": status, "images_only": put_policy(slot["token"]).get("mimeLimit")},
    )
    upload(slot, PDF)
    status, _, out = finish(vault, slot["attachment_id"])
    g.case(
        "chat.att.vault.complete_without_token", {"status": status, "body": norm(out)}
    )
    status, _, out = finish(vault, slot["attachment_id"], room_token=room_token)
    g.case(
        "chat.att.vault.complete_with_token",
        {"status": status, "kind": out.get("kind")},
    )
    made["vault_att"] = (slot, out)

    print(
        "\n== chat attachments: the sweeper keeps what it must and finds what it should =="
    )
    ready_keys = [
        r[0] for r in sql("select key from chat_attachments where state='ready'")
    ]
    unfinished = ask(board, "never.png", len(pic))[2]
    g.case(
        "chat.att.ledger",
        {
            "ready_attachments_all_in_files": all(
                sql("select count(*) from files where key=?", (k,))[0][0] == 1
                for k in ready_keys
            ),
            "ready_attachments_none_in_ledger": all(
                sql("select count(*) from pending_uploads where key=?", (k,))[0][0] == 0
                for k in ready_keys
            ),
            "unfinished_slot_in_ledger": sql(
                "select count(*) from pending_uploads where key=?", (unfinished["key"],)
            )[0][0],
            "unfinished_slot_not_in_files": sql(
                "select count(*) from files where key=?", (unfinished["key"],)
            )[0][0],
        },
    )

    print("\n== chat attachments: sending them with a message ==")

    def say(room, body, ids, cid, key=KEY_A, ip=IP_A, room_token=None):
        payload = {"nick": "n", "body": body, "attachments": ids, "client_id": cid}
        return call("POST", f"{room}/messages", member(key, ip, room_token), payload)

    def shaped(out):
        """The parts of a message a golden may pin (ids and times move)."""
        m = out.get("message", out) if isinstance(out, dict) else {}
        return {
            "body": m.get("body"),
            "attachments": [
                {k: v for k, v in a.items() if k in ("kind", "name", "removed", "size")}
                | {"urls": sorted(k for k in a if k.endswith("_url"))}
                for a in m.get("attachments", [])
            ]
            if isinstance(m, dict)
            else None,
        }

    def fresh(room, name, content, key, ip, room_token=None):
        status, _, slot = ask(
            room, name, len(content), key=key, ip=ip, room_token=room_token
        )
        assert status == 201, slot
        assert upload(slot, content)[0] == 200
        status, _, done = finish(room, slot["attachment_id"], key, ip, room_token)
        assert status == 200, done
        return done

    pic_a = made["picture"][1]
    status, _, out = say(board, "mine now", [pic_a["id"]], "b3-other", KEY_B, IP_B)
    g.case("chat.att.bind.someone_elses", {"status": status, "body": norm(out)})
    status, _, out = say(board, "x", [999999], "b3-ghost", KEY_B, IP_B)
    g.case("chat.att.bind.unknown_id", {"status": status, "body": norm(out)})
    status, _, out = say(board, "x", "7", "b3-type", KEY_B, IP_B)
    g.case("chat.att.bind.bad_type", {"status": status, "body": norm(out)})
    status, _, out = say(board, "x", list(range(1, 60)), "b3-many", KEY_B, IP_B)
    g.case("chat.att.bind.too_many_ids", {"status": status, "body": norm(out)})
    status, _, out = say(board, "", [], "b3-empty", KEY_B, IP_B)
    g.case("chat.att.bind.nothing_to_say", {"status": status, "body": norm(out)})
    g.case(
        "chat.att.bind.refusals_bound_nothing",
        {
            "linked": sql(
                "select count(*) from chat_attachments where message_id is not null"
            )[0][0]
        },
    )

    mine = fresh(board, "mine.png", png(12, 6), KEY_B, IP_B)
    status, _, posted = say(
        board, "look at this", [mine["id"], mine["id"]], "b3-dup", KEY_B, IP_B
    )
    g.case("chat.att.bind.same_id_twice", {"status": status, "body": norm(posted)})
    status, _, posted = say(board, "", [mine["id"]], "b3-ok", KEY_B, IP_B)
    g.case("chat.att.bind.ok", {"status": status, "message": shaped(posted)})
    msg_id = posted["message"]["id"]
    g.case(
        "chat.att.bind.row",
        {
            "state": sql(
                "select state from chat_attachments where id=?", (mine["id"],)
            )[0][0],
            "linked_to_it": sql(
                "select message_id from chat_attachments where id=?", (mine["id"],)
            )[0][0]
            == msg_id,
        },
    )
    status, _, again = say(board, "again", [mine["id"]], "b3-again", KEY_B, IP_B)
    g.case("chat.att.bind.twice", {"status": status, "body": norm(again)})
    status, _, replay = say(board, "", [mine["id"]], "b3-ok", KEY_B, IP_B)
    g.case("chat.att.bind.replay", {"status": status, "message": shaped(replay)})

    status, _, page = call(
        "GET", f"{board}/messages?limit=100", member(KEY_C, "10.0.0.9")
    )
    carried = [m for m in page["items"] if m["id"] == msg_id][0]
    g.case(
        "chat.att.read.public_message",
        {"status": status, "message": shaped({"message": carried})},
    )
    st, headers, body = get_url(carried["attachments"][0]["thumb_url"])
    g.case(
        "chat.att.read.public_thumb_works",
        {"status": st, "content_type": headers.get("Content-Type")},
    )

    # one attachment, two racing posts: exactly one message gets it
    racer = fresh(board, "race.png", png(10, 5), KEY_B, IP_B)
    status, was = admin("GET", "/api/chat/admin/settings")
    settings(source_minute=100, room_minute=1000, global_minute=1000)
    slow = call("GET", board)[2]["slowmode_s"]
    admin("PUT", "/api/chat/admin/rooms/1", {"slowmode_s": 0})
    outcomes = []

    def race(n):
        r = say(board, f"race {n}", [racer["id"]], f"b3-race-{n}", KEY_B, IP_B)
        outcomes.append(r[0])

    threads = [threading.Thread(target=race, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    admin("PUT", "/api/chat/admin/rooms/1", {"slowmode_s": slow})
    settings(
        source_minute=was["source_minute"],
        room_minute=was["room_minute"],
        global_minute=was["global_minute"],
    )
    g.case(
        "chat.att.bind.race",
        {
            "created": outcomes.count(201),
            "refused": sorted(o for o in outcomes if o != 201),
            "bound_once": sql(
                "select count(*) from chat_attachments where id=? and message_id is not null",
                (racer["id"],),
            )[0][0],
        },
    )

    # signing: a fresh URL for a live attachment, a bare marker for everything else
    sign = f"{board}/attachments/sign"
    status, _, out = call(
        "POST",
        sign,
        member(KEY_C, "10.0.0.9"),
        {"ids": [mine["id"], pic_a["id"], 999999]},
    )
    g.case(
        "chat.att.sign.live_unsent_unknown",
        {
            "status": status,
            "items": [
                {
                    "id_is_asked": i["id"] in (mine["id"], pic_a["id"], 999999),
                    "removed": i.get("removed", False),
                    "has_url": "thumb_url" in i,
                }
                for i in out["items"]
            ],
        },
    )
    record("chat.att.sign.not_ints", "POST", sign, member(), {"ids": ["a"]})
    record("chat.att.sign.too_many", "POST", sign, member(), {"ids": list(range(101))})
    record(
        "chat.att.sign.no_such_room",
        "POST",
        "/api/chat/rooms/nope/attachments/sign",
        member(),
        {"ids": [1]},
    )
    status, _, out = call(
        "POST",
        f"{vault}/attachments/sign",
        member(),
        {"ids": [made["vault_att"][1]["id"]]},
    )
    g.case(
        "chat.att.sign.password_room_without_token",
        {
            "status": status,
            "body": norm(out),
            "no_signature_anywhere": "token=" not in json.dumps(out),
        },
    )

    # a password room: bytes of its files are only signed for a holder of the token
    vid = made["vault_att"][1]["id"]
    status, _, posted = say(
        vault, "the handout", [vid], "b3-vault", KEY_A, IP_A, room_token
    )
    g.case(
        "chat.att.bind.file_in_password_room",
        {"status": status, "message": shaped(posted)},
    )
    status, _, bare = call("GET", f"{vault}/messages", member())
    g.case(
        "chat.att.read.vault_without_token",
        {
            "status": status,
            "body": norm(bare),
            "no_signature_anywhere": "token=" not in json.dumps(bare),
        },
    )
    status, _, held = call("GET", f"{vault}/messages", member(KEY_A, IP_A, room_token))
    g.case(
        "chat.att.read.vault_with_token",
        {
            "status": status,
            "has_download_url": "download_url" in json.dumps(held),
            "has_view_url": "view_url" in json.dumps(held),
        },
    )
    status, _, out = call(
        "POST",
        f"{vault}/attachments/sign",
        member(KEY_A, IP_A, room_token),
        {"ids": [vid]},
    )
    g.case(
        "chat.att.sign.password_room_with_token",
        {"status": status, "has_url": "download_url" in out["items"][0]},
    )

    # the admin sees the bookkeeping; a recalled message loses its files for everyone else
    status, listing = admin("GET", "/api/chat/admin/messages?size=100")
    g.case(
        "chat.att.admin.list",
        {"status": status, "has_state": "state" in json.dumps(listing)},
    )
    status, out = admin("POST", "/api/chat/admin/messages/recall", {"ids": [msg_id]})
    g.case("chat.att.admin.recall", {"status": status})
    status, _, page = call(
        "GET", f"{board}/messages?limit=100", member(KEY_C, "10.0.0.9")
    )
    gone = [m for m in page["items"] if m["id"] == msg_id][0]
    g.case(
        "chat.att.read.recalled_has_none",
        {"attachments": gone["attachments"], "deleted": gone["deleted"]},
    )
    status, _, out = call(
        "POST", sign, member(KEY_C, "10.0.0.9"), {"ids": [mine["id"]]}
    )
    g.case(
        "chat.att.sign.recalled_message",
        {
            "status": status,
            "items": [
                {"removed": i.get("removed"), "has_url": "thumb_url" in i}
                for i in out["items"]
            ],
        },
    )
    status, listing = admin("GET", "/api/chat/admin/messages?deleted=1&size=5")
    g.case(
        "chat.att.admin.recalled_still_signed",
        {"status": status, "has_thumb": "thumb_url" in json.dumps(listing)},
    )

    print("\n== chat attachments: the owner's tools ==")

    def digest_of(content):
        return hashlib.sha1(content).hexdigest()

    def rows_of(listing):
        return [
            {
                "kind": r["kind"],
                "name": r["name"],
                "state": r["state"],
                "removed_by": r["removed_by"],
                "in_file_manager": r["fm_path"] is not None,
                "signed": "thumb_url" in r or "download_url" in r,
            }
            for r in listing["items"]
        ]

    adm = "/api/chat/admin"
    # the cases below send several messages in a row from one member
    admin("PUT", f"{adm}/rooms/1", {"slowmode_s": 0})
    status, listing = admin("GET", f"{adm}/attachments?size=100")
    g.case(
        "chat.att.admin.attachments",
        {
            "status": status,
            "total": listing["total"],
            "row_fields": sorted(listing["items"][0]),
            "rows": rows_of(listing),
        },
    )
    for name, query in (
        ("removed", "state=removed"),
        ("files", "kind=file"),
        ("vault", "room=vault"),
        ("by_hash", f"hash={digest_of(png(12, 6))}"),
        ("paged", "size=2&page=2"),
        ("bad_state", "state=bogus"),
        ("bad_kind", "kind=video"),
        ("bad_hash", "hash=a%20b"),
        ("bad_member", "member=zz"),
        ("no_such_room", "room=nope"),
    ):
        status, out = admin("GET", f"{adm}/attachments?{query}")
        g.case(
            f"chat.att.admin.attachments.{name}",
            {
                "status": status,
                "total": out.get("total"),
                "rows": rows_of(out) if status == 200 else out,
            },
        )
    status, _, out = call("GET", f"{adm}/attachments")
    g.case("chat.att.admin.attachments.no_token", {"status": status, "body": out})

    # destroying the recalled message's picture: no evidence period, object and mirror row go now
    mine_key = sql("select key from chat_attachments where id=?", (mine["id"],))[0][0]
    fake.clear_calls()
    status, out = admin("POST", f"{adm}/attachments/destroy", {"ids": [mine["id"]]})
    calls = fake.calls()
    g.case(
        "chat.att.admin.destroy",
        {
            "status": status,
            "body": out,
            "deleted_exactly_its_object": [
                c["key"] for c in calls if c["op"] == "delete"
            ]
            == [mine_key],
            "cdn_refreshed": norm([c["urls"] for c in calls if c["op"] == "refresh"]),
            "object_left": mine_key in fake.keys(),
            "mirror_rows_left": sql(
                "select count(*) from files where key=?", (mine_key,)
            )[0][0],
            "row": list(
                sql(
                    "select state,removed_by from chat_attachments where id=?",
                    (mine["id"],),
                )[0]
            ),
            "stored_counter_matches_rows": sql(
                "select bytes from chat_budgets where day=0 and source='att-stored'"
            )[0][0]
            == sql(
                "select coalesce(sum(size),0) from chat_attachments "
                "where state in ('ready','linked','removed','purging')"
            )[0][0],
        },
    )
    status, listing = admin("GET", f"{adm}/attachments?state=gone")
    g.case(
        "chat.att.admin.destroyed_row",
        {"status": status, "rows": rows_of(listing)},
    )
    status, listing = admin("GET", f"{adm}/messages?deleted=1&size=5")
    g.case(
        "chat.att.admin.destroyed_not_signed_any_more",
        {"status": status, "has_thumb": "thumb_url" in json.dumps(listing)},
    )
    fake.clear_calls()
    status, out = admin("POST", f"{adm}/attachments/destroy", {"ids": [mine["id"]]})
    g.case(
        "chat.att.admin.destroy.twice",
        {"status": status, "body": out, "store_calls": len(fake.calls())},
    )
    status, out = admin(
        "POST", f"{adm}/attachments/destroy", {"ids": [unfinished["attachment_id"]]}
    )
    g.case(
        "chat.att.admin.destroy.unfinished_slot",
        {
            "status": status,
            "body": out,
            "state": sql(
                "select state from chat_attachments where id=?",
                (unfinished["attachment_id"],),
            )[0][0],
        },
    )
    for name, body in (
        ("no_ids", {"ids": []}),
        ("too_many", {"ids": list(range(101))}),
        ("not_ints", {"ids": ["a"]}),
        ("no_list", {"ids": 5}),
        ("long_reason", {"ids": [1], "reason": "x" * 201}),
        ("bad_block", {"ids": [1], "block": "yes"}),
    ):
        status, out = admin("POST", f"{adm}/attachments/destroy", body)
        g.case(f"chat.att.admin.destroy.{name}", {"status": status, "body": out})
    status, _, out = call("POST", f"{adm}/attachments/destroy", None, {"ids": [1]})
    g.case("chat.att.admin.destroy.no_token", {"status": status, "body": out})

    # banning the bytes: the attachment, its twin waiting unsent, and the same bytes tomorrow
    evil = png(11, 7)
    first = fresh(board, "evil.png", evil, KEY_B, IP_B)
    twin = fresh(board, "evil2.png", evil, KEY_C, "10.0.0.9")
    status, _, posted = say(board, "see", [first["id"]], "b5-evil", KEY_B, IP_B)
    cursor = posted["message"]["seq"]
    fake.clear_calls()
    status, out = admin(
        "POST",
        f"{adm}/attachments/destroy",
        {"ids": [first["id"]], "block": True, "reason": "contract"},
    )
    calls = fake.calls()
    g.case(
        "chat.att.admin.destroy.block",
        {
            "status": status,
            "body": out,
            "objects_deleted": len([c for c in calls if c["op"] == "delete"]),
            "twin_state": list(
                sql(
                    "select state,removed_by from chat_attachments where id=?",
                    (twin["id"],),
                )[0]
            ),
            "banned": [
                list(r)
                for r in sorted(sql("select hash,reason from chat_blocked_hashes"))
            ],
            "is_the_buckets_hash": digest_of(evil)
            in [r[0] for r in sql("select hash from chat_blocked_hashes")],
        },
    )
    status, _, page = call(
        "GET", f"{board}/messages?after={cursor}", member(KEY_C, "10.0.0.9")
    )
    g.case(
        "chat.att.admin.destroy.live_readers_see_it",
        {
            "status": status,
            "attachments": [m["attachments"] for m in page["items"]],
        },
    )
    status, out = admin("GET", f"{adm}/blocked-hashes")
    g.case(
        "chat.att.admin.blocked_hashes",
        {
            "status": status,
            "items": [
                {k: v for k, v in i.items() if k != "created_at"} for i in out["items"]
            ],
            "fields": sorted(out["items"][0]),
        },
    )
    status, slot = ask(board, "again.png", len(evil), key=KEY_B, ip=IP_B)[::2]
    st_up, _ = upload(slot, evil)
    status_c, _, out_c = finish(board, slot["attachment_id"], KEY_B, IP_B)
    g.case(
        "chat.att.admin.blocked_bytes_are_refused",
        {
            "upload_status": st_up,
            "complete_status": status_c,
            "complete_body": out_c,
            "object_left": slot["key"] in fake.keys(),
            "row_left": sql(
                "select count(*) from chat_attachments where id=?",
                (slot["attachment_id"],),
            )[0][0],
        },
    )
    other = fresh(board, "fine.png", png(11, 8), KEY_B, IP_B)
    g.case("chat.att.admin.blocked_other_bytes_pass", {"state": other["kind"]})
    for name, body in (
        ("no_hashes", {"hashes": []}),
        ("not_list", {"hashes": "x"}),
        ("not_strings", {"hashes": [1]}),
        ("bad_chars", {"hashes": ["a b"]}),
    ):
        status, out = admin("POST", f"{adm}/blocked-hashes/delete", body)
        g.case(f"chat.att.admin.unblock.{name}", {"status": status, "body": out})
    status, out = admin(
        "POST", f"{adm}/blocked-hashes/delete", {"hashes": [digest_of(evil), "nope"]}
    )
    g.case("chat.att.admin.unblock", {"status": status, "body": out})
    again = fresh(board, "again.png", evil, KEY_B, IP_B)
    g.case("chat.att.admin.unblocked_bytes_pass", {"kind": again["kind"]})

    # a CDN that is down changes nothing for the owner: the object is gone either way
    victim = fresh(board, "victim.png", png(9, 9), KEY_B, IP_B)
    fake.refuse("refresh", 500)
    status, out = admin("POST", f"{adm}/attachments/destroy", {"ids": [victim["id"]]})
    fake.allow("refresh")
    g.case(
        "chat.att.admin.destroy.cdn_down",
        {
            "status": status,
            "body": out,
            "state": sql(
                "select state from chat_attachments where id=?", (victim["id"],)
            )[0][0],
        },
    )
    # an object store that refuses the delete leaves the row queued for cleanup, and says so
    stuck = fresh(board, "stuck.png", png(9, 10), KEY_B, IP_B)
    fake.refuse("delete", 500)
    status, out = admin("POST", f"{adm}/attachments/destroy", {"ids": [stuck["id"]]})
    fake.allow("delete")
    g.case(
        "chat.att.admin.destroy.store_down",
        {
            "status": status,
            "body": out,
            "state": sql(
                "select state from chat_attachments where id=?", (stuck["id"],)
            )[0][0],
            "mirror_rows_left": sql(
                "select count(*) from files where key=(select key from chat_attachments where id=?)",
                (stuck["id"],),
            )[0][0],
        },
    )

    status, stats = admin("GET", f"{adm}/stats")
    g.case(
        "chat.att.admin.stats",
        {
            "status": status,
            "fields": sorted(stats),
            "attachments": stats["attachments"],
            "attachment_bytes": stats["attachment_bytes"],
            "bytes_are_the_rows": stats["attachment_bytes"]
            == sql(
                "select coalesce(sum(size),0) from chat_attachments "
                "where state in ('ready','linked','removed','purging')"
            )[0][0],
        },
    )
    for name, query in (("with", 1), ("without", 0), ("bad", 2)):
        status, out = admin("GET", f"{adm}/messages?has_attachments={query}&size=100")
        g.case(
            f"chat.att.admin.messages.has_attachments.{name}",
            {
                "status": status,
                "carrying": sorted(
                    set(bool(m["attachments"]) for m in out.get("items", []))
                ),
                "detail": out.get("detail"),
            },
        )

    return made
