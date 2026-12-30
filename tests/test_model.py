import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent_audit import _model


class ModelClientTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(_model, "_ROOT", root))
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        (root / "pyproject.toml").touch()
        self.env = root / ".env"
        self.env.write_text("DEMO_MODEL=gemini/test\nGEMINI_API_KEY=fake-google-key\n")
        self.https = self.enterContext(patch.object(_model, "HTTPSConnection"))
        self.http = self.enterContext(patch.object(_model, "HTTPConnection"))
        self.response = self.https.return_value.getresponse.return_value
        self.response.status = 200
        self.http.return_value.getresponse.return_value = self.response
        self.reply("hello")

    def reply(self, text, finish="stop"):
        message = {"role": "assistant", "content": text}
        choice = {"message": message, "finish_reason": finish}
        self.response.read.return_value = json.dumps({"choices": [choice]}).encode()

    def test_remote_requires_explicit_consent_even_with_saved_credentials(self):
        for value in (False, None, "false", 1):
            with self.assertRaisesRegex(_model.ModelError, "Hosted"):
                _model.complete("private", allow_hosted=value)
        self.https.assert_not_called()
        os.environ["AI_MODEL"] = "custom/test"
        os.environ["AI_BASE_URL"] = "https://example.test/v1"
        with self.assertRaisesRegex(_model.ModelError, "Hosted"):
            _model.complete("private")
        self.https.assert_not_called()
        os.environ["AI_MODEL"] = "ollama/local"
        self.assertEqual(_model.complete("private"), "hello")

    def test_project_settings_are_private_and_provider_specific(self):
        self.assertEqual(_model.complete("question", allow_hosted=True), "hello")
        self.assertEqual(self.https.call_args.args[0], "generativelanguage.googleapis.com")
        _, path, body, headers = self.https.return_value.request.call_args.args
        self.assertEqual(path, "/v1beta/openai/chat/completions")
        self.assertEqual(headers["Authorization"], "Bearer fake-google-key")
        self.assertNotIn("fake-google-key", body)
        self.assertNotIn("GEMINI_API_KEY", os.environ)

        os.environ["DEMO_MODEL"] = "ollama/local"
        _model.complete("second question", allow_hosted=True)
        _, path, body, headers = self.http.return_value.request.call_args.args
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(json.loads(body)["model"], "local")
        self.assertNotIn("Authorization", headers)

        os.environ["DEMO_MODEL"] = "openai/another"
        with self.assertRaisesRegex(_model.ModelError, "OPENAI_API_KEY"):
            _model.complete("test", allow_hosted=True)
        os.environ["OPENAI_API_KEY"] = "separate"
        _model.complete("test", allow_hosted=True)
        self.assertEqual(self.https.call_args.args[0], "api.openai.com")
        headers = self.https.return_value.request.call_args.args[-1]
        self.assertEqual(headers["Authorization"], "Bearer separate")

    def test_custom_destinations_do_not_inherit_other_keys(self):
        self.env.write_text(
            "DEMO_MODEL=custom/team/id\nDEMO_BASE_URL=https://example.test/v1\n"
            "GEMINI_API_KEY=fake-google-key\n"
        )
        os.environ["DEMO_API_KEY"] = "unrelated"
        _model.complete("test", allow_hosted=True)
        _, _, body, headers = self.https.return_value.request.call_args.args
        self.assertNotIn("Authorization", headers)
        self.assertEqual(json.loads(body)["model"], "team/id")
        os.environ["DEMO_MODEL"] = "custom/test"
        for base in ("http://example.test", "https://u@host", "https://host/?key=x", ""):
            os.environ["DEMO_BASE_URL"] = base
            with self.assertRaises(_model.ModelError):
                _model.complete("test", allow_hosted=True)
        self.https.assert_called_once()
        self.http.assert_not_called()

    def test_bad_responses_fail_without_echoing_content_or_retrying(self):
        for status, text, finish in (
            (302, "redirect", "stop"),
            (429, "private error", "stop"),
            (200, "fake-google-key", "stop"),
            (200, "partial", "length"),
            (200, "\x1b[2J", "stop"),
        ):
            self.response.status = status
            self.reply(text, finish)
            with self.assertRaises(_model.ModelError) as error:
                _model.complete("test", allow_hosted=True)
            self.assertNotIn(text, str(error.exception))
        self.assertEqual(self.https.call_count, 5)
