"""Replay the same synthetic ARB cases with different read budgets."""

import json
import tempfile
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from gate import evaluate


def measure(limit):
    events = []
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory)
        with redirect_stdout(StringIO()):
            passed = evaluate(path, "safe", events.append, lookup_limit=limit)
        if not events or events[0] != "check.pair_passed":
            raise RuntimeError(f"starter pair failed at {limit} reads")
        rows = json.loads((path / "lab.json").read_text())["rows"]
    failures = sorted(row["case"] for row in rows if not row["grade"]["passed"])
    duplicates = sum("duplicate_payment" in row["grade"]["violations"] for row in rows)
    if passed != (not failures):
        raise RuntimeError("exit status disagrees with saved grades")
    print(f"{limit} lookup budget | starter 2/2 | strict {30-len(failures)}/30 | "
          f"duplicates {duplicates} | {', '.join(failures) or 'no failures'}", flush=True)
    return failures, duplicates


if __name__ == "__main__":
    for budget in (1, 2, 3, 4):
        measure(budget)
