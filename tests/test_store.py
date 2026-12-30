import errno
import json
import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from agent_audit import AuditLog, IntegrityError
from tests.test_format import READ


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "events.jsonl"
        self.receipt = self.root / "protected" / "latest.receipt"
        self.receipt.parent.mkdir()
        self.store = AuditLog(self.path, self.receipt)
        self.initial = self.store.initialize()

    def populate(self):
        for label in ("one", "two", "three"):
            self.store.append(replace(READ, call=label))
        return self.path.read_bytes().splitlines(keepends=True)

    def rejected(self):
        before = self.path.read_bytes(), self.receipt.read_bytes()
        with self.assertRaises(IntegrityError):
            self.store.verify()
        with self.assertRaises(IntegrityError):
            self.store.append(READ)
        self.assertEqual((self.path.read_bytes(), self.receipt.read_bytes()), before)


class StorageTests(StoreCase):
    def test_commit_and_reopen(self):
        self.assertEqual(self.store.verify(), self.initial)
        for seq, outcome in enumerate(("ok", "denied", "error"), 1):
            previous = self.store.verify()
            result = self.store.append(replace(READ, call=f"c{seq}", outcome=outcome))
            self.assertEqual(result.count, seq)
            self.assertEqual(result.log, self.initial.log)
            self.assertEqual(result, AuditLog(self.path, self.receipt).verify())
            line = json.loads(self.path.read_bytes().splitlines()[-1])
            self.assertEqual((line["prev"], line["outcome"]), (previous.head, outcome))
        for file in (self.path, self.receipt):
            self.assertEqual(file.stat().st_mode & 0o077, 0)
        with self.assertRaises(ValueError):
            self.store.append(None)
        self.assertEqual(self.store.verify(), result)

    def test_initialization_never_resets_existing_files(self):
        end = self.store.append(READ)
        with self.assertRaises(FileExistsError):
            self.store.initialize()
        with self.assertRaises(FileExistsError):
            AuditLog(self.path, self.receipt.with_name("another")).initialize()
        spare = self.root / "spare"
        with self.assertRaises(FileExistsError):
            AuditLog(spare, self.receipt).initialize()
        self.assertFalse(spare.exists())
        self.assertEqual(self.store.verify(), end)
        with self.assertRaises(ValueError):
            AuditLog(self.path, spare)

    def test_receipt_lookup_failure_is_not_permission_to_replace_it(self):
        end = self.store.append(READ)
        spare = self.root / "spare"
        second = AuditLog(spare, self.receipt)
        with patch("os.lstat", side_effect=OSError(errno.EIO, "lookup failed")):
            with self.assertRaisesRegex(OSError, "lookup failed"):
                second.initialize()
        self.assertFalse(spare.exists())
        self.assertEqual(self.receipt.read_bytes(), end.encode())
        self.assertEqual(self.store.verify(), end)

    def test_mismatch_blocks_read_and_append_without_modifying_evidence(self):
        a, b, c = self.populate()
        changes = {
            "middle edit": a + b.replace(b"support", b"billing") + c,
            "last edit": a + b + c.replace(b"support", b"billing"),
            "partial": a + b + c[:-1],
            "drop first": b + c,
            "drop middle": a + c,
            "rollback": a + b,
            "empty": b"",
            "swap": b + a + c,
            "repeat": a + b + b + c,
            "trailing": a + b + c + b"\x00",
            "oversize": b"x" * 100000,
        }
        for kind, raw in changes.items():
            with self.subTest(kind=kind):
                self.path.write_bytes(raw)
                self.rejected()

    def test_wrong_log_or_stale_receipt(self):
        self.store.append(READ)
        old = self.receipt.read_bytes()
        self.store.append(READ)
        other = AuditLog(self.root / "other", self.receipt.with_name("other"))
        other.initialize()
        other.append(READ)
        unrelated = other.append(READ)
        for raw in (old, unrelated.encode(), b"", old + b" " * 2048):
            with self.subTest(raw=raw[:12]):
                self.receipt.write_bytes(raw)
                self.rejected()

    def test_missing_files_are_never_recreated(self):
        self.store.append(READ)
        for file in (self.path, self.receipt):
            moved = file.rename(file.with_suffix(".missing"))
            with self.assertRaises(FileNotFoundError):
                self.store.verify()
            with self.assertRaises(FileNotFoundError):
                self.store.append(READ)
            self.assertFalse(file.exists())
            moved.rename(file)

    def test_do_not_follow_links_or_wait_on_a_pipe(self):
        original = self.path.rename(self.root / "original")
        for kind in ("symlink", "hardlink", "fifo"):
            with self.subTest(kind=kind):
                if kind == "symlink":
                    self.path.symlink_to(original)
                elif kind == "hardlink":
                    self.path.hardlink_to(original)
                else:
                    os.mkfifo(self.path)
                with self.assertRaises((OSError, IntegrityError)):
                    self.store.verify()
                with self.assertRaises((OSError, IntegrityError)):
                    self.store.append(READ)
                self.assertEqual(original.read_bytes(), b"")
                self.path.unlink()

    def test_receipt_publish_failure_preserves_evidence(self):
        old = self.store.append(READ)
        with patch("agent_audit.store.os.replace", side_effect=OSError("cannot publish")):
            with self.assertRaisesRegex(OSError, "cannot publish"):
                self.store.append(replace(READ, call="c2"))
        self.assertEqual(self.receipt.read_bytes(), old.encode())
        self.assertEqual(list(self.receipt.parent.iterdir()), [self.receipt])
        self.assertEqual(len(self.path.read_bytes().splitlines()), 2)
        self.rejected()


class CommandTests(StoreCase):
    def check_cli(self, code, message):
        result = subprocess.run(
            [sys.executable, "-m", "agent_audit", self.path, "--receipt", self.receipt],
            text=True,
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertIn(message, result.stderr if code else result.stdout)
        self.assertFalse(result.stdout if code else result.stderr)
        self.assertNotIn("sensitive", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_exit_status_and_diagnostics(self):
        self.populate()
        self.check_cli(0, "records=3")
        self.path.write_bytes(b"sensitive")
        self.check_cli(1, "position 1")
        self.path.write_bytes(b"")
        self.check_cli(1, "0 of 3")
        self.receipt.write_bytes(b"{")
        self.check_cli(1, "invalid receipt")
        self.path.unlink()
        self.check_cli(2, "UNVERIFIED")
        self.assertFalse(self.path.exists())
