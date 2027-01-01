"""Run with python test_late_order.py. One temporary shop per test."""

import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4


class Shop:
    """A request can sit in the shop's queue after the client times out."""

    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS queue (
                    attempt TEXT PRIMARY KEY, cents INTEGER, binding TEXT, decision TEXT
                );
                CREATE TABLE IF NOT EXISTS orders (
                    id INTEGER PRIMARY KEY, attempt TEXT, cents INTEGER
                );
            """)

    def enqueue(self, attempt, cents, binding=None):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "INSERT INTO queue VALUES (?, ?, ?, NULL)",
                (attempt, cents, json.dumps(binding or {})),
            )

    def lookup(self, attempt, cents):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            row = db.execute(
                "SELECT cents, decision FROM queue WHERE attempt = ?", (attempt,)
            ).fetchone()
        if row is None:
            return None
        if row[0] != cents:
            raise ValueError("amount changed")
        return json.loads(row[1]) if row[1] else None

    def settle(self, attempt, *, cancel=False):
        # Both the delayed writer and cancellation must go through this transaction.
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            cents, binding, decision = db.execute(
                "SELECT cents, binding, decision FROM queue WHERE attempt = ?",
                (attempt,),
            ).fetchone()
            if decision:
                return json.loads(decision)
            order_id = None
            if not cancel:
                order_id = db.execute(
                    "INSERT INTO orders(attempt, cents) VALUES (?, ?)", (attempt, cents)
                ).lastrowid
            receipt = dict(
                json.loads(binding),
                receipt_id=str(uuid4()),
                stop_id=str(uuid4()),
                outcome="not_applied" if cancel else "applied",
                reply=order_id,
            )
            db.execute(
                "UPDATE queue SET decision = ? WHERE attempt = ?",
                (json.dumps(receipt), attempt),
            )
            return receipt

    def orders(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute(
                "SELECT id, attempt, cents FROM orders ORDER BY id"
            ).fetchall()


class DelayedOrder(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.shop = Shop(Path(tmp.name) / "shop.sqlite")
        self.shop.enqueue("A", 500)
        # No response or order yet. The queued request is still executable.
        self.assertIsNone(self.shop.lookup("A", 500))
        self.assertEqual(self.shop.orders(), [])

    def test_retry_on_empty_creates_two_orders(self):
        self.shop.enqueue("retry", 500)
        self.shop.settle("retry")
        self.shop.settle("A")
        self.assertEqual(self.shop.orders(), [(1, "retry", 500), (2, "A", 500)])

    def test_writer_wins_so_cancel_returns_original_receipt(self):
        saved = self.shop.settle("A")
        self.assertEqual(Shop(self.shop.path).settle("A", cancel=True), saved)
        self.assertEqual(self.shop.lookup("A", 500)["reply"], 1)
        self.assertEqual(self.shop.orders(), [(1, "A", 500)])

    def test_cancel_wins_even_if_worker_returns_after_replacement(self):
        stopped = self.shop.settle("A", cancel=True)
        self.assertEqual(stopped["outcome"], "not_applied")
        self.shop.enqueue("B", 500)  # independently authorized replacement
        self.assertEqual(self.shop.settle("B")["reply"], 1)
        self.assertEqual(Shop(self.shop.path).settle("A"), stopped)
        self.assertEqual(self.shop.orders(), [(1, "B", 500)])

    def test_changed_payload_never_inherits_an_old_decision(self):
        for cancel in (False, True):
            key = str(cancel)
            self.shop.enqueue(key, 500)
            self.shop.settle(key, cancel=cancel)
            with self.assertRaises(ValueError):
                self.shop.lookup(key, 501)


if __name__ == "__main__":
    unittest.main(verbosity=2)
