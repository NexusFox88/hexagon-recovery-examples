"""Project a finished parcel fixture into a local run, outside the graph process."""

import argparse
import json
import subprocess
from pathlib import Path
from uuid import uuid4

EXECUTOR = "parcel-observer"
KINDS = ("tool.result", "constraint.violated")


def inspect_receipt(summary):
    data = json.loads(summary.read_text())
    log = summary.with_name(summary.name.removesuffix(".summary.json") + ".jsonl")
    if data["agent_name"] != "parcel-example" or log.stem != data["session_id"]:
        raise ValueError("expected the parcel session")
    result = subprocess.run(
        ["aura", "verify", "chain", str(log)], capture_output=True, text=True, check=True
    )
    if json.loads(result.stdout)["hash_chain_valid"] is not True:
        raise ValueError("invalid session export")
    rows = [json.loads(line) for line in log.read_text().splitlines()]
    if len(rows) != data["event_count"] or any(r["session_id"] != log.stem for r in rows):
        raise ValueError("session mismatch")
    labels = [r["kind"] for r in rows if r["kind"] in KINDS]
    report = data["audit_report"]
    tools = report["scorecard"]["tools"]
    if labels != list(KINDS) or (tools["calls"], tools["denied"], report["verdict"]) != (1, 1, "fail"):
        raise ValueError("expected one lookup and one blocked redirect")
    return labels, report["verdict"]


def record(summary):
    from hexagon import Hexagon

    labels, verdict = inspect_receipt(summary)
    job = Hexagon.local().track(EXECUTOR, str(uuid4()))
    job.claim()
    for index, kind in enumerate(labels):
        job.emit(f"step/{index}", "aura." + kind)
    job.finish("completed", {"audit": verdict})
    print(job.id)


def read(run_id):
    from hexagon import Hexagon

    client = Hexagon.local()
    run = client.external_run(run_id)
    if run["executor"] != EXECUTOR or run["state"] != "completed":
        raise ValueError("expected a completed observation")
    events = client.external_events(run_id)["events"]
    labels = [e["type"] for e in events if e["type"].startswith("aura.")]
    if labels != ["aura." + k for k in KINDS] or events[-1]["type"] != "run.completed":
        raise ValueError("incomplete history")
    print(*labels, "audit=" + events[-1]["data"]["audit"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--summary", type=Path)
    mode.add_argument("--read", metavar="RUN_ID")
    args = parser.parse_args()
    if args.summary:
        record(args.summary)
    else:
        read(args.read)
