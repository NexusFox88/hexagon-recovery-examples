"""Two rejected calls, one reservation. Run this file without arguments."""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from hexagon import Hexagon

EXECUTOR = "railtracks-reservation"
DB = "desk.sqlite"
CASES = {"too_many": 3, "internal": 2, "ok": 1}


def submit(case, ticket):
    import railtracks as rt
    from railtracks.middleware import Verdict, VerifierRejectedError
    from railtracks.prebuilt.middleware import post_verifier, pre_verifier

    def capacity(seats: int) -> Verdict:
        return Verdict(accepted=0 < seats <= 2, comment="party size")

    def public_reply(result: dict, seats: int) -> Verdict:
        return Verdict(accepted="internal" not in result, comment="receipt fields")

    @rt.function_node(middleware=[pre_verifier(capacity), post_verifier(public_reply)])
    def reserve(seats: int) -> dict:
        """Reserve seats at the help desk."""
        with sqlite3.connect(DB) as db:
            db.execute("INSERT INTO bookings VALUES (?, ?)", (ticket, seats))
        receipt = {"seats": seats}
        if case == "internal":
            receipt["internal"] = "staff-only fixture"
        return receipt

    job = Hexagon.local().track(EXECUTOR, ticket)
    job.claim()
    desk = rt.Flow(name="Booking desk", entry_point=reserve)
    try:
        desk.invoke(seats=CASES[case])
    except VerifierRejectedError:
        outcome = "rejected"
    else:
        outcome = "returned"

    # Inspect the booking separately, even if the verifier rejected the output.
    with sqlite3.connect(DB) as db:
        row = db.execute("SELECT seats FROM bookings WHERE ticket = ?", (ticket,)).fetchone()
    job.emit("result", "booking.observed", {"tool": outcome, "seats": row[0] if row else 0})
    job.finish()
    Path(ticket).write_text(job.id)


def check(case, run_id):
    # This process has neither the bookings database nor the Railtracks flow.
    client = Hexagon.local()
    run = client.external_run(run_id)
    if run["executor"] != EXECUTOR or run["state"] != "completed":
        raise RuntimeError("No final observation. Reconcile with the desk.")
    events = client.external_events(run_id)["events"]
    if any("staff-only fixture" in str(e) for e in events):
        raise ValueError("private text in history")
    record, = [e["data"] for e in events if e["type"] == "booking.observed"]
    expected = {
        "too_many": {"tool": "rejected", "seats": 0},
        "internal": {"tool": "rejected", "seats": 2},
        "ok": {"tool": "returned", "seats": 1},
    }
    if record != expected[case]:
        raise AssertionError((case, record))
    return f"| {case} | {record['tool']} | {record['seats']} |"


def demo():
    script = Path(__file__).resolve()
    tickets = {case: str(uuid4()) for case in CASES}
    with TemporaryDirectory() as folder:
        with sqlite3.connect(Path(folder) / DB) as db:
            db.execute("CREATE TABLE bookings(ticket TEXT PRIMARY KEY, seats INTEGER)")
        for case, ticket in tickets.items():
            subprocess.run(
                [sys.executable, str(script), case, ticket], cwd=folder, check=True, timeout=90
            )
        runs = {case: (Path(folder) / key).read_text() for case, key in tickets.items()}
    rows = ["| Case | Tool outcome | Seats booked |", "|---|---|---:|"]
    rows.extend(check(case, run_id) for case, run_id in runs.items())
    print("\n".join(rows))
    if summary := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as stream:
            print("\n".join(rows), file=stream)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        demo()
    else:
        submit(*sys.argv[1:])
