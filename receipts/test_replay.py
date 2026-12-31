"""A malformed shop summary must never reach the control plane."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock

from replay import read, record

ROWS = [
    {"case": "normal", "decision": "defer", "reply": "success", "committed": True},
    {"case": "over_limit", "decision": "deny", "reply": "error", "committed": False},
    {"case": "late", "decision": "defer", "reply": "error", "committed": True},
]


class Receipts(TestCase):
    def test_reject_invalid_input_before_creating_a_run(self):
        client = Mock()
        for change in (
            {"amount": 2500},
            {"case": "late"},
            {"committed": 1},
            {"reply": "raw"},
        ):
            rows = deepcopy(ROWS)
            rows[0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                record(client, rows)
        client.track.assert_not_called()

    def test_reject_unrelated_or_unfinished_runs(self):
        client = Mock()
        for executor, state in [("other", "completed"), ("refund-demo", "running")]:
            client.external_run.return_value = {"executor": executor, "state": state}
            with self.assertRaises(ValueError):
                read(client, "run")
        client.external_events.assert_not_called()

    def test_missing_or_duplicate_receipts_are_incomplete(self):
        client = Mock()
        client.external_run.return_value = {
            "executor": "refund-demo",
            "state": "completed",
        }
        for rows in [ROWS[:-1], ROWS + ROWS[:1], [ROWS[0], ROWS[0], ROWS[2]]]:
            client.external_events.return_value = {
                "events": [{"type": "refund.outcome", "data": row} for row in rows]
            }
            with self.assertRaises(ValueError):
                read(client, "run")
