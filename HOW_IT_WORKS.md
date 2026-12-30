# How to verify a recorded action

The last remaining line of a shortened log has no way to tell you what used to follow it. A receipt can. For Atlas #42 the reviewer expects three records, so even two perfectly linked records fail verification.

## Record a tool result

Run this example in the checkout or after installing the package. The application supplies the labels after observing a tool result. Use opaque identifiers and keep prompts, credentials, personal data and raw tool outputs out of the labels.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_audit import Action, AuditLog

with TemporaryDirectory() as work:
    root = Path(work)
    trusted = root / "protected"
    trusted.mkdir(mode=0o700)
    log = AuditLog(root / "events.jsonl", trusted / "latest.receipt")
    log.initialize()
    end = log.append(
        Action(
            agent="support",
            run="shift-7",
            call="call-3",
            tool="close",
            target="atlas/42",
            outcome="ok",
        )
    )
    assert log.verify() == end
    print(end.count, end.head)
```

Call `initialize()` once for a new pair. Both parent directories must already exist and must be different. To reopen, construct `AuditLog` with the same paths and call `verify()` or `append()` directly. Reinitialization refuses existing evidence. The log and receipt must each be regular files with a single link. Final path components cannot be symlinks.

`append()` records one observation per call. The call ID is a correlation label. Reusing it records another observation. A missing response does not imply failure. Check the latest receipt and reconcile with the host's call history before retrying.

## Who controls the evidence?

| Participant | Responsibility |
| --- | --- |
| Host | Authenticate the agent, observe the tool, choose safe labels and own the writer. Keep configuration, parent directories and paths stable. |
| Log editor in this experiment | Can read or replace the log between operations and recalculate every public link. Cannot control the host, change the verifier or write to the receipt directory. |
| Receipt custodian | Protect the latest receipt and its association with the intended stream. Give the reviewer a current copy through a trusted channel independent of the log. |
| Reviewer | Use a stable snapshot and the receipt for the same point in time. Treat any nonzero exit as a failed verification. |

For a local deployment the writer can run as a separate OS account that owns a private receipt directory. Give log readers access only to exported copies. A sibling directory under the same account provides no isolation against that account. The demo uses one account to make the experiment easy to repeat.

The receipt is unsigned. No secret is needed to recompute the chain. An editor with access to both files can change both. A signature could authenticate a receipt in transit, but an older signed receipt would still need a freshness check. The design relies on the host's protected current state. It offers no public proof of origin, cross-reviewer agreement, trusted clock or confidentiality.

This distinction follows [OWASP's guidance on protection of stored logs](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html#protection). For a different use case involving inclusion proofs, compare [RFC 9162 section 2](https://www.rfc-editor.org/rfc/rfc9162.html#section-2). This project verifies a full linear history.

## Version 1 bytes

[The codec](agent_audit/_format.py) writes a compact ASCII JSON object with keys sorted in ascending order, no spaces and one final LF byte. One object per line. The size limit is 1,024 bytes per record or receipt. The verifier reconstructs the exact allowed bytes, which rejects alternate spellings, unknown or duplicate keys, CRLF and missing final newlines.

| Field | Rule |
| --- | --- |
| `v`, `log` | Integer 1 and a per-log ID of 32 lowercase hexadecimal characters from 16 random bytes. Both files include these. |
| `seq` | One-based position in append order. |
| `prev` | 64 zero characters on the first line. Thereafter the lowercase hex SHA-256 digest of the entire preceding line including LF. |
| `time_ns` | Host wall clock in nanoseconds since the Unix epoch. Sequence controls order even if the clock goes backward. |
| `agent`, `run`, `call`, `tool`, `target` | Each must fully match `[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}`. |
| `outcome` | Exactly `ok`, `denied` or `error`. |

The receipt contains exactly `count`, `head`, `log` and `v`. Its head is the SHA-256 digest of the last complete line in lowercase hex. For an empty log the count is zero and the head is 64 zeros. The empty file contains no ID until its first record. Sequence, count and time are integers from 0 through 2⁶³ − 1, with sequence starting at 1.

A verifier starts from the receipt's log ID and an empty history. It checks every sequence number and link, requires exactly the stated count, compares the final digest, and rejects trailing bytes. A broken link at position 3 can mean the bytes at position 2 changed. The error identifies where consistency failed. It cannot identify the editor or their intent.

[The fixed vector](tests/test_format.py) pins one complete line and digest. [The independent calculation](tests/test_evidence.py) builds bytes from literal templates, uses an external checksum program and supplies a decreasing clock to the writer.

## What a writer can promise

[Storage](agent_audit/store.py) uses a dedicated local receipt directory as a stable lock target. Cooperating readers take a shared `flock`. Writers hold the exclusive lock through verification and publication. A lock on the old receipt inode would stop protecting the current receipt after replacement.

1. Stream the full log and compare it to the current receipt. Stop on any mismatch.
2. Append the new line with `O_APPEND`, check the byte count and sync the log.
3. Write and sync a temporary receipt in the protected directory.
4. Atomically replace the current receipt, sync its directory and return the new receipt.

Atomic [file replacement](https://docs.python.org/3.12/library/os.html#os.replace) only covers step 4. A log append and a receipt change can be observed separately after a crash. Each append costs O(n) time for n existing records and bounded working memory. Building n records this way costs O(n²) total time. The lock serializes streams sharing a receipt directory.

This assumes a local filesystem with working advisory directory locks, file and directory sync and atomic same-directory rename. A noncooperating process can ignore the lock. Prevent concurrent hostile changes and use a stable snapshot for review. Network filesystems, Windows, hardware power loss and malicious filesystem implementations are outside the tested boundary.

### When a check fails

| Observation | Response |
| --- | --- |
| Input rejected with `ValueError` | Correct the label, outcome or path configuration before writing. |
| `IntegrityError` or CLI status 1 | Preserve both files, stop appending and investigate. A mismatch can indicate tampering, an interrupted write, or the wrong snapshot. |
| `OSError` or CLI status 2 | Check file availability, permissions, storage and invocation. A write error after replacement can leave a new receipt visible. |
| CLI status 0 | This copy matches the supplied receipt. Determine the receipt's freshness separately. |

After an interruption, a complete but unacknowledged extra line is still a mismatch. Preserve any temporary receipt too. Never regenerate a trusted receipt from suspect bytes. Restore an independently retained backup to a new path and check it against the current receipt. If no matching backup exists, the receipt alone cannot reconstruct missing entries.

Writing a ticket and appending an observation are separate operations. If the host crashes between them, the ticket may change without a recorded action. An integration requiring completeness needs its own execution and recovery protocol.

## Check the evidence

First run `python3 -m agent_audit.demo --save evidence` in a clean checkout. If you already ran the [README example](README.md#inspect-the-files), use its files. The following commands use the optional SQLite CLI and `shasum`. Linux users can substitute `sha256sum` for `shasum -a 256`.

```sh
sqlite3 -readonly evidence/tickets.sqlite 'SELECT project,id,state FROM tickets ORDER BY project'
wc -l evidence/events.jsonl evidence/drop-last.jsonl
tail -n 1 evidence/events.jsonl | shasum -a 256
cat evidence/protected/latest.receipt
python3 -m agent_audit evidence/restored.jsonl --receipt evidence/protected/latest.receipt
```

Expect `atlas|42|closed` and `orion|42|open`. The files have three and two lines. Compare the digest printed by the checksum tool with `head`. This checks the last line only. The verifier checks the preceding links as well. IDs and timestamps vary by run, so compare files from the same experiment.

To run the checks from source, use `python3 -m unittest discover` and `python3 -m tests.mutations`. The latter runs each selected test once unchanged, then again with one deliberate mistake in a temporary copy. It requires the targeted assertion to fail. [See the measured results](IMPLEMENTATION.md).

### Build the distributions

Run from the root of a fresh checkout. Building may download packaging tools. The resulting wheel has no third-party runtime dependencies. The source archive includes the tests and guides.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install build
.venv/bin/python -m build
.venv/bin/python -m pip install --no-deps dist/*.whl
.venv/bin/python -I -m agent_audit.demo
```

`-I` keeps the checkout off the import path for the last command, so the demo exercises the installed package.
