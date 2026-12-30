import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "evidence"

    def run_demo(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "agent_audit.demo", *args],
            text=True,
            capture_output=True,
            timeout=15,
        )

    def test_same_experiment_with_and_without_saved_files(self):
        temporary = self.run_demo()
        saved = self.run_demo("--save", self.root)
        for result in (temporary, saved):
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("drop last     | parses     | pass        | FAIL", result.stdout)
            self.assertIn("rebuild links | parses     | pass        | FAIL", result.stdout)
            self.assertIn("log ends after 2 of 3 records", result.stdout)
        self.assertEqual(temporary.stdout, saved.stdout)
        with closing(sqlite3.connect(self.root / "tickets.sqlite")) as db:
            rows = db.execute("SELECT project FROM tickets WHERE state='closed'").fetchall()
        self.assertEqual(rows, [("atlas",)])
        original = (self.root / "events.jsonl").read_bytes()
        first, denial, last = original.splitlines(keepends=True)
        self.assertEqual(json.loads(denial)["outcome"], "denied")
        self.assertEqual(json.loads(last)["target"], "atlas/42")
        self.assertEqual((self.root / "drop-last.jsonl").read_bytes(), first + denial)
        self.assertEqual((self.root / "restored.jsonl").read_bytes(), original)
        rebuilt = (self.root / "rebuild-links.jsonl").read_bytes().splitlines(keepends=True)
        self.assertEqual(json.loads(rebuilt[1])["outcome"], "ok")
        self.assertNotEqual(json.loads(rebuilt[2])["prev"], json.loads(last)["prev"])

    def test_an_existing_directory_is_untouched(self):
        self.root.mkdir()
        protected = self.root / "events.jsonl"
        protected.write_bytes(b"keep")
        result = self.run_demo("--save", self.root)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(list(self.root.iterdir()), [protected])
        self.assertEqual(protected.read_bytes(), b"keep")
