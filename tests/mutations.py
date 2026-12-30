"""Run one targeted test per deliberately broken copy. Never edit the working tree."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MISMATCH = (
    "test_store.StorageTests.test_mismatch_blocks_read_and_append_without_modifying_evidence"
)
ORDER = "test_workers.WriterTests.test_sync_and_publication_order"

# Each source fragment must match exactly once. A crash or import failure is
# not evidence that the relevant assertion can reject this change.
VARIANTS = [
    (
        "ignore final digest",
        "store",
        "if current.head != expected.head:",
        "if False:",
        MISMATCH,
    ),
    (
        "allow a shorter prefix",
        "store",
        'raise IntegrityError(f"log ends after {current.count} of {expected.count} records")',
        "return",
        MISMATCH,
    ),
    ("ignore trailing bytes", "store", "if stream.read(1):", "if False:", MISMATCH),
    (
        "skip pre-append verification",
        "store",
        "current = self._verify(fd)",
        "current = read_receipt(self._receipt.read_bytes())",
        MISMATCH,
    ),
    (
        "accept noncanonical records",
        "_format",
        "if raw != expected:",
        "if False:",
        "test_format.FormatTests.test_ambiguous_or_malformed_records",
    ),
    (
        "publish before writing the log",
        "store",
        "_sync_write(fd, raw)\n                _publish(self._receipt, directory, updated)",
        "_publish(self._receipt, directory, updated)\n                _sync_write(fd, raw)",
        ORDER,
    ),
    ("skip directory sync", "store", "os.fsync(directory)", "pass", ORDER),
    (
        "drop the lock",
        "store",
        "fcntl.flock(directory, mode)",
        "pass",
        "test_workers.WriterTests.test_exclusive_lock_survives_receipt_replacement",
    ),
    (
        "ignore receipt lookup errors",
        "store",
        "except FileNotFoundError:",
        "except OSError:",
        "test_store.StorageTests.test_receipt_lookup_failure_is_not_permission_to_replace_it",
    ),
]


def run(root: Path, test: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", "-m", "unittest", f"tests.{test}"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
    )


def main() -> None:
    for label, module, before, after, test in VARIANTS:
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for package in ("agent_audit", "tests"):
                shutil.copytree(
                    ROOT / package, root / package, ignore=shutil.ignore_patterns("__pycache__")
                )
            target = root / "agent_audit" / f"{module}.py"
            source = target.read_text(encoding="utf-8")
            if source.count(before) != 1:
                raise RuntimeError(f"review mutation after source change ({label})")
            baseline = run(root, test)
            if baseline.returncode != 0:
                raise RuntimeError(f"baseline failed ({label})\n{baseline.stderr}")
            target.write_text(source.replace(before, after), encoding="utf-8")
            result = run(root, test)
            if (
                result.returncode != 1
                or "AssertionError" not in result.stderr
                or f"FAIL: {test.split('.')[-1]}" not in result.stderr
                or "ERROR:" in result.stderr
            ):
                raise RuntimeError(f"missing expected failure ({label})\n{result.stderr}")
            print(f"Rejected | {label}")


if __name__ == "__main__":
    main()
