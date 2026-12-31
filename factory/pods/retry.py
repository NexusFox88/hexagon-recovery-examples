"""Run upstream verify_item in a process we can kill during send_followup."""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

from check import send


def verify(workspace, mode):
    sys.path.insert(0, workspace)
    from boards import factory_ops
    from boards.store import JsonRecord

    record = JsonRecord("board.json")
    board = record.read()
    (row,) = board["items"].values()
    receipt = "repair.json" if mode == "verify" else "failure.json"
    result = json.loads(Path(receipt).read_text())
    assert row["check_retries"] == (1 if mode == "verify" else 0)
    actions = []

    def save(run_id, item_id, **fields):
        assert run_id == board["id"]
        record.update(lambda state: state["items"][item_id].update(fields))

    def run_checks(task_id):
        assert task_id == row["task_id"]
        return result["checks"], None, 200

    def followup(task_id, prompt):
        assert task_id == row["task_id"]
        assert "cart" in prompt and "exit code 1" in prompt
        command = json.loads(Path("request.json").read_text())
        assert command["phase"] == f"check-{row['check_retries'] + 1}"
        repaired = send()
        assert repaired["state"] == "passed"
        if mode == "cut":
            # The remote worker has finished. No retry count or local receipt yet.
            os._exit(75)
        Path("repair.json").write_text(json.dumps(repaired))
        return {"task_id": task_id}, None

    # Supply the server callbacks used by verify_item. The fixture has no UI.
    srv = SimpleNamespace(
        BoardRunsManager=SimpleNamespace(_set_item=save, _run_record=lambda _: record),
        ClaudeTaskManager=SimpleNamespace(
            run_checks=run_checks, send_followup=followup
        ),
        BoardReviewManager=SimpleNamespace(
            attach_verification=lambda *a, **kw: actions.append(a[2]["state"]),
            log_factory_event=lambda *a, **kw: actions.append(kw["state"]),
        ),
        EventBroker=SimpleNamespace(
            publish=lambda topic, data: actions.append(data["op"])
        ),
    )
    verdict, verification = factory_ops.verify_item(srv, board["id"], board, row)
    saved = record.read()["items"][row["id"]]
    assert saved["check_retries"] == 1
    if mode == "recover":
        assert verdict == "retry" and saved["awaiting_check_retry"]
        assert actions == ["failed", "verify_retry"]
    else:
        assert mode == "verify" and verdict == "pass"
        assert verification["attempt"] == 2 and not saved["awaiting_check_retry"]
        assert actions == ["passed", "verified"]


if __name__ == "__main__":
    verify(*sys.argv[1:])
