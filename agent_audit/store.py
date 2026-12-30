"""Local POSIX storage. The host owns the receipt directory and both paths."""

import fcntl
import json
import os
import secrets
import stat
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from ._format import (
    MAX_LINE,
    Action,
    IntegrityError,
    Receipt,
    check_record,
    read_receipt,
    record,
)


@contextmanager
def _directory(path: Path) -> Iterator[int]:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _regular(path: Path, flags: int) -> Iterator[int]:
    # Refuse symlinks, shared inodes and special files. Never wait on a FIFO.
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise IntegrityError("expected a regular file with one link")
        yield fd
    finally:
        os.close(fd)


def _check(stream: BinaryIO, expected: Receipt, counts: dict[str, int] | None = None) -> None:
    current = Receipt(expected.log)
    for _ in range(expected.count):
        raw = stream.readline(MAX_LINE + 1)
        if not raw:
            raise IntegrityError(f"log ends after {current.count} of {expected.count} records")
        current = check_record(current, raw)
        if counts is not None:
            counts[json.loads(raw)["outcome"]] += 1
    if current.head != expected.head:
        raise IntegrityError("final digest differs from the trusted receipt")
    if stream.read(1):
        raise IntegrityError(f"extra data after {expected.count} records")


def _sync_write(fd: int, data: bytes) -> None:
    if os.write(fd, data) != len(data):
        raise OSError("incomplete write")
    os.fsync(fd)


def _publish(path: Path, directory: int, receipt: Receipt) -> None:
    # Readers will see either complete receipt. Never promote trailing log
    # bytes after a failure, even when they form a valid continuation.
    fd, name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        try:
            _sync_write(fd, receipt.encode())
        finally:
            os.close(fd)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    os.fsync(directory)


class AuditLog:
    """One local stream and a separately protected latest receipt.

    All participants must use the same path pair. Construction performs no writes.
    The host must provide stable directories and exclude hostile concurrent writes.
    """

    def __init__(self, path: str | os.PathLike, receipt: str | os.PathLike):
        self._path = Path(path).absolute()
        self._receipt = Path(receipt).absolute()
        if self._path.parent.samefile(self._receipt.parent):
            raise ValueError("use separate directories for the log and the receipt")

    @contextmanager
    def _lock(self, mode: int) -> Iterator[int]:
        # Lock a stable inode. Replacing the receipt would invalidate a lock
        # taken on the old receipt file. Use a dedicated directory per stream.
        with _directory(self._receipt.parent) as directory:
            fcntl.flock(directory, mode)
            yield directory

    def initialize(self) -> Receipt:
        """Create a new empty log and receipt. Never reset existing evidence."""
        with self._lock(fcntl.LOCK_EX) as directory:
            # A failed lookup must never be treated as evidence of absence.
            try:
                os.lstat(self._receipt)
            except FileNotFoundError:
                pass
            else:
                raise FileExistsError("receipt already exists")
            initial = Receipt(secrets.token_hex(16))
            with _regular(self._path, os.O_CREAT | os.O_EXCL | os.O_WRONLY) as fd:
                os.fsync(fd)
            with _directory(self._path.parent) as parent:
                os.fsync(parent)
            _publish(self._receipt, directory, initial)
            return initial

    def _verify(self, fd: int, counts: dict[str, int] | None = None) -> Receipt:
        with _regular(self._receipt, os.O_RDONLY) as source:
            with os.fdopen(source, "rb", closefd=False) as receipt:
                expected = read_receipt(receipt.read(MAX_LINE + 1))
        with os.fdopen(fd, "rb", closefd=False) as stream:
            _check(stream, expected, counts)
        return expected

    def verified_counts(self) -> tuple[Receipt, dict[str, int]]:
        """Count exactly the verified bytes under one shared lock."""
        counts = {"ok": 0, "denied": 0, "error": 0}
        with self._lock(fcntl.LOCK_SH), _regular(self._path, os.O_RDONLY) as fd:
            return self._verify(fd, counts), counts

    def verify(self) -> Receipt:
        """Read a consistent snapshot or raise IntegrityError or OSError."""
        with self._lock(fcntl.LOCK_SH), _regular(self._path, os.O_RDONLY) as fd:
            return self._verify(fd)

    def append(self, action: Action) -> Receipt:
        """Check all prior records before acknowledging a new observation."""
        with self._lock(fcntl.LOCK_EX) as directory:
            with _regular(self._path, os.O_RDWR | os.O_APPEND) as fd:
                current = self._verify(fd)
                raw, updated = record(current, action, time.time_ns())
                _sync_write(fd, raw)
                _publish(self._receipt, directory, updated)
                return updated
