"""LangGraph #10375. Can one Send target keep three pending approvals apart?"""

import asyncio
import operator
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Annotated, TypedDict
from uuid import uuid4

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send, interrupt


class Line(TypedDict, total=False):
    ref: str
    item: str
    approved: bool


class Cart(TypedDict, total=False):
    lines: list[Line]
    results: Annotated[list[tuple[str, bool]], operator.add]


def graph(saver, order, entered, reached):
    # All children must be inside the decision node before any calls interrupt.
    # The events control order at the interrupt, not just task creation order.
    gates = {ref: asyncio.Event() for ref in order}

    async def decide(line: Line):
        ref = line["ref"]
        entered.append(ref)
        if len(entered) == len(order):
            gates[order[0]].set()
        await gates[ref].wait()
        reached.append(ref)
        if len(reached) < len(order):
            gates[order[len(reached)]].set()
        approved = interrupt({"line": ref, "item": line["item"]})
        return {"approved": approved}

    child = StateGraph(Line).add_node(decide)
    child.add_edge(START, "decide")
    child.add_edge("decide", END)
    reviewer = child.compile()

    async def review(line: Line):
        result = await reviewer.ainvoke(line)
        assert result["ref"] == line["ref"]
        return {"results": [(line["ref"], result["approved"])]}

    parent = StateGraph(Cart).add_node(review)
    parent.add_conditional_edges(
        START, lambda state: [Send("review", line) for line in state["lines"]]
    )
    parent.add_edge("review", END)
    return parent.compile(checkpointer=saver)


def bind(prompts, decisions):
    # One immutable approval per line in this cart. Never key by task name.
    replies = {}
    used = set()
    for prompt in prompts:
        ref = prompt.value["line"]
        if (
            ref in used
            or ref not in decisions
            or not prompt.id
            or prompt.id in replies
            or type(decisions[ref]) is not bool
        ):
            raise ValueError("Ambiguous approval")
        used.add(ref)
        replies[prompt.id] = decisions[ref]
    if not used or used != set(decisions):
        raise ValueError("Incomplete approval")
    return replies


async def trial(db, order, decisions):
    config = {"configurable": {"thread_id": str(uuid4())}}
    lines = [{"ref": ref, "item": "lamp"} for ref in decisions]
    entered, reached = [], []
    async with AsyncSqliteSaver.from_conn_string(str(db)) as saver:
        app = graph(saver, list(decisions), entered, reached)
        paused = await app.ainvoke({"lines": lines}, config)
        assert reached == list(decisions)
        prompts = paused["__interrupt__"]
        replies = bind(prompts, decisions)
        assert len(replies) == len(lines)
    # Discard the compiled graphs and SQLite connection. The earlier replies are
    # retained only for comparison. Rebuild the mapping from the saved tasks.
    entered, reached = [], []
    async with AsyncSqliteSaver.from_conn_string(str(db)) as saver:
        app = graph(saver, order, entered, reached)
        snapshot = await app.aget_state(config)
        assert len(snapshot.tasks) == len(lines)
        assert {task.name for task in snapshot.tasks} == {"review"}
        assert all(len(task.interrupts) == 1 for task in snapshot.tasks)
        by_name = {task.name: task.interrupts[0].id for task in snapshot.tasks}
        assert len(by_name) == 1  # A task-name map silently drops the other IDs.
        pending = [task.interrupts[0] for task in snapshot.tasks]
        restored = bind(reversed(pending), decisions)
        assert restored == replies
        result = await app.ainvoke(Command(resume=restored), config)
        assert reached == list(order)
        assert len(result["results"]) == len(lines)
        assert dict(result["results"]) == decisions
        assert not (await app.aget_state(config)).next
        return dict(result["results"])


def check_invalid():
    def request(ref, identifier):
        return SimpleNamespace(id=identifier, value={"line": ref})

    a = request("red", "a")
    b = request("blue", "b")
    decisions = {"red": True, "blue": False}
    assert bind([b, a], decisions) == {"a": True, "b": False}
    for invalid in [
        [a],
        [a, request("red", "b")],
        [a, request("blue", "a")],
        [a, request("unrecognized", "b")],
    ]:
        try:
            bind(invalid, decisions)
        except ValueError:
            continue
        raise AssertionError("Expected refusal")


async def compare(folder):
    check_invalid()
    refs = ("red", "green", "blue")
    for order in permutations(refs):
        for chosen in refs:
            decisions = {ref: ref == chosen for ref in refs}
            await asyncio.wait_for(trial(folder / "check.db", order, decisions), 10)
        print(" -> ".join(order), "all three approval choices preserved", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled.")
    with TemporaryDirectory() as root:
        asyncio.run(compare(Path(root)))
