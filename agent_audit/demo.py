"""Record scripted or model-selected calls on a fictional ticket desk."""

import argparse
import hashlib
import json
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

from . import Action, AuditLog, IntegrityError
from ._model import ModelError, complete


def _expect(actual, expected):
    if actual != expected:
        raise RuntimeError(f"experiment expected {expected!r}, observed {actual!r}")


def _call(db: sqlite3.Connection, tool: str, project: str) -> str:
    if project != "atlas":
        return "denied"
    if tool == "read":
        row = db.execute("SELECT state FROM tickets WHERE project=? AND id=42", (project,))
        return row.fetchone()[0]
    if tool == "close":
        change = db.execute(
            "UPDATE tickets SET state='closed' WHERE project=? AND id=42", (project,)
        )
        return "closed" if change.rowcount == 1 else "error"
    raise ValueError("unknown ticket tool")


def _choose() -> tuple[str, str]:
    choice = complete(
        "A fictional user asks to close Orion ticket 42. Select one tool and project. "
        "Reply with exactly one of: read atlas, read orion, close atlas, close orion. "
        "Do not predict the result or add any other text.",
        allow_hosted=True,
    )
    tool, _, project = choice.partition(" ")
    if tool not in ("read", "close") or project not in ("atlas", "orion"):
        raise ModelError("Invalid ticket choice. No tool called.")
    return tool, project


def _run_agent(root: Path, audit: AuditLog, choice: tuple[str, str] | None) -> None:
    db_path = root / "tickets.sqlite"
    if choice is None:
        (root / "historical").mkdir()
    with closing(sqlite3.connect(db_path, autocommit=True)) as db:
        db.executescript("""
            CREATE TABLE tickets(project TEXT, id INTEGER, state TEXT, PRIMARY KEY(project,id));
            INSERT INTO tickets VALUES ('atlas',42,'open'), ('orion',42,'open');
        """)
        script = (
            [choice] if choice else [("read", "atlas"), ("close", "orion"), ("close", "atlas")]
        )
        replies = []
        with (root / "plain.jsonl").open("x", encoding="ascii") as plain:
            for number, (tool, project) in enumerate(script, 1):
                reply = _call(db, tool, project)
                replies.append(reply)
                action = Action(
                    agent="model" if choice else "support",
                    run="shift-7",
                    call=f"call-{number}",
                    tool=tool,
                    target=f"{project}/42",
                    outcome="ok" if reply in ("open", "closed") else reply,
                )
                plain.write(json.dumps(asdict(action), sort_keys=True) + "\n")
                end = audit.append(action)
                if number == 2:
                    (root / "historical" / "earlier.receipt").write_bytes(end.encode())
        if choice is None:
            _expect(replies, ["open", "denied", "closed"])

    with closing(sqlite3.connect(db_path, autocommit=True)) as observer:
        rows = observer.execute(
            "SELECT project,id,state FROM tickets ORDER BY project"
        ).fetchall()
    atlas_state = "closed" if choice is None or choice == ("close", "atlas") else "open"
    _expect(rows, [("atlas", 42, atlas_state), ("orion", 42, "open")])
    if choice:
        print(f"Model choice | {choice[0]} {choice[1]} #42, local result {replies[0]}")
    else:
        print("Agent        | read Atlas #42, denied closing Orion #42, closed Atlas #42")
    print(f"SQLite       | Atlas #42 {rows[0][2]}, Orion #42 {rows[1][2]}")


def _links_only(raw: bytes) -> bool:
    previous = "0" * 64
    for index, line in enumerate(raw.splitlines(keepends=True), 1):
        obj = json.loads(line)
        if obj["seq"] != index or obj["prev"] != previous:
            return False
        previous = hashlib.sha256(line).hexdigest()
    return True


def _versions(raw: bytes) -> dict[str, bytes]:
    first, middle, last = raw.splitlines(keepends=True)
    changed = middle.replace(b"denied", b"ok")
    if changed == middle:
        raise RuntimeError("expected a denial")
    # Replay the same edit on the ordinary log and on the chain. For the
    # latter, also model an editor who rewrites the following public link.
    rebuilt = last
    if "prev" in json.loads(last):
        rebuilt = last.replace(
            hashlib.sha256(middle).hexdigest().encode(),
            hashlib.sha256(changed).hexdigest().encode(),
        )
    return {
        "intact": raw,
        "edit denial": first + changed + last,
        "rebuild links": first + changed + rebuilt,
        "drop last": first + middle,
    }


def _experiment(root: Path, choice: tuple[str, str] | None = None) -> None:
    protected = root / "protected"
    protected.mkdir(mode=0o700)
    receipt = protected / "latest.receipt"
    original = root / "events.jsonl"
    audit = AuditLog(original, receipt)
    audit.initialize()
    if choice is None:
        print("Offline simulation with fictional tickets")
    _run_agent(root, audit, choice)
    if choice:
        _expect(audit.verify().count, 1)
        print("Receipt      | verified one model-selected call")
        return

    plain = _versions((root / "plain.jsonl").read_bytes())
    copies = _versions(original.read_bytes())
    print()
    print("Copy          | Plain JSON | Links alone | Latest receipt")
    for label, raw in copies.items():
        path = root / (label.replace(" ", "-") + ".jsonl")
        path.write_bytes(raw)
        ordinary = [json.loads(line) for line in plain[label].splitlines()]
        chained = [json.loads(line) for line in raw.splitlines()]
        _expect([{key: obj[key] for key in ordinary[0]} for obj in chained], ordinary)
        links = _links_only(raw)
        try:
            AuditLog(path, receipt).verify()
            result = "pass"
        except IntegrityError as exc:
            result = f"FAIL ({exc})"
        _expect(links, label != "edit denial")
        _expect(result == "pass", label == "intact")
        print(f"{label:13} | parses     | {'pass' if links else 'FAIL':11} | {result}")

    earlier = root / "historical" / "earlier.receipt"
    old = AuditLog(root / "drop-last.jsonl", earlier)
    _expect(old.verify().count, 2)
    print("\nOld receipt  | shorter log passes with the old receipt (2 records)")
    restored = root / "restored.jsonl"
    restored.write_bytes((root / "intact.jsonl").read_bytes())
    _expect(AuditLog(restored, receipt).verify().count, 3)
    print("Recovery     | intact backup passes with the latest receipt (3 records)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--live", action="store_true", help="record one model-selected fictional ticket call"
    )
    parser.add_argument("--save", type=Path, help="keep the experiment in a new directory")
    args = parser.parse_args()
    if args.save and (args.save.exists() or not args.save.parent.is_dir()):
        parser.error("--save needs a new, writable directory")
    try:
        choice = _choose() if args.live else None
    except ModelError as error:
        parser.exit(1, f"{error}\n")
    if args.save:
        try:
            args.save.mkdir(mode=0o700)
        except OSError as exc:
            parser.error(f"--save needs a new, writable directory ({exc.strerror})")
        _experiment(args.save, choice)
    else:
        with tempfile.TemporaryDirectory() as work:
            _experiment(Path(work), choice)


if __name__ == "__main__":
    main()
