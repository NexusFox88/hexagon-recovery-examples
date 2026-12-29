"""Optional Hexagon integration for one trusted application and one user."""

import asyncio
from uuid import NAMESPACE_URL, uuid5

from aiohttp import web
from hexagon import Hexagon, HexagonError


def open_job(turn_id):
    external_id = uuid5(NAMESPACE_URL, "urn:voice-example:" + turn_id).hex
    return Hexagon.local(timeout=5).track("voice-example", external_id)


def claim(turn_id):
    job = open_job(turn_id)
    try:
        job.claim()
    except HexagonError as error:
        if error.status == 409:
            raise web.HTTPConflict() from None
        raise
    except ValueError as error:
        if str(error) == "agent_not_running":
            raise web.HTTPConflict() from None
        raise
    return job


def stopped(job):
    job.client.cancel_external_run(job.id)
    job.finish("cancelled", {"stop_receipt": "voice.graph_exited"})


async def record(turn_id, work):
    # Wait for a claim even on a hang-up. A lost response must never start work.
    opening = asyncio.create_task(asyncio.to_thread(claim, turn_id))
    try:
        job = await asyncio.shield(opening)
    except asyncio.CancelledError:
        job = await opening
        await asyncio.to_thread(stopped, job)
        raise
    try:
        await work()
    except (asyncio.CancelledError, ConnectionError):
        # The graph stream has closed before we acknowledge cancellation.
        await asyncio.to_thread(stopped, job)
        raise
    except Exception:
        await asyncio.to_thread(job.finish, "failed")
        raise
    else:
        await asyncio.to_thread(job.finish)
