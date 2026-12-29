"""Run Twring's TypeScript reader against a real graph on a loopback socket."""

import argparse
import asyncio
import json
import secrets
from pathlib import Path
from uuid import uuid4

from agent import application
from aiohttp import web


async def main(root, track):
    token = secrets.token_hex(24)
    first, second = uuid4().hex, uuid4().hex
    calls = []
    stopped = asyncio.Event()
    recorded = {first: asyncio.Event(), second: asyncio.Event()}

    async def lookup():
        calls.append("lookup")
        if len(calls) == 1:
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                stopped.set()
                raise
        return "12:15"

    async def observer(key, work):
        from recording import record

        try:
            await record(key, work)
        finally:
            recorded[key].set()

    app = application(token, lookup, record=observer if track else None)
    runner = web.AppRunner(app, handler_cancellation=True)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        url = f"http://127.0.0.1:{runner.addresses[0][1]}/cord/turns"
        cmd = root / "node_modules/.bin/tsx"
        child = await asyncio.create_subprocess_exec(
            str(cmd),
            str(Path(__file__).with_name("client.mjs")),
            str(root),
            stdin=asyncio.subprocess.PIPE,
        )
        try:
            await asyncio.wait_for(
                child.communicate(
                    json.dumps(
                        {"url": url, "token": token, "a": first, "b": second}
                    ).encode()
                ),
                25,
            )
        finally:
            if child.returncode is None:
                child.kill()
                await child.wait()
        if child.returncode:
            raise RuntimeError("Twring client failed")
        await asyncio.wait_for(stopped.wait(), 4)
        if len(calls) != 2:
            raise RuntimeError("unexpected number of lookups")
        if track:
            from recording import claim, open_job

            for key, expected in [(first, "cancelled"), (second, "completed")]:
                await asyncio.wait_for(recorded[key].wait(), 6)
                job = await asyncio.to_thread(open_job, key)
                page = await asyncio.to_thread(job.page)
                kinds = [r["type"] for r in page["events"]]
                if kinds[-1] != "run." + expected or kinds.count("agent.claimed") != 1:
                    raise RuntimeError("unexpected run state")
                if key == first and kinds[-2] != "run.cancelling":
                    raise RuntimeError("missing cancellation request")
                # Simulate a new server process with an empty in-memory key set.
                try:
                    await asyncio.to_thread(claim, key)
                except web.HTTPConflict:
                    pass
                else:
                    raise RuntimeError("a second server claimed the same turn")
                print("Hexagon", expected, kinds)
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    asyncio.run(main(args.checkout.resolve(), args.record))
