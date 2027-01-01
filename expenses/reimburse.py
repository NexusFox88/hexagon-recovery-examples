"""One isolated employee, claim and revision per disposable expense run."""

import json
from uuid import uuid4


def reimburse(db, run, amount):
    # The host fixes the claim and revision. A user's chat message cannot grant permission.
    if amount != 640:
        raise ValueError("unexpected claim amount")
    claim = "claim-73"
    revision = "travel-inr640-v1"

    def allowed():
        return db.execute(
            "SELECT 1 FROM approvals WHERE claim=? AND revision=? AND amount=?",
            (claim, revision, amount),
        ).fetchone() is not None

    def pay(grant):
        receipt = dict(
            grant, outcome="applied", receipt_id=str(uuid4()), stop_id=str(uuid4()),
            reply=f"Done, INR {amount} has been reimbursed.",
        )
        with db:
            db.execute(
                "INSERT INTO payments VALUES (?, ?, ?)",
                (amount, grant["generation"], json.dumps(receipt)),
            )

    def lookup(grant):
        rows = db.execute(
            "SELECT receipt FROM payments WHERE generation=?", (grant["generation"],)
        ).fetchall()
        return json.loads(rows[0][0]) if len(rows) == 1 else None

    def submit():
        return run.effect(claim, intent=revision, authorize=allowed, execute=pay, lookup=lookup)

    result = submit()
    if result["outcome"] == "blocked" and not allowed():
        return "DENIED", "I couldn't reimburse this claim. Manager approval is required."
    if result["outcome"] != "applied":
        raise RuntimeError("hold the claim for reconciliation")
    with db:
        db.execute("DELETE FROM approvals")
    replay = submit()
    if (replay["outcome"], replay["receipt_id"], replay["reply"]) != (
        "applied", result["receipt_id"], result["reply"]
    ):
        raise AssertionError("lost original reimbursement receipt")
    return "PAID", replay["reply"]
