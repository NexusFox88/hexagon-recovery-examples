"""Three identical Send tasks. Check routing within one paused execution."""

import asyncio
import operator
from contextvars import ContextVar
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, TypedDict
from uuid import uuid4

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, Send, interrupt


class Line(TypedDict, total=False):
    item: str
    answer: str


class Cart(TypedDict):
    count: int
    results: Annotated[list[tuple[str, str]], operator.add]


def graph(saver, reached, order=()):
    # Test instrumentation only. Neither the payload nor the resume value
    # carries a task ID. All three calls must overlap inside the child.
    parent_id = ContextVar("parent_id")
    barrier = asyncio.Barrier(3)
    turns = [asyncio.Event() for _ in range(4)]
    turns[0].set()

    async def decide(line: Line):
        assert line == {"item": "lamp"}
        task = parent_id.get()
        await barrier.wait()
        if order:
            position = order.index(task)
            await turns[position].wait()
            turns[position + 1].set()
        reached.append(task)
        return {"answer": interrupt({"item": line["item"]})}

    child = StateGraph(Line).add_node(decide)
    child.add_edge(START, "decide")
    child.add_edge("decide", END)
    reviewer = child.compile()

    async def review(line: Line, runtime: Runtime):
        task = runtime.execution_info.task_id
        token = parent_id.set(task)
        try:
            result = await reviewer.ainvoke(line)
            return {"results": [(task, result["answer"])]}
        finally:
            parent_id.reset(token)

    parent = StateGraph(Cart).add_node(review)
    parent.add_conditional_edges(
        START,
        lambda state: [Send("review", {"item": "lamp"}) for _ in range(state["count"])],
    )
    parent.add_edge("review", END)
    return parent.compile(checkpointer=saver)


def pending(snapshot):
    tasks = snapshot.tasks
    assert len(tasks) == 3 and {t.name for t in tasks} == {"review"}
    assert all(
        len(t.interrupts) == 1 and t.interrupts[0].value == {"item": "lamp"}
        for t in tasks
    )
    pairs = {t.id: t.interrupts[0].id for t in tasks}
    assert len(pairs) == len(set(pairs.values())) == 3
    return pairs


async def trial(db, permutation, insertion, *, swap=False):
    config = {"configurable": {"thread_id": str(uuid4())}}
    reached = []
    async with AsyncSqliteSaver.from_conn_string(str(db)) as saver:
        app = graph(saver, reached)
        paused = await app.ainvoke({"count": 3}, config)
        pairs = pending(await app.aget_state(config))
        assert len(reached) == 3 and set(reached) == set(pairs)
        assert {i.id for i in paused["__interrupt__"]} == set(pairs.values())
        # Assign answers to opaque tasks only after the pause.
        ids = sorted(pairs)
        expected = dict(zip(ids, ["red", "green", "blue"], strict=True))

    order = [ids[i] for i in permutation]
    reached = []
    async with AsyncSqliteSaver.from_conn_string(str(db)) as saver:
        app = graph(saver, reached, order)
        restored = pending(await app.aget_state(config))
        assert restored == pairs
        replies = {restored[ids[i]]: expected[ids[i]] for i in insertion}
        if swap:
            a, b, _ = replies
            replies[a], replies[b] = replies[b], replies[a]
        result = await app.ainvoke(Command(resume=replies), config)
        assert reached == order
        assert len(result["results"]) == len(dict(result["results"])) == 3
        assert not (await app.aget_state(config)).tasks
        return dict(result["results"]) == expected


async def main():
    with TemporaryDirectory() as folder:
        db = Path(folder) / "state.db"
        baseline = (0, 1, 2)
        matched = await asyncio.wait_for(trial(db, baseline, baseline, swap=True), 10)
        assert not matched, "Swapped answers escaped detection"
        for order in permutations(range(3)):
            for insertion in permutations(range(3)):
                matched = await asyncio.wait_for(trial(db, order, insertion), 10)
                assert matched, (order, insertion)
    print(
        "36/36: three identical Sends, six interrupt orders x six reply orders, SQLite reopened, swapped answers detected"
    )


if __name__ == "__main__":
    asyncio.run(main())
