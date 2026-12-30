# What the checks established

[Build plan](PLAN.md) · [Plan commit](https://github.com/vais-hnav/tamper-evident-audit-logger/commit/b666c76)

Runs used CPython 3.12.16 and 3.13.17 on Apple Silicon macOS. Test counts below refer to the suite at each commit, separately on each interpreter.

## 1. Agree on the exact bytes

[4 tests](https://github.com/vais-hnav/tamper-evident-audit-logger/commit/ed6b459) pinned a record including the final LF against an external `shasum -a 256` calculation. Changing a number to a boolean, inserting a duplicate key or removing that last byte failed validation.

## 2. Protect the end of the log

[12 tests](https://github.com/vais-hnav/tamper-evident-audit-logger/commit/75f24c3) exercised the writer and command. A forced receipt replacement error left two complete lines and a receipt for one. Both verification and the next append refused the mismatch. The test read both files again to confirm that the attempted append left them unchanged.

## 3. Ask the ticket store

[14 tests](https://github.com/vais-hnav/tamper-evident-audit-logger/commit/644c03a) included a saved and a temporary demo. A separate SQLite query found Atlas closed and Orion open. Removing the last line hid the Atlas closure. Both the unanchored links and an earlier receipt accepted the short copy. The latest receipt reported two of three records. Changing the Orion denial and recalculating the following link kept the count at three but changed the final digest.

## 4. Investigate the failure paths

**A receipt could be overwritten during initialization.** With a one-record log already present, a second initialization used a fresh log path and the same receipt. An injected I/O error during `lstat` made `lexists` report false. The second initialization wrote an empty receipt over the existing one. The regression test failed on both runtimes before [the fix](https://github.com/vais-hnav/tamper-evident-audit-logger/commit/6a7d3c5). Now only `FileNotFoundError` permits creation. All 15 tests passed with the previous receipt intact.

[23 tests and nine deliberate mistakes](https://github.com/vais-hnav/tamper-evident-audit-logger/commit/c6fb336) covered the following checks.

| Independent observation | Result |
| --- | --- |
| [Literal record bytes and external SHA-256](tests/test_evidence.py) | All four lines and five receipts agreed, even while the clock moved backward. |
| All ordered selections of zero through four records, allowing repeats | 341 histories × 5 receipts. Only the 5 exact matches passed out of 1,705 comparisons. |
| Change each byte position of a 961-byte stream | All 961 strict prefixes and all 961 single low-bit flips failed against the four-record receipt. |
| [Eight processes racing to append](tests/test_workers.py) | Eight distinct workers returned positions 1 through 8. Each call ID and returned digest matched the line at its position. |
| Shared lock probe from another process | Blocked immediately before and after receipt replacement. Acquired after append returned. |
| [Mutation checks](tests/mutations.py) | Nine unchanged controls passed. Nine altered copies failed the intended assertions. |

### Exit a writer with one existing record

The child calls `os._exit` at a selected boundary. The parent reopens the files and checks the actual bytes and the latest receipt.

| Child exits | Parent observes |
| --- | --- |
| Before the first write | One record verifies. |
| After writing 12 bytes | Extra bytes. Verification and append stop. |
| After syncing the log | Two complete records but a receipt for one. Both operations stop. |
| Before replacing the receipt | Same mismatch even with a complete temporary receipt. |
| After replacement, before syncing the directory | Two records verify even though the caller received no answer. |
| After append returns | Two records verify. |

These exits test process interruption on a running operating system. They do not simulate loss of power. The [recovery notes](HOW_IT_WORKS.md#when-a-check-fails) explain why a verifier must never silently adopt an extra line.

## 5. Reproduce the checks

Use the [build commands](HOW_IT_WORKS.md#build-the-distributions) to produce a source archive with the tests and a wheel containing the runtime package. The demo and CLI can run from an installation outside the checkout. The mutation checks require the source tree.

The package check used build 1.6.1 and setuptools 84.2.1 to build the wheel from the source distribution. Four fresh environments covered the two interpreters and both archives. In each, the library loaded from the installed package outside the checkout. All 23 tests passed, the library example ran, and the CLI rejected the shortened log only when given the current receipt. The unpacked source distribution also reproduced all nine mutation failures. Linux was not exercised in these runs.
