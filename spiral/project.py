"""Publish only lifecycle metadata from an explicitly selected Spiral run."""

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

from hexagon import Hexagon


def snapshot(binary, home, item, run):
    data = subprocess.check_output(
        [binary, "read", str(home), item, str(run)], timeout=15
    )
    source = json.loads(data)
    rows = source["rows"]
    if len({r["id"] for r in rows}) != len(rows):
        raise RuntimeError("Duplicate span IDs")
    if sum(r["kind"] == "run_started" for r in rows) != 1:
        raise RuntimeError("Expected one start")
    # Same-second timestamps may sort by ID. Keep lifecycle boundaries explicit.
    rows.sort(
        key=lambda row: {"run_started": -1, "run_finished": 1}.get(row["kind"], 0)
    )
    return source


def project(client, key, source):
    job = client.track("spiral-read", key)
    known = {}
    cursor = "0"
    while True:
        batch = client.external_events(job.id, after=cursor)["events"]
        if not batch:
            break
        for row in batch:
            if int(row["id"]) != int(cursor) + 1:
                raise RuntimeError("Incomplete history")
            cursor = row["id"]
            known[row["source_id"]] = row
    state = source["state"]
    terminal = {
        "success": "completed",
        "failed": "failed",
        "interrupted": "failed",
    }.get(state)
    finished = sum(row["kind"] == "run_finished" for row in source["rows"])
    if finished != int(terminal is not None) or (not terminal and state != "in_flight"):
        raise RuntimeError("Unsupported or ambiguous run outcome")
    wanted = {}
    for row in source["rows"]:
        digest = hashlib.sha256((key + "/" + row["id"]).encode()).hexdigest()
        wanted["span/" + digest] = {"kind": row["kind"]}
    if any(k and k.startswith("span/") and k not in wanted for k in known):
        raise RuntimeError("The source lost a previously published span")
    for k, data in wanted.items():
        if k in known and (
            known[k]["type"] != "spiral.span" or known[k]["data"] != data
        ):
            raise RuntimeError("The stored receipt differs from the source")
    receipt = known.get("agent/finish")
    if receipt:
        if (
            not terminal
            or receipt["type"] != "run." + terminal
            or receipt["data"] != {"outcome": state}
            or not wanted.keys() <= known.keys()
        ):
            raise RuntimeError("History changed after settlement")
        return job
    for k, data in wanted.items():
        if k not in known:
            job.emit(k, "spiral.span", data)
    if terminal:
        job.finish(terminal, {"outcome": state})
    return job


def exercise(binary, case):
    with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as cache:
        client = Hexagon.local()
        key = uuid4().hex
        with subprocess.Popen(
            [binary, "demo", home, case],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as proc:
            if proc.stdout.readline().strip() != "checking":
                raise RuntimeError("Spiral never entered the worker")
            start = snapshot(binary, home, "example/changes#1", 7)
            assert start["state"] == "in_flight"
            job = project(client, key, start)
            reader = job.watch(Path(cache) / "reader.sqlite")
            assert next(reader)["type"] == "run.started"
            assert next(reader)["data"]["kind"] == "run_started"
            reader.close()
            proc.communicate("go\n", timeout=45)
            assert proc.returncode == 0
        end = snapshot(binary, home, "example/changes#1", 7)
        assert end["state"] == {"pass": "success", "fail": "failed"}[case]
        for _ in range(2):
            assert project(Hexagon.local(), key, end).id == job.id
        rows = list(job.watch(Path(cache) / "reader.sqlite"))
        assert len(rows) == len(end["rows"]) + 2
        assert rows == list(job.watch(Path(cache) / "new.sqlite"))
        assert rows[-2]["data"]["kind"] == "run_finished"
        assert rows[-1]["type"] == ("run.completed" if case == "pass" else "run.failed")
        print(
            f"Spiral {case}: {len(end['rows'])} runner spans. Both readers reached {rows[-1]['type']}. Re-import added zero rows."
        )


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("binary")
    args.add_argument("--source", nargs=3, metavar=("HOME", "ITEM", "RUN"))
    args.add_argument("--import-local", action="store_true")
    a = args.parse_args()
    if a.source:
        home, item, run = a.source
        selected = snapshot(a.binary, home, item, int(run))
        print("Selected", len(selected["rows"]), "spans.", selected["state"])
        if a.import_local:
            scope = [str(Path(home).resolve()), item, int(run)]
            key = hashlib.sha256(json.dumps(scope).encode()).hexdigest()
            project(Hexagon.local(), key, selected)
            print("Local projection verified.")
    elif a.import_local:
        args.error("Choose a source first.")
    else:
        for case in ("pass", "fail"):
            exercise(a.binary, case)
