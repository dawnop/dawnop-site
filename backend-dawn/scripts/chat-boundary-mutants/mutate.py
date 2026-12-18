#!/usr/bin/env python3
"""Apply one compiling chat boundary mutant in place.

The contract under test (the chat backend, P1): an incremental read sees exactly
the changes after its cursor and a deletion is one of them; the public message
shape never carries the kept original; a long poll takes its wake-up ticket
before it reads; slow mode and the per-minute budget refuse exactly at their
limits; a ban applies where its scope says; deleting a room takes its bans.

Each mutant is a plausible way to get one of those wrong, and each must still
compile: a mutant that fails to build tests the compiler, not the assertions.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mutant_workdir import require_workdir  # noqa: E402
from test_project import source_path  # noqa: E402

TICKET_FIRST = (
    "  let ticket: Option[Ticket] = if wanting { Some((hub.ticket)(room_id)) } else { None }\n"
    "  match read()? {\n"
)
TICKET_AFTER_READ = (
    "  let first = read()?\n"
    "  let ticket: Option[Ticket] = if wanting { Some((hub.ticket)(room_id)) } else { None }\n"
    "  match first {\n"
)

MUTANTS = {
    # ---- the cursor ----
    "changes-after-inclusive": (
        "src/repo/repo_chat.dawn",
        "where room_id=? and seq>? order by seq,id limit ?",
        "where room_id=? and seq>=? order by seq,id limit ?",
    ),
    "delete-keeps-seq": (
        "src/repo/repo_chat.dawn",
        "let seq = bump_seq(m.room_id, now, false)?",
        'let seq = scalar_int("select seq from chat_rooms where id=?", [PInt(m.room_id)])?',
    ),
    # ---- what the public may see ----
    "public-json-keeps-original": (
        "src/repo/repo_chat.dawn",
        "obj(message_pairs(m, admin, if m.deleted_at != None && not admin { [] } else { atts }))",
        "obj(message_pairs(m, admin || m.deleted_at != None, if m.deleted_at != None && not admin { [] } else { atts }))",
    ),
    # A deleted message must reach the public only as an id, a seq and "gone".
    "gone-marker-leaks-nick": (
        "src/repo/repo_chat.dawn",
        'obj([("id", jint(m.id)), ("seq", jint(m.seq)), ("gone", jbool(true))])',
        'obj(message_pairs(m, false, atts) ++ [("gone", jbool(true))])',
    ),
    "gone-marker-leaks-original": (
        "src/repo/repo_chat.dawn",
        'obj([("id", jint(m.id)), ("seq", jint(m.seq)), ("gone", jbool(true))])',
        'obj(message_pairs(m, true, atts) ++ [("gone", jbool(true))])',
    ),
    # A deleted message must not come back in the latest page or an older one.
    "history-shows-deleted": (
        "src/repo/repo_chat.dawn",
        "from chat_messages where room_id=? and hidden_at is null order by id desc limit ?",
        "from chat_messages where room_id=? order by id desc limit ?",
    ),
    "older-pages-show-deleted": (
        "src/repo/repo_chat.dawn",
        "where room_id=? and id<? and hidden_at is null order by id desc limit ?",
        "where room_id=? and id<? order by id desc limit ?",
    ),
    # Deleting a recalled message is a change readers must be told about.
    "delete-after-recall-keeps-seq": (
        "src/repo/repo_chat.dawn",
        'set hidden_at=?,seq=? where id=?", [PInt(now), PInt(seq), PInt(id)]',
        'set hidden_at=? where id=?", [PInt(now), PInt(id)]',
    ),
    # A recall must stay in public history, only a delete removes the row.
    "recall-hides": (
        "src/repo/repo_chat.dawn",
        "let hide_at: SqlV = if hidden { PInt(now) } else { PNull }",
        "let hide_at: SqlV = PInt(now)",
    ),
    # ---- the long poll ----
    "poll-ticket-after-read": (
        "src/api/api_chat.dawn",
        TICKET_FIRST,
        TICKET_AFTER_READ,
    ),
    # ---- admission ----
    "slowmode-inclusive": (
        "src/svc/chat.dawn",
        "now - at < room.slowmode_s",
        "now - at <= room.slowmode_s",
    ),
    "duplicate-window-ignored": (
        "src/svc/chat.dawn",
        'if dup_window > 0 && repo_chat_att.posted_same_since(room.id, digest, text, map(atts, a => unwrap_or(a.hash, "")), now - dup_window)?',
        'if repo_chat_att.posted_same_since(room.id, digest, text, map(atts, a => unwrap_or(a.hash, "")), now - 60)?',
    ),
    "source-minute-off-by-one": (
        "src/svc/chat.dawn",
        "m == minute && mc >= limit",
        "m == minute && mc > limit",
    ),
    # ---- bans ----
    "ban-room-scope-inverted": (
        "src/repo/repo_chat.dawn",
        "(room_id is null or room_id=?)",
        "(room_id is not null or room_id=?)",
    ),
    "delete-room-keeps-bans": (
        "src/repo/repo_chat.dawn",
        '  let _b = exec("delete from chat_bans where room_id=?", [PInt(id)])?\n',
        "  let _b = 0\n",
    ),
    # ---- room tokens (P2): what a token is bound to, and when it dies ----
    "room-mac-drops-epoch": (
        "src/util/chat_token.dawn",
        '"${room_id}:${created_at}:${fingerprint}:${epoch}:${exp}"',
        '"${room_id}:${created_at}:${fingerprint}:0:${exp}"',
    ),
    "room-mac-drops-pwfp": (
        "src/util/chat_token.dawn",
        'let fingerprint = str.slice(sha256_hex(unwrap_or(pw_hash, "")), 0, 16)',
        'let fingerprint = str.slice(sha256_hex(""), 0, 16)',
    ),
    "room-mac-drops-room-id": (
        "src/util/chat_token.dawn",
        '"${room_id}:${created_at}:${fingerprint}',
        '"0:${created_at}:${fingerprint}',
    ),
    "room-token-expiry-inclusive": (
        "src/util/chat_token.dawn",
        "exp > now &&",
        "exp >= now &&",
    ),
    "poll-skips-token-recheck": (
        "src/api/api_chat.dawn",
        "Some((r, p)) -> if chat.admitted_to(secret, r, token, clock()) { Ok(Some((r, p))) } else { Err(refusal(chat.gated())) }",
        "Some((r, p)) -> Ok(Some((r, p)))",
    ),
    # The token is judged against a row read before the write transaction opened,
    # which is what an eviction landing in the gap defeats. Only post_gapped's hook
    # can put a writer in that gap, and it is what the assertion uses.
    "post-checks-token-outside-tx": [
        (
            "src/svc/chat.dawn",
            "  gap()?\n",
            "  let stale = match repo_chat.room_by_slug(slug)? {\n"
            "    Some(r) -> r\n"
            "    None -> return Ok(Err(gated()))\n"
            "  }\n"
            "  gap()?\n",
        ),
        (
            "src/svc/chat.dawn",
            "if not admitted_to(secret, room, room_token, now) {",
            "if not admitted_to(secret, stale, room_token, now) {",
        ),
    ],
    "listing-leaks-password-room": (
        "src/api/api_chat.dawn",
        'if r.kind == "public" { repo_chat.room_json(r, conf, None) } else { repo_chat.room_stub_json(r) }',
        "repo_chat.room_json(r, conf, None)",
    ),
    # ---- administration (P2): eviction, password changes and who may have one ----
    "evict-skips-notify": (
        "src/api/api_chat_admin.dawn",
        '      (hub.notify)(id)\n      note("evict room=',
        '      note("evict room=',
    ),
    "password-change-skips-notify": (
        "src/api/api_chat_admin.dawn",
        '      (hub.notify)(r.id)\n      note("password room=',
        '      note("password room=',
    ),
    "evict-keeps-epoch": (
        "src/repo/repo_chat.dawn",
        "set epoch=epoch+1,updated_at=?",
        "set epoch=epoch,updated_at=?",
    ),
    "evict-allows-public-room": (
        "src/svc/chat_admin.dawn",
        'if r.kind != "password" { Ok(Err(no(409, "公开房间没有入房凭证"))) }\n    else {\n      repo_chat.bump_epoch',
        'if false { Ok(Err(no(409, "公开房间没有入房凭证"))) }\n    else {\n      repo_chat.bump_epoch',
    ),
    "default-room-takes-password": (
        "src/svc/chat_admin.dawn",
        'Some(r) -> if r.slug == DEFAULT_SLUG { Ok(Err(no(409, "默认房间不能设置密码"))) }',
        'Some(r) -> if false { Ok(Err(no(409, "默认房间不能设置密码"))) }',
    ),
    "clear-password-keeps-hash": (
        "src/repo/repo_chat.dawn",
        "set kind='public',pw_hash=null,pw_lookup=null,updated_at=?",
        "set kind='public',pw_hash=pw_hash,pw_lookup=null,updated_at=?",
    ),
    # ---- joining (P2): the five tiers and their refunds ----
    "join-room-minute-off-by-one": (
        "src/svc/chat.dawn",
        "m == minute && mc >= per_minute",
        "m == minute && mc > per_minute",
    ),
    "join-hash-ceiling-off-by-one": (
        "src/svc/chat.dawn",
        "minute == m && limit <= mc",
        "minute == m && limit < mc",
    ),
    "join-refunds-hash-ceiling": (
        "src/svc/chat.dawn",
        '    refund(now / 86400, "join-g", now / 60)?\n',
        '    refund(now / 86400, "join-g", now / 60)?\n    refund(now / 86400, "join-c", now / 60)?\n',
    ),
    "join-keeps-room-failure-charge": (
        "src/svc/chat.dawn",
        "    refund(now / 86400, kf, now / 60)\n",
        "    Ok(())\n",
    ),
    "join-skips-dummy-hash": (
        "src/svc/chat.dawn",
        "as long as a wrong password does.\n        if not adm.fused { let _burn",
        "as long as a wrong password does.\n        if not adm.fused && false { let _burn",
    ),
    "join-failure-tier-real-rooms-only": (
        "src/svc/chat.dawn",
        "        if lookup == None { charge(day, kf, 0, minute)? }\n",
        "        if lookup == None && room != None { charge(day, kf, 0, minute)? }\n",
    ),
    "join-hash-before-admission": (
        "src/svc/chat.dawn",
        "  match join_admitted(secret, source, slug, None, now)? {\n",
        "  let _early = check(password, chat_token.DUMMY_HASH)\n  match join_admitted(secret, source, slug, None, now)? {\n",
    ),
    # ---- entering by password alone: the lookup, its uniqueness and the join that uses it ----
    "clear-password-keeps-lookup": (
        "src/repo/repo_chat.dawn",
        "set kind='public',pw_hash=null,pw_lookup=null,updated_at=?",
        "set kind='public',pw_hash=null,pw_lookup=pw_lookup,updated_at=?",
    ),
    "change-password-keeps-old-lookup": (
        "src/repo/repo_chat.dawn",
        "set kind='password',pw_hash=?,pw_lookup=?,pw_changed_at=?",
        "set kind='password',pw_hash=?,pw_lookup=coalesce(pw_lookup,?),pw_changed_at=?",
    ),
    "duplicate-password-allowed": (
        "src/svc/chat_admin.dawn",
        "Some(owner) -> Ok(owner.id != id)",
        "Some(owner) -> Ok(false)",
    ),
    "join-by-password-skips-dummy-hash": (
        "src/svc/chat.dawn",
        "      None -> {\n        if not adm.fused { let _burn",
        "      None -> {\n        if not adm.fused && false { let _burn",
    ),
    "join-by-password-trusts-lookup": (
        "src/svc/chat.dawn",
        '        # The lookup matched, so this is the password; bcrypt confirms it against the stored hash.\n        if not check(password, unwrap_or(r.pw_hash, "")) {',
        "        # The lookup matched, so this is the password; bcrypt confirms it against the stored hash.\n        if false {",
    ),
    "join-by-password-charges-room-tier": (
        "src/svc/chat.dawn",
        "        if lookup == None { charge(day, kf, 0, minute)? }\n",
        "        charge(day, kf, 0, minute)?\n",
    ),
    "join-by-password-keeps-fuse-charge": (
        "src/svc/chat.dawn",
        "          join_refunded_fuse(now)?\n",
        "",
    ),
    # A ban from the room a password finds must read as a plain miss, never as a ban.
    "join-by-password-leaks-room-ban": (
        "src/svc/chat.dawn",
        "            Some(_) -> None\n            None -> candidate",
        '            Some(until) -> return Ok(Err(no(403, "你已被禁止进入此房间", match until { Some(t) -> t - now\n              None -> 0 })))\n            None -> candidate',
    ),
    "join-by-password-ignores-room-ban": (
        "src/svc/chat.dawn",
        "            Some(_) -> None\n            None -> candidate",
        "            Some(_) -> candidate\n            None -> candidate",
    ),
    "join-by-password-hash-before-admission": (
        "src/svc/chat.dawn",
        "  match join_admitted(secret, source, ANY_ROOM, Some(chat_token.pw_lookup(secret, password)), now)? {\n",
        "  let _early = check(password, chat_token.DUMMY_HASH)\n  match join_admitted(secret, source, ANY_ROOM, Some(chat_token.pw_lookup(secret, password)), now)? {\n",
    ),
}


def replace_once(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    count = text.count(old)
    if count != 1:
        raise ValueError(f"expected one anchor in {path}, found {count}: {old!r}")
    path.write_text(text.replace(old, new), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mutant", choices=sorted(MUTANTS), nargs="?")
    parser.add_argument("project", type=Path, nargs="?")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()

    if args.list:
        for name in MUTANTS:
            print(name)
        return 0
    if not args.mutant or args.project is None:
        parser.error("need a mutant name and a project directory")

    project = require_workdir(args.project)
    edits = MUTANTS[args.mutant]
    # One edit is a (file, old, new) triple; a mutant that needs two places is a list of them.
    for rel, old, new in [edits] if isinstance(edits, tuple) else edits:
        replace_once(source_path(project, rel), old, new)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
