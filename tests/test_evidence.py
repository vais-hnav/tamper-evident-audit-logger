"""Independent acceptance criteria for a fixed four-call history."""

import itertools
import shutil
import subprocess
from unittest.mock import patch

from agent_audit import Action, IntegrityError
from tests.test_store import StoreCase

CALLS = (
    ("read", "atlas/42", "ok"),
    ("close", "orion/42", "denied"),
    ("read", "atlas/99", "error"),
    ("close", "atlas/42", "ok"),
)


def external_sha256(data: bytes) -> str:
    command = ["shasum", "-a", "256"] if shutil.which("shasum") else ["sha256sum"]
    result = subprocess.run(command, input=data, capture_output=True, check=True, timeout=10)
    return result.stdout.split()[0].decode("ascii")


def reference(log: str) -> tuple[list[bytes], list[bytes]]:
    """Construct literal bytes without the library codec, JSON encoder or hashlib."""
    lines, receipts = [], []
    head = "0" * 64
    for n in range(5):
        if n:
            tool, target, outcome = CALLS[n - 1]
            line = (
                f'{{"agent":"support","call":"c{n}","log":"{log}","outcome":"{outcome}",'
                f'"prev":"{head}","run":"shift","seq":{n},"target":"{target}",'
                f'"time_ns":{1000 - n},"tool":"{tool}","v":1}}\n'
            ).encode("ascii")
            lines.append(line)
            head = external_sha256(line)
        receipts.append(
            f'{{"count":{n},"head":"{head}","log":"{log}","v":1}}\n'.encode("ascii")
        )
    return lines, receipts


class EvidenceTests(StoreCase):
    def test_writer_matches_independent_bytes_even_as_clock_moves_back(self):
        lines, receipts = reference(self.initial.log)
        self.assertEqual(self.receipt.read_bytes(), receipts[0])
        for n, (tool, target, outcome) in enumerate(CALLS, 1):
            call = Action(
                agent="support",
                call=f"c{n}",
                run="shift",
                tool=tool,
                target=target,
                outcome=outcome,
            )
            with patch("time.time_ns", return_value=1000 - n):
                end = self.store.append(call)
            self.assertEqual(self.path.read_bytes(), b"".join(lines[:n]))
            self.assertEqual(self.receipt.read_bytes(), receipts[n])
            self.assertEqual(end.encode(), receipts[n])

    def test_each_receipt_accepts_only_its_exact_history(self):
        lines, receipts = reference(self.initial.log)
        accepted = []
        checks = 0
        for size in range(5):
            for order in itertools.product(range(4), repeat=size):
                self.path.write_bytes(b"".join(lines[i] for i in order))
                for n, receipt in enumerate(receipts):
                    self.receipt.write_bytes(receipt)
                    checks += 1
                    try:
                        self.store.verify()
                    except IntegrityError:
                        continue
                    accepted.append((order, n))
        self.assertEqual(checks, 1705)
        self.assertEqual(accepted, [(tuple(range(n)), n) for n in range(5)])

    def test_every_truncation_and_one_bit_change_per_byte(self):
        lines, receipts = reference(self.initial.log)
        data = b"".join(lines)
        self.receipt.write_bytes(receipts[-1])
        self.path.write_bytes(data)
        self.assertEqual(self.store.verify().count, 4)
        for offset, byte in enumerate(data):
            prefix = data[:offset]
            changed = prefix + bytes([byte ^ 1]) + data[offset + 1 :]
            for kind, raw in (("truncate", prefix), ("flip", changed)):
                with self.subTest(offset=offset, kind=kind):
                    self.path.write_bytes(raw)
                    with self.assertRaises(IntegrityError):
                        self.store.verify()
