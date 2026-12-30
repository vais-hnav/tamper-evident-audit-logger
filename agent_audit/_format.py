"""Version 1 commits to the exact bytes of each LF-terminated record."""

import hashlib
import json
import re
from dataclasses import dataclass

MAX_LINE = 1024
ZERO = "0" * 64
_LIMIT = 2**63 - 1
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}")


class IntegrityError(Exception):
    """Stored evidence is malformed or inconsistent. Never include untrusted data."""


def _integer(value: int) -> bool:
    return type(value) is int and 0 <= value <= _LIMIT


def _hex(value: str, size: int) -> bool:
    return (
        type(value) is str
        and len(value) == size
        and re.fullmatch("[0-9a-f]+", value) is not None
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class Action:
    """Host-supplied labels. Keep prompts, secrets and raw tool output out of these."""

    agent: str
    run: str
    call: str
    tool: str
    target: str
    outcome: str

    def __post_init__(self):
        for name in ("agent", "run", "call", "tool", "target"):
            value = getattr(self, name)
            if type(value) is not str or not _LABEL.fullmatch(value):
                raise ValueError(f"invalid {name} identifier")
        if type(self.outcome) is not str or self.outcome not in ("ok", "denied", "error"):
            raise ValueError("invalid outcome")


@dataclass(frozen=True, slots=True)
class Receipt:
    """One trusted assertion about the exact extent of a log."""

    log: str
    count: int = 0
    head: str = ZERO

    def __post_init__(self):
        if not _hex(self.log, 32) or not _integer(self.count) or not _hex(self.head, 64):
            raise ValueError("invalid receipt fields")
        if self.count == 0 and self.head != ZERO:
            raise ValueError("invalid empty receipt")

    def encode(self) -> bytes:
        return _encode(v=1, log=self.log, count=self.count, head=self.head)


def _encode(**fields) -> bytes:
    return (json.dumps(fields, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def _object(raw: bytes) -> dict:
    if len(raw) > MAX_LINE:
        raise ValueError("oversized input")
    obj = json.loads(raw.decode("ascii"))
    if type(obj) is not dict:
        raise ValueError("expected an object")
    return obj


def read_receipt(raw: bytes) -> Receipt:
    try:
        obj = _object(raw)
        receipt = Receipt(obj["log"], obj["count"], obj["head"])
        if receipt.encode() == raw:
            return receipt
    except (ValueError, KeyError, RecursionError):
        pass
    raise IntegrityError("invalid receipt")


def record(previous: Receipt, action: Action, time_ns: int) -> tuple[bytes, Receipt]:
    if type(action) is not Action or not _integer(time_ns):
        raise ValueError("invalid action or timestamp")
    seq = previous.count + 1
    raw = _encode(
        v=1,
        log=previous.log,
        seq=seq,
        prev=previous.head,
        time_ns=time_ns,
        agent=action.agent,
        run=action.run,
        call=action.call,
        tool=action.tool,
        target=action.target,
        outcome=action.outcome,
    )
    return raw, Receipt(previous.log, seq, hashlib.sha256(raw).hexdigest())


def check_record(previous: Receipt, raw: bytes) -> Receipt:
    # Reconstruct the one permitted representation. This also rejects duplicate
    # keys, alternate number spellings, unknown fields and a missing final LF.
    seq = previous.count + 1
    try:
        obj = _object(raw)
        action = Action(
            agent=obj["agent"],
            run=obj["run"],
            call=obj["call"],
            tool=obj["tool"],
            target=obj["target"],
            outcome=obj["outcome"],
        )
        expected, current = record(previous, action, obj["time_ns"])
    except (ValueError, KeyError, RecursionError):
        raise IntegrityError(f"invalid record at position {seq}") from None
    if raw != expected:
        raise IntegrityError(f"record or link mismatch at position {seq}")
    return current
