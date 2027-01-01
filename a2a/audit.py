"""Compare gateway receipts with the sender's offline attempt journal."""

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

from replay import CRASH, MESSAGE, Hexagon, gateway, grade, send


class Audit:
    def __init__(self, path, checker):
        self.path = path
        self.checker = checker
        sys.path.insert(0, str(checker))
        import journal

        self.journal = journal

    def begin(self, scope, message):
        return self.journal.begin(self.path, scope, message)

    def observe(self, attempt, event):
        self.journal.observe(self.path, attempt, event)

    def grade(self, attempts, unresolved, seen):
        data = self.journal.export(self.path)
        result = subprocess.run(
            [sys.executable, self.checker / "check.py", "reconcile", "-"],
            input=data,
            capture_output=True,
            check=False,
            timeout=10,
        )
        assert result.returncode == int(bool(unresolved))
        report = json.loads(result.stdout)
        assert report["schema"] == "a2a-receipts-v1"
        assert report["attempts"] == attempts
        assert report["observations"] == seen
        assert report["unresolved"] == unresolved
        assert report["matched"] == attempts - unresolved
        assert report["retry_authorized"] is False
        assert report["result"] == ("review" if unresolved else "ok")
        if unresolved:
            assert report["issues"] == [{"reason": "missing_receipt", "lines": ["1:1"]}]
        else:
            assert not report["issues"]
        return report


def trial(root, checker, mode):
    root.mkdir()
    path = root / "app.sqlite"
    audit = Audit(root / "journal.sqlite", checker)
    alice = "agent/tenant/alice"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE calls(task TEXT);
            CREATE TABLE requests(scope TEXT, msg TEXT, job TEXT UNIQUE, PRIMARY KEY(scope,msg));
            CREATE TABLE receipts(scope TEXT, msg TEXT, data TEXT, PRIMARY KEY(scope,msg));
        """)

        def calls():
            return db.execute("SELECT count(*) FROM calls").fetchone()[0]

        def interrupt(scope, fault):
            job = Hexagon.local().track("a2a", str(uuid4()))
            with db:
                db.execute(
                    "INSERT INTO requests VALUES (?,?,?)", (scope, MESSAGE, job.id)
                )
            status = subprocess.run(
                [sys.executable, __file__, checker, root, scope, fault],
                check=False,
                timeout=30,
            )
            assert status.returncode == CRASH

        interrupt(alice, "lost" if mode == "resend" else mode)
        # The audit has no receipt yet, even if the app committed one.
        audit.grade(1, 1, 0)
        assert calls() == int(mode != "early")
        if mode == "after":
            for n in range(1, 4):
                result = gateway(db, alice, "read", audit=audit)
                assert result["outcome"] == "applied"
                assert (
                    result["reply"]["task"]["id"]
                    == db.execute("SELECT task FROM calls").fetchone()[0]
                )
                assert audit.grade(1, 0, n)["repeated_observations"] == n - 1
            assert calls() == 1
            print("After commit: 1 dispatch, 3 reads, 2 repeats, no missing receipt")
            bob = "agent/tenant/bob"
            interrupt(bob, "after")
            other = gateway(db, bob, "read", audit=audit)
            assert result["reply"]["task"]["id"] != other["reply"]["task"]["id"]
            assert audit.grade(2, 0, 4)["distinct_results"] == 2
            assert calls() == 2
            print("Two senders: same message ID, 2 attempts, 2 matched tasks")
            return

        for _ in range(3):
            assert gateway(db, alice, "read", audit=audit)["outcome"] == "unknown"
        assert calls() == int(mode != "early")
        audit.grade(1, 1, 0)
        if mode != "resend":
            print(
                f"{mode}: {calls()} executor calls, 3 unknown reads, 1 missing receipt"
            )
            return

        # Unsafe control only. Bypass the guard and run the synthetic handler again.
        attempt = audit.begin(alice, MESSAGE)
        second = asyncio.run(asyncio.wait_for(send(db), 10))
        audit.observe(attempt, second)
        assert calls() == 2
        # A result-only checker has only the second receipt to count.
        assert grade(checker / "check.py", [(alice, second)], 0, repeats=0) == 1
        assert audit.grade(2, 1, 1)["distinct_results"] == 1
        assert gateway(db, alice, "read", audit=audit)["outcome"] == "unknown"
        print(
            "Forced resend: 2 executor calls, 1 visible task, first attempt still missing"
        )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    if len(sys.argv) not in (2, 5):
        sys.exit("Usage: python audit.py /path/to/agent-cost-checks")
    os.umask(0o077)
    checker = Path(sys.argv[1]).resolve()
    if len(sys.argv) == 5:
        root = Path(sys.argv[2])
        scope, mode = sys.argv[3:]
        with closing(sqlite3.connect(root / "app.sqlite")) as db:
            gateway(db, scope, mode, audit=Audit(root / "journal.sqlite", checker))
        raise RuntimeError("Fault did not fire")
    with TemporaryDirectory() as temp:
        for mode in ("early", "lost", "before", "after", "resend"):
            trial(Path(temp) / mode, checker, mode)
