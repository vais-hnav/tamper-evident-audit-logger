import json
from unittest.mock import patch

from agent_audit import Action, IntegrityError, summarize
from tests.test_store import StoreCase


class VerifiedSummary(StoreCase):
    @patch("agent_audit.summary.complete", return_value="Advisory only")
    def test_only_counts_from_the_same_verified_snapshot(self, ask):
        self.assertEqual(summarize(self.store).receipt.count, 0)
        ask.assert_not_called()
        for i, outcome in enumerate(("ok", "denied", "error", "ok")):
            self.store.append(
                Action(
                    agent="secret-agent",
                    run="job",
                    call=str(i),
                    tool="private-tool",
                    target="private-id",
                    outcome=outcome,
                )
            )
        result = summarize(self.store, allow_hosted=True)
        self.assertEqual(result.receipt, self.store.verify())
        self.assertEqual(result.counts, {"ok": 2, "denied": 1, "error": 1})
        prompt = ask.call_args.args[0]
        self.assertEqual(json.loads(prompt.split("Counts: ")[1]), result.counts)
        for hidden in ("private", "secret-agent", result.receipt.head, result.receipt.log):
            self.assertNotIn(hidden, prompt)

    @patch("agent_audit.summary.complete")
    def test_tampered_tail_never_calls_model(self, ask):
        self.path.write_bytes(b"extra")
        with self.assertRaises(IntegrityError):
            summarize(self.store, allow_hosted=True)
        ask.assert_not_called()
