"""Observe real files after abrupt worker exits and concurrent appends."""

import json
import multiprocessing
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from unittest.mock import patch

from agent_audit import Action, AuditLog, IntegrityError
from tests.test_evidence import external_sha256
from tests.test_format import READ
from tests.test_store import StoreCase

CHILD = """
import os, sys
from agent_audit import AuditLog, Action

path, receipt, point = sys.argv[1:]
write, sync, replace = os.write, os.fsync, os.replace

def stop(here):
    if here == point:
        os._exit(47)

def log_write(fd, raw):
    stop("before")
    if point == "partial":
        write(fd, raw[:12])
        os._exit(47)
    return write(fd, raw)

def log_sync(fd):
    sync(fd)
    stop("log-synced")

def publish(src, dest):
    stop("before-replace")
    replace(src, dest)
    stop("after-replace")

os.write, os.fsync, os.replace = log_write, log_sync, publish
AuditLog(path, receipt).append(Action(
    agent="support", call="c2", run="r1", tool="close", target="atlas/42", outcome="ok"
))
stop("returned")
"""


class InterruptionTests(unittest.TestCase):
    def test_exit_at_each_boundary(self):
        for point in (
            "before",
            "partial",
            "log-synced",
            "before-replace",
            "after-replace",
            "returned",
        ):
            with self.subTest(point=point):
                self.observe_exit(point)

    def observe_exit(self, point):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root / "events.jsonl"
        receipt = root / "protected" / "latest.receipt"
        receipt.parent.mkdir()
        original = AuditLog(path, receipt)
        original.initialize()
        first = original.append(READ)
        saved = path.read_bytes()
        result = subprocess.run(
            [sys.executable, "-c", CHILD, path, receipt, point],
            capture_output=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 47, result.stderr)
        reopened = AuditLog(path, receipt)
        contents = path.read_bytes()
        self.assertTrue(contents.startswith(saved))
        tail = contents[len(saved) :]
        stored = receipt.read_bytes()
        if point in ("after-replace", "returned"):
            self.assertEqual(json.loads(stored)["count"], 2)
            self.assertEqual(json.loads(stored)["head"], external_sha256(tail))
            self.assertEqual(json.loads(tail)["call"], "c2")
            self.assertEqual(reopened.verify().count, 2)
            return
        self.assertEqual(stored, first.encode())
        if point == "before":
            self.assertEqual(tail, b"")
            self.assertEqual(reopened.verify(), first)
            return
        if point == "partial":
            self.assertEqual(len(tail), 12)
        else:
            self.assertEqual(json.loads(tail)["call"], "c2")
        with self.assertRaises(IntegrityError):
            reopened.verify()
        with self.assertRaises(IntegrityError):
            reopened.append(READ)
        self.assertEqual((path.read_bytes(), receipt.read_bytes()), (contents, stored))
        # Recover from the saved copy without discarding the suspect original.
        backup = root / "backup"
        backup.write_bytes(saved)
        self.assertEqual(AuditLog(backup, receipt).verify(), first)


def _worker(path, receipt, number):
    call = f"worker-{number}"
    action = Action(
        agent="support", run="r1", call=call, tool="read", target="atlas/42", outcome="ok"
    )
    _barrier.wait(timeout=20)
    end = AuditLog(path, receipt).append(action)
    return os.getpid(), call, end.count, end.head


def _share_barrier(barrier):
    global _barrier
    _barrier = barrier


class WriterTests(StoreCase):
    def test_eight_writers(self):
        ctx = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(
            8, mp_context=ctx, initializer=_share_barrier, initargs=(ctx.Barrier(8),)
        ) as pool:
            jobs = [pool.submit(_worker, self.path, self.receipt, i) for i in range(8)]
            results = [job.result(timeout=30) for job in jobs]
        self.assertEqual(len({pid for pid, *_ in results}), 8)
        lines = self.path.read_bytes().splitlines(keepends=True)
        self.assertEqual(len(lines), 8)
        previous = "0" * 64
        for seq, raw in enumerate(lines, 1):
            obj = json.loads(raw)
            self.assertEqual((obj["seq"], obj["prev"]), (seq, previous))
            previous = external_sha256(raw)
            self.assertIn((obj["call"], seq, previous), [row[1:] for row in results])
        self.assertEqual(self.store.verify().head, previous)

    def test_sync_and_publication_order(self):
        events = []
        write, sync, replace = os.write, os.fsync, os.replace
        log_inode = self.path.stat().st_ino
        directory = self.receipt.parent.stat().st_ino

        def identify(fd):
            inode = os.fstat(fd).st_ino
            return {log_inode: "log", directory: "directory"}.get(inode, "receipt")

        def observe_write(fd, data):
            events.append(("write", identify(fd)))
            return write(fd, data)

        def observe_sync(fd):
            events.append(("sync", identify(fd)))
            return sync(fd)

        def observe_replace(src, dest):
            events.append(("publish", dest.name))
            return replace(src, dest)

        with (
            patch("os.write", observe_write),
            patch("os.fsync", observe_sync),
            patch("os.replace", observe_replace),
        ):
            self.store.append(READ)
        self.assertEqual(
            events,
            [
                ("write", "log"),
                ("sync", "log"),
                ("write", "receipt"),
                ("sync", "receipt"),
                ("publish", self.receipt.name),
                ("sync", "directory"),
            ],
        )

    def test_exclusive_lock_survives_receipt_replacement(self):
        probe = """
import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_DIRECTORY)
try:
    fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
except BlockingIOError:
    sys.exit(12)
"""
        replace = os.replace
        observed = []

        def try_reader():
            result = subprocess.run(
                [sys.executable, "-c", probe, self.receipt.parent],
                capture_output=True,
                timeout=10,
            )
            observed.append(result.returncode)

        def publish(src, dest):
            try_reader()
            replace(src, dest)
            try_reader()

        with patch("os.replace", publish):
            self.store.append(READ)
        try_reader()
        self.assertEqual(observed, [12, 12, 0])

    def test_short_write_is_not_acknowledged(self):
        write = os.write
        with (
            patch("os.write", side_effect=lambda fd, raw: write(fd, raw[:12])),
            self.assertRaises(OSError),
        ):
            self.store.append(READ)
        self.assertEqual(self.receipt.read_bytes(), self.initial.encode())
        self.assertEqual(self.path.stat().st_size, 12)
        self.rejected()
