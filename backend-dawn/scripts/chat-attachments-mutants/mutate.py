#!/usr/bin/env python3
"""Apply one compiling chat attachment mutant in place.

The contract under test (chat attachments, B4 and B5): a removed attachment is
deleted only after its evidence period and never twice; an admin's destroy takes
the file manager row, the object and the bytes at once and tells live readers; a
ban on a content hash is enforced when an upload is finished and reaches the
unsent copies of the same bytes; an object that cannot be deleted stays queued;
a file the owner moved out of chat/ is theirs; an attachment belongs to the
member and the room it was finished in; the owner's list never signs what is
queued for deletion.

Each mutant is a plausible way to get one of those wrong, and each must still
compile: a mutant that fails to build tests the compiler, not the assertions.
A guard that two layers both enforce (the precheck and the write transaction) is
mutated in both, or the mutant would be equivalent.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mutant_workdir import require_workdir  # noqa: E402
from test_project import source_path  # noqa: E402

REPO = "src/repo/repo_chat_att.dawn"
SVC = "src/svc/chat_attach.dawn"

MUTANTS = {
    # ---- the evidence period ----
    "evidence-purge-too-early": (
        REPO,
        "where state='removed' and purge_after<=? limit ?",
        "where state='removed' and purge_after<=?+604800 limit ?",
    ),
    "draft-retired-at-once": (
        REPO,
        "PInt(now), PInt(now), PInt(now - draft_hours * 3600), PInt(cap - touched)",
        "PInt(now), PInt(now), PInt(now), PInt(cap - touched)",
    ),
    "counter-forgets-the-queue": (
        REPO,
        "const COUNTED: String = \"('ready','linked','removed','purging')\"",
        "const COUNTED: String = \"('ready','linked','removed')\"",
    ),
    # ---- the file manager's row and the owner's own files ----
    "destroy-keeps-mirror-row": (
        REPO,
        "if force || path == mirror_path {",
        "if path == mirror_path {",
    ),
    "cleanup-deletes-adopted-file": (
        REPO,
        "if force || path == mirror_path {",
        'if force || path != "" {',
    ),
    # ---- the queue ----
    "purge-failure-marks-gone": (
        SVC,
        '    Err(m) -> Err("${a.key}: ${m}")\n',
        "    Err(m) -> {\n"
        "      let _g = with_immediate_tx(() => repo_chat_att.mark_gone(a))?\n"
        '      Err("${a.key}: ${m}")\n'
        "    }\n",
    ),
    "gone-keeps-stored-bytes": (
        REPO,
        "if n == 1 { add_stored(0 - unwrap_or(a.size, 0))? }",
        "if n == 1 { add_stored(0)? }",
    ),
    "destroy-requeues-gone": (
        SVC,
        'fn destroyable(a: Att) -> Bool = a.state == "ready"',
        'fn destroyable(a: Att) -> Bool = a.state == "gone" || a.state == "ready"',
    ),
    "destroy-skips-live-readers": (
        SVC,
        "Some(room) -> { rooms = rooms ++ [room] }",
        "Some(_room) -> { }",
    ),
    # ---- the hash ban ----
    "ban-not-enforced": (
        SVC,
        "if with_db(a.db, () => repo_chat_att.blocked(st.hash))? {",
        "if false && with_db(a.db, () => repo_chat_att.blocked(st.hash))? {",
    ),
    "ban-skips-unsent-twins": (
        SVC,
        "for twin in repo_chat_att.ready_with_hash(h)? {",
        "for twin in list.take(repo_chat_att.ready_with_hash(h)?, 0) {",
    ),
    "ban-not-recorded": (
        SVC,
        "          repo_chat_att.block_hash(h, reason, now)?\n",
        "          if false { repo_chat_att.block_hash(h, reason, now)? }\n",
    ),
    # ---- what the owner's list may sign ----
    "owner-list-signs-queued": (
        SVC,
        'a.kind != "" && present && a.state != "purging" && a.state != "gone"',
        'a.kind != "" && present && a.state != "gone"',
    ),
    # ---- who may finish and send an attachment (each guard stands in two layers) ----
    "complete-ignores-owner": [
        (
            SVC,
            'if att.room_id == room.id && att.member_digest == digest && att.state == "pending" {',
            'if att.room_id == room.id && att.state == "pending" {',
        ),
        (
            SVC,
            'if fresh.state != "pending" || fresh.member_digest != digest {',
            'if fresh.state != "pending" {',
        ),
    ],
    "send-ignores-room": [
        (
            "src/svc/chat.dawn",
            "let mine = a.room_id == room.id && a.member_digest == digest",
            "let mine = a.member_digest == digest",
        ),
        (
            REPO,
            "where id=? and room_id=? and member_digest=? and state='ready'",
            "where id=? and (room_id=? or 1=1) and member_digest=? and state='ready'",
        ),
    ],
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
