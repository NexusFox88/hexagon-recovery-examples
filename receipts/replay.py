"""Record the three synthetic shop outcomes, or read a recording in another process."""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from hexagon import Hexagon

CASES = ("normal", "over_limit", "late")
FIELDS = {"case", "decision", "reply", "committed"}


def validate(rows):
    if not isinstance(rows, list) or len(rows) != len(CASES):
        raise ValueError("Expected three receipts")
    for case, row in zip(CASES, rows):
        if not isinstance(row, dict) or set(row) != FIELDS or row["case"] != case:
            raise ValueError("Unexpected case or receipt fields")
        if (
            row["decision"] not in ("defer", "deny")
            or row["reply"] not in ("success", "error")
            or type(row["committed"]) is not bool
        ):
            raise ValueError("Unexpected outcome")
    return rows


def record(client, rows):
    validate(rows)
    job = client.track("refund-demo", uuid4().hex)
    job.claim()
    for row in rows:
        job.emit(row["case"], "refund.outcome", row)
    job.finish()
    return job.id


def read(client, run_id):
    run = client.external_run(run_id)
    if run["executor"] != "refund-demo" or run["state"] != "completed":
        raise ValueError("Expected a completed refund demo")
    events = client.external_events(run_id)["events"]
    return validate([e["data"] for e in events if e["type"] == "refund.outcome"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--record", type=Path, metavar="RECUSAL_CHECKOUT")
    mode.add_argument("--read", metavar="RUN_ID")
    args = parser.parse_args()
    client = Hexagon.local()
    if args.read is not None:
        print(json.dumps(read(client, args.read)))
        return
    script = args.record.resolve() / "examples" / "langgraph_receipts.py"
    out = subprocess.check_output([sys.executable, str(script)], text=True, timeout=60)
    print(record(client, json.loads(out)))


if __name__ == "__main__":
    main()
