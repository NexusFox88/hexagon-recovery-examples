"""Run agentest's importer on same-tool calls that finish in reverse order."""

import json
import runpy
import sys
from pathlib import Path
from uuid import uuid4

from hexagon import Hexagon


def check(root):
    sys.path.insert(0, str(root / "src"))
    from agentest.standards.importers import NativeLogError, adapt

    example = root / "examples" / "hexagon_import"
    read_trace = runpy.run_path(str(example / "record.py"))["read_trace"]
    mapping = example / "import" / "map.json"

    def import_events(trace):
        return adapt(
            {"agent": "claims", "input": "Check the claims", "trace": trace},
            json.loads(mapping.read_text()),
            base=mapping.parent,
        )

    keys = [f"claim-{i}" for i in range(257)]
    client = Hexagon.local()
    job = client.track("expense-demo", uuid4().hex)
    job.claim()
    for key in keys:
        job.emit(
            f"call/{key}",
            "expense.call",
            {"call_id": key, "name": "lookup", "args": {"id": key}},
        )
    # The first two never return. The third returns a tool error.
    for key in reversed(keys[2:]):
        job.emit(
            f"result/{key}",
            "expense.result",
            {"call_id": key, "result": f"status/{key}", "error": key == keys[2]},
        )
    job.finish("completed")
    events = read_trace(client, job.id)
    assert len(events) == len(keys) * 2 - 2
    calls = import_events(events).tool_calls
    assert len(calls) == len(keys)
    for i, (key, call) in enumerate(zip(keys, calls, strict=True)):
        assert call.arguments["id"] == key
        assert call.result == (None if i < 2 else f"status/{key}")
        assert bool(call.error) == (i == 2)
    for broken in (events + [events[-1]], events[-1:]):
        try:
            import_events(broken)
        except NativeLogError:
            continue
        raise AssertionError("An unmatched result passed the importer")
    print("257 lookups, 255 reverse results, 2 unanswered, 1 error on the right call")
    print("Duplicate and orphan results rejected")


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        sys.exit("Run with assertions enabled: python expenses/reverse.py AGENTEST_DIR")
    check(Path(sys.argv[1]).resolve())
