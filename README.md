# Tamper-Evident Audit Logger

## Summarize a real audit log

Copy [`.env.example`](.env.example) to `.env` if you don't have one yet. Set `GEMINI_API_KEY` for `AI_MODEL=gemini/gemini-3.5-flash-lite`. To test the connection with fictional data, run `python3 -m agent_audit.demo --live` in this checkout.

Use Python 3.12+ on a local POSIX filesystem. Point the command at your [existing log and trusted current receipt](HOW_IT_WORKS.md#record-a-tool-result).

```sh
python3 -m agent_audit events.jsonl --receipt protected/latest.receipt --summarize --allow-hosted
```

Verification and counting use the same locked snapshot. Only totals for `ok`, `denied` and `error` go to the model after the lock is released. The JSON result includes the local receipt, authoritative counts and an advisory explanation. A mismatch stops the request before any model call. Omit both model flags to verify entirely offline.

Python hosts can call `agent_audit.summarize(log, allow_hosted=True)`. Protect the receipt separately. Verification cannot detect a rollback of both the log and the receipt.

**Model settings.** Keep the key in the ignored `.env` or the shell. Installed packages use the shell. Use `ollama/MODEL_TAG`, `openai/MODEL_ID` or `custom/MODEL_ID` with the matching settings for other providers. Legacy `DEMO_MODEL` settings still work. Omit `--allow-hosted` for a trusted loopback server. Use only a local server that does not forward data. Hosted requests may incur charges.

## Try the fictional example

**Atlas ticket 42 is closed. The audit log ends before anyone closed it.** Every remaining record is genuine, and every link still checks out.

This Python library gives a reviewer one more piece of evidence. After each recorded agent action, it updates a separate receipt with the log ID, record count and final SHA-256 digest. The reviewer can check a copy of the log offline against the latest receipt.

[Run the experiment](#run-the-experiment) · [Inspect the files](#inspect-the-files) · [Use the library](HOW_IT_WORKS.md#record-a-tool-result) · [Check the evidence](HOW_IT_WORKS.md#check-the-evidence)

## Run the experiment

Use Python 3.12 or newer on a local macOS or Linux filesystem. The demo uses the standard library. No model, network connection or API key is needed after cloning.

```sh
git clone https://github.com/vais-hnav/tamper-evident-audit-logger.git
cd tamper-evident-audit-logger
python3 -m agent_audit.demo
```

A scripted support agent reads Atlas #42, gets denied when it tries to close Orion #42, then closes Atlas #42. Both tickets are fictional. A second connection reads the SQLite database and finds Atlas closed and Orion open.

The [experiment](agent_audit/demo.py) changes copies of that same history.

| Copy | Ordinary JSON | Links alone | Latest receipt |
| --- | --- | --- | --- |
| Original three calls | Parses | Pass | Pass |
| Change the Orion denial to success | Parses | Fail | Fail at the next link |
| Make the same edit and rebuild the link | Parses | Pass | Fail on the final digest |
| Remove the final Atlas call | Parses | Pass | Fail with 2 of 3 records |

**Try the last row with the old receipt.** It passes. The reviewer needs a current receipt from a source the log editor cannot roll back. The two directories in the demo illustrate that separation. Anyone who controls both can restore a matching older pair.

## Record a model choice

```sh
python3 -m agent_audit.demo --live
```

One request asks the model to select a tool and project for a fictional Orion ticket. The host checks the choice, runs the local tool, records its actual outcome and verifies the one-record receipt. An Orion close should be denied. Add `--save model-evidence` to keep this log and receipt in a new directory. Use the offline run below for the three-record tampering experiment.

## Inspect the files

Use a new directory. The first verification below succeeds. The second exits with status 1.

```sh
python3 -m agent_audit.demo --save evidence
python3 -m agent_audit evidence/events.jsonl --receipt evidence/protected/latest.receipt
python3 -m agent_audit evidence/drop-last.jsonl --receipt evidence/protected/latest.receipt
```

```text
MISMATCH | log ends after 2 of 3 records
```

Change only the receipt and repeat the check.

```sh
python3 -m agent_audit evidence/drop-last.jsonl --receipt evidence/historical/earlier.receipt
```

Look for `records=2`. [Inspect ticket state, recalculate the digest and check the restored copy](HOW_IT_WORKS.md#check-the-evidence).

## Verify the implementation

Run from the repository root with `shasum` or `sha256sum` available.

```sh
python3 -m unittest discover
python3 -m tests.mutations
```

The tests compare 341 histories with five receipts, interrupt a writer at six points, and match the results of eight concurrent writers to the stored bytes. The second command checks nine deliberately broken copies in temporary directories.

## Where the guarantee ends

The host reports actions and protects the receipt. A matching log cannot establish whether the host omitted a call, supplied a false outcome or kept the latest receipt. The writer rereads the full log on each append. This design fits small local runs. [Read the storage and failure rules](HOW_IT_WORKS.md#what-a-writer-can-promise) before integrating it.

[Original plan](PLAN.md) · [Implementation log](IMPLEMENTATION.md) · [Record format](HOW_IT_WORKS.md#version-1-bytes)
