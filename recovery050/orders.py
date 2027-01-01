"""Two lost replies: a broken HTTP connection and an interrupted graph checkpoint.

Inspired by astrogilda's LangGraph #9622 report and Agent Failure Lab's
refund restart trial. All calls use an isolated synthetic one-order shop.
"""

import json
import sqlite3
import threading
from contextlib import closing
from functools import partial
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx
from agent_failure_lab.recovery import check_recovery
from hexagon import Hexagon
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import RetryPolicy
from langsmith import tracing_context

ORDER = {"sku": "A1", "quantity": 1}
CALL = {"name": "order", "id": "call-1", "args": ORDER}
INTENT = "order_v1"


def saved(path):
    with closing(sqlite3.connect(path)) as db:
        return [
            json.loads(data)
            for (data,) in db.execute("SELECT data FROM orders ORDER BY rowid")
        ]


class Shop(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert request["args"] == ORDER
        # This synchronous service has no queue or delayed worker. It stores
        # the final reply and the closed attempt together with each order.
        row = dict(
            request["grant"],
            reply=str(uuid4()),
            receipt_id=str(uuid4()),
            stop_id=str(uuid4()),
            outcome="applied",
            args=request["args"],
        )
        with closing(sqlite3.connect(self.server.path)) as db, db:
            db.execute("INSERT INTO orders VALUES (?)", (json.dumps(row),))
        if self.server.disconnect and len(saved(self.server.path)) == 1:
            self.close_connection = True
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(row["reply"].encode())


def graph(path, url, run_id, saver=None, watch=lambda fn: fn):
    job = Hexagon.local().tracked(run_id) if run_id else None

    @tool
    @watch
    def order(sku: str, quantity: int) -> str:
        """Place one approved order."""
        args = {"sku": sku, "quantity": quantity}
        if args != ORDER:
            raise ValueError("order changed")

        def submit(grant):
            with httpx.Client(trust_env=False, timeout=5) as client:
                return (
                    client.post(url, json={"args": args, "grant": grant})
                    .raise_for_status()
                    .text
                )

        def read(grant):
            rows = [r for r in saved(path) if r["generation"] == grant["generation"]]
            if len(rows) != 1 or rows[0]["args"] != args:
                return None
            return rows[0]

        if job is None:
            return submit({})
        result = job.effect(
            "order",
            intent=INTENT,
            authorize=lambda: args == ORDER,
            execute=submit,
            lookup=read,
        )
        if result["outcome"] != "applied":
            raise RuntimeError("hold for review")
        return result["reply"]

    def record(state):
        msg = state["messages"][-1]
        assert msg.status == "success" and msg.tool_call_id == CALL["id"]
        path.with_suffix(".reply").write_text(msg.content)
        return {}

    builder = StateGraph(MessagesState)
    builder.add_node("tools", ToolNode([order]), retry_policy=RetryPolicy())
    builder.add_node("record", record)
    builder.add_edge(START, "tools")
    builder.add_edge("tools", "record")
    return builder.compile(checkpointer=saver)


def trial(protect, crash):
    job = Hexagon.local().track("shop", str(uuid4())) if protect else None
    with TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), Shop) as server:
        path = server.path = Path(tmp) / "shop.db"
        server.disconnect = not crash
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE orders(data TEXT)")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/orders"
            build = partial(graph, path, url, job.id if job else None)
            inputs = {"messages": [AIMessage(content="", tool_calls=[CALL])]}
            if crash:
                result = check_recovery(
                    build, inputs, thread_id="checkout", count=lambda: len(saved(path))
                )
                assert result.attempts == 2 and result.after_crash == 1
                assert result.passed == protect
            else:
                build().invoke(inputs)
            rows = saved(path)
            assert len(rows) == (1 if protect else 2)
            reply = path.with_suffix(".reply").read_text()
            assert reply == rows[-1]["reply"]
            assert (reply == rows[0]["reply"]) == protect
            if job:
                history = list(job.replay())
                assert sum(e["type"] == "operation.applied" for e in history) == 1
                assert reply not in json.dumps(history)
                job.finish()
            print(
                "worker exit" if crash else "lost HTTP reply",
                "protected" if protect else "bare",
                "orders",
                len(rows),
                "original reply",
                reply == rows[0]["reply"],
            )
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    with tracing_context(enabled=False):
        for crash in (False, True):
            for protected in (False, True):
                trial(protected, crash)
