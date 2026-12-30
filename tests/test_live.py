import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from agent_audit import AuditLog, demo


class LiveTest(unittest.TestCase):
    def test_host_records_and_verifies_actual_tool_outcome(self):
        for choice, expected in (("close orion", "denied"), ("read atlas", "ok")):
            root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "evidence"
            with (
                patch("sys.argv", ["demo", "--live", "--save", str(root)]),
                patch.object(demo, "complete", return_value=choice) as ask,
                redirect_stdout(io.StringIO()) as output,
            ):
                demo.main()
            ask.assert_called_once()
            self.assertIn("verified one", output.getvalue())
            log = root / "events.jsonl"
            tool, project = choice.split()
            event = json.loads(log.read_bytes())
            self.assertEqual(event["tool"], tool)
            self.assertEqual(event["target"], f"{project}/42")
            self.assertEqual(event["outcome"], expected)
            self.assertEqual(AuditLog(log, root / "protected/latest.receipt").verify().count, 1)

    def test_extra_model_claim_or_unknown_tool_cannot_create_evidence(self):
        for reply in ("close orion ok", "delete atlas", "close unknown"):
            root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "evidence"
            with (
                patch("sys.argv", ["demo", "--live", "--save", str(root)]),
                patch.object(demo, "complete", return_value=reply),
                redirect_stderr(io.StringIO()) as errors,
                self.assertRaises(SystemExit) as failure,
            ):
                demo.main()
            self.assertEqual(failure.exception.code, 1)
            self.assertNotIn(reply, errors.getvalue())
            self.assertFalse(root.exists())
