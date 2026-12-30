import unittest
from dataclasses import replace

from agent_audit import Action, IntegrityError, Receipt
from agent_audit._format import MAX_LINE, check_record, read_receipt, record

START = Receipt("0123456789abcdef0123456789abcdef")
READ = Action(
    agent="support", run="r1", call="c1", tool="ticket.read", target="atlas/42", outcome="ok"
)
LINE = (
    b'{"agent":"support","call":"c1","log":"0123456789abcdef0123456789abcdef",'
    b'"outcome":"ok","prev":"0000000000000000000000000000000000000000000000000000000000000000",'
    b'"run":"r1","seq":1,"target":"atlas/42","time_ns":1700000000000000000,'
    b'"tool":"ticket.read","v":1}\n'
)
# shasum -a 256 over the literal bytes above, including the newline.
HEAD = "52be983d302b116e89a557797082c0948c238e9944ff94f3b54540fe23fa6f87"


class FormatTests(unittest.TestCase):
    def test_fixed_vector(self):
        end = Receipt(START.log, 1, HEAD)
        self.assertEqual(record(START, READ, 1700000000000000000), (LINE, end))
        self.assertEqual(check_record(START, LINE), end)
        self.assertEqual(read_receipt(end.encode()), end)
        raw, second = record(end, READ, 0)
        self.assertIn(b'"prev":"' + HEAD.encode() + b'"', raw)
        self.assertEqual(check_record(end, raw), second)
        with self.assertRaises(IntegrityError):
            check_record(START, raw)

    def test_bounded_identifiers_and_times(self):
        for name in ("agent", "call", "run", "target", "tool"):
            for value in (None, True, 1, [], "", "a\nb", "abc ", "a" * 129, "é"):
                with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                    replace(READ, **{name: value})
        for bad in ("done", 0, False, {}, None):
            with self.assertRaises(ValueError):
                replace(READ, outcome=bad)
        for bad in (True, 1.0, -1, 2**63, "1"):
            with self.assertRaises(ValueError):
                record(START, READ, bad)
        labels = dict.fromkeys(("agent", "call", "run", "target", "tool"), "a" * 128)
        prior = Receipt(START.log, 2**63 - 2, HEAD)
        raw, end = record(prior, Action(**labels, outcome="denied"), 2**63 - 1)
        self.assertLessEqual(len(raw), MAX_LINE)
        self.assertEqual(check_record(prior, raw), end)
        with self.assertRaises(ValueError):
            record(end, READ, 0)

    def test_ambiguous_or_malformed_records(self):
        for raw in (
            LINE.rstrip(),
            LINE.replace(b"\n", b"\r\n"),
            LINE + b"\n",
            LINE.replace(b"{", b'{"agent":"other",'),
            LINE.replace(b"{", b'{"extra":0,'),
            LINE.replace(b'"seq":1', b'"seq":true'),
            LINE.replace(b'":1}', b'":1.0}'),
            LINE.replace(b'"v":1', b'"v":2'),
            LINE.replace(b"support", b"\\u0073upport"),
            LINE.replace(b"1700000000000000000", b"NaN"),
            b"\xff",
            b"[]",
            b"{}",
            b"",
            b"[" * MAX_LINE,
            b" " * (MAX_LINE + 1),
        ):
            with self.subTest(raw=raw), self.assertRaises(IntegrityError):
                check_record(START, raw)

    def test_receipt_requires_the_exact_schema(self):
        raw = START.encode()
        for bad in (
            raw + raw,
            raw[:-1],
            raw.replace(b'"count":0', b'"count":false'),
            raw.replace(b'"v":1', b'"v":2'),
            raw.replace(b"{", b'{"count":3,'),
            raw.replace(b"0" * 64, HEAD.encode()),
            raw.replace(b"abcdef", b"ABCDEF"),
            b"null",
            b"{}",
            b"\xff",
        ):
            with self.subTest(bad=bad), self.assertRaises(IntegrityError):
                read_receipt(bad)
