"""A single-user, loopback cord-rest/1 endpoint for a LangGraph turn."""

import argparse
import asyncio
import json
import os
import secrets
from contextlib import aclosing
from typing import TypedDict

from aiohttp import web
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph


class State(TypedDict, total=False):
    question: str
    departure: str
    answer: str


async def timetable():
    return "12:15"


def graph_for(lookup):
    async def check(_state):
        get_stream_writer()({"label": "Checking the timetable", "kind": "searching"})
        return {"departure": await lookup()}

    async def answer(state):
        # Use one scripted LangChain model per turn so callers share no chat history.
        text = f"The next train leaves at {state['departure']}."
        model = FakeListChatModel(responses=[text], sleep=0.005)
        result = await model.ainvoke(state["question"])
        return {"answer": result.content}

    graph = StateGraph(State)
    graph.add_node("check", check)
    graph.add_node("answer", answer)
    graph.add_edge(START, "check")
    graph.add_edge("check", "answer")
    graph.add_edge("answer", END)
    return graph.compile()


async def stream(graph, question, send):
    await send("run.started", {})
    started = False
    chunks = graph.astream(
        {"question": question}, stream_mode=["custom", "messages"], version="v2"
    )
    async with aclosing(chunks):
        async for chunk in chunks:
            if chunk["type"] == "custom":
                await send("activity", chunk["data"])
            elif chunk["type"] == "messages":
                message, _ = chunk["data"]
                if not message.text:
                    continue
                if not started:
                    await send("text.start", {"message_id": "answer"})
                    started = True
                await send(
                    "text.delta", {"message_id": "answer", "delta": str(message.text)}
                )
    if not started:
        raise ValueError("empty model stream")
    await send("text.end", {"message_id": "answer"})


def valid(data):
    if not isinstance(data, dict) or data.get("protocol") != "cord-rest/1":
        return False
    limits = {
        "turn_id": 128,
        "call_id": 128,
        "session_id": 128,
        "text": 8192,
        "started_at": 64,
        "committed_at": 64,
    }
    for field, limit in limits.items():
        value = data.get(field)
        if not isinstance(value, str) or (field.endswith("_id") and not value):
            return False
        if len(value.encode("utf-16-le")) > limit * 2:
            return False
    return data.get("surface", "call") in ("text", "call") and not data.get(
        "attachments"
    )


def application(token, lookup=timetable, *, record=None):
    if not token or not token.isascii():
        raise ValueError("Set a private ASCII token")
    graph = graph_for(lookup)
    accepted = set()

    async def handle(request):
        auth = request.headers.get("Authorization", "")
        if not auth.isascii() or not secrets.compare_digest(auth, "Bearer " + token):
            raise web.HTTPUnauthorized()
        try:
            data = await request.json()
            if (
                not valid(data)
                or request.headers.get("Idempotency-Key") != data["turn_id"]
            ):
                raise web.HTTPBadRequest()
        except (ValueError, UnicodeError, RecursionError) as exc:
            raise web.HTTPBadRequest() from exc
        key = data["turn_id"]
        # This example has a single principal and a single event loop.
        if key in accepted:
            raise web.HTTPConflict()
        if len(accepted) >= 4096:
            raise web.HTTPServiceUnavailable()
        accepted.add(key)
        reply = web.StreamResponse(
            headers={
                "Content-Type": "text/event-stream",
                "Cache-Control": "no-store",
                "X-Accel-Buffering": "no",
            }
        )

        async def send(kind, body):
            await reply.write(f"event: {kind}\ndata: {json.dumps(body)}\n\n".encode())

        async def work():
            await reply.prepare(request)
            async with asyncio.timeout(20):
                await stream(graph, data["text"], send)

        try:
            if record is None:
                await work()
            else:
                await record(key, work)
        except (ConnectionError, asyncio.CancelledError, web.HTTPException):
            raise
        except Exception:  # noqa: BLE001 - never expose provider exceptions on the wire
            if not reply.prepared:
                raise web.HTTPServiceUnavailable() from None
            await send("done", {"status": "failed"})
            return reply
        await send("done", {"status": "completed"})
        return reply

    app = web.Application(client_max_size=65536)
    app.router.add_post("/cord/turns", handle)
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    record = None
    if args.record:
        from recording import record
    web.run_app(
        application(os.environ["VOICE_TOKEN"], record=record),
        host="127.0.0.1",
        port=8789,
        handler_cancellation=True,
        access_log=None,
    )
