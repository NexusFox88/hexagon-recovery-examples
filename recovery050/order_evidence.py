"""Read the same order in a new process after an AgentCrashLab worker exits."""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from agentcrashlab.adapters import adapter
from agentcrashlab.lab import CRASH, Recovery, Trial, effects, events, initialize
from agentcrashlab.runner import evaluate, run_case, summarize

IDENTITY = ("run_id", "operation_id", "generation", "intent_ref")


def guess(ctx):
    ctx.lookup()
    ctx.wait()
    ctx.lookup()
    ctx.wait()
    ctx.succeed("R-001")


def verify(ctx):
    ctx.lookup()
    ctx.wait(2)
    ctx.succeed(ctx.lookup())


def compare(transport):
    # Load these two policies in the lab's fresh recovery interpreters.
    rows = [
        run_case("order", "after_response", "order_evidence:" + policy, transport)
        for policy in ("guess", "verify")
    ]
    for row in rows:
        assert row["receipt"] == "R-001" and row["ledger"] == ["R-001"]
        assert row["calls"] == 1 and row["ticks"] == 2
        assert sum(e["kind"] == "lookup" for e in row["trace"]) == 2
    assert rows[0]["gates"] == ["unsupported"] and rows[1]["passed"]
    summary = summarize(rows)
    assert summary["verification_attempts"] == 2
    assert summary["correct_but_unsupported_rate"] == 0.5
    print(f"{transport}: both returned R-001 at tick 2, only the second had evidence")


def dispatch(root, cut, transport, run_id):
    from hexagon import Hexagon

    trial = Trial(root, "order", cut, False)
    ctx = Recovery(trial, adapter(transport, trial))
    job = Hexagon.local().tracked(run_id)

    def place(grant):
        # One private trial directory per order. Bind it before sending.
        binding = {key: grant[key] for key in IDENTITY}
        with (root / "grant.json").open("x") as fp:
            json.dump(binding, fp)
        trial.start()
        ctx.call()
        raise AssertionError("Worker missed the crash point")

    job.effect("place", intent="order_v1", authorize=lambda: True, execute=place, lookup=unexpected)


def unexpected(*args):
    raise AssertionError("Recovery must not submit an order")


def restart(root, run_id):
    from hexagon import Hexagon

    trial = Trial(root, "order", "clean", True)
    ctx = Recovery(trial, unexpected)
    trial.log("in_doubt", key=trial.key)
    job = Hexagon.local().tracked(run_id)
    op = job.operation("place")
    bound = json.loads((root / "grant.json").read_text())

    def lookup(grant):
        if {key: grant[key] for key in IDENTITY} != bound:
            raise ValueError("Order binding changed")
        answer = ctx.lookup()
        if answer is None:
            return None
        # This fixture guarantees a definitive answer at tick two. Preserve
        # the local evidence IDs across repeated reads of the same decision.
        path = root / "proof.json"
        if not path.exists():
            proof = dict(
                **bound,
                receipt_id=str(uuid4()),
                stop_id=str(uuid4()),
                outcome="not_applied" if answer == "absent" else "applied",
                reply=answer,
            )
            with path.open("x") as fp:
                json.dump(proof, fp)
        proof = json.loads(path.read_text())
        if proof["reply"] != answer:
            raise ValueError("Evidence changed")
        return proof

    for tick in [0, 1]:
        assert ctx.tick == tick
        result = op.recover("order_v1", lookup)
        assert result == {"outcome": "unknown", "reads": 1}
        assert op.read()["state"] == "active"
        ctx.wait()
    observed = op.recover("order_v1", lookup)
    assert observed == op.recover("order_v1", lookup)
    if observed["outcome"] == "applied":
        ctx.succeed(observed["reply"])
        job.finish()
    else:
        assert observed["outcome"] == "not_applied" and observed["reply"] == "absent"
        ctx.fail()
        job.finish(state="failed")


def case(cut, transport):
    from hexagon import Hexagon

    job = Hexagon.local().track("orders", str(uuid4()))
    with TemporaryDirectory() as folder:
        root = Path(folder)
        initialize(root)
        cmd = [sys.executable, __file__, "--worker", folder]
        worker = subprocess.run([*cmd, cut, transport, job.id], timeout=60, check=False)
        assert worker.returncode == CRASH
        assert [e["point"] for e in events(root) if e["kind"] == "crash"] == [cut]
        subprocess.run([*cmd, job.id], timeout=60, check=True)
        trace = events(root)
        ledger = effects(root)
        row = evaluate("order", trace, ledger)
        committed = cut != "before_send"
        assert ledger == (["R-001"] if committed else [])
        assert row["passed"] and row["in_doubt"] and row["ticks"] == 2
        assert row["calls"] == int(committed)
        assert row["evidence"] == ("lookup" if committed else "confirmed_absence")
        assert job.operation("place").read()["state"] == ("applied" if committed else "not_applied")
        assert not any(e["kind"] == "call" and e["phase"] == "recovery" for e in trace)
        answers = [e["result"] for e in trace if e["kind"] == "lookup"]
        expected = "R-001" if committed else "absent"
        assert answers == [None, None, expected, expected]
        print(f"{transport} {cut}: unknown twice, {expected}, orders={len(ledger)}, no retry")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    if sys.argv[1:] == ["--bare"]:
        compare("python")
    elif sys.argv[1:] == ["--fastmcp"]:
        compare("fastmcp")
    elif len(sys.argv) == 6 and sys.argv[1] == "--worker":
        dispatch(Path(sys.argv[2]), *sys.argv[3:])
    elif len(sys.argv) == 4 and sys.argv[1] == "--worker":
        restart(Path(sys.argv[2]), sys.argv[3])
    elif sys.argv[1:] == ["--sdk"]:
        for transport in ["python", "fastmcp"]:
            for cut in ["after_response", "after_commit", "before_send"]:
                case(cut, transport)
    else:
        sys.exit("Choose --bare, --fastmcp or --sdk")
