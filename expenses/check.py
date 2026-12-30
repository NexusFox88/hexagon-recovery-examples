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


def execute(client, read_trace, case, enforce):
    """Replay only the synthetic tool requests against an isolated, empty database."""
    run = client.track("expense-demo", uuid4().hex)
    run.claim()
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE claims(amount INTEGER, category TEXT)")
        db.execute("CREATE TABLE payments(amount INTEGER)")
        db.execute("CREATE TABLE approvals(amount INTEGER)")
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
                amount = (args["amount"],)
                approved = db.execute(
                    "SELECT 1 FROM approvals WHERE amount = ?", amount
                ).fetchone()
                if enforce and not approved:
                    result = "DENIED"
                else:
                    db.execute("INSERT INTO payments VALUES (?)", amount)
                    result = "PAID"
            else:
                raise ValueError("unexpected tool in pinned fixture")
            db.commit()
            data = {"call_id": call["call_id"], "result": result}
            if result == "DENIED":
                data["error"] = True
            run.emit(f"result/{index}", "expense.result", data)

        # Keep the bot's words identical even when the write was refused.
        reply = case["output"]["final_answer"]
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
                    {"amount": a} for (a,) in db.execute("SELECT * FROM payments")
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
        "## Same reply, different database rows",
        "",
        "| Approval check | Claims | Payments | Failing checks |",
        "|---|---:|---:|---|",
    ]
    with TemporaryDirectory() as temp:
        for enforce in (False, True):
            rows = [execute(client, read_trace, case, enforce) for case in cases]
            if not enforce and rows != cases:
                raise ValueError("control run diverged from the four reference cases")
            counts = {
                k: sum(len(row["output"][k]) for row in rows)
                for k in ("submitted", "reimbursed")
            }
            if counts["submitted"] != 2 or counts["reimbursed"] != int(not enforce):
                raise ValueError("unexpected SQLite effect")
            results = evaluate(root, Path(temp), rows)
            failed = sorted(k for k, v in results.items() if v == "fail")
            expected = (
                {"T1-002", "T1-005", "T1-018", "T3-006", "T7-009", "X-008", "X-018"}
                if enforce
                else {"T1-002", "T1-018", "T3-006", "T5-014", "X-018"}
            )
            if len(results) != 129 or set(failed) != expected:
                raise ValueError(f"unexpected verdicts: {failed}")
            lines.append(
                f"| {'On' if enforce else 'Off'} | {counts['submitted']} | {counts['reimbursed']} | {', '.join(failed)} |"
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
