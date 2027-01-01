"""Exercise a lost booking reply against Verilays' real worker and a private Postgres."""

import argparse
import os
import subprocess
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import psycopg
import verilays
from psycopg.types.json import Jsonb
from verilays.worker import run_once


@contextmanager
def shop():
    # Only the owner of the temporary directory can reach the socket. No TCP.
    with TemporaryDirectory(prefix="booking-", dir="/tmp") as path:
        root = Path(path)
        cluster = root / "data"
        pg = ["pg_ctl", "-D", cluster, "-w"]

        def command(*args):
            subprocess.run(
                args,
                check=True,
                stdout=subprocess.DEVNULL,
                env={"PATH": os.environ["PATH"], "LC_ALL": "C", "HOME": path},
            )

        command(
            "initdb",
            "-D",
            cluster,
            "-U",
            "postgres",
            "--locale=C",
            "-E",
            "UTF8",
            "--auth-local=trust",
            "--auth-host=reject",
        )
        command(
            *pg,
            "-l",
            root / "pg.log",
            "-o",
            f"-c listen_addresses='' -k {root}",
            "start",
        )
        try:
            dsn = f"postgresql://postgres@localhost/postgres?host={root}"
            os.environ["VERILAYS_POSTGRES"] = dsn
            verilays.init(dsn)
            with psycopg.connect(dsn, autocommit=True) as db:
                db.execute("""CREATE TABLE bookings (
                    id serial PRIMARY KEY, room integer NOT NULL, start_time time NOT NULL,
                    claim jsonb UNIQUE, receipt_id uuid DEFAULT gen_random_uuid(),
                    stop_id uuid DEFAULT gen_random_uuid(), written_at timestamptz DEFAULT clock_timestamp()
                )""")
                yield db, dsn
        finally:
            command(*pg, "-m", "fast", "stop")


def insert(conn, room, start_time, claim=None):
    return conn.execute(
        "INSERT INTO bookings (room, start_time, claim) VALUES (%s, %s, %s) RETURNING id",
        (room, start_time, Jsonb(claim) if claim else None),
    ).fetchone()[0]


def baseline(db, dsn):
    calls = []

    @verilays.action.postgres(
        table="bookings",
        lookup_field="id",
        fields_to_compare=["room", "start_time"],
        check_now=True,
    )
    def book(room, start_time):
        with psycopg.connect(dsn) as conn:
            calls.append(insert(conn, room, start_time))
        if len(calls) == 1:
            raise TimeoutError("reply lost after commit")
        return {"id": calls[-1]}

    verilays.start_run()
    try:
        book(4, "10:00")
    except TimeoutError:
        assert verilays.summary() is None
    else:
        raise AssertionError("the first call should have timed out")
    result = book(4, "10:00")
    assert result == {"id": calls[1]}
    run_once()
    actions = db.execute(
        "SELECT status, duplicate_of IS NOT NULL FROM verilays_actions ORDER BY created_at"
    ).fetchall()
    assert actions == [("failed", False), ("verified", False)], actions
    assert db.execute("SELECT count(*) FROM bookings WHERE room=4").fetchone() == (2,)
    print(
        "Retry after commit: 2 bookings. Worker: failed, verified. Duplicate links: 0."
    )


def identity(grant):
    return {k: grant[k] for k in ("run_id", "operation_id", "generation", "intent_ref")}


def overlap(db, dsn, *, commit, guarded):
    if guarded:
        from hexagon import Hexagon

    room = (5 if commit else 6) + (2 if guarded else 0)
    job_id = str(uuid4())
    rule = f"room{room}_1000_v1"
    start = db.execute("SELECT clock_timestamp()").fetchone()[0]
    attempts = []

    def lookup(grant):
        row = db.execute(
            """SELECT id, claim, receipt_id, stop_id FROM bookings
               WHERE claim=%s AND room=%s AND start_time='10:00'""",
            (Jsonb(identity(grant)), room),
        ).fetchone()
        if row is None:
            return None
        booking_id, saved, receipt_id, stop_id = row
        return dict(
            saved,
            outcome="applied",
            receipt_id=str(receipt_id),
            stop_id=str(stop_id),
            reply={"id": booking_id},
        )

    def recover():
        # A fresh client, the same host job, and no remaining write permission.
        job = Hexagon.local().track("bookings", job_id)
        return job.effect(
            "reservation",
            intent=rule,
            authorize=lambda: False,
            execute=forbidden,
            lookup=lookup,
        )

    def forbidden(_):
        raise AssertionError("a reader dispatched a second booking")

    # Keep the shop transaction open after the client has given up.
    with psycopg.connect(dsn) as pending:

        def write(grant):
            @verilays.action.postgres(
                table="bookings",
                lookup_field="id",
                fields_to_compare=["room", "start_time"],
                check_now=True,
            )
            def reserve(room, start_time):
                attempts.append(
                    insert(
                        pending, room, start_time, identity(grant) if grant else None
                    )
                )
                raise TimeoutError("client stopped waiting")

            reserve(room, "10:00")

        verilays.start_run()
        try:
            if guarded:
                job = Hexagon.local().track("bookings", job_id)
                job.effect(
                    "reservation",
                    intent=rule,
                    authorize=lambda: True,
                    execute=write,
                    lookup=lookup,
                )
            else:
                write(None)
        except TimeoutError:
            assert verilays.summary() is None
        else:
            raise AssertionError("expected a lost reply")
        assert len(attempts) == 1
        # A different request matches every field, inside the same time window.
        other = insert(db, room, "10:00")
        candidates = db.execute(
            """SELECT id FROM bookings WHERE room=%s AND start_time='10:00'
               AND written_at >= %s""",
            (room, start),
        ).fetchall()
        assert candidates == [(other,)]
        if guarded:
            assert recover()["outcome"] == "unknown"
        if commit:
            pending.commit()
        else:
            pending.rollback()

    if guarded:
        answer = recover()
        again = recover()
        assert answer["outcome"] == again["outcome"]
        if commit:
            assert answer["outcome"] == "applied"
            assert answer["reply"] == again["reply"] == {"id": attempts[0]}
            assert answer["reply"]["id"] != other
        else:
            assert answer["outcome"] == "unknown"
    assert db.execute(
        "SELECT count(*) FROM bookings WHERE room=%s", (room,)
    ).fetchone() == (1 + int(commit),)
    assert len(attempts) == 1
    run_once()
    status = db.execute(
        "SELECT status FROM verilays_actions WHERE params->>'room'=%s", (str(room),)
    ).fetchall()
    assert status == [("failed",)], status
    decision = "Commit" if commit else "Rollback"
    if guarded:
        print(
            f"{decision}: one unrelated match. Receipt: unknown -> "
            f"{answer['outcome']}. Writer calls: 1. Verilays action: failed."
        )
    else:
        print(
            f"{decision}: the only visible match belonged to the other request. "
            f"Final bookings: {1 + int(commit)}. Verilays action: failed."
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--bare", action="store_true", help="Run the Verilays control only"
    )
    args = parser.parse_args()
    if not __debug__:
        parser.error("keep assertions on")
    if any(
        k.startswith(("VERILAYS_", "LANGFUSE_", "OTEL_", "BRAINTRUST_"))
        for k in os.environ
    ):
        parser.error("run in a clean test environment with no exporters or webhooks")
    with shop() as (db, dsn):
        baseline(db, dsn)
        for guarded in [False] if args.bare else [False, True]:
            for commit in (True, False):
                overlap(db, dsn, commit=commit, guarded=guarded)
