"""Project a synthetic Spiral trace into one Hexagon run with two independent views."""

import json
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from hexagon import Hexagon


def read_fixture(binary, outcome):
    raw = subprocess.check_output([binary, outcome], text=True, timeout=30)
    spans = [json.loads(line) for line in raw.splitlines()]
    if [s["state"] for s in spans] != ["in_flight", "in_flight", outcome]:
        raise RuntimeError("Unexpected result from Spiral's run status fold")
    if len({s["id"] for s in spans}) != len(spans):
        raise RuntimeError("The same span passed the store twice")
    return spans


def check(binary, directory, outcome):
    spans = read_fixture(binary, outcome)
    key = uuid4().hex
    job = Hexagon.local().track("spiral-fixture", key)
    job.claim()
    left, right = directory / "left.sqlite", directory / "right.sqlite"

    with closing(job.watch(left)) as a, closing(job.watch(right)) as b:
        prefix = [next(a), next(a)]
        if prefix != [next(b), next(b)]:
            raise RuntimeError("Readers opened different runs")
        for index, span in enumerate(spans):
            # Use the source ID for deduplication. Hexagon assigns its own replay sequence.
            job.emit("span/" + span["id"], "spiral.status", {"state": span["state"]})
            current = next(b)
            if index == 0:
                if current != next(a):
                    raise RuntimeError("Readers disagreed before the disconnect")
                a.close()
            if current["data"]["state"] != span["state"]:
                raise RuntimeError("Live reader lost a transition")
        terminal = {"success": "completed", "interrupted": "failed"}[spans[-1]["state"]]
        job.finish(terminal)
        live_tail = list(b)
        if [r["type"] for r in live_tail] != ["run." + terminal]:
            raise RuntimeError("Missing or duplicate terminal event")

    reopened = Hexagon.local().track("spiral-fixture", key)
    if reopened.id != job.id:
        raise RuntimeError("Opening a reader started a new run")
    rows = list(reopened.watch(left))
    if rows != list(reopened.watch(right)):
        raise RuntimeError("Recovered history differs from the live view")
    if [row["id"] for row in rows] != ["1", "2", "3", "4", "5", "6"]:
        raise RuntimeError("Gap or duplicate in the recovered sequence")
    if [r["type"] for r in rows].count("agent.claimed") != 1:
        raise RuntimeError("Unexpected claim count")
    states = [r["data"]["state"] for r in rows if r["type"] == "spiral.status"]
    if states != [s["state"] for s in spans] or rows[-1]["type"] != "run." + terminal:
        raise RuntimeError("Recovered view lost a transition")
    print(f"Spiral {outcome}: one live reader, one resumed at 3. Both reached 6 ({terminal}).")


if __name__ == "__main__":
    for result in ("success", "interrupted"):
        with TemporaryDirectory() as temp:
            check(Path(sys.argv[1]).resolve(), Path(temp), result)
