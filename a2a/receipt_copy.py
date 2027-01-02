"""Give the external watcher a copy of a receipt left by a dead gateway."""

import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import audit
from replay import CRASH, MESSAGE, Hexagon, gateway


def check(root, checker):
    sender = root / "journal.sqlite"
    receiver = root / "app.sqlite"
    snapshot = root / "copy.sqlite"
    scope = "agent/tenant/alice"
    job = Hexagon.local().track("a2a", str(uuid4()))
    with closing(sqlite3.connect(receiver)) as db:
        db.executescript("""
            CREATE TABLE calls(task TEXT);
            CREATE TABLE requests(scope TEXT, msg TEXT, job TEXT UNIQUE, PRIMARY KEY(scope,msg));
            CREATE TABLE receipts(scope TEXT, msg TEXT, data TEXT, PRIMARY KEY(scope,msg));
        """)
        with db:
            db.execute("INSERT INTO requests VALUES (?,?,?)", (scope, MESSAGE, job.id))
        child = subprocess.run(
            [sys.executable, audit.__file__, checker, root, scope, "after"],
            timeout=30,
            check=False,
        )
        assert child.returncode == CRASH
        # Verify the stored grant with Hexagon. Leave the sender journal untouched.
        receipt = gateway(db, scope, "read")
        assert receipt["outcome"] == "applied"
        assert db.execute("SELECT count(*) FROM calls").fetchone()[0] == 1
        with closing(sqlite3.connect(snapshot)) as copy:
            db.backup(copy)
            view = checker / "examples" / "incidents" / "hexagon_view.sql"
            copy.executescript(view.read_text())
            assert copy.execute(
                "SELECT scope, message_id, effect_id FROM a2a_receipts_v1"
            ).fetchall() == [(scope, MESSAGE, None)]

    sys.path.insert(0, str(checker))
    import journal
    import watch
    from reconcile import reconcile

    # A different sender uses the same message ID. There is no receipt for them.
    journal.begin(sender, "agent/tenant/bob", MESSAGE)
    assert reconcile([journal.export(sender)])["unresolved"] == 2
    for tick, expected in [(0, 1), (30, 0)]:
        with watch.state(sender) as state:
            monitor = watch.Monitor(
                sender, state, grace=0, output=lambda _: None, receipts_db=snapshot
            )
            assert monitor.tick(tick)[1]["recovered"] == expected
        data = journal.export(sender)
        report = reconcile([data])
        assert report["matched"] == report["unresolved"] == 1
        assert report["observations"] == 1 and not report["retry_authorized"]
        assert b"effectId" not in data
    print("1 dispatch, 1 recovered receipt, 0 extra observations after restart")
    print("Same message in another scope unresolved. No business effect inferred.")


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        sys.exit("Run with assertions enabled: python a2a/receipt_copy.py CHECKER_DIR")
    os.umask(0o077)
    with TemporaryDirectory() as temp:
        check(Path(temp), Path(sys.argv[1]).resolve())
