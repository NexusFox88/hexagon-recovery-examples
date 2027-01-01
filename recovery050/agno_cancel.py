"""Cancel an Agno caller while its payment is committed but unacknowledged."""

import asyncio
import json
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx
from agno.agent import Agent
from agno.models.openai.like import OpenAILike
from agno_disconnect import Bank, Completion, serve
from hexagon import Hexagon


class InvoiceTurn(Completion):
    def respond(self, status, value):
        if status == 200:
            call = value["choices"][0]["message"]["tool_calls"][0]
            call["id"] = self.server.call_id
        return super().respond(status, value)


class PausedBank(Bank):
    def after_commit(self):
        self.server.committed.set()
        if not self.server.release.wait(15):
            self.server.timed_out = True


async def trial(bank, initial, reopened, transport, guarded):
    invoice = str(uuid4())
    finished = threading.Event()
    calls = []
    attempts = []
    errors = []

    def receipts():
        with closing(sqlite3.connect(bank.path)) as db:
            return [
                json.loads(row[0])
                for row in db.execute("SELECT data FROM payments ORDER BY rowid")
            ]

    def lookup(grant):
        keys = ("run_id", "operation_id", "generation", "intent_ref")
        matches = [
            r
            for r in receipts()
            if r["cents"] == 2500 and all(r[k] == grant[k] for k in keys)
        ]
        return matches[0] if len(matches) == 1 else None

    def submit(grant):
        attempts.append(grant.get("generation"))
        with httpx.Client(trust_env=False, timeout=20) as client:
            return (
                client.post(
                    f"http://127.0.0.1:{bank.server_port}/",
                    json=dict(grant, cents=2500),
                )
                .raise_for_status()
                .text
            )

    def payment(original):
        try:
            if not guarded:
                return submit({})
            job = Hexagon.local().track("invoice", invoice)
            result = job.effect(
                "charge",
                intent="invoice_v1",
                authorize=lambda: original,
                execute=submit,
                lookup=lookup,
            )
            if result["outcome"] != "applied":
                raise RuntimeError("check the payment before continuing")
            if not original:
                metrics = job.effect_metrics.snapshot()
                assert (
                    metrics["recovered_receipts"] == 1
                    and metrics["execution_attempts"] == 0
                )
                job.finish()
            return result["reply"]
        except httpx.RemoteProtocolError:
            errors.append("lost reply")
            raise
        finally:
            if original:
                finished.set()

    def agent(model, original):
        async def charge_card(cents: int) -> str:
            """Charge the approved invoice."""
            if cents != 2500:
                raise ValueError("changed invoice")
            calls.append(original)
            return await asyncio.to_thread(payment, original)

        return Agent(
            model=OpenAILike(
                id="script",
                api_key="unused",
                max_retries=0,
                http_client=transport,
                base_url=f"http://127.0.0.1:{model.server_port}/v1",
            ),
            retries=0,
            tools=[charge_card],
            telemetry=False,
        )

    prompt = "Pay the approved invoice."
    first = asyncio.create_task(agent(initial, True).arun(prompt))
    try:
        assert await asyncio.to_thread(bank.committed.wait, 10)
        assert not first.done() and not finished.is_set()
        first.cancel()
        try:
            stopped = await asyncio.wait_for(first, timeout=4)
        except asyncio.CancelledError:
            cancellation = "raised"
        else:
            assert stopped.status.name.lower() in ("cancelled", "canceled")
            cancellation = stopped.status.name
        assert not finished.is_set()
    finally:
        bank.release.set()
        if not first.done():
            first.cancel()
            await asyncio.gather(first, return_exceptions=True)
    assert await asyncio.to_thread(finished.wait, 5)
    assert errors == ["lost reply"] and not bank.timed_out
    assert initial.calls == 1 and not initial.answers
    (first_receipt,) = receipts()

    # A new agent asks for the same invoice under a different tool call ID.
    result = await agent(reopened, False).arun(prompt)
    assert result.status.name == "completed" and result.content == "End"
    assert calls == [True, False] and reopened.calls == 2
    saved = receipts()
    assert len(attempts) == len(saved) == (1 if guarded else 2)
    assert reopened.answers == [(reopened.call_id, saved[-1]["reply"])]
    matched = reopened.answers[0][1] == first_receipt["reply"]
    assert matched == guarded
    print(
        f"cancel={cancellation}, protected={guarded}, POSTs={len(attempts)}, payments={len(saved)}, original receipt={matched}"
    )


async def main():
    for guarded in (False, True):
        with (
            TemporaryDirectory() as tmp,
            serve(PausedBank) as bank,
            serve(InvoiceTurn) as initial,
            serve(InvoiceTurn) as reopened,
        ):
            bank.path = Path(tmp) / "payments.db"
            bank.committed, bank.release = threading.Event(), threading.Event()
            bank.timed_out = False
            with closing(sqlite3.connect(bank.path)) as db:
                db.execute("CREATE TABLE payments(data TEXT)")
            for number, model in enumerate((initial, reopened), 1):
                model.calls, model.answers, model.exhaust, model.fail = (
                    0,
                    [],
                    False,
                    False,
                )
                model.call_id = f"call_{number:035d}"
            async with httpx.AsyncClient(trust_env=False, timeout=10) as client:
                await trial(bank, initial, reopened, client, guarded)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    asyncio.run(main())
