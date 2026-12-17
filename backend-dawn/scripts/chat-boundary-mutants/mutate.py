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
        "obj(message_pairs(m, admin))",
        "obj(message_pairs(m, admin || m.deleted_at != None))",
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
    rel, old, new = MUTANTS[args.mutant]
    replace_once(source_path(project, rel), old, new)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
