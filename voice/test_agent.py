"""Local HTTP contract checks with a gate inside a running graph node."""

import asyncio
import json
import secrets
import unittest

from agent import application
from aiohttp import ClientSession, web


def turn(key):
    now = "2026-12-01T00:00:00.000Z"
    return {
        "protocol": "cord-rest/1",
        "turn_id": key,
        "call_id": "call",
        "session_id": "session",
        "text": "Which train is next?",
        "started_at": now,
        "committed_at": now,
    }


class TurnTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.cancelled = asyncio.Event()
        self.writes = []

        async def lookup():
            self.entered.set()
            try:
                await self.release.wait()
            except asyncio.CancelledError:
                self.cancelled.set()
                raise
            self.writes.append("finished")
            return "12:15"

        self.token = secrets.token_hex(24)
        runner = web.AppRunner(
            application(self.token, lookup), handler_cancellation=True
        )
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        self.url = f"http://127.0.0.1:{runner.addresses[0][1]}/cord/turns"
        self.client = ClientSession()
        self.addAsyncCleanup(self.client.close)

    async def send(self, key, header=None, token=None):
        return await asyncio.wait_for(
            self.client.post(
                self.url,
                json=turn(key),
                headers={
                    "Authorization": "Bearer " + (token or self.token),
                    "Idempotency-Key": header or key,
                },
            ),
            4,
        )

    async def test_cancel_during_tool_then_next_turn(self):
        response = await self.send("A")
        await asyncio.wait_for(self.entered.wait(), 3)
        self.assertIn(
            b"activity",
            await asyncio.wait_for(response.content.readuntil(b"event: activity"), 3),
        )
        self.assertEqual((await self.send("A")).status, 409)
        response.close()
        await asyncio.wait_for(self.cancelled.wait(), 3)
        self.assertEqual(self.writes, [])
        self.assertEqual((await self.send("A")).status, 409)
        self.release.set()
        async with await self.send("B") as reply:
            raw = await asyncio.wait_for(reply.text(), 5)
        frames = [
            json.loads(line[6:])
            for line in raw.splitlines()
            if line.startswith("data: ")
        ]
        self.assertGreater(sum("delta" in f for f in frames), 1)
        self.assertEqual(
            "".join(f.get("delta", "") for f in frames),
            "The next train leaves at 12:15.",
        )
        self.assertEqual(frames[-1], {"status": "completed"})
        self.assertEqual(self.writes, ["finished"])

    async def test_rejected_requests_do_not_reserve_the_key(self):
        self.assertEqual((await self.send("C", token="wrong")).status, 401)
        self.assertEqual((await self.send("C", header="D")).status, 400)
        self.assertFalse(self.entered.is_set())
        self.release.set()
        async with await self.send("C") as response:
            self.assertEqual(response.status, 200)
            await response.read()
        self.assertEqual(self.writes, ["finished"])
