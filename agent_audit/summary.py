"""Advisory explanation of aggregate outcomes from an independently checked snapshot."""

import json
from dataclasses import dataclass

from ._format import Receipt
from ._model import complete
from .store import AuditLog


@dataclass(frozen=True)
class Summary:
    receipt: Receipt
    counts: dict[str, int]
    explanation: str


def summarize(log: AuditLog, *, allow_hosted: bool = False) -> Summary:
    """Finish verification and release the lock before contacting any model."""
    receipt, counts = log.verified_counts()
    if not receipt.count:
        return Summary(receipt, counts, "No actions recorded.")
    explanation = complete(
        "Summarize these agent tool outcomes in two short sentences. Distinguish "
        "policy denials from tool errors. Avoid guessing causes, identities or integrity. "
        "Counts: " + json.dumps(counts),
        allow_hosted=allow_hosted,
    )
    return Summary(receipt, counts, explanation)
