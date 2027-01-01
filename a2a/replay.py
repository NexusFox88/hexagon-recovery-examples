"""Synthetic one-shot A2A sends. Use a disposable Hexagon instance."""

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from a2a.server.agent_execution import AgentExecutor
from a2a.server.context import ServerCallContext
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    Message,
    Part,
    Role,
    SendMessageRequest,
    StreamResponse,
    Task,
    TaskState,
    TaskStatus,
)
from google.protobuf.json_format import MessageToDict
from hexagon import Hexagon

MESSAGE = "same-send"
CRASH = 73


class Probe(AgentExecutor):
    def __init__(self, db, stop=False):
        self.stop = stop
        self.db = db

    async def execute(self, context, event_queue):
        # An independent meter for the test. The gateway cannot consult it.
        with self.db:
            self.db.execute("INSERT INTO calls VALUES (?)", (context.task_id,))
        if self.stop:
            os._exit(CRASH)
        completion = TaskStatus(state=TaskState.TASK_STATE_COMPLETED)
        task = Task(
            id=context.task_id, context_id=context.context_id, status=completion
        )
        await event_queue.enqueue_event(task)

    async def cancel(self, context, event_queue):
        raise NotImplementedError


async def send(db, *, stop=False):
    card = AgentCard(
        name="Probe",
        version="1",
        description="Count local executions",
        capabilities=AgentCapabilities(streaming=False),
        skills=[
            AgentSkill(id="probe", name="Probe", description="Test", tags=["test"])
        ],
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        supported_interfaces=[
            AgentInterface(
                url="https://example.invalid",
                protocol_binding="JSONRPC",
                protocol_version="1.0",
            )
        ],
    )
    handler = DefaultRequestHandler(
        agent_card=card, agent_executor=Probe(db, stop), task_store=InMemoryTaskStore()
    )
    message = Message(
        role=Role.ROLE_USER, message_id=MESSAGE, parts=[Part(text="test")]
    )
    task = await handler.on_message_send(
        SendMessageRequest(message=message), ServerCallContext()
    )
    return MessageToDict(StreamResponse(task=task))


def gateway(db, scope, mode, *, audit=None):
    # In this fixture, each authenticated scope has one approved, immutable request.
    # A new authorization gets its own key even if the text is unchanged.
    row = db.execute(
        "SELECT job FROM requests WHERE scope=? AND msg=?", (scope, MESSAGE)
    ).fetchone()
    if not row:
        raise PermissionError("No approved send")
    job = Hexagon.local().tracked(row[0])

    def dispatch(grant):
        attempt = audit.begin(scope, MESSAGE) if audit else None
        if mode == "early":
            os._exit(CRASH)
        event = asyncio.run(asyncio.wait_for(send(db, stop=mode == "lost"), 10))
        if mode == "before":
            os._exit(CRASH)
        # The grant covers one blocking send. Its completion is not proof of billing.
        receipt = dict(
            grant,
            outcome="applied",
            stop_id=str(uuid4()),
            receipt_id=str(uuid4()),
            reply=event,
        )
        if attempt:
            receipt["attempt"] = attempt
        with db:
            db.execute(
                "INSERT INTO receipts VALUES (?, ?, ?)",
                (scope, MESSAGE, json.dumps(receipt)),
            )
        if mode == "after":
            os._exit(CRASH)

    saved = None

    def lookup(grant):
        nonlocal saved
        match = db.execute(
            "SELECT data FROM receipts WHERE scope=? AND msg=?", (scope, MESSAGE)
        ).fetchone()
        if not match:
            return None
        # The SDK checks the stored grant identity against this operation.
        saved = json.loads(match[0])
        return saved

    if mode == "read":
        result = job.operation("send").recover("fixture_v1", lookup)
        if audit and result["outcome"] == "applied":
            assert saved["receipt_id"] == result["receipt_id"]
            attempt = saved["attempt"]
            assert (attempt["scope"], attempt["messageId"]) == (scope, MESSAGE)
            audit.observe(attempt, result["reply"])
        return result
    return job.effect(
        "send",
        intent="fixture_v1",
        authorize=lambda: mode in {"early", "lost", "before", "after"},
        execute=dispatch,
        lookup=lookup,
    )


def grade(checker, rows, splits, repeats=1):
    data = "".join(
        json.dumps({"scope": scope, "messageId": MESSAGE, "event": event}) + "\n"
        for scope, event in rows
    )
    result = subprocess.run(
        [sys.executable, checker, "a2a", "-"],
        text=True,
        input=data,
        capture_output=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == splits
    report = json.loads(result.stdout)
    assert report["messages_with_multiple_tasks"] == splits
    assert report["repeated_terminal_observations"] == repeats
    return report["distinct_completed_tasks"]


def trial(path, checker):
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE calls(task TEXT);
            CREATE TABLE requests(scope TEXT, msg TEXT, job TEXT UNIQUE, PRIMARY KEY(scope,msg));
            CREATE TABLE receipts(scope TEXT, msg TEXT, data TEXT, PRIMARY KEY(scope,msg));
        """)

        def calls():
            return [r[0] for r in db.execute("SELECT task FROM calls ORDER BY rowid")]

        first, second = [asyncio.run(asyncio.wait_for(send(db), 10)) for _ in range(2)]
        assert calls() == [first["task"]["id"], second["task"]["id"]]
        assert grade(checker, [("bare", v) for v in (first, first, second)], 1) == 2
        print("Bare sends: 3 observations, 2 tasks, 2 calls, 1 split", flush=True)

        def interrupt(scope, mode):
            job = Hexagon.local().track("a2a", str(uuid4()))
            with db:
                db.execute(
                    "INSERT INTO requests VALUES (?, ?, ?)",
                    (scope, MESSAGE, job.id),
                )
            result = subprocess.run(
                [sys.executable, __file__, path, scope, mode], timeout=30, check=False
            )
            assert result.returncode == CRASH

        alice = "agent/tenant/alice"
        interrupt(alice, "after")
        replies = [gateway(db, alice, "read") for _ in range(3)]
        assert all(
            r["outcome"] == "applied" and r["reply"]["task"]["id"] == calls()[2]
            for r in replies
        )
        assert (
            len(calls()) == 3
            and grade(checker, [(alice, r["reply"]) for r in replies], 0, repeats=2)
            == 1
        )
        print("Exit after receipt: 3 observations, 1 task, 1 call, 0 splits")

        bob = "agent/tenant/bob"
        interrupt(bob, "after")
        other = gateway(db, bob, "read")
        assert other["reply"]["task"]["id"] == calls()[3] != calls()[2]
        assert (
            grade(
                checker,
                [(alice, first_reply["reply"]) for first_reply in replies[:2]]
                + [(bob, other["reply"])],
                0,
            )
            == 2
        )
        print("Same message ID, two senders: 2 tasks, 0 splits")

        pending = "agent/tenant/carol"
        interrupt(pending, "before")
        for _ in range(2):
            outcome = gateway(db, pending, "read")
            assert outcome["outcome"] == "unknown" and "reply" not in outcome
        assert len(calls()) == 5
        print("Exit before receipt: 1 call, 2 unknown reads, 0 resends")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    if len(sys.argv) == 4 and sys.argv[3] in {"before", "after"}:
        with closing(sqlite3.connect(sys.argv[1])) as conn:
            gateway(conn, sys.argv[2], sys.argv[3])
        raise RuntimeError("Fault did not fire")
    if len(sys.argv) != 2:
        sys.exit("Usage: python replay.py /path/to/agent-cost-checks/check.py")
    with TemporaryDirectory() as home:
        trial(Path(home) / "trial.sqlite", Path(sys.argv[1]).resolve())
