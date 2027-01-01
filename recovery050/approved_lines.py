"""Keep two identical cart lines separate when a shop commits and the caller exits."""

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from dynamic_reviews import trial as fan_out
from hexagon import Hexagon
from parallel_reviews import LINES, review


def checkout(db, job, line, answers):
    def authorized():
        # These are the shop's immutable decisions in this single-cart fixture.
        # A resumed graph can identify a candidate, never grant itself permission.
        return answers[line] is True and db.execute(
            "SELECT approved FROM reviews WHERE line=? AND item='lamp'", (line,)
        ).fetchone() == (1,)

    def ship(grant):
        with db:
            db.execute("BEGIN IMMEDIATE")
            if not authorized():
                raise PermissionError
            receipt = dict(
                grant,
                receipt_id=str(uuid4()),
                stop_id=str(uuid4()),
                outcome="applied",
                reply=str(uuid4()),
            )
            db.execute(
                "INSERT INTO shipments VALUES (?,?)", (line, json.dumps(receipt))
            )
        # End this disposable worker after commit, before it can confirm the write.
        os._exit(72)

    return job.effect(
        line,
        intent="lamp_v1",
        authorize=authorized,
        execute=ship,
        lookup=lambda _: read(db, line),
    )


def read(db, line):
    row = db.execute("SELECT receipt FROM shipments WHERE line=?", (line,)).fetchone()
    return json.loads(row[0]) if row else None


def dispatch(folder):
    with closing(sqlite3.connect(folder / "shop.db")) as db:
        run, line, answers = json.loads((folder / "dispatch.json").read_text())
        job = Hexagon.local().tracked(run)
        checkout(db, job, line, answers)
        raise AssertionError("Expected exit after write")


def trial(folder):
    job = Hexagon.local().track("cart", str(uuid4()))
    with closing(sqlite3.connect(folder / "shop.db")) as db:
        db.executescript("""
            CREATE TABLE reviews(line TEXT PRIMARY KEY, item TEXT, approved INTEGER);
            INSERT INTO reviews VALUES ('left','lamp',1), ('right','lamp',0);
            CREATE TABLE shipments(line TEXT PRIMARY KEY, receipt TEXT NOT NULL);
        """)
        approved = {"left": True, "right": False}
        wrong = asyncio.run(review(separate=False, reverse=True, decisions=approved))
        assert wrong == {"left": False, "right": True}
        for line in LINES:
            assert checkout(db, job, line, wrong)["outcome"] == "blocked"
        assert not db.execute("SELECT * FROM shipments").fetchall()
        print("Reordered answers: both held, zero shipments", flush=True)

        verified = asyncio.run(review(separate=True, reverse=True, decisions=approved))
        assert verified == approved
        assert checkout(db, job, "right", verified)["outcome"] == "blocked"
        (folder / "dispatch.json").write_text(json.dumps([job.id, "left", verified]))
        proc = subprocess.run(
            [sys.executable, __file__, "--dispatch", str(folder)],
            timeout=30,
            check=False,
        )
        assert proc.returncode == 72
        assert db.execute("SELECT line FROM shipments").fetchall() == [("left",)]
        original = read(db, "left")
        reader = Hexagon.local().tracked(job.id)
        op = reader.operation("left")
        assert op.read()["state"] == "active"
        assert (
            op.recover("lamp_v1", lambda _: read(db, "right"))["outcome"] == "unknown"
        )
        assert op.read()["state"] == "active"
        for _ in range(2):
            result = op.recover("lamp_v1", lambda _: read(db, "left"))
            assert result["outcome"] == "applied"
            assert result["reply"] == original["reply"]
        assert reader.operation("right").read() is None
        history = list(reader.replay())
        assert sum(e["type"] == "operation.applied" for e in history) == 1
        assert original["reply"] not in json.dumps(history)
        assert db.execute("SELECT line FROM shipments").fetchall() == [("left",)]
        reader.finish()
        print(
            "Separate tasks: left shipped once, right denied, original reply recovered twice"
        )


def same_target(folder):
    decisions = {"red": False, "green": True, "blue": False}
    answers = asyncio.run(
        asyncio.wait_for(
            fan_out(folder / "graph.db", ["blue", "green", "red"], decisions), 10
        )
    )
    job = Hexagon.local().track("cart", str(uuid4()))
    with closing(sqlite3.connect(folder / "shop.db")) as db:
        db.executescript("""
            CREATE TABLE reviews(line TEXT PRIMARY KEY, item TEXT, approved INTEGER);
            INSERT INTO reviews VALUES ('red','lamp',0), ('green','lamp',1), ('blue','lamp',0);
            CREATE TABLE shipments(line TEXT PRIMARY KEY, receipt TEXT NOT NULL);
        """)
        assert answers == decisions
        # A swapped answer must not grant permission in the shop.
        for line in ("red", "blue"):
            swapped = dict(answers, green=False)
            swapped[line] = True
            assert checkout(db, job, line, swapped)["outcome"] == "blocked"
        assert not db.execute("SELECT line FROM shipments").fetchall()
        (folder / "dispatch.json").write_text(json.dumps([job.id, "green", answers]))
        proc = subprocess.run(
            [sys.executable, __file__, "--dispatch", str(folder)],
            timeout=30,
            check=False,
        )
        assert proc.returncode == 72
        original = read(db, "green")
        reader = Hexagon.local().tracked(job.id)
        assert reader.operation("green").read()["state"] == "active"
        for _ in range(2):
            result = reader.operation("green").recover(
                "lamp_v1", lambda _: read(db, "green")
            )
            assert (
                result["outcome"] == "applied" and result["reply"] == original["reply"]
            )
        assert db.execute("SELECT line FROM shipments").fetchall() == [("green",)]
        assert sum(e["type"] == "operation.applied" for e in reader.replay()) == 1
        reader.finish()
        print(
            "Same target: green shipped once, red and blue blocked, receipt recovered twice"
        )


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled.")
    if len(sys.argv) == 3 and sys.argv[1] == "--dispatch":
        dispatch(Path(sys.argv[2]))
    elif len(sys.argv) == 1:
        with TemporaryDirectory() as tmp:
            trial(Path(tmp))
        with TemporaryDirectory() as tmp:
            same_target(Path(tmp))
    else:
        sys.exit("Run without arguments in the disposable test workspace.")
