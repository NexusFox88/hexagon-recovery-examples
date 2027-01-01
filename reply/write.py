"""Create one synthetic booking, then exit before returning the tool reply."""

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from hexagon import Hexagon


def book(file, grant):
    receipt = dict(
        run_id=grant["run_id"],
        operation_id=grant["operation_id"],
        intent_ref=grant["intent_ref"],
        generation=grant["generation"],
        receipt_id=str(uuid4()),
        outcome="applied",
        reply={"status": "booked", "seat": "12B", "reference": str(uuid4())},
    )
    with sqlite3.connect(file) as db:
        db.execute("INSERT INTO bookings VALUES (?)", (json.dumps(receipt),))
    os._exit(71)


def demo(folder):
    file = folder / "desk.sqlite"
    with sqlite3.connect(file) as db:
        db.execute("CREATE TABLE bookings(receipt TEXT NOT NULL)")
        db.execute("CREATE TABLE stopped(generation TEXT PRIMARY KEY, stop_id TEXT NOT NULL)")

    job = Hexagon.local().track("booking", str(uuid4()))
    grant = job.operation("reserve").claim("seat12B_v1")
    child = subprocess.run(
        [sys.executable, __file__, str(file)],
        input=json.dumps(grant), text=True, timeout=20, check=False,
    )
    if child.returncode != 71:
        raise RuntimeError("Expected the worker to exit after commit")

    # Only this process could write this single-tenant, local booking.
    # Do not use worker exit as proof that a remote service stopped.
    with sqlite3.connect(file) as db:
        db.execute("INSERT INTO stopped VALUES (?, ?)", (grant["generation"], str(uuid4())))

    replies = []
    for _ in range(2):
        raw = subprocess.check_output(
            ["node", Path(__file__).with_name("resume.mjs"), job.id, str(file)],
            text=True, timeout=30,
        )
        replies.append(json.loads(raw))
    with sqlite3.connect(file) as db:
        rows = db.execute("SELECT receipt FROM bookings").fetchall()
    assert len(rows) == 1 and replies == [json.loads(rows[0][0])["reply"]] * 2
    history = list(job.replay())
    assert sum(e["type"] == "operation.applied" for e in history) == 1
    assert replies[0]["reference"] not in json.dumps(history)
    print("One booking. Both fresh readers returned the original reply.")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    if len(sys.argv) == 2:
        book(Path(sys.argv[1]), json.load(sys.stdin))
    else:
        with TemporaryDirectory() as folder:
            demo(Path(folder))
