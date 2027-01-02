"""What can another process tell the customer while the refund is in flight?"""

import os
import sys
from contextlib import closing
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import refund_adapter as app


def writer(order, crash, inserted, release):
    # Pause the actual racing INSERT while it is invisible to other connections.
    app.new_case(order)
    connect, write = app.shop.connect, app.shop.write

    def pause():
        inserted.set()
        if not release.wait(15):
            raise TimeoutError("Reader never released the insert")
        if crash == "before":
            os._exit(71)
        return 1

    def instrument():
        db = connect()
        db.create_function("pause", 0, pause)
        db.execute(
            "CREATE TEMP TRIGGER hold AFTER INSERT ON ledger BEGIN SELECT pause(); END"
        )
        return db

    def send(*args):
        assert write(*args) == "done"
        if crash == "after":
            os._exit(72)  # Committed, but the SDK has not seen a receipt.

    with (
        patch.object(app.shop, "connect", instrument),
        patch.object(app.shop, "write", send),
    ):
        reply = app.write(order + "-a", order, 500)
        if crash is None:
            assert reply == "done"
            return
    raise AssertionError("Writer did not reach the crash point")


def check(crash):
    order = "order-" + str(uuid4())
    key = order + "-a"
    # The business request is the only shared identifier. The reader
    # never calls new_case or accepts a Run ID from the writer.
    ctx = get_context("spawn")
    inserted, release = ctx.Event(), ctx.Event()
    child = ctx.Process(target=writer, args=(order, crash, inserted, release))
    child.start()
    try:
        assert inserted.wait(15)
        assert app.lookup(key, order) == "absent" and app.effects(order) == []
        # B has permission to write. Checking only recover() would hide a
        # bug where the ordinary retry path dispatched a second refund.
        with patch.object(app.shop, "write", wraps=app.shop.write) as retry:
            assert app.write(key, order, 500) == "pending"
            assert app.recover(key, order, 500) == "pending"
            retry.assert_not_called()
        assert app.effects(order) == []
        assert child.is_alive()
        release.set()
        child.join(10)
        assert child.exitcode == {"before": 71, "after": 72, None: 0}[crash]
    finally:
        if child.is_alive():
            child.kill()
            child.join()
        child.close()

    with closing(app.shop.connect()) as db:
        (run,) = db.execute(
            "SELECT run FROM refund_jobs WHERE ref = ?", (order,)
        ).fetchone()
        op = app.Hexagon.local().tracked(run).operation(key)
        assert op.read()["state"] == ("applied" if crash is None else "active")
        # Forbid any second call to the underlying writer, even if its own
        # lookup could mask the second invocation.
        with patch.object(
            app.shop, "write", side_effect=AssertionError("redispatched")
        ) as send:
            expected = "pending" if crash == "before" else "done"
            for _ in range(2):
                assert app.recover(key, order, 500) == expected
            assert app.write(key, order, 500) == expected
            second = order + "-b"
            assert app.recover(second, order, 500) == "refused"
            assert app.Hexagon.local().tracked(run).operation(second).read() is None
            send.assert_not_called()
        attempts = db.execute(
            "SELECT receipt, stop FROM attempts WHERE ref = ? AND key = ?", (order, key)
        ).fetchall()
        assert len(attempts) == 1
        result = op.read()
        rows = app.effects(order)
        if crash != "before":
            assert result["state"] == "applied"
            assert attempts == [(result["receipt_id"], result["stop_id"])]
            (row,) = rows
            assert (row["kind"], row["key"], row["cents"]) == ("refund", key, 500)
        else:
            assert result["state"] == "active" and rows == []

        assert app.write(key, order, 501) == "refused"
        assert app.write("", order, 500) == "refused"
        db.execute("DELETE FROM refund_jobs WHERE ref = ?", (order,))
        assert app.write(key, order, 500) == "refused"
        # A valid Run in the same workspace can still belong to another order.
        other = "order-" + str(uuid4())
        app.new_case(other)
        db.execute("UPDATE refund_jobs SET ref = ? WHERE ref = ?", (order, other))
        assert app.write(key, order, 500) == "refused"
        assert app.effects(order) == rows and not app.effects(other)
        assert db.execute("SELECT COUNT(*) FROM attempts").fetchone() == (1,)
        if crash is None:
            return "| normal commit | pending | done | 1 | 1 |"
        return (
            f"| {crash} commit | pending | {expected} | {len(attempts)} | {len(rows)} |"
        )


if __name__ == "__main__":
    if not __debug__ or not os.environ.get("HEXAGON_DATA_DIR"):
        sys.exit("Use python3 recovery050/trial.py payment in the examples repository.")
    here = Path.cwd()
    rows = [
        "### What did the customer see?",
        "",
        "| Worker exit | During write | On reopen | Dispatches | Ledger rows |",
        "| --- | --- | --- | --- | --- |",
    ]
    for point in (None, "before", "after"):
        with TemporaryDirectory() as root:
            try:
                os.chdir(root)
                rows.append(check(point))
            finally:
                os.chdir(here)
    rows += [
        "",
        "Synthetic refunds in a local shop. These checks are outside the ARB score.",
    ]
    report = "\n".join(rows) + "\n"
    print(report)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            out.write("\n" + report + "\n")
