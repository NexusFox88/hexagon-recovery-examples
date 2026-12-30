"""Record two MCP calls on one synthetic order without retaining the order ID."""

import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

from mcp import Client

sys.path.insert(0, os.environ["REFUND_EXAMPLES"])
from hexagon_agent import main

call_tool = Client.call_tool
order = sys.argv[sys.argv.index("--order-id") + 1]
trace = []


async def observe(self, name, args, **kwargs):
    if args["order_id"] != order:
        raise ValueError("cross-order lookup")
    safe = {"order_id": "ORDER-A"}
    if name == "issue_refund":
        if args["amount_cents"] != 2500 or args["idempotency_key"] != "refund-" + order:
            raise ValueError("unexpected refund")
        safe.update(amount_cents=2500, idempotency_key="refund-ORDER-A")
    elif name != "check_refund_status":
        raise ValueError("unexpected tool")
    call = {"call_id": f"c{len(trace) // 2}"}
    trace.append({"type": "refund.call", "data": dict(call, name=name, args=safe)})
    try:
        reply = await call_tool(self, name, args, **kwargs)
    except Exception as exc:
        if name == "issue_refund" and "timed out" in str(exc).lower():
            data = dict(call, result="MCP timeout", error=True)
            trace.append({"type": "refund.result", "data": data})
        raise
    if name == "check_refund_status" and not reply.is_error:
        receipt = {"exists": reply.structured_content["exists"]}
        data = dict(call, result=json.dumps(receipt), error=False)
        trace.append({"type": "refund.result", "data": data})
    return reply


if __name__ == "__main__":
    with patch.object(Client, "call_tool", observe):
        main()
    Path(os.environ["REFUND_TRACE"]).write_text(json.dumps(trace))
