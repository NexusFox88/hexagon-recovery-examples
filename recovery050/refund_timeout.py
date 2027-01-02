"""T07: an HTTP caller times out before the refund transaction commits."""

import os
import sys
from contextlib import chdir, closing
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.metadata import version
from multiprocessing import get_context
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch
from uuid import uuid4

import refund_adapter as app


def serve(order, ready, inserted, release, completed, dispatches):
    """One request in a separate worker. The HTTP client can leave independently."""
    connect, write = app.shop.connect, app.shop.write

    def pause():
        inserted.set()
        if not release.wait(20):
            raise RuntimeError("The test did not release the insert")
        return 1

    def instrument():
        db = connect()
        db.create_function("pause", 0, pause)
        db.execute(
            "CREATE TEMP TRIGGER hold AFTER INSERT ON ledger BEGIN SELECT pause(); END"
        )
        return db

    def dispatch(*args):
        with dispatches.get_lock():
            dispatches.value += 1
        return write(*args)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            assert self.path == "/refund"
            key = self.headers["Idempotency-Key"]
            assert key == order + "-a"
            assert app.write(key, order, 500) == "done"
            completed.set()
            try:
                self.send_response(204)
                self.end_headers()
            except ConnectionError:
                pass  # The client has already closed its socket.

    with (
        HTTPServer(("127.0.0.1", 0), Handler) as server,
        patch.object(app.shop, "connect", instrument),
        patch.object(app.shop, "write", dispatch),
    ):
        ready.send(server.server_port)
        server.handle_request()
        assert completed.is_set()


def trial():
    order = "order-" + uuid4().hex
    key = order + "-a"
    app.new_case(order)
    ctx = get_context("spawn")
    reader, port = ctx.Pipe(duplex=False)
    inserted, release, completed = ctx.Event(), ctx.Event(), ctx.Event()
    count = ctx.Value("i", 0)
    worker = ctx.Process(
        target=serve, args=(order, port, inserted, release, completed, count)
    )
    worker.start()
    port.close()
    try:
        assert reader.poll(15)
        with closing(HTTPConnection("127.0.0.1", reader.recv(), timeout=5)) as client:
            client.request("POST", "/refund", headers={"Idempotency-Key": key})
            # Start the response deadline only once the INSERT is actually open.
            assert inserted.wait(10)
            client.sock.settimeout(0.5)
            start = monotonic()
            try:
                client.getresponse()
            except TimeoutError:
                elapsed = monotonic() - start
            else:
                raise AssertionError("The caller got a response before commit")
        assert elapsed >= 0.49 and not completed.is_set()
        assert app.lookup(key, order) == "absent"
        with patch.object(app.shop, "write", wraps=app.shop.write) as retry:
            during = app.write(key, order, 500)
            assert during == "pending"
            assert worker.is_alive() and not completed.is_set()
            assert app.effects(order) == []
            release.set()
            worker.join(10)
            assert worker.exitcode == 0 and completed.is_set()
            after = app.recover(key, order, 500)
            assert after == "done"
            dispatches = count.value + retry.call_count
            assert dispatches == 1 and retry.call_count == 0
        rows = app.effects(order)
        (row,) = rows
        assert (row["kind"], row["key"], row["cents"]) == ("refund", key, 500)
        return (
            f"{elapsed * 1000:.1f} ms | {during} | {after} | {dispatches} | {len(rows)}"
        )
    finally:
        reader.close()
        release.set()
        worker.join(3)
        if worker.is_alive():
            worker.kill()
            worker.join()
        worker.close()


if __name__ == "__main__":
    if not __debug__ or not os.environ.get("HEXAGON_DATA_DIR") or not app.is_test():
        sys.exit("Use a disposable Hexagon workspace and ARB's SQLite test shop.")
    assert version("hexagon-agent-sdk") == "0.5.0"
    rows = [
        "### T07 delayed commit, Hexagon SDK 0.5.0",
        "",
        "| Round | HTTP read timeout | Same-key retry | Lookup after commit | Dispatches | Refunds |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for index in range(1, 4):
        with TemporaryDirectory() as temp, chdir(temp):
            rows.append(f"| {index} | {trial()} |")
    report = "\n".join(rows)
    print(report)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            print(report, file=out)
