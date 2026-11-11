"""Open the last complete report without making a service request."""

import argparse
import hashlib
import json
import re
import sys
import webbrowser
from pathlib import Path


def report_path(output):
    pointer = json.loads((output / "latest.json").read_text(encoding="utf-8"))
    run_id = pointer["run_id"]
    if not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ValueError("Invalid run id")
    run_dir = output / "runs" / run_id
    snapshot = (run_dir / "snapshot.json").read_bytes()
    if hashlib.sha256(snapshot).hexdigest() != pointer["snapshot_sha256"]:
        raise ValueError("Snapshot integrity check failed")
    path = run_dir / "report.html"
    if not path.is_file():
        raise ValueError("Report is missing")
    return path.resolve()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("output"))
    parser.add_argument("--no-open", action="store_true", help="Print the report path without opening a browser")
    args = parser.parse_args()
    try:
        path = report_path(args.output)
    except (OSError, ValueError, KeyError, TypeError):
        print("No valid complete report found. Run price_monitor.py successfully first.", file=sys.stderr)
        return 1
    print("Last complete report (this command does not collect new prices):")
    print(path)
    if not args.no_open and not webbrowser.open(path.as_uri()):
        print("Automatic opening was unavailable. Open the printed report path in your browser.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
