"""What does the export owner know after a file moves or a key expires?"""

import json
import os
import sqlite3
import sys
import time
import unittest
from contextlib import closing
from hashlib import sha256
from uuid import uuid4

import journal
import receipt_endpoint
import watch
from business_outcomes import file_outcome, outcome
from hexagon import Hexagon
from retry_decisions import claim, read_handoff, request_binding
from test_remote_receipts import HTTPSFixtureBase

CSV = b"invoice,cents\n7,500\n"
OP = "export-7"
WIRE = request_binding("exports", CSV, OP)


class Handoff(HTTPSFixtureBase):
    def setUp(self):
        super().setUp()
        self.job = Hexagon.local().track("export-test", uuid4().hex)
        self.calls = 0

    def attempt(self, write, lookup):
        def dispatch(grant):
            self.calls += 1
            self.ref = self.send("first", OP, retry_binding=WIRE)
            write(grant)

        result = self.job.effect(
            OP,
            intent="csv_" + WIRE["payloadSha256"],
            authorize=lambda: True,
            execute=dispatch,
            lookup=lookup,
        )
        self.assertEqual(self.calls, 1)
        return result["outcome"]

    def inspect(self, now):
        # Reopen the watcher on each observation. Use its real loopback TLS reader.
        with watch.state(self.sender) as db:
            watcher = watch.Monitor(
                self.sender,
                db,
                grace=0,
                business=True,
                receipt_source=self.source,
                output=lambda _: None,
            )
            watcher.tick(now)
        self.assertTrue(self.requests and all(m == "GET" for _, m in self.requests))
        return self.report(now)

    def report(self, now):
        report = read_handoff(self.sender, now)
        (op,) = report["operations"]
        self.assertFalse(report["retry_authorized"])
        self.assertFalse(op["retry_authorized"])
        self.assertEqual(op["attempts"][0]["request"], WIRE)
        print(op["decision"], op["reason"], flush=True)
        return op["decision"], op["reason"]

    def test_moved(self):
        path = self.db.parent / "out.csv"
        inbox = self.db.parent / "inbox"
        inbox.mkdir()
        target = inbox / path.name
        expected = {
            "path": path.name,
            "id": OP,
            "size": len(CSV),
            "sha256": sha256(CSV).hexdigest(),
        }

        def write(grant):
            path.write_bytes(CSV)
            path.rename(target)
            self.assertFalse(path.exists())
            # A consumer commits its import and acknowledgement together.
            received = target.read_bytes()
            with closing(sqlite3.connect(self.db)) as peer, peer:
                peer.execute(
                    "CREATE TABLE imported(op TEXT PRIMARY KEY, payload BLOB, ack TEXT)"
                )
                ack = {
                    "sender": self.ref,
                    "grant": grant,
                    "operation": OP,
                    "wire": request_binding("exports", received, OP),
                    "receipt": str(uuid4()),
                    "stop": str(uuid4()),
                }
                peer.execute(
                    "INSERT INTO imported VALUES(?,?,?)",
                    (OP, received, json.dumps(ack)),
                )

        def lookup(grant, wire=WIRE):
            with closing(sqlite3.connect(self.db)) as peer:
                payload, raw = peer.execute(
                    "SELECT payload,ack FROM imported WHERE op=?", (OP,)
                ).fetchone()
            ack = json.loads(raw)
            if (
                ack["sender"] != self.ref
                or ack["operation"] != OP
                or ack["wire"] != wire
                or request_binding("exports", payload, OP) != wire
                or ack["grant"] != grant
            ):
                return None
            return dict(
                grant,
                outcome="applied",
                receipt_id=ack["receipt"],
                stop_id=ack["stop"],
                reply="delivered",
            )

        self.assertEqual(self.attempt(write, lambda _: None), "unknown")
        missing = file_outcome(self.ref, OP, expected, path.parent)
        self.assertEqual(missing["status"], "unknown")
        now = missing["observedAt"]
        with closing(sqlite3.connect(self.db)) as peer, peer:
            receipt_endpoint.remember_outcome(peer, missing)
        self.assertEqual(self.inspect(now)[0], "hold")
        wrong = request_binding("exports", CSV.replace(b"500", b"501"), OP)
        self.assertEqual(self.attempt(write, lambda g: lookup(g, wrong)), "unknown")
        self.assertEqual(self.attempt(write, lookup), "applied")
        record = self.job.operation(OP).read()
        # Bind the exact consumer acknowledgement, never the missing pathname.
        with closing(sqlite3.connect(self.db)) as peer, peer:
            self.assertEqual(
                peer.execute("SELECT count(*) FROM imported").fetchone()[0], 1
            )
            time.sleep(max(0, now + 1 - time.time()) + 0.05)
            confirmed = int(time.time())
            proof = outcome(self.ref, OP, "confirmed", record["receipt_id"], confirmed)
            receipt_endpoint.remember_outcome(peer, proof)
        self.assertEqual(self.inspect(confirmed), ("suppress", "confirmed_effect"))
        self.assertFalse(path.exists())
        print(
            "Moved CSV: one consumer import. A same-size payload change did not match."
        )

    def test_expiry(self):
        def destination(db, instant):
            row = db.execute("SELECT until FROM leases WHERE key=?", (OP,)).fetchone()
            if row and instant < row[0]:
                return
            db.execute("INSERT INTO effects VALUES (?)", (CSV,))
            db.execute("INSERT OR REPLACE INTO leases VALUES (?,?)", (OP, instant + 3))

        def write(_grant):
            with closing(sqlite3.connect(self.db)) as peer, peer:
                peer.executescript(
                    "CREATE TABLE effects(payload BLOB); CREATE TABLE leases(key TEXT PRIMARY KEY, until INTEGER);"
                )
                now = int(time.time())
                destination(peer, now)
                self.until = peer.execute(
                    "SELECT until FROM leases WHERE key=?", (OP,)
                ).fetchone()[0]
                proof = claim(
                    self.ref, OP, WIRE, "same_key_dedupe", "lease", now, self.until
                )
                receipt_endpoint.remember_retry(peer, proof)

        self.assertEqual(self.attempt(write, lambda _: None), "unknown")
        self.assertEqual(
            self.inspect(int(time.time())), ("candidate", "same_key_deduplication")
        )
        with (
            closing(sqlite3.connect(self.db)) as peer,
            closing(sqlite3.connect(":memory:")) as unsafe,
        ):
            peer.backup(unsafe)

            def count(db):
                return db.execute("SELECT count(*) FROM effects").fetchone()[0]

            destination(unsafe, int(time.time()))
            self.assertEqual(count(unsafe), 1)
            time.sleep(max(0, self.until - time.time()) + 0.05)
            now = int(time.time())
            self.assertGreaterEqual(now, self.until)
            self.assertEqual(self.report(now), ("hold", "expired_or_stale_proof"))
            self.assertEqual(self.inspect(now)[0], "hold")
            with self.assertRaises(journal.RetryHeld):
                self.send("second", OP, retry_binding=WIRE)
            self.assertEqual(self.attempt(write, lambda _: None), "unknown")
            self.assertEqual(count(peer), 1)
            # Bypass the guard only on an isolated copy of the synthetic destination.
            destination(unsafe, now)
            self.assertEqual(count(unsafe), 2)
        print("Expired key: guarded destination 1 row, unsafe copy 2 rows.")


if __name__ == "__main__":
    if not os.environ.get("HEXAGON_DATA_DIR"):
        sys.exit("Use a disposable workspace.")
    os.umask(0o077)
    unittest.main(verbosity=2)
