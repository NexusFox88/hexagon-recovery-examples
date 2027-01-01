"""Reopen saved Harbour logs after a relay dies between append and checkpoint."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from hexagon import Hexagon

HERE = Path(__file__).resolve()


def fixture(repo, tmp):
    file = repo / "internal/run/versions_overlay_test.go"
    overlay = tmp / "overlay.json"
    output = tmp / "rows.json"
    overlay.write_text(
        json.dumps({"Replace": {str(file): str(HERE.with_name("versions_test.go"))}})
    )
    subprocess.run(
        [
            "go",
            "test",
            "-race",
            "-count=1",
            "-overlay",
            str(overlay),
            "-run",
            "^TestVersionCursors$",
            "./internal/run",
        ],
        cwd=repo,
        check=True,
        timeout=180,
        env=dict(os.environ, VERSION_ROWS=str(output)),
    )
    return json.loads(output.read_text())


def rows(job, after):
    return [e["source_id"] for e in job.replay(after) if e["type"] == "build.line"]


def check(repo, tmp):
    logs = fixture(repo, tmp)
    assert logs == [[1, 2], [1, 2]]
    # A local line cursor of 2 would discard the entire second version.
    assert not [i for i in logs[1] if i > logs[0][-1]]
    keys = [f"v{v}/{line}" for v, log in enumerate(logs) for line in log]
    job = Hexagon.local().track("build", str(uuid4()))
    first = job.emit(keys[0], "build.line")["id"]
    slow = job.replay(first)
    child = subprocess.run(
        [sys.executable, HERE, "--relay", job.id, keys[1]], check=False, timeout=15
    )
    assert child.returncode == 71
    # Pin A's snapshot after event 2, before the relay reads either log again.
    second = next(slow)
    assert second["source_id"] == keys[1]
    reopened = Hexagon.local().tracked(job.id)
    for key in keys:
        reopened.emit(key, "build.line")
    fast = Hexagon.local().tracked(job.id)
    assert rows(fast, first) == keys[1:]
    assert list(slow) == []
    assert rows(job, second["id"]) == keys[2:]
    history = list(job.replay())
    assert "private fixture text" not in json.dumps(history)
    assert rows(job, "0") == keys
    for i, event in enumerate(e for e in history if e["type"] == "build.line"):
        assert rows(fast, event["id"]) == keys[i + 1 :]
    job.finish()
    assert rows(fast, first) == keys[1:]
    print(
        "Harbour: [1,2] + [1,2], reader B saw 3 remaining, A caught up, 4 unique records"
    )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    if sys.argv[1] == "--relay":
        Hexagon.local().tracked(sys.argv[2]).emit(sys.argv[3], "build.line")
        os._exit(71)
    with TemporaryDirectory() as directory:
        check(Path(sys.argv[1]).resolve(), Path(directory))
