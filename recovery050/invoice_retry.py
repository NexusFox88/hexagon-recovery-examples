"""Agno #10366: a successful tool is followed by a failed model call."""

import json
import sqlite3
import threading
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx
from agno.agent import Agent
from agno.models.openai.like import OpenAILike
from hexagon import Hexagon


class Model(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        messages = json.loads(self.rfile.read(int(self.headers["Content-Length"])))[
            "messages"
        ]
        self.server.calls += 1
        n = self.server.calls
        if n % 2:
            msg = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": f"call_{n:035d}",
                        "type": "function",
                        "function": {
                            "name": "charge_card",
                            "arguments": '{"cents":2500}',
                        },
                    }
                ],
            }
        else:
            tools = [m for m in messages if m["role"] == "tool"]
            self.server.answers.append(
                (tools[-1]["tool_call_id"], tools[-1]["content"])
            )
            if n < 6 or self.server.exhaust:
                self.respond(
                    500,
                    {
                        "error": {
                            "message": "synthetic model failure",
                            "type": "server_error",
                        }
                    },
                )
                return
            msg = {"role": "assistant", "content": "Received"}
        self.respond(
            200,
            {
                "id": f"response-{n}",
                "object": "chat.completion",
                "model": "script",
                "created": 1,
                "choices": [
                    {
                        "index": 0,
                        "message": msg,
                        "finish_reason": "tool_calls" if n % 2 else "stop",
                    }
                ],
            },
        )

    def respond(self, status, value):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def trial(protected, exhaust):
    with TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), Model) as server:
        server.calls, server.answers, server.exhaust = 0, [], exhaust
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        path = Path(tmp) / "terminal.db"
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE charges(data TEXT)")

        def receipts():
            with closing(sqlite3.connect(path)) as db:
                return [
                    json.loads(row[0])
                    for row in db.execute("SELECT data FROM charges ORDER BY rowid")
                ]

        def charge(job, cents):
            if cents != 2500:
                raise ValueError("amount changed")

            def submit(grant):
                row = dict(
                    grant,
                    cents=cents,
                    outcome="applied",
                    reply=str(uuid4()),
                    stop_id=str(uuid4()),
                    receipt_id=str(uuid4()),
                )
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute("INSERT INTO charges VALUES (?)", (json.dumps(row),))
                return row["reply"]

            def lookup(saved):
                matches = [
                    r
                    for r in receipts()
                    if r["generation"] == saved["generation"] and r["cents"] == cents
                ]
                return matches[0] if len(matches) == 1 else None

            if job is None:
                return submit({})
            result = job.effect(
                "charge",
                intent="invoice_v1",
                authorize=lambda: cents == 2500,
                execute=submit,
                lookup=lookup,
            )
            if result["outcome"] != "applied":
                raise RuntimeError("hold for review")
            return result["reply"]

        job = Hexagon.local().track("checkout", str(uuid4())) if protected else None

        def charge_card(cents: int) -> str:
            """Charge the approved invoice and return its receipt."""
            return charge(job, cents)

        local = httpx.Client(trust_env=False, timeout=5)
        agent = Agent(
            model=OpenAILike(
                id="script",
                api_key="unused",
                max_retries=0,
                http_client=local,
                base_url=f"http://127.0.0.1:{server.server_port}/v1",
            ),
            retries=2,
            delay_between_retries=0,
            tools=[charge_card],
            telemetry=False,
        )
        try:
            answer = agent.run("Charge the approved invoice.")
            if exhaust:
                assert (
                    answer.status.name == "error"
                    and "synthetic model failure" in str(answer.content)
                ), answer.content
            else:
                assert (
                    answer.status.name == "completed" and answer.content == "Received"
                )
        finally:
            local.close()
            server.shutdown()
            thread.join()
        rows = receipts()
        assert server.calls == 6 and len(rows) == (1 if protected else 3)
        assert server.answers == [
            (f"call_{n:035d}", rows[i % len(rows)]["reply"])
            for i, n in enumerate((1, 3, 5))
        ], server.answers
        if job:
            assert sum(e["type"] == "operation.applied" for e in job.replay()) == 1
            counts = job.effect_metrics.snapshot()
            assert counts["execution_attempts"] == counts["confirmed_effects"] == 1
            assert (
                counts["recovered_receipts"] == 2
                and counts["reconciliation_reads"] == 3
            )
            job.finish("failed" if exhaust else "completed")
            other = Hexagon.local().track("checkout", str(uuid4()))
            # A new authorization for the same amount must get a new receipt.
            assert charge(other, 2500) != rows[0]["reply"]
            assert charge(other, 2500) == receipts()[1]["reply"]
            assert len(receipts()) == 2
            other.finish()
        print(
            "agent",
            "failed" if exhaust else "completed",
            "protected",
            protected,
            "tool replies",
            len(server.answers),
            "charges for first approval",
            len(rows),
        )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    for exhausted in (True, False):
        for guarded in (False, True):
            trial(guarded, exhausted)
