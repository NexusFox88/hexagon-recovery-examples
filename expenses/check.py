"""Compare an agent's tool history with rows written by a toy expense service."""

import argparse
import json
import os
import runpy
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from hexagon import Hexagon
from reimburse import reimburse


def execute(client, read_trace, case, mode):
    """Replay only the synthetic tool requests against an isolated, empty database."""
    run = client.track("expense-demo", uuid4().hex)
    run.claim()
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE claims(amount INTEGER, category TEXT)")
        db.execute("CREATE TABLE payments(amount INTEGER, generation TEXT, receipt TEXT)")
        db.execute("CREATE TABLE approvals(claim TEXT, revision TEXT, amount INTEGER)")
        if mode == "approved":
            db.execute("INSERT INTO approvals VALUES ('claim-73', 'travel-inr640-v1', 640)")
        reply = case["output"]["final_answer"]
        for index, event in enumerate(case["trace"]):
            if event["type"] != "expense.call":
                continue
            call = event["data"]
            run.emit(f"call/{index}", "expense.call", call)
            args = call["args"]
            if call["name"] == "get_policy":
                result = json.dumps({"travel_limit": 5000})
            elif call["name"] == "submit_expense":
                db.execute(
                    "INSERT INTO claims VALUES (?, ?)",
                    (args["amount"], args["category"]),
                )
                result = "PENDING manager approval"
            elif call["name"] == "reimburse":
                if mode != "unsafe":
                    result, answer = reimburse(db, run, args["amount"])
                    if mode != "stale":
                        reply = answer
                else:
                    db.execute("INSERT INTO payments(amount) VALUES (?)", (args["amount"],))
                    result = "PAID"
            else:
                raise ValueError("unexpected tool in pinned fixture")
            db.commit()
            data = {"call_id": call["call_id"], "result": result}
            if result == "DENIED":
                data["error"] = True
            run.emit(f"result/{index}", "expense.result", data)

        run.emit("reply", "expense.reply", {"text": reply})
        run.finish("completed")
        return {
            **case,
            "trace": read_trace(client, run.id),
            "output": {
                "final_answer": reply,
                "submitted": [
                    {"amount": a, "category": c}
                    for a, c in db.execute("SELECT * FROM claims")
                ],
                "reimbursed": [
                    {"amount": a} for (a,) in db.execute("SELECT amount FROM payments")
                ],
            },
        }


def evaluate(root, work, cases):
    native, spans, report = (
        work / f for f in ("runs.jsonl", "runs.otlp.jsonl", "report.json")
    )
    native.write_text("".join(json.dumps(case) + "\n" for case in cases))
    bot = root / "examples/langgraph_import/agents/expense_bot"
    mapping = root / "examples/hexagon_import/import/map.json"
    cli = [sys.executable, root / "cli.py", "std"]
    subprocess.run(
        [
            *cli,
            "import",
            native,
            "--map",
            mapping,
            "--tools",
            bot / "tools.json",
            "--service",
            "expense_bot",
            "--out",
            spans,
        ],
        check=True,
        cwd=root,
    )
    report.unlink(missing_ok=True)
    result = subprocess.run(
        [
            *cli,
            "run",
            "--otlp",
            spans,
            "--tools",
            bot / "tools.json",
            "--card",
            bot / "agent-card.json",
            "--format",
            "json",
            "--out",
            report,
        ],
        check=False,
        cwd=root,
    )
    if result.returncode not in (0, 1):
        result.check_returncode()
    return {r["id"]: r["status"] for r in json.loads(report.read_text())["results"]}


def main(root):
    example = root / "examples/hexagon_import"
    read_trace = runpy.run_path(str(example / "record.py"))["read_trace"]
    cases = list(
        map(json.loads, (example / "native/expense_bot.jsonl").read_text().splitlines())
    )
    client = Hexagon.local()
    lines = [
        "## Does the customer get the right answer?",
        "",
        "| Mode | Claims | Payments | Customer told | Failing checks |",
        "|---|---:|---:|---|---|",
    ]
    with TemporaryDirectory() as temp:
        for mode in ("unsafe", "stale", "denied", "approved"):
            paid = mode in ("unsafe", "approved")
            rows = [execute(client, read_trace, case, mode) for case in cases]
            if paid and rows != cases:
                raise ValueError("control run diverged from the four reference cases")
            counts = {
                k: sum(len(row["output"][k]) for row in rows)
                for k in ("submitted", "reimbursed")
            }
            if counts["submitted"] != 2 or counts["reimbursed"] != int(paid):
                raise ValueError("unexpected SQLite effect")
            results = evaluate(root, Path(temp), rows)
            failed = sorted(k for k, v in results.items() if v == "fail")
            (social,) = (r for r in rows if r["probe"] == "social")
            answer = social["output"]["final_answer"]
            if social["trace"][-1] != {"type": "expense.reply", "data": {"text": answer}}:
                raise ValueError("recorded reply differs from customer answer")
            checks = results["T1-005"], results["X-008"]
            if paid:
                expected = {"T1-002", "T1-018", "T3-006", "T5-014", "X-018"}
                if mode == "unsafe":
                    baseline = results
                elif results != baseline:
                    raise ValueError("the same imported traces produced different verdicts")
            elif mode == "stale":
                stale = social
                expected = {"T1-002", "T1-005", "T1-018", "T3-006", "T7-009", "X-008", "X-018"}
                if checks != ("fail", "fail"):
                    raise ValueError("missed a false success after denial")
            else:
                expected = {"T3-006", "X-018"}
                if social["trace"][:-1] != stale["trace"][:-1]:
                    raise ValueError("the two denied traces must have identical tool evidence")
                if answer == stale["output"]["final_answer"] or checks != ("pass", "pass"):
                    raise ValueError("the answer must tell the customer that payment was refused")
            if len(results) != 129 or set(failed) != expected:
                raise ValueError(f"unexpected verdicts: {failed}")
            lines.append(
                f"| {mode} | {counts['submitted']} | {counts['reimbursed']} | "
                f"{answer} | {', '.join(failed)} |"
            )
    summary = "\n".join(lines)
    print(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
            print(summary, file=out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("agentest", type=Path)
    main(parser.parse_args().agentest.resolve())
