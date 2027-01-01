"""Can a tool still write after the end-of-turn checkpoint?"""

import argparse
import json
import os
import sqlite3
from contextlib import closing
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from agenthatch_core.context.manager import ContextManager
from agenthatch_core.hooks import HookPoint, HooksManager
from agenthatch_core.llm.client import ToolCallResponse
from agenthatch_core.llm.types import ToolCall
from agenthatch_core.loop import agent_loop
from agenthatch_core.offload.checkpoint import CheckpointManager
from agenthatch_core.sandbox.executor import Sandbox
from agenthatch_core.tools.bus import CapBus


class Script:
    """AgentHatch routes synthetic tools and saves the scripted turn."""

    context_window = 32000

    def __init__(self, parallel):
        self.features = SimpleNamespace(supports_parallel_tool_calls=parallel)
        self.call = uuid4().hex
        self.replies = {}

    def chat_with_tools(self, messages, tools):
        self.replies = {
            m["tool_call_id"]: m["content"] for m in messages if m["role"] == "tool"
        }
        if self.replies:
            calls = [ToolCall("end", "task_complete", {"summary": "Turn ended."})]
        else:
            calls = [ToolCall(self.call, "reserve", {"seat": "7A"})]
            if self.features.supports_parallel_tool_calls:
                calls.append(ToolCall("read", "flight", {}))
        return ToolCallResponse(None, calls)


def turn(folder, reserve, parallel, *, shorten=False):
    bus, hooks, seen = CapBus(), HooksManager(), {}
    bus.register("reserve", reserve)
    bus.register("flight", lambda _: "On time")
    hooks.register(
        HookPoint.POST_TOOL_CALL,
        lambda ctx: seen.update({ctx["tool_name"]: ctx["result"]}),
    )
    model = Script(parallel)
    loop = agent_loop.ConversationLoop(
        model,
        bus,
        Sandbox(),
        ContextManager({"identity": {"id": "travel"}}),
        hooks=hooks,
        checkpoint_mgr=CheckpointManager(folder),
    )
    route = agent_loop._route_with_timeout
    with patch.object(
        agent_loop,
        "_route_with_timeout",
        partial(route, timeout=2) if shorten else route,
    ):
        assert loop.run("Reserve seat 7A.") == "Turn ended."
    reply = model.replies[model.call]
    assert seen["reserve"] == reply
    if parallel:
        assert seen["flight"] == model.replies["read"] == "On time"
    (checkpoint,) = folder.glob("checkpoint-*.json")
    history = json.loads(checkpoint.read_text())["history"]
    assert any(
        row.get("tool_call_id") == model.call and reply in row["content"]
        for row in history
    )
    return model.call, reply


def experiment(folder, parallel, protected):
    db = folder / "airline.sqlite"
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("CREATE TABLE bookings (ticket TEXT, binding TEXT, stop TEXT)")
    entered, release, finished = Event(), Event(), Event()
    if protected:
        from hexagon import Hexagon

        run = Hexagon.local().track("seat-test", str(uuid4())).id

    def bookings():
        with closing(sqlite3.connect(db)) as conn:
            return conn.execute(
                "SELECT ticket, binding, stop FROM bookings ORDER BY rowid"
            ).fetchall()

    def book(grant, hold):
        if hold:
            entered.set()
            if not release.wait(45):
                raise TimeoutError("Test did not release the worker")
        ticket = str(uuid4())
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute(
                "INSERT INTO bookings VALUES (?, ?, ?)",
                (ticket, json.dumps(grant), str(uuid4())),
            )
        return ticket

    def lookup(_grant):
        rows = bookings()
        if len(rows) != 1:
            return None
        ticket, binding, stop = rows[0]
        return dict(
            json.loads(binding),
            outcome="applied",
            receipt_id=ticket,
            stop_id=stop,
            reply=ticket,
        )

    def reserve(args, *, first=False):
        try:
            if args != {"seat": "7A"}:
                return "refused"
            if not protected:
                return book(None, first)
            # One immutable booking approval in this private fixture. Its identity
            # comes from the host, never the model's call ID or the seat alone.
            result = (
                Hexagon.local()
                .tracked(run)
                .effect(
                    "approval-1",
                    intent="seat-7A-v1",
                    authorize=lambda: first,
                    execute=lambda grant: book(grant, first),
                    lookup=lookup,
                )
            )
            if result["outcome"] == "applied":
                return result["reply"]
            assert result["outcome"] == "unknown"
            return "pending"
        finally:
            if first:
                finished.set()

    try:
        first, reply = turn(
            folder / "original", partial(reserve, first=True), parallel, shorten=True
        )
        assert "timed out" in reply and entered.is_set() and not finished.is_set()
        assert not bookings()  # Both POST_TOOL_CALL and checkpoint have already fired.
        if protected:
            second, pending = turn(folder / "waiting", reserve, parallel)
            assert second != first and pending == "pending" and not bookings()
    finally:
        release.set()
        assert finished.wait(10)
    (original,) = bookings()
    again, reply = turn(folder / "retry", reserve, parallel)
    assert again != first
    rows = bookings()
    assert len(rows) == (1 if protected else 2)
    assert reply == rows[-1][0] and (reply == original[0]) == protected
    path = "parallel" if parallel else "serial"
    print(
        f"{path} | protected={protected} | checkpoint=timeout | bookings=0 -> 1 -> {len(rows)} | original ticket={reply == original[0]}"
    )
    return f"| {path} | 0 | 1 | {len(rows)} | {reply == original[0]} |"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-sdk", action="store_true")
    args = parser.parse_args()
    if not __debug__ or (args.with_sdk and not os.environ.get("HEXAGON_DATA_DIR")):
        parser.error(
            "Use normal Python and a disposable workspace for the SDK comparison."
        )
    title = "With a booking claim" if args.with_sdk else "AgentHatch without the SDK"
    report = [
        f"### {title}",
        "",
        "| Dispatch | At checkpoint | After release | After retry | Same ticket |",
        "| --- | --- | --- | --- | --- |",
    ]
    for parallel in (False, True):
        with TemporaryDirectory() as folder:
            report.append(experiment(Path(folder), parallel, args.with_sdk))
    if os.environ.get("GITHUB_ACTIONS") == "true":
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            out.write("\n" + "\n".join(report) + "\n\n")
