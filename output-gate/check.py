"""A blocked response still has a tool receipt. Reopen it without running the tool."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from hexagon import Hexagon


def read_trace(run_id):
    from athar.adapters import import_hexagon_run
    from athar.ui.app import get_trace_nodes

    trace = import_hexagon_run(run_id, workspace="refund-lab")
    print(json.dumps(get_trace_nodes(trace)))


def inspect(run_id):
    return json.loads(
        subprocess.check_output([sys.executable, __file__, "inspect", run_id])
    )


def check(example):
    output = subprocess.check_output([sys.executable, example, "--record"], text=True)
    lines = output.splitlines()
    assert lines[0].startswith("Run ID: ")
    run_id = lines[0].split()[-1]
    assert lines[1:] == [
        "I couldn't verify the refund status.",
        "Your refund is pending.",
    ]

    client = Hexagon.local()
    before = client.external_events(run_id)["events"]
    assert [e["type"] for e in before] == [
        "run.started",
        "agent.claimed",
        "tool.completed",
        "output.checked",
        "run.completed",
    ]
    assert before[2]["data"] == {"name": "refund_status"}
    assert before[3]["data"] == {"blocked": True}
    first = inspect(run_id)
    assert first == inspect(run_id)
    assert first["count"] == 5
    # The debugger stores a safe placeholder for application-defined event names.
    assert [n["func_name"] for n in first["nodes"]] == [
        "hexagon.run.started",
        "hexagon.agent.claimed",
        "hexagon.tool.completed",
        "hexagon.custom",
        "hexagon.run.completed",
    ]
    assert "refund_status" not in json.dumps(first)
    assert client.external_events(run_id)["events"] == before
    print("Lookup ran once. Gate blocked the reply. Two fresh readers saw five nodes.")

    # Simulate closing the debugger during a busy shift, then catching up past page one.
    shift = client.track("night-shift", run_id)
    shift.claim()
    shift.emit("open", "tool.started", {"order": "fixture-order"})
    partial = inspect(shift.id)
    assert partial["count"] == 3
    for n in range(501):
        shift.emit(f"progress-{n}", "item.checked", {"line": n})
    shift.emit("close", "tool.completed", {})
    shift.finish()
    complete = inspect(shift.id)
    assert complete["nodes"][:3] == partial["nodes"]
    assert [row["seq_num"] for row in complete["nodes"]] == list(range(1, 507))
    assert complete == inspect(shift.id)
    assert "fixture-order" not in json.dumps(complete)
    print("Closed after 3. Reopened after another 503. Still 506 on the next read.")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    if sys.argv[1] == "inspect":
        read_trace(sys.argv[2])
    else:
        with TemporaryDirectory() as tmp:
            os.environ["ATHAR_DB_PATH"] = str(Path(tmp) / "shift.db")
            check(sys.argv[1])
