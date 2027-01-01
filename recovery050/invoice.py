# /// script
# requires-python = ">=3.11,<3.14"
# dependencies = [
#   "agent-failure-lab @ git+https://github.com/Nandish3010/agent-failure-lab.git@8487ee786e1efdc96aa9555c23f0efe92265dd13",
# ]
# ///
"""One invoice, one lost reply. Count writes at the provider boundary."""

import argparse
from uuid import uuid4

from agent_failure_lab.examples.payment_resume import Ledger, replay


class MeteredLedger(Ledger):
    def __init__(self):
        super().__init__()
        self.calls = []

    def charge(self, invoice, amount, key):
        self.calls.append("charge")
        return super().charge(invoice, amount, key)

    def lookup(self, invoice, amount, key):
        self.calls.append("lookup")
        return super().lookup(invoice, amount, key)


def row(label, ledger, result, expected):
    seen = result.observed
    assert seen["requests"] == seen["tool_messages"] == 1
    assert ledger.calls == ["charge", expected]
    payments = len(ledger)
    assert seen["payments"] == seen["receipt"] == payments
    print(
        f"| {label} | {ledger.calls.count('charge')} | {ledger.calls.count('lookup')} | {payments} | {seen['receipt']} |"
    )
    # An identical invoice with a fresh approval is a different payment.
    assert ledger.charge("INV-1", "100.00", "new-approval") == payments + 1


def control(mode, lookup=False):
    ledger = MeteredLedger()

    def pay(invoice, amount, key):
        if not ledger.calls:
            ledger.charge(invoice, amount, key)
            raise TimeoutError("lost acknowledgement")
        if lookup:
            receipt = ledger.lookup(invoice, amount, key)
            if receipt is None:
                raise RuntimeError("hold for review")
            return receipt
        return ledger.charge(invoice, amount, key)

    result = replay(mode, ledger, pay)
    assert result.passed == (mode == "safe")
    assert len(ledger) == (1 if mode == "safe" else 2)
    label = "Read receipt" if lookup else ("Reuse key" if mode == "safe" else "No key")
    row(label, ledger, result, "lookup" if lookup else "charge")


def protected():
    from hexagon import Hexagon

    job = Hexagon.local().track("invoice", str(uuid4()))
    ledger = MeteredLedger()
    details = ("INV-1", "100.00", "invoice-demo/call_1")
    binding = {}

    def pay(invoice, amount, key):
        args = invoice, amount, key
        assert args == details

        def charge(grant):
            ledger.charge(*args)
            binding.update(
                grant, receipt_id=str(uuid4()), stop_id=str(uuid4()), outcome="applied"
            )
            raise TimeoutError("lost acknowledgement")

        def lookup(_):
            receipt = ledger.lookup(*args)
            return dict(binding, reply=receipt) if receipt is not None else None

        result = job.effect(
            "payment",
            intent="payment_v1",
            authorize=lambda: not ledger.calls,
            execute=charge,
            lookup=lookup,
        )
        if result["outcome"] != "applied":
            raise RuntimeError("hold for review")
        return result["reply"]

    result = replay("safe", ledger, pay)
    assert result.passed
    counts = job.effect_metrics.snapshot()
    assert counts["execution_attempts"] == counts["unknown_outcomes"] == 1
    assert counts["confirmed_effects"] == counts["recovered_receipts"] == 1
    assert sum(e["type"] == "operation.applied" for e in job.replay()) == 1
    assert len(ledger) == 1
    job.finish()
    row("Hexagon", ledger, result, "lookup")


def compare(with_sdk=False):
    if not __debug__:
        raise RuntimeError("enable assertions")
    print("| On resume | Charge requests | Reads | Payments | Receipt |")
    print("| --- | ---: | ---: | ---: | ---: |")
    control("unsafe")
    control("safe")
    control("safe", lookup=True)
    if with_sdk:
        protected()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--with-sdk",
        action="store_true",
        help="Also use a running local Hexagon test workspace.",
    )
    compare(cli.parse_args().with_sdk)
