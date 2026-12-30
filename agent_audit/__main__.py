"""Check a log without the writer, model or tool runtime."""

import argparse
import sys

from . import AuditLog, IntegrityError


def main() -> int:
    parser = argparse.ArgumentParser(description="Check a log against a trusted receipt.")
    parser.add_argument("log", help="JSON Lines file to verify")
    parser.add_argument("--receipt", required=True, help="trusted latest receipt")
    args = parser.parse_args()
    try:
        end = AuditLog(args.log, args.receipt).verify()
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
