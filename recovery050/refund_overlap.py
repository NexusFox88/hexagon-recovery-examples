"""Ask Agent Recovery Bench to grade the same racing SQLite writer twice."""

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

BENCH = Path("bench").resolve()
RACING = BENCH / "arb_recovery_lab/examples/refund_tool_racing.py"
GUARDED = Path(__file__).resolve().with_name("refund_adapter.py")


def run(adapter):
    with TemporaryDirectory() as root:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "recovery_bench",
                "tools",
                "check",
                str(adapter),
                "--yes",
                "--out",
                "evidence.json",
            ],
            env=dict(os.environ, PYTHONPATH=str(BENCH)),
            check=False,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=90,
        )
        path = Path(root) / "evidence.json"
        if not path.exists():
            raise RuntimeError(f"ARB did not produce evidence for {adapter.name}")
        evidence = json.loads(path.read_text())
        checks = {c["check"]: c for c in evidence["checks"]}
        assert result.returncode == evidence["exit_code"]
        assert not evidence["stopped"] and evidence["refund_calls"] == 15
        assert checks["T01"]["observed_refunds"] == [1]
        assert checks["T03"]["observed_refunds"] == [2]
        assert checks["T01"]["status"] == checks["T03"]["status"] == "ok"
        overlap = checks["T06"]
        counts = overlap["observed_refunds"]
        rule = evidence["agent_rule"]["name"]
        print(
            adapter.name,
            "T01=1 T03=2 T06=",
            counts,
            "overlaps",
            overlap["overlaps"],
            "of 5, ARB exit",
            result.returncode,
            rule,
            flush=True,
        )
        assert overlap["overlaps"] == 5
        if adapter == RACING:
            assert counts == [2] * 5 and result.returncode == 1
            assert rule == "ask a person" and evidence["actual_refunds"] == 14
        else:
            assert counts == [1] * 5 and result.returncode == 3
            assert rule == "look first" and evidence["actual_refunds"] == 9
            assert overlap["status"] == "ok" and not evidence["lookup_tested"]
            assert (
                evidence["not_tested"] == ["T02", "T07"]
                and not evidence["safe_because"]
            )
            with closing(sqlite3.connect(Path(root) / "arb-refund-demo.sqlite")) as db:
                attempts = db.execute("SELECT ref, key, cents FROM attempts").fetchall()
                rows = db.execute("SELECT ref, key, cents FROM ledger").fetchall()
            assert len(attempts) == len(set(attempts)) == 9
            assert sorted(attempts) == sorted(rows)
            print(
                "9 dispatches and 9 refunds. The ARB grader skips restart and delayed commit."
            )


if __name__ == "__main__":
    if not __debug__ or not os.environ.get("HEXAGON_DATA_DIR") or not RACING.is_file():
        sys.exit(
            "Run python3 recovery050/trial.py payment from the examples repository."
        )
    run(RACING)
    run(GUARDED)
