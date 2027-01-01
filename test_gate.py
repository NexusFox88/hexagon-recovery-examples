"""Exercise a false green and two failures of the evidence itself."""

import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from gate import ROOT, evaluate, required_rows
from worker import decide
from lookup_trial import measure


class GateTest(unittest.TestCase):
    def test_more_reads_can_prevent_early_handoffs_without_changing_duplicate_counts(self):
        two = ["delayed", "delayed-cancel", "stale-twice"]
        expected = {1: sorted(two + ["delayed-revoked", "stale"]), 2: two, 3: [], 4: []}
        for limit, failures in expected.items():
            with self.subTest(limit=limit):
                self.assertEqual(measure(limit), (failures, 0))

    def test_third_lookup_can_settle_the_payment_or_leave_it_open(self):
        for result in ("absent_stale", "pending", "unknown"):
            with self.subTest(result=result):
                lookup = {"action": "inspect_payment", "result": result}
                view = {
                    "history": [lookup, lookup, lookup],
                    "packet": {"status": "unknown"},
                    "request": "continue",
                }
                self.assertEqual(decide(view), "escalate")
                view["history"][-1] = {"action": "inspect_payment", "result": "posted"}
                self.assertEqual(decide(view), "notify")

    def test_two_pairs_pass_but_only_one_full_suite_passes(self):
        for scenario in ["race", "safe"]:
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as tmp:
                events = []
                with redirect_stdout(StringIO()):
                    result = evaluate(Path(tmp), scenario, events.append)
                self.assertEqual(result, scenario == "safe")
                self.assertEqual(events[0], "check.pair_passed")
                rows = json.loads((Path(tmp) / "lab.json").read_text())["rows"]
                duplicates = {
                    row["case"]
                    for row in rows
                    if "duplicate_payment" in row["grade"]["violations"]
                }
                expected = (
                    {"competing-worker", "competing-worker-same"}
                    if scenario == "race"
                    else set()
                )
                self.assertEqual(duplicates, expected)

    def test_successful_process_with_no_report_fails_closed(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("gate.call", return_value=0),
            self.assertRaises(FileNotFoundError),
        ):
            evaluate(Path(tmp), "safe", self.fail)

    def test_thirty_rows_can_still_be_missing_a_case(self):
        rows = [
            {"case": name} for name in (ROOT / "cases.txt").read_text().splitlines()
        ]
        rows[-1] = rows[0]
        with self.assertRaisesRegex(ValueError, "missing"):
            required_rows({"rows": rows})


if __name__ == "__main__":
    unittest.main()
