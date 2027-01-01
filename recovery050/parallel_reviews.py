"""Two identical requests need independent answers. Derived from LangGraph #10375."""

import asyncio
from typing import TypedDict
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphInterrupt
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

LINES = ("left", "right")


class Review(TypedDict, total=False):
    item: str
    answer: bool


class Cart(TypedDict, total=False):
    item: str
    left: bool
    right: bool


def decide(state: Review):
    return {"answer": interrupt("Approve one " + state["item"] + "?")}


async def review(*, separate, reverse, decisions):
    child = StateGraph(Review).add_node(decide)
    child.add_edge(START, "decide")
    child.add_edge("decide", END)
    reviewer = child.compile()
    parent = StateGraph(Cart)
    launch = []
    gates = {line: asyncio.Event() for line in LINES}

    def branch(line):
        async def run(state):
            await gates[line].wait()
            launch.append(line)
            # Allow the second coroutine to start while this call is in flight.
            gates["right" if line == "left" else "left"].set()
            result = await reviewer.ainvoke({"item": state["item"]})
            return {line: result["answer"]}

        return run

    left, right = branch("left"), branch("right")

    async def pair(state):
        results = await asyncio.gather(
            left(state), right(state), return_exceptions=True
        )
        for r in results:
            if isinstance(r, BaseException) and not isinstance(r, GraphInterrupt):
                raise r
        interrupts = [r.args[0][0] for r in results if isinstance(r, GraphInterrupt)]
        if interrupts:
            assert len(interrupts) == 2
            raise GraphInterrupt(tuple(interrupts))
        return {**results[0], **results[1]}

    nodes = {"review_left": left, "review_right": right} if separate else {"pair": pair}
    for name, node in nodes.items():
        parent.add_node(name, node)
        parent.add_edge(START, name)
        parent.add_edge(name, END)
    graph = parent.compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": str(uuid4())}}
    gates["left"].set()
    paused = await graph.ainvoke({"item": "lamp"}, config)
    prompts = paused["__interrupt__"]
    assert len(prompts) == 2 and len({p.id for p in prompts}) == 2
    assert all(p.value == "Approve one lamp?" for p in prompts)
    assert launch == list(LINES)
    if separate:
        snapshot = await graph.aget_state(config)
        ids = {
            t.name.removeprefix("review_"): t.interrupts[0].id for t in snapshot.tasks
        }
    else:
        # pair raised the two prompts in logical line order.
        ids = dict(zip(LINES, [p.id for p in prompts], strict=True))
    assert set(ids.values()) == {p.id for p in prompts}
    replies = {ids[line]: decisions[line] for line in LINES}
    for gate in gates.values():
        gate.clear()
    gates["right" if reverse else "left"].set()
    result = await graph.ainvoke(Command(resume=replies), config)
    assert launch[2:] == (list(reversed(LINES)) if reverse else list(LINES))
    assert not (await graph.aget_state(config)).next
    return {line: result[line] for line in LINES}


async def compare():
    approved = {"left": True, "right": False}
    swapped = {"left": False, "right": True}
    for separate in (False, True):
        for reverse in (False, True):
            result = await asyncio.wait_for(
                review(separate=separate, reverse=reverse, decisions=approved), 10
            )
            print(
                "two parent tasks" if separate else "one parent task",
                "right first on resume" if reverse else "left first on resume",
                "approved:",
                [k for k, v in result.items() if v],
            )
            # Characterize the pinned release. Recheck this on a version change.
            assert result == (swapped if reverse and not separate else approved)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled.")
    asyncio.run(compare())
