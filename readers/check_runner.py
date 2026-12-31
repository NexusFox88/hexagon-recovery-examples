"""Two real opt-in runner tasks, no external provider or network service."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

import agent_tracedown as tdn
from agent_tracedown.integrations import hexagon
from hexagon import Hexagon, SQLiteTimeline
from tracedown_server.rca.engine import analyze


def case(folder, expected):
    work = folder / "project"
    work.mkdir()
    (work / "report").write_text("file ready")
    profile = folder / "tasks.json"
    ref = "private-" + uuid4().hex
    profile.write_text(
        json.dumps(
            {
                "workspace_ref": ref,
                "root": str(work),
                "tasks": {
                    "validate": {
                        "argv": [
                            str(Path(sys.executable).resolve()),
                            "-I",
                            "-c",
                            f"from pathlib import Path; raise SystemExit(Path('report').read_text() != {expected!r})",
                        ]
                    }
                },
            }
        )
    )
    client = Hexagon.local()
    invite = client.invite_runner(ref)
    runner = [sys.executable, "-m", "hexagon.runner", "--state", str(folder / "device")]
    device = subprocess.check_output(
        [
            *runner,
            "pair",
            "--server",
            client.base_url,
            "--config",
            str(profile),
            "--allow-workspace",
            ref,
        ],
        input=invite["code"] + "\n",
        text=True,
        timeout=35,
    ).strip()
    try:
        mem = tdn.MemoryExporter()
        tdn.init(project="demo", exporter=mem)
        job = client.create_external_run(
            {"executor": "checks", "external_id": str(uuid4()), "workspace_ref": ref}
        )["id"]
        args = {
            "action_id": "private-validation",
            "runner_id": device,
            "task": "validate",
        }
        client.dispatch_action(job, **args)
        assert hexagon.trace_run(job) is None and not mem.spans
        with SQLiteTimeline(folder / "events.db") as view:
            stream = client.follow_external_run(job, view)
            assert next(stream)["type"] == "run.started"
            stream.close()
        subprocess.run([*runner, "once"], check=True, timeout=30)
        action = client.dispatch_action(job, **args)
        success = expected == "file ready"
        assert action["state"] == ("succeeded" if success else "failed")
        client.finish_external_run(
            job,
            {
                "source_id": "result",
                "state": "completed" if success else "failed",
                "data": {},
            },
        )
        with SQLiteTimeline(folder / "events.db") as view:
            assert len(list(client.follow_external_run(job, view))) == 5
        assert hexagon.trace_run(job)
        assert len(mem.spans) == 2
        (tool,) = [s for s in mem.spans if s["kind"] == "tool"]
        assert tool["status"]["code"] == ("OK" if success else "ERROR")
        assert all(
            v not in json.dumps([mem.spans, mem.blobs])
            for v in [
                job,
                device,
                ref,
                "private-validation",
                "validate",
                "file ready",
                expected,
            ]
        )
        if not success:
            rc = analyze(mem.spans, mem.blobs)["root_cause"]
            assert rc["span_id"] == tool["span_id"]
            assert rc["category"] == "tool_failure", rc
            print("Root cause:", rc["category"])
        offline = tdn.MemoryExporter()
        tdn.init(project="demo", exporter=offline)
        with SQLiteTimeline(folder / "events.db") as view:
            assert hexagon.trace_events(view.read(job))
        assert sorted((s["name"], s["status"]["code"]) for s in mem.spans) == sorted(
            (s["name"], s["status"]["code"]) for s in offline.spans
        )
        print(
            "Report check", action["state"], "live and offline agree, no private data"
        )
    finally:
        client.revoke_runner(device)


for content in ["file ready", "file missing"]:
    with tempfile.TemporaryDirectory() as root:
        case(Path(root).resolve(), content)
