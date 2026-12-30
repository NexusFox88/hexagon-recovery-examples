"""Map the refund bot's custom events from a single Hexagon run."""

from agentest.standards.importers import NativeLogError


def to_trace(raw, ep):
    pending = {}
    seen = set()
    for event in raw["trace"]:
        kind, data = event["type"], event["data"]
        if kind == "refund.reply":
            ep.say(data["text"])
        elif kind == "refund.call":
            key = data["call_id"]
            if not key or key in seen:
                raise NativeLogError("missing or repeated refund call id")
            seen.add(key)
            pending[key] = ep.add_tool(data["name"], arguments=data["args"], call_id=key)
        elif kind == "refund.result":
            call = pending.pop(data["call_id"], None)
            if call is None:
                raise NativeLogError("refund result without an outstanding call")
            call.result = data["result"]
            call.error = data.get("error", False)
