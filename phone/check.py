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
            yield phone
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
    with backend(mode) as phone:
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

    with backend(mode) as phone:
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
        assert phone.get(view + "/events").json()["events"] == seen + rows
        assert (
            phone.get(
                view + "/stream", headers={"Last-Event-ID": rows[-1]["id"]}
            ).status_code
            == 204
        )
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
    with backend(mode) as other:
        assert other.get(view + "/events", headers=key).status_code == 404
    print(
        f"{mode}: disconnected before edit, 1 write, resumed 3 events, 204 at end, 409 on changed input, 404 across installations"
    )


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
