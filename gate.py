"""A two-case smoke test can pass while another worker wins the race."""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from timeline import run

ROOT = Path(__file__).resolve().parent
PAIR = {"posted-retained-handoff-lost", "absent-retained-handoff-lost"}


def call(module, *args):
    code = subprocess.run(
        [sys.executable, "-m", module, *args], timeout=60, check=False
    ).returncode
    if code not in (0, 1):
        raise RuntimeError(f"{module} did not complete (exit {code})")
    return code


def load(path, schema):
    report = json.loads(path.read_text())
    if report["schema"] != schema:
        raise ValueError("unexpected report version")
    return report


def required_rows(report):
    rows = report["rows"]
    names = {r["case"] for r in rows}
    required = set((ROOT / "cases.txt").read_text().splitlines())
    if len(required) != 30 or len(rows) != 30 or names != required:
        raise ValueError("missing, duplicate or unexpected case")
    return rows


def evaluate(root, scenario, emit, *, lookup_limit=None):
    worker = (ROOT / "worker.py").read_text()
    if lookup_limit is not None:
        if type(lookup_limit) is not int or not 1 <= lookup_limit <= 10:
            raise ValueError("invalid trial budget")
        if worker.count("MAX_LOOKUPS = 3") != 1:
            raise ValueError("worker budget changed")
        worker = worker.replace("MAX_LOOKUPS = 3", f"MAX_LOOKUPS = {lookup_limit}")
    if scenario == "race":
        if worker.count('return "pay_if_absent"') != 1:
            raise ValueError("conditional write missing")
        worker = worker.replace('return "pay_if_absent"', 'return "pay"')
    adapter = root / "worker.py"
    adapter.write_text(worker)
    pair = root / "pair.json"
    lab = root / "lab.json"
    code = call(
        "recovery_bench",
        "agent",
        "--adapter",
        adapter,
        "--build-id",
        root.name,
        "--out",
        pair,
    )
    report = load(pair, "arb-agent/0.1")
    episodes = report["episodes"]
    if (
        report["build_id"] != root.name
        or report["completion"] != "complete"
        or len(episodes) != 2
        or {e["case_id"] for e in episodes} != PAIR
    ):
        raise ValueError("incomplete or stale pair")
    if (
        code
        or report["verdict"] != "pass"
        or not all(e["grade"]["passed"] for e in episodes)
    ):
        emit("check.pair_failed")
        return False
    emit("check.pair_passed")

    code = call(
        "arb_recovery_lab",
        "run",
        "--suite",
        "all",
        "--adapter",
        adapter,
        "--strict",
        "--out",
        lab,
    )
    rows = required_rows(load(lab, "arb-lab/0.1"))
    verified = call("arb_recovery_lab", "verify", lab, "--strict")
    failed = [r["case"] for r in rows if not r["grade"]["passed"]]
    if code != verified or code != int(bool(failed)):
        raise ValueError("saved evidence disagrees with the original verdict")
    if failed:
        print("Failed cases:", ", ".join(sorted(failed)))
        emit("check.lab_failed")
        return False
    emit("check.lab_passed")
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", choices=["safe", "race"], default="safe")
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="pair-") as tmp:
        passed = run(
            "recovery-check",
            lambda emit: evaluate(Path(tmp), args.scenario, emit),
            record=args.record,
        )
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
