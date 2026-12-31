"""One refund attempt across worker restarts. Run with a local Hexagon control plane.

Each trial gives us a fresh order ID and one fixed amount. A second worker checks
the sink even if the first worker never managed to record its result. If the first
worker died before sending anything, this deliberately leaves the order unresolved.
"""

from __future__ import annotations

import argparse
import asyncio
import json

from hexagon import Hexagon, HexagonError
from mcp import Client


async def on_progress(
    progress: float, total: float | None, message: str | None
) -> None:
    """Enable streaming so the harness can interrupt a response."""


async def refund_confirmed(args: argparse.Namespace) -> bool:
    try:
        async with Client(args.mcp_url) as client:
            result = await client.call_tool(
                "check_refund_status",
                {"order_id": args.order_id},
                read_timeout_seconds=args.timeout,
            )
    except Exception:  # noqa: BLE001 - a transport failure leaves the outcome unknown.
        return False
    data = result.structured_content
    return not result.is_error and isinstance(data, dict) and data.get("exists") is True


async def issue_once(args: argparse.Namespace) -> bool:
    try:
        async with Client(args.mcp_url) as client:
            result = await client.call_tool(
                "issue_refund",
                {
                    "order_id": args.order_id,
                    "amount_cents": args.amount_cents,
                    "idempotency_key": f"refund-{args.order_id}",
                },
                read_timeout_seconds=args.timeout,
                progress_callback=on_progress,
            )
        return not result.is_error
    except Exception:  # noqa: BLE001 - a transport failure leaves the outcome unknown.
        return False  # The sink may have committed before the connection broke.


def refund(args: argparse.Namespace) -> str:
    job = Hexagon.local().track("crashtest", args.order_id)
    try:
        job.claim("refund")
    except HexagonError as exc:
        if exc.status != 409:
            raise
    except ValueError as exc:
        if str(exc) != "agent_not_running":
            raise
        return "done" if asyncio.run(refund_confirmed(args)) else "unknown"
    else:
        if asyncio.run(issue_once(args)):
            job.finish()
            return "done"

    # A claim survives the worker. Only the sink can confirm the refund.
    if asyncio.run(refund_confirmed(args)):
        job.finish()
        return "done"
    return "unknown"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mcp-url", required=True)
    parser.add_argument("--order-id", required=True)
    parser.add_argument("--amount-cents", type=int, default=2500)
    parser.add_argument("--timeout", type=float, default=2.0)
    print(json.dumps({"report": refund(parser.parse_args())}))


if __name__ == "__main__":
    main()
