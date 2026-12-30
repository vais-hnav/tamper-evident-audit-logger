# Can a closed ticket disappear from the audit trail?

A support agent closes ticket 42. A reviewer gets a shorter copy of the log ending just before that call. Every remaining entry looks genuine. Can the reviewer tell that the last record disappeared?

## What the reviewer needs

Give the host a Python library for recording tool outcomes and the reviewer a command that runs offline. Keep the latest receipt outside the log editor's control. It identifies the log and commits to a record count and the last digest. A copy of both files from yesterday can still agree. The reviewer must get today's receipt from an independent, trusted source.

The host supplies identifiers and outcomes. Leave prompts, raw arguments and tool replies out of the format. Protect the host, paths, and receipt directory separately. Use local files on macOS or Linux, Python 3.12 or newer and the standard library. The experiment uses fictional tickets. It needs no model, credentials or hosted service.

## Build and check

1. **Define the bytes.** Give each action a sequence number and a link to the previous record. Pin the versioned JSON Lines format with a fixed vector. Reject ambiguous encodings and invalid fields.
2. **Protect the last record.** Check the whole file under a lock before appending. Sync the record, then publish the new receipt by atomic replacement. Exercise the library and command against edits, omissions, reordering, extra bytes, stale backups and missing files. Preserve mismatched files for inspection.
3. **Run the same calls three ways.** Observe a real local ticket store. Compare what an ordinary log, internal links alone and the current receipt reveal about the same edits. Restore an intact copy and verify again.
4. **Try to falsify the result.** Recalculate from raw bytes outside the library. Interrupt real worker processes around the commit boundary, race writers and test whether deliberately broken versions pass the checks.
5. **Reproduce it elsewhere.** Document the trust boundary and file format. Run the tests and experiment from a clean clone and check both source and wheel installations.

## What counts as a pass

The exact acknowledged history passes. Any tested alteration, including a complete rollback to a valid earlier prefix, fails against the latest receipt. A failed check cannot silently advance the receipt. An interrupted write may leave extra bytes, which must stay visible. A receipt published just before a worker exits can outlive the response to its caller.

The experiment cannot establish whether a compromised host omitted a call or lied about its outcome. Recording an observation and making a change in another system are separate operations.
