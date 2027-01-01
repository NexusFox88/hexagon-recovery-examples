"""A test adapter for ARB's local SQLite shop, one approval per refund key."""

import json
from contextlib import closing
from uuid import uuid4

from arb_recovery_lab.examples import refund_tool_racing as shop
from hexagon import Hexagon

TEST_SYSTEM = "Disposable ARB SQLite shop and local Hexagon API, no money moves"
KEY_LASTS = "Only for this experiment. Never replay after deleting the workspace."
TOOL_VERSION = "Hexagon Python SDK 0.5.0"
effects = shop.effects
lookup = shop.lookup
jobs = {}


def is_test():
    return shop.TEST_SYSTEM == "Local SQLite demo, no money moves"


def new_case(ref):
    shop.new_case(ref)
    jobs[ref] = Hexagon.local().track("refund", ref).id
    with closing(shop.connect()) as db:
        # No unique key or lock here. The original racing INSERT is unchanged.
        db.execute(
            "CREATE TABLE IF NOT EXISTS attempts "
            "(ref TEXT, key TEXT, cents INTEGER, binding TEXT, receipt TEXT, stop TEXT)"
        )


def write(key, order, cents):
    # The fixture approves exactly two distinct 500-cent requests per order.
    if order not in jobs or key not in (order + "-a", order + "-b") or cents != 500:
        return "refused"
    job = Hexagon.local().tracked(jobs[order])

    def send(grant):
        with closing(shop.connect()) as db:
            db.execute(
                "INSERT INTO attempts VALUES (?, ?, ?, ?, ?, ?)",
                (order, key, cents, json.dumps(grant), str(uuid4()), str(uuid4())),
            )
        shop.write(key, order, cents)

    def read(_grant):
        # Only this adapter writes to this fresh shop. In a shared system the
        # destination must record the binding and return the original reply.
        with closing(shop.connect()) as db:
            rows = db.execute(
                """
                SELECT binding, receipt, stop, kind, ledger.cents
                FROM attempts JOIN ledger USING (ref, key)
                WHERE ref = ? AND key = ? AND attempts.cents = ?
                """,
                (order, key, cents),
            ).fetchall()
        if len(rows) != 1 or rows[0][3:] != ("refund", cents):
            return None
        binding, receipt, stop = rows[0][:3]
        return dict(
            json.loads(binding),
            receipt_id=receipt,
            stop_id=stop,
            outcome="applied",
            reply="done",
        )

    result = job.effect(
        key, intent="refund_500", authorize=lambda: True, execute=send, lookup=read
    )
    return result["reply"] if result["outcome"] == "applied" else "pending"
