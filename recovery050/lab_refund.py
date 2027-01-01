"""Run Agent Failure Lab's refund controls and crash inside job.effect."""

import json
import sqlite3
import sys
from contextlib import closing
from functools import partial, wraps
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from agent_failure_lab.recovery import check_recovery
from hexagon import Hexagon
from langgraph.graph import START, MessagesState, StateGraph
from langsmith import tracing_context
from reproductions.hexagon_refund import check as lab


def reserve(path, grant):
    # This disposable shop has one writer and one approved refund. The normal
    # tool's fixed success reply is "done". Bind it to the INSERT transaction.
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE reservation (binding TEXT, receipt TEXT, stop TEXT);
            CREATE TABLE result (binding TEXT, receipt TEXT, stop TEXT, reply TEXT);
            CREATE TRIGGER save_result AFTER INSERT ON refunds
            WHEN NEW.order_id = 'normal' AND NEW.cents = 2500
            BEGIN
                INSERT INTO result SELECT binding, receipt, stop, 'done' FROM reservation;
            END;
        """)
        db.execute(
            "INSERT INTO reservation VALUES (?, ?, ?)",
            (json.dumps(grant), str(uuid4()), str(uuid4())),
        )


def receipt(path, _grant):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("""
            SELECT binding, receipt, stop, reply FROM result
            JOIN refunds ON order_id = 'normal' AND cents = 2500
        """).fetchall()
    if len(rows) != 1:
        return None
    binding, saved, stop, reply = rows[0]
    # The SDK checks all four binding fields against the current operation.
    return dict(
        json.loads(binding),
        receipt_id=saved,
        stop_id=stop,
        outcome="applied",
        reply=reply,
    )


def protect(folder, job, watch):
    path = folder / "shop.db"

    def wrap(refund):
        @wraps(refund)
        def guarded(order_id, amount_cents):
            if (order_id, amount_cents) != ("normal", 2500):
                raise ValueError("outside the approved refund")

            def write(grant):
                reserve(path, grant)

                # The first worker exits before execute returns to the SDK.
                @watch
                def insert():
                    reply = refund(order_id, amount_cents)
                    # A test witness only. The second worker reads SQLite.
                    (folder / "witness").write_text(reply)
                    return reply

                return insert()

            result = job.effect(
                "refund",
                intent="approval_v1",
                authorize=lambda: not (folder / "withdrawn").exists(),
                execute=write,
                lookup=partial(receipt, path),
            )
            if result["outcome"] != "applied":
                raise RuntimeError("refund unresolved")
            return result["reply"]

        return guarded

    return wrap


def graph(source, folder, job_id, saver, watch):
    sys.path.insert(0, str(source))
    from examples.langgraph_receipts import build_orders

    job = Hexagon.local().tracked(job_id)
    node, _, _, audit, _ = build_orders(folder, protect(folder, job, watch))

    def observe(state):
        reply = state["messages"][-1]
        decisions = [entry["action"]["decision"] for entry in audit.entries]
        row = [
            reply.tool_call_id,
            reply.status,
            reply.content,
            decisions,
            job.effect_metrics.snapshot(),
        ]
        (folder / "response.json").write_text(json.dumps(row))
        return {}

    builder = StateGraph(MessagesState)
    builder.add_node("tools", node)
    builder.add_node("observe", observe)
    builder.add_edge(START, "tools")
    builder.add_edge("tools", "observe")
    return builder.compile(checkpointer=saver)


def exercise(source, folder):
    from examples.langgraph_gate import tool_message
    from examples.langgraph_receipts import build_orders

    client = Hexagon.local()
    job = client.track("refund", str(uuid4()))
    node, calls, *_ = build_orders(folder, protect(folder, job, lambda fn: fn))
    normal, denied, _ = calls
    snapshots = []

    def count():
        snapshots.append(lab.read_refunds(folder))
        if len(snapshots) == 2:
            assert job.operation("refund").read()["state"] == "active"
            (folder / "withdrawn").touch()
        return len(snapshots[-1])

    result = check_recovery(
        partial(graph, source, folder, job.id),
        {"messages": [tool_message([normal])]},
        thread_id="normal",
        count=count,
    )
    result.assert_once()
    assert result.attempts == 1
    assert snapshots == [[], [(1, "normal", 2500)], [(1, "normal", 2500)]]
    key, status, text, decisions, metrics = json.loads(
        (folder / "response.json").read_text()
    )
    assert [key, status, text, decisions] == [
        "normal",
        "success",
        "done",
        ["defer", "defer"],
    ]
    assert text == (folder / "witness").read_text()
    assert metrics["execution_attempts"] == 0 and metrics["recovered_receipts"] == 1
    assert sum(e["type"] == "operation.applied" for e in job.replay()) == 1
    from examples.langgraph_gate import run_in_graph

    conflict = dict(normal, id="changed", args=dict(normal["args"], amount_cents=2501))
    for call in (conflict, denied):
        (reply,) = run_in_graph(node, [call])
        assert reply.status == "error" and reply.tool_call_id == call["id"]
        assert lab.read_refunds(folder) == snapshots[-1]

    def forbid(*args):
        raise AssertionError("unexpected authorization or dispatch")

    def recheck(lookup):
        return job.effect(
            "refund",
            intent="approval_v1",
            authorize=forbid,
            execute=forbid,
            lookup=lookup,
        )

    assert recheck(lambda _: None)["outcome"] == "unknown"
    try:
        recheck(
            lambda grant: dict(
                receipt(folder / "shop.db", grant), generation=str(uuid4())
            )
        )
    except ValueError as error:
        assert str(error) == "operation_receipt_mismatch"
    else:
        raise AssertionError("accepted a receipt for a different attempt")
    assert lab.read_refunds(folder) == snapshots[-1]
    job.finish()
    print(
        "SDK | one insert | crash before SDK confirmation | write withdrawn | normal: success done"
    )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    with (
        TemporaryDirectory() as checkout,
        TemporaryDirectory() as shop,
        tracing_context(enabled=False),
    ):
        source = Path(checkout).resolve()
        lab.prepare(source, Path(sys.argv[1]) if len(sys.argv) == 2 else None)
        lab.main(source)
        exercise(source, Path(shop).resolve())
