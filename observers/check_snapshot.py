"""Inspect a live fulfilment check before and after a lost acknowledgement."""

import sqlite3
from uuid import uuid4

import tracepress as tp
from hexagon import Hexagon

client = Hexagon.local()
order = "private-" + uuid4().hex
db = sqlite3.connect(":memory:")
db.execute("create table dispatch(order_id text primary key)")
job = client.track("fulfilment", order)
job.claim()
job.emit("lookup", "agent.tool_call", {"order": order})
before = tp.read.hexagon(job.id)
assert before.table("runs").collect()[0].values["state"] == "running"
db.execute("insert into dispatch values(?)", (order,))
db.commit()
job.emit("shipped", "agent.tool_result", {"order": order, "label": "private-value"})
for i in range(503):
    job.emit("retry-" + str(i), "warehouse.private", {"order": order})
job.emit("err", "agent.error", {"message": "private-error"})
job.finish("failed")
early = before.table("steps").collect()
assert len(early) == 3 and early[-1].values["kind"] == "agent.tool_call"
other = client.track("fulfilment", uuid4().hex)
other.claim()
other.finish()
after = tp.read.hexagon([job.id, other.id], client=client)
runs = after.table("runs").collect()
assert {r.key[0][1]: r.values["state"] for r in runs} == {
    job.id: "failed",
    other.id: "completed",
}


def counts(src):
    return {
        r.key[0][1]: r.values["n"]
        for r in src.table("steps")
        .group_by("run")
        .reduce(lambda rows: {"n": len(rows)}, columns={"n": int})
        .collect()
    }


rows = after.table("steps").collect()
assert not any("private" in str(row.values) for row in rows + runs)
assert [r.values["kind"] for r in rows if r.key[0][1] == job.id][-2:] == [
    "agent.error",
    "run.failed",
]
assert (
    counts(after)
    == counts(tp.replay(after, seed=3, shuffle_within=4, duplicates=0.3))
    == {job.id: 509, other.id: 3}
)
assert db.execute("select count(*) from dispatch").fetchone()[0] == 1
print(
    "Snapshot stopped at 3. After refresh: 509 failed-run events and 3 completed-run events."
)
print(
    "One dispatch. Replay matched batch. No private order ID, payload or custom kind in the tables."
)
