"""Compare a TracePress snapshot with the rows saved by the phone."""

import json
import sys

import tracepress as tp

run_id, state = sys.argv[1:]
saved = json.load(sys.stdin)
src = tp.read.hexagon(run_id)
header, = src.table("runs").collect()
assert header.values["state"] == state
assert header.values["n_steps"] == len(saved)
steps = src.table("steps").collect()
assert all(row.key[0][1] == run_id for row in steps)
assert [
    {"id": str(row.key[1][1]), "type": row.values["kind"]} for row in steps
] == saved
assert not any("private fixture" in repr(row.values) for row in steps)
print(f"TracePress: {state}, {len(saved)} matching IDs and event types", flush=True)
