"""Check a log without the writer, model or tool runtime."""

import argparse
import json
import sys
from dataclasses import asdict

from . import AuditLog, IntegrityError, ModelError, summarize


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify a log and optionally summarize verified outcomes.",
        allow_abbrev=False,
    )
    parser.add_argument("--summarize", action="store_true", help="explain verified counts")
    parser.add_argument("--allow-hosted", action="store_true", help="send only outcome counts")
    parser.add_argument("log", help="JSON Lines file to verify")
    parser.add_argument("--receipt", required=True, help="trusted latest receipt")
    args = parser.parse_args()
    try:
        log = AuditLog(args.log, args.receipt)
        if args.summarize:
            summary = summarize(log, allow_hosted=args.allow_hosted)
            print(json.dumps(asdict(summary)))
            return 0
        end = log.verify()
    except ModelError as error:
        parser.exit(2, f"{error}\n")
    except IntegrityError as exc:
        print(f"MISMATCH | {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        message = exc.strerror if isinstance(exc, OSError) else str(exc)
        print(f"UNVERIFIED | {message or 'I/O error'}", file=sys.stderr)
        return 2
    print(f"VERIFIED | log={end.log} records={end.count} sha256={end.head}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
