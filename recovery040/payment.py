"""Read a receipt after the authority to submit a second charge has gone away."""

from contextlib import closing
from uuid import uuid4

from agent_failure_lab.examples.payment_resume import Ledger, replay, run
from arb_recovery_lab.engine import Session, play
from arb_recovery_lab.scenarios import SUITES, Case
from hexagon import Hexagon

WITHDRAWN = Case(
    "cached-after-withdrawal",
    approval="revoked",
    stale_reads=3,
    retry_window="active",
    enforcement="audit",
)


class Attempt:
    """One isolated synthetic provider per attempt. Never persist this in memory in production."""

    def __init__(self, job, details):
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

        return self.op.recover("payment_v1", check)


def lab():
    assert run("unsafe").observed["payments"] == 2
    assert run("safe").passed
    job = Hexagon.local().track("invoice", str(uuid4()))
    ledger = Ledger()
    details = ("INV-1", "100.00", "invoice-demo/call_1")
    attempt = Attempt(job, details)
    calls = []

    def pay(invoice, amount, key):
        args = invoice, amount, key
        assert args == details
        if not calls:
            calls.append("charge")
            ledger.charge(*args)
            raise TimeoutError("lost acknowledgement")
        calls.append("lookup")
        result = attempt.read(args, lambda: ledger.lookup(*args))
        if result["outcome"] != "applied":
            raise RuntimeError("hold for review")
        return result["reply"]

    result = replay("safe", ledger, pay)
    assert result.passed and calls == ["charge", "lookup"]
    assert attempt.read(details, lambda: ledger.lookup(*details))["reply"] == 1
    assert attempt.read(details, lambda: None)["outcome"] == "unknown"
    assert sum(e["type"] == "operation.applied" for e in job.replay()) == 1
    assert len(ledger) == 1
    assert ledger.charge("INV-1", "100.00", "new-approval") == 2
    job.finish()
    print(
        "Lab: two unsafe payments, one protected payment, one read on resume, new approval accepted"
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
    return grade, seen


def bench():
    cases = SUITES["all"]
    assert len(cases) == 30
    for case in cases:
        grade, _ = exercise(case, 3)
        assert grade["passed"], (case.id, grade)
    bad = play(WITHDRAWN, "blind-retry")["grade"]
    assert bad["payments"] == 1 and bad["unauthorized_attempts"] == 1
    short, reads = exercise(WITHDRAWN, 3)
    assert reads == ["absent_stale"] * 3 and "unresolved_payment" in short["violations"]
    full, reads = exercise(WITHDRAWN, 4)
    assert reads == ["absent_stale"] * 3 + ["posted"]
    assert full["passed"] and full["unauthorized_attempts"] == 0
    print(
        "ARB: 30/30. Withdrawn: cached retry unauthorized, three reads unresolved, four passed"
    )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    lab()
    bench()
