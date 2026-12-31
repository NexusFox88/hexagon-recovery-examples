"""Drop a mobile SSE connection while the delivery fee edit is still pending."""

import asyncio
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from contextlib import chdir, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx

ROOT = "/api/v1/mobile/project/hexagon"


def compare_snapshot(run, state, saved):
    # Run the analysis stack separately from the mobile app's pinned environment.
    if python := os.getenv("TRACEPRESS_PYTHON"):
        subprocess.run(
            [python, str(Path(__file__).with_name("compare.py")), run, state],
            input=json.dumps(saved),
            text=True,
            check=True,
            timeout=35,
        )


def edit_file():
    with Path("writes").open("a") as stream:
        stream.write("edit\n")
    shop = Path("shop.py")
    shop.write_text(shop.read_text().replace("amount > 500", "amount >= 500"))


def serve(mode):
    import uvicorn
    from fastapi import FastAPI
    from fastapi.responses import StreamingResponse
    from jarvis import hexagon_bridge as bridge

    async def agent(request):
        async def edit():
            if request.message != "Fix the boundary at 500":
                raise ValueError("Unexpected request")
            yield 'data: {"type":"tool_call","content":"private fixture"}\n\n'
            async with asyncio.timeout(40):
                while not Path("release").exists():
                    await asyncio.sleep(0.05)
            await asyncio.to_thread(edit_file)
            if Path("pause-after-write").exists():
                Path("edited").touch()
                await asyncio.sleep(60)
            yield 'data: {"type":"tool_result","content":"private fixture"}\n\n'
            yield 'data: {"type":"done"}\n\n'
            yield "data: [DONE]\n\n"

        return StreamingResponse(edit(), media_type="text/event-stream")

    # Replace only the model-facing handler selected for this test.
    if mode == "react":
        bridge.agent_stream = agent
    else:
        bridge.claude_code_stream = agent
    app = FastAPI()
    bridge.install_local(app)
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[3]), log_level="warning")


@contextmanager
def backend(mode):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen([sys.executable, __file__, "serve", mode, str(port)])
    try:
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}", timeout=12, trust_env=False
        ) as phone:
            for _ in range(160):
                if proc.poll() is not None:
                    raise RuntimeError("Server exited")
                try:
                    if phone.get("/openapi.json").status_code == 200:
                        break
                except httpx.ConnectError:
                    time.sleep(0.1)
            else:
                raise TimeoutError("Server startup")
            yield phone, proc
    finally:
        proc.terminate()
        proc.wait(timeout=12)


def check(mode):
    os.environ.update(
        JARVIS_API_KEY=secrets.token_hex(32),
        HEXAGON_INSTANCE_ID=str(uuid4()),
        HEXAGON_BINDING_KEY=secrets.token_hex(32),
    )
    path = f"{ROOT}/{mode}/{uuid4()}"
    body = {"message": "Fix the boundary at 500"}
    key = {"X-API-Key": os.environ["JARVIS_API_KEY"]}
    Path("shop.py").write_text("def fee(amount): return 0 if amount > 500 else 6\n")
    with backend(mode) as (phone, _):
        assert phone.post(path, json=body).status_code == 401
        phone.headers.update(key)
        launch = phone.post(path, json=body)
        assert launch.status_code == 202
        run = launch.json()["run"]
        view = f"{ROOT}/{run}"
        with phone.stream("GET", view + "/stream") as response:
            response.raise_for_status()
            seen = []
            for line in response.iter_lines():
                if line.startswith("data: "):
                    event = json.loads(line[6:])
                    seen.append(event)
                    if event["type"] == "agent.tool_call":
                        break
        assert seen[-1]["type"] == "agent.tool_call"
        cursor = seen[-1]["id"]
        assert not Path("writes").exists()
        from athar import TraceStore
        from athar.adapters import import_hexagon_run
        from backchannel.transcript.hexagon import parse

        def reopen():
            db = TraceStore("inspect.db")
            try:
                trace = import_hexagon_run(run, workspace="demo", store=db)
                nodes = db.get_nodes(trace)
                assert all(
                    term not in repr(nodes)
                    for term in (run, "private fixture", body["message"])
                )
                return [node["func_name"] for node in nodes]
            finally:
                db.conn.close()

        first = reopen()
        compare_snapshot(run, "running", seen)
        Path("watch.run").write_text(run + "\n")
        assert [r.text for r in parse("watch.run")] == ["Run started."]
        # Both HTTP streams are closed. Let the worker finish before restarting the server.
        assert phone.post(path, json=body).json() == launch.json()
        Path("release").touch()
        from hexagon import Hexagon

        client = Hexagon.local()
        for _ in range(200):
            if client.external_run(run)["state"] == "completed":
                break
            time.sleep(0.05)
        else:
            raise TimeoutError("Detached worker did not finish")

    with backend(mode) as (phone, _):
        phone.headers.update(key)
        assert phone.post(path, json=body).json() == launch.json()
        assert (
            phone.post(path, json={"message": "Different request"}).status_code == 409
        )
        tail = phone.get(view + "/stream", headers={"Last-Event-ID": cursor})
        tail.raise_for_status()
        rows = [
            json.loads(line[6:])
            for line in tail.text.splitlines()
            if line.startswith("data: ")
        ]
        assert [row["type"] for row in rows] == [
            "agent.tool_result",
            "agent.done",
            "run.completed",
        ]
        assert all(set(row) == {"id", "type"} for row in seen + rows)
        # The stream saw the call. The phone closed before saving the last row.
        history = seen + rows
        compare_snapshot(run, "completed", history)
        saved = seen[:-1]
        assert saved + rows != history
        for prefix in (saved, []):
            params = {"after": prefix[-1]["id"]} if prefix else {}
            recovered = phone.get(view + "/events", params=params)
            recovered.raise_for_status()
            assert prefix + recovered.json()["events"] == history
        print(mode, "Restored all six rows from a partial or empty timeline.")
        assert (
            phone.get(
                view + "/stream", headers={"Last-Event-ID": rows[-1]["id"]}
            ).status_code
            == 204
        )
    final = reopen()
    assert final == reopen() and final[: len(first)] == first
    assert len(first) == len(seen) and len(final) == len(seen + rows)
    print(mode, "Athar after restart", final)
    assert [r.text for r in parse("watch.run")] == ["Run started.", "Run completed."]
    assert final == ["hexagon." + row["type"] for row in seen + rows]
    assert Path("writes").read_text() == "edit\n"
    subprocess.run(
        [
            sys.executable,
            "-c",
            "from shop import fee; assert list(map(fee,[499,500,501])) == [6,0,0]",
        ],
        check=True,
    )
    os.environ["HEXAGON_INSTANCE_ID"] = str(uuid4())
    with backend(mode) as (other, _):
        assert other.get(view + "/events", headers=key).status_code == 404
    print(
        f"{mode}: disconnected before edit, 1 write, resumed 3 events, 204 at end, 409 on changed input, 404 across installations"
    )


def crash_after_write(mode):
    """Kill only our disposable backend, between the file write and its receipt."""
    os.environ.update(
        JARVIS_API_KEY=secrets.token_hex(32),
        HEXAGON_INSTANCE_ID=str(uuid4()),
        HEXAGON_BINDING_KEY=secrets.token_hex(32),
    )
    path = f"{ROOT}/{mode}/{uuid4()}"
    body = {"message": "Fix the boundary at 500"}
    key = {"X-API-Key": os.environ["JARVIS_API_KEY"]}
    Path("shop.py").write_text("def fee(amount): return 0 if amount > 500 else 6\n")
    Path("pause-after-write").touch()
    with backend(mode) as (phone, proc):
        phone.headers.update(key)
        launch = phone.post(path, json=body)
        assert launch.status_code == 202
        run = launch.json()["run"]
        view = f"{ROOT}/{run}/events"
        Path("release").touch()
        for _ in range(200):
            if Path("edited").exists():
                break
            time.sleep(0.05)
        else:
            raise TimeoutError("No file write")
        # Even a trusted operator must not resolve a worker we can see running.
        assert phone.post(f"{ROOT}/{run}/reconcile", json={
            "after": "3", "stop_id": str(uuid4()), "receipt_id": str(uuid4()),
            "outcome": "applied",
        }).status_code == 409
        proc.kill()
        exit_code = proc.wait(timeout=10)
        assert exit_code != 0
        stop_id = str(uuid4())
        Path(stop_id).write_text(json.dumps({"run": run, "pid": proc.pid, "exit": exit_code}))

    Path("pause-after-write").unlink()
    assert Path("shop.py").read_text() == "def fee(amount): return 0 if amount >= 500 else 6\n"
    with backend(mode) as (phone, _):
        phone.headers.update(key)
        saved = phone.get(view).json()["events"]
        assert saved[-1]["type"] == "agent.tool_call"
        assert phone.post(path, json=body).json() == launch.json()
        assert phone.post(path, json={"message": "Change it"}).status_code == 409
        compare_snapshot(run, "running", saved)
        assert phone.get(view).json()["events"] == saved
        assert phone.get(view, params={"after": saved[-1]["id"]}).json()["events"] == []
        # Customer evidence lives on the laptop. Only opaque IDs cross the API.
        status = f"{ROOT}/{run}/recovery"
        resolve = f"{ROOT}/{run}/reconcile"
        point = phone.get(status).json()
        assert point["after"] == saved[-1]["id"] and point["outcome"] is None
        assert json.loads(Path(stop_id).read_text())["run"] == run
        assert Path("writes").read_text() == "edit\n"
        receipt_id = str(uuid4())
        Path(receipt_id).write_text(json.dumps({
            "run": run, "after": point["after"], "outcome": "applied",
            "observed": Path("shop.py").read_text(),
        }))
        body_proof = {"stop_id": stop_id, "receipt_id": receipt_id,
                      "after": point["after"], "outcome": "applied"}
        assert phone.post(resolve, json={**body_proof, "after": "1"}).status_code == 409
        # Discard the response and resubmit the same proof after another restart.
        assert phone.post(resolve, json=body_proof).status_code == 200

    with backend(mode) as (phone, _):
        phone.headers.update(key)
        assert phone.post(resolve, json=body_proof).json() == {
            "run": run, "outcome": "applied", "state": "failed",
        }
        assert phone.post(resolve, json={**body_proof, "outcome": "not_applied"}).status_code == 409
        assert phone.post(path, json=body).json() == launch.json()
        final = phone.get(status)
        assert final.json()["outcome"] == "applied" and final.json()["state"] == "failed"
        assert receipt_id not in final.text and stop_id not in final.text
        tail = phone.get(view, params={"after": saved[-1]["id"]}).json()["events"]
        assert tail == [{"id": final.json()["after"], "type": "run.failed"}]
        compare_snapshot(run, "failed", saved + tail)
    assert Path("writes").read_text() == "edit\n"
    print(mode, "Verified one edit after worker exit. One failed run. No second write.")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    if len(sys.argv) > 1:
        serve(sys.argv[2])
    else:
        for mode in ("react", "claude"):
            with TemporaryDirectory() as folder, chdir(folder):
                os.environ["HOME"] = folder
                check(mode)
            with TemporaryDirectory() as folder, chdir(folder):
                os.environ["HOME"] = folder
                crash_after_write(mode)
