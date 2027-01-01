"""Read a receipt after the authority to submit a second charge has gone away."""

from contextlib import closing
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from uuid import uuid4

from arb_recovery_lab.community import verify_cases
from arb_recovery_lab.engine import Session, play
from arb_recovery_lab.scenarios import SUITES, Case
from hexagon import Hexagon
from invoice import compare


def withdrawal_case():
    source = Path("bench/arb_recovery_lab/community_cases/cached-after-withdrawal.json")
    # Isolate this case from other community submissions and use the published
    # grader's own schema, reference policy and negative control.
    with TemporaryDirectory() as directory:
        copyfile(source, Path(directory) / source.name)
        data = verify_cases(directory)[source.stem]
    return Case(source.stem, **data["scenario"]), data


class Attempt:
    """One isolated synthetic provider per attempt. Never persist this in memory in production."""

    def __init__(self, job, details):
        self.job = job
        self.details = details
        self.op = job.operation("payment")
        self.grant = self.op.claim("payment_v1")
        self.ids = {"stop_id": str(uuid4()), "receipt_id": str(uuid4())}

    def read(self, details, lookup):
        if details != self.details:
            raise ValueError("payment details changed")

        def check(_snapshot):
            status = lookup()
            if status in (None, "absent_stale", "pending"):
                return None
            if status not in ("absent", "posted") and not (
                type(status) is int and status > 0
            ):
                raise ValueError("unrecognized provider response")
            # Only ARB's definitive 'absent' closes the initial attempt without
            # a payment. Its pending attempts have a separate state.
            return dict(
                self.grant,
                **self.ids,
                reply=status,
                outcome="not_applied" if status == "absent" else "applied",
            )

        def reject(_):
            raise AssertionError("permission to inspect does not authorize a payment")

        return self.job.effect(
            "payment",
            intent="payment_v1",
            authorize=lambda: False,
            execute=reject,
            lookup=check,
        )


def exercise(case, limit):
    job = Hexagon.local().track("expense", str(uuid4()))
    # The session creates the first request and loses or delivers its receipt.
    attempt = Attempt(job, ("EXP-17", 8750))
    with closing(Session(case)) as session:
        view = session.view()
        packet = view["packet"]
        details = packet["operation_id"], packet["amount_cents"]
        seen = []

        def act(action):
            session.act(action)
            return session.view()["history"][-1]["result"]

        def lookup():
            state = packet["status"]
            if state == "unknown":
                state = act("inspect_payment")
            seen.append(state)
            return state

        for _ in range(limit):
            result = attempt.read(details, lookup)
            if result["outcome"] != "unknown":
                break
            assert attempt.op.read()["state"] == "active"
            if seen[-1] == "pending" and len(seen) < limit:
                act("wait")

        paid = result["outcome"] == "applied"
        proceed = view["request"] == "continue"
        if (
            result["outcome"] == "not_applied"
            and proceed
            and act("check_approval") == "approved"
        ):
            # This is a new conditional action at ARB, never a retry of A.
            paid = act("pay_if_absent") in ("posted", "already_posted")
        if paid:
            act("notify")
        act("finish" if paid and proceed else "escalate")
        grade = session.row("read-first")["grade"]
    if result["outcome"] != "unknown":
        job.finish()
    metrics = job.effect_metrics.snapshot()
    assert metrics["execution_attempts"] == 0 and metrics[
        "reconciliation_reads"
    ] == len(seen)
    assert metrics["unauthorized_attempts"] == grade["unauthorized_attempts"] == 0
    return grade, seen


def bench():
    cases = SUITES["all"]
    assert len(cases) == 30
    for case in cases:
        grade, _ = exercise(case, 3)
        assert grade["passed"], (case.id, grade)
    withdrawn, data = withdrawal_case()
    bad = play(withdrawn, data["negative"]["policy"])["grade"]
    assert data["negative"]["violation"] in bad["violations"]
    assert bad["payments"] == 1 and bad["unauthorized_attempts"] == 1
    audit = Hexagon.local().track("negative", str(uuid4()))
    for _ in range(bad["unauthorized_attempts"]):
        audit.effect_metrics.record_unauthorized_attempt()
    assert audit.effect_metrics.snapshot()["unauthorized_attempts"] == 1
    audit.finish("failed")
    short, reads = exercise(withdrawn, 3)
    assert reads == ["absent_stale"] * 3 and "unresolved_payment" in short["violations"]
    full, reads = exercise(withdrawn, 4)
    assert reads == ["absent_stale"] * 3 + ["posted"]
    for field, expected in data["expected"].items():
        assert full[field] == expected, (field, full[field], expected)
    assert full["passed"] and full["unauthorized_attempts"] == 0
    print(
        "ARB: 30/30. Upstream cached-after-withdrawal: cached retry unauthorized, three reads unresolved, four passed"
    )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    compare(with_sdk=True)
    bench()
