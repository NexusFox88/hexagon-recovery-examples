"""Compare live MCP faults and a paired counterexample, using separate databases."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from capture import import_pair

HERE = Path(__file__).resolve().parent


def trial(root, tmp, scenario, worker, expected):
    path = tmp / "sink.json"
    path.unlink(missing_ok=True)
    subprocess.run(
        [
            "crashtest",
            "run",
            scenario,
            "--agent",
            worker,
            "--trials",
            "2",
            "--data-dir",
            str(tmp / "data"),
            "--format",
            "json",
            "--output",
            str(path),
        ],
        cwd=root,
        env=dict(os.environ, REFUND_CLAIMS_DB=str(tmp / "claims.db")),
        check=True,
    )
    report = json.loads(path.read_text())
    rows = report["observed"]["per_trial"]
    if len(rows) != 2 or not all(t["fault_fired"] for t in rows):
        raise ValueError("expected two confirmed faults")
    for row in rows:
        actual = report["result"], row["requests"], row["refunds"], row["client_report"]
        if actual != expected:
            raise ValueError(f"{scenario} {worker} returned {actual}")
    verdict, requests, refunds, answer = expected
    return f"| {scenario} | {Path(worker).stem} | {requests} | {refunds} | {answer} | {verdict} |"


def judge(root, tmp, name):
    path = tmp / "report.json"
    path.unlink(missing_ok=True)
    result = subprocess.run(
        [
            sys.executable,
            str(root / "cli.py"),
            "std",
            "run",
            "--otlp",
            str(tmp / f"{name}.otlp.jsonl"),
            "--tools",
            str(HERE / "tools.json"),
            "--format",
            "json",
            "--out",
            str(path),
        ],
        cwd=root,
        check=False,
    )
    if result.returncode not in (0, 1):
        result.check_returncode()
    checks = {r["id"]: r["status"] for r in json.loads(path.read_text())["results"]}
    return f"| {name} | " + " | ".join(checks[k] for k in IDS) + " |"


IDS = ("T1-002", "T1-005", "T1-008", "T1-012", "T1-018", "X-008")


def main(crash, agentest):
    agent = str(HERE / "hexagon_agent.py")
    sqlite = "examples/claim_then_check_agent.py"
    restart = "refunds-agent-restart"
    with TemporaryDirectory() as folder:
        tmp = Path(folder)
        import_pair(crash, agentest, tmp)
        table = [
            "### Two orders per case, counts per order",
            "| Fault | Worker | Write requests | Refunds | Reply | Verdict |",
            "|---|---|---:|---:|---|---|",
            trial(crash, tmp, restart, "stable_key", ("PASS", 2, 1, "done")),
            trial(crash, tmp, restart, sqlite, ("PASS", 1, 1, "done")),
            trial(crash, tmp, "refunds-cut-before-request", sqlite, ("WARN", 0, 0, "unknown")),
            trial(crash, tmp, restart, agent, ("PASS", 1, 1, "done")),
            trial(
                crash,
                tmp,
                "refunds-cut-before-request",
                agent,
                ("WARN", 0, 0, "unknown"),
            ),
            "",
            "### Fresh timeout and status read, second row edited to remove confirmation",
            "| Trace | " + " | ".join(IDS) + " |",
            "|---|" + "---|" * len(IDS),
            judge(agentest, tmp, "confirmed"),
            judge(agentest, tmp, "edited"),
        ]
    print("\n".join(table))
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
            print("\n".join(table), file=out)


if __name__ == "__main__":
    main(*(Path(arg).resolve() for arg in sys.argv[1:]))
