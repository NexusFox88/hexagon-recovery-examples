"""Lose the projection worker on either side of a committed status write."""

import json
import os
import subprocess
import sys
from multiprocessing import get_context
from uuid import uuid4

from hexagon import Hexagon


def publish(job, span):
    job.emit("span/" + span["id"], "spiral.status", {"state": span["state"]})


def writer(key, first, second, when):
    job = Hexagon.local().track("spiral-writer", key)
    job.claim()
    publish(job, first)
    if when == "after":
        publish(job, second)
    # No parent acknowledgement, cleanup handler or terminal receipt.
    os._exit(23)


def reconcile(job, span, events):
    source = "span/" + span["id"]
    matches = [e for e in events if e["source_id"] == source]
    if not matches:
        # Only project an immutable status. Never launch the agent again.
        publish(job, span)
        return "absent"
    if (
        len(matches) != 1
        or matches[0]["type"] != "spiral.status"
        or matches[0]["data"] != {"state": span["state"]}
    ):
        raise RuntimeError("Conflicting receipt")
    return "present"


def check(binary, when):
    key = uuid4().hex
    with subprocess.Popen(
        [binary, "interrupted", "--pause"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as fold:
        first, second = [json.loads(fold.stdout.readline()) for _ in range(2)]
        child = get_context("spawn").Process(
            target=writer, args=(key, first, second, when)
        )
        child.start()
        child.join(20)
        if child.is_alive():
            child.kill()
            child.join()
        if child.exitcode != 23:
            raise RuntimeError("Writer did not reach the selected exit point")

        fold.stdin.write("inspect\n")
        fold.stdin.flush()
        if json.loads(fold.stdout.readline()) != {"state": "in_flight"}:
            raise RuntimeError("The other run's finish changed this run")
        client = Hexagon.local()
        job = client.track("spiral-writer", key)
        run = client.external_run(job.id)
        if run["state"] != "running":
            raise RuntimeError("A writer exit settled the job")

        # Both trials fit on a single page. Verify that the receipt is complete.
        events = client.external_events(job.id)["events"]
        end_id = int(run["last_id"])
        if end_id not in (3, 4) or [r["id"] for r in events] != [
            str(i) for i in range(1, end_id + 1)
        ]:
            raise RuntimeError("Unexpected pre-recovery history")
        receipt = reconcile(job, second, events)
        if receipt != {"before": "absent", "after": "present"}[when]:
            raise RuntimeError("Receipt did not match the writer's exit point")

        # Only this separate, explicit source decision can settle the run.
        end, _ = fold.communicate("finish\n", timeout=10)
        finish = json.loads(end)
        if fold.returncode or finish["state"] != "interrupted":
            raise RuntimeError("Missing interruption decision")
        publish(job, finish)
        job.finish("failed")

    rows = client.external_events(job.id)["events"]
    if [r["type"] for r in rows] != [
        "run.started",
        "agent.claimed",
        "spiral.status",
        "spiral.status",
        "spiral.status",
        "run.failed",
    ]:
        raise RuntimeError("Missing or duplicate receipt")
    if [r["source_id"] for r in rows[2:5]] != [
        "span/" + s["id"] for s in (first, second, finish)
    ]:
        raise RuntimeError("Wrong span order")
    print(
        f"Writer exited {when} write. Receipt {receipt}. One claim, three spans, one finish."
    )


if __name__ == "__main__":
    for boundary in ("before", "after"):
        check(sys.argv[1], boundary)
