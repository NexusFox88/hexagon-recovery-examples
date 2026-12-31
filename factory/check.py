"""Use kube-coder's board identities with Hexagon and a disposable dispatch log."""

import argparse
import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from hexagon import Hexagon, HexagonError


def send(db, source, phase, stop):
    job = Hexagon.local().track("board-example", source)
    try:
        job.claim(phase)
    except (HexagonError, ValueError) as exc:
        if isinstance(exc, HexagonError):
            if exc.status != 409:
                raise
        elif str(exc) != "agent_not_running":
            raise
        # A claim by itself gives no evidence that a worker was started.
        with closing(sqlite3.connect(db)) as log:
            receipts = log.execute(
                "SELECT id FROM deliveries WHERE source=? AND phase=?", (source, phase)
            ).fetchall()
        if len(receipts) != 1:
            return "unknown"
        if isinstance(exc, ValueError):
            return "already closed"
        receipt = receipts[0][0]
    else:
        if stop == "before":
            sys.exit(75)
        with closing(sqlite3.connect(db)) as log, log:
            receipt = log.execute(
                "INSERT INTO deliveries(source, phase) VALUES (?, ?)", (source, phase)
            ).lastrowid
        if stop == "after":
            sys.exit(75)
    job.emit("delivery/" + phase, "factory.accepted", {"phase": phase, "ref": receipt})
    return "confirmed"


def exercise(workspace):
    sys.path.insert(0, str(workspace.resolve()))
    from boards import factory, runs

    def dispatch(key, phase, stop="none"):
        try:
            return subprocess.check_output(
                [sys.executable, __file__, "--send", str(db), key, phase, stop],
                text=True,
                timeout=30,
            ).strip()
        except subprocess.CalledProcessError as exc:
            if exc.returncode == 75 and stop != "none":
                return "stopped"
            raise

    def source(run, row):
        key = runs.item_source(run["board_id"], run["id"], row["id"])
        assert runs.parse_item_source(key) == (run["board_id"], run["id"], row["id"])
        return key

    client = Hexagon.local()
    item = {"id": "issue:42", "title": "Rebuild the index"}
    board = "demo-" + uuid4().hex[:12]
    first = runs.new_run(
        runs.make_run_id(100, "aa01"), board, isolate=True, verify=True
    )
    row = runs.new_run_item(item, content_hash=runs.content_hash(item))
    key = source(first, row)
    with TemporaryDirectory() as tmp:
        db = Path(tmp) / "queue.db"
        with closing(sqlite3.connect(db)) as log:
            # No uniqueness constraint on (source, phase). A duplicate would show up.
            log.execute(
                "CREATE TABLE deliveries(id INTEGER PRIMARY KEY, source TEXT, phase TEXT)"
            )
            assert dispatch(key, "start", "after") == "stopped"
            assert dispatch(key, "start") == "confirmed"
            assert dispatch(key, "start") == "confirmed"
            job = client.track("board-example", key)
            cursor = client.external_run(job.id)["last_id"]

            used = row["check_retries"]
            assert (
                factory.check_retry_decision({"state": "failed"}, retries_used=used)
                == "retry"
            )
            repair = f"check-{used + 1}"
            assert dispatch(key, repair) == "confirmed"
            assert dispatch(key, repair) == "confirmed"
            events = client.external_events(job.id, after=cursor)["events"]
            assert [
                e["data"]["phase"] for e in events if e["type"] == "factory.accepted"
            ] == [repair]
            job.finish()
            assert dispatch(key, "start") == "already closed"

            sent_back = runs.new_run(
                runs.make_run_id(200, "aa02"), board, origin="send_back", isolate=True
            )
            resumed = runs.new_run_item(
                item,
                content_hash=row["content_hash"],
                resume={"task_id": "prior-build"},
            )
            next_key = source(sent_back, resumed)
            assert next_key != key
            assert dispatch(next_key, "start") == "confirmed"
            client.track("board-example", next_key).finish()

            other = runs.new_run_item({"id": "issue:43"}, content_hash="synthetic")
            cut = source(first, other)
            assert dispatch(cut, "start", "before") == "stopped"
            assert dispatch(cut, "start") == "unknown"
            actual = list(
                log.execute("SELECT source, phase FROM deliveries ORDER BY id")
            )
            assert actual == [(key, "start"), (key, repair), (next_key, "start")]
            print(
                json.dumps(
                    {"accepted": [phase for _, phase in actual], "cut": "unknown"}
                )
            )


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--workspace", type=Path)
    mode.add_argument("--send", nargs=4, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.send:
        print(send(*args.send))
    else:
        exercise(args.workspace)
