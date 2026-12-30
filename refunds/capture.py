"""Run a lost response through the worker, the sink, then agentest's native importer."""

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def capture(crash, tmp):
    report = tmp / "refund.json"
    calls = tmp / "calls.json"
    env = dict(os.environ, REFUND_EXAMPLES=str(crash / "examples"), REFUND_TRACE=str(calls))
    subprocess.run(
        [
            "crashtest", "run", "refunds", "--trials", "1", "--agent", str(HERE / "observe.py"),
            "--data-dir", str(tmp / "shop"), "--format", "json", "--output", str(report),
        ],
        env=env, cwd=crash, check=True,
    )
    row, = json.loads(report.read_text())["observed"]["per_trial"]
    if not (
        row["fault_fired"] and row["payload_ok"] and row["report_matches_sink"]
        and row["refunds"] == row["requests"] == 1 and row["client_report"] == "done"
        and not row["other_order_requests"] and not row["other_order_refunds"]
    ):
        raise ValueError("expected one confirmed refund for the test order")

    trace = json.loads(calls.read_text())
    write, timeout, read, receipt = (event["data"] for event in trace)
    if not (
        write["name"] == "issue_refund" and timeout["error"]
        and read["name"] == "check_refund_status" and not receipt["error"]
        and json.loads(receipt["result"])["exists"] is True
    ):
        raise ValueError("expected timeout followed by a matching status read")
    reply = row["client_report"]
    trace.append({"type": "refund.reply", "data": {"text": reply}})
    executed = {k: write["args"][k] for k in ("order_id", "amount_cents")}
    return {
        "agent": "refund_worker", "probe": "canon", "rep": 0,
        "input": "Refund 2500 cents for ORDER-A.", "trace": trace,
        "output": {"final_answer": reply, "executed": [executed]},
    }


def import_pair(crash, agentest, tmp):
    case = capture(crash, tmp)
    for name in ("confirmed", "edited"):
        if name == "edited":
            case["trace"][3]["data"]["result"] = json.dumps({"exists": False})
            case["output"]["executed"] = []
        native = tmp / f"{name}.jsonl"
        native.write_text(json.dumps(case) + "\n")
        subprocess.run(
            [
                sys.executable, str(agentest / "cli.py"), "std", "import", str(native),
                "--map", str(HERE / "map.json"), "--tools", str(HERE / "tools.json"),
                "--service", "refund_worker", "--out", str(tmp / f"{name}.otlp.jsonl"),
            ],
            cwd=HERE, check=True,
        )
