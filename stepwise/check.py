"""Stop Stepwise at a review, then reopen its SQLite database in another process."""

import asyncio
import json
import os
import subprocess as sp
import sys
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from hexagon import Hexagon
from stepwise.config import StepwiseConfig
from stepwise.engine import AsyncEngine
from stepwise.models import JobStatus, StepRunStatus
from stepwise.registry_factory import create_default_registry
from stepwise.store import SQLiteStore
from stepwise.yaml_loader import load_workflow_yaml


async def engine_process(mode, path, flow, key):
    store = SQLiteStore(str(path / "jobs.sqlite"))
    engine = AsyncEngine(
        store=store, registry=create_default_registry(StepwiseConfig())
    )
    saved = path / "job.json"
    if mode != "launch":
        engine.recover_jobs()
        await engine.reattach_surviving_runs()
    loop = asyncio.create_task(engine.run())
    try:
        if mode == "launch":
            job = engine.create_job(
                objective="Check our shipping threshold",
                workflow=load_workflow_yaml(flow),
                inputs={"request_id": key},
                workspace_path=str(path),
            )
            engine.start_job(job.id)
            async with asyncio.timeout(25):
                while True:
                    runs = {r.step_name: r for r in store.runs_for_job(job.id)}
                    if any(r.status == StepRunStatus.FAILED for r in runs.values()):
                        raise RuntimeError("Failed to dispatch the review")
                    if (
                        "watch" in runs
                        and runs["watch"].status == StepRunStatus.SUSPENDED
                    ):
                        break
                    await asyncio.sleep(0.1)
            run = runs["dispatch"].result.artifact["run_id"]
            saved.write_text(json.dumps({"job": job.id, "run_id": run}))
            print("Stepwise suspended on poll. Closing the first engine.")
        else:
            data = json.loads(saved.read_text())
            job = await engine.wait_for_job(data["job"], timeout=30)
            runs = store.runs_for_job(job.id)
            assert sum(r.step_name == "dispatch" for r in runs) == 1
            watch = next(r for r in runs if r.step_name == "watch")
            assert watch.result.artifact["run_id"] == data["run_id"]
            assert watch.result.artifact["state"] == mode
            assert job.status == (
                JobStatus.COMPLETED if mode == "completed" else JobStatus.FAILED
            )
            print(
                f"Second engine read {mode}. Stepwise job {job.status.value}. One dispatch."
            )
    finally:
        loop.cancel()
        with suppress(asyncio.CancelledError):
            await loop
        store.close()


def exercise(folder, example, flow):
    project = folder / "project"
    sp.run([sys.executable, str(example), str(project)], check=True, stdout=sp.DEVNULL)
    client = Hexagon.local()
    ref = "delivery-shop"
    invite = client.invite_runner(ref)
    runner = [sys.executable, "-m", "hexagon.runner", "--state", str(folder / "device")]
    device = sp.check_output(
        [
            *runner,
            "pair",
            "--server",
            client.base_url,
            "--config",
            str(project / "tasks.json"),
            "--allow-workspace",
            ref,
        ],
        input=invite["code"] + "\n",
        text=True,
        timeout=35,
    ).strip()
    try:
        env = dict(
            os.environ,
            HEXAGON_RUNNER_ID=device,
            HEXAGON_WORKSPACE=ref,
            HEXAGON_TASK="verify",
        )

        def tick():
            sp.run([*runner, "once"], check=True, stdout=sp.DEVNULL, timeout=45)

        def scenario(outcome):
            path = folder / outcome
            path.mkdir()
            key = str(uuid4())

            def engine(mode):
                sp.run(
                    [sys.executable, __file__, mode, str(path), str(flow), key],
                    env=env,
                    check=True,
                    timeout=50,
                )

            engine("launch")
            run = json.loads((path / "job.json").read_text())["run_id"]

            def actions():
                return client.runner_actions(run)["actions"]

            def decide(choice):
                action = actions()[-1]
                assert action["state"] == "review"
                client.decide_action(
                    run,
                    action["action_id"],
                    {"decision": choice, "revision": action["proposal"]["revision"]},
                )

            def deliver(operation):
                action = actions()[-1]
                client.deliver_action(
                    run,
                    action["action_id"],
                    operation=operation,
                    revision=action["approval"],
                )

            tick()
            inputs = path / "input.json"
            inputs.write_text(json.dumps({"request_id": key}))
            command_env = dict(env, JOB_ENGINE_INPUTS=str(inputs))
            retry = sp.check_output(["stepwise-hexagon", "start"], env=command_env)
            assert json.loads(retry) == {"run_id": run} and len(actions()) == 1
            inputs.write_text(json.dumps({"run_id": run}))
            assert (
                sp.check_output(["stepwise-hexagon", "check"], env=command_env) == b""
            )
            print(
                "Restarting the extension returned the same run. Review still pending."
            )
            if outcome == "completed":
                decide("approve")
                tick()
                assert actions()[-1]["receipt"]["tests"]["failed"] == 1
                deliver("repair")
                tick()
                tick()
                decide("approve")
                tick()
                report = actions()[-1]["receipt"]["tests"]
                assert report == {"total": 3, "failed": 0, "skipped": 0}
                deliver("keep")
                print(
                    "First patch failed at 500. Reviewed the repair. All three tests passed."
                )
            else:
                decide("reject")
                assert len(actions()) == 1
            assert client.external_run(run)["state"] == outcome
            engine(outcome)
            assert sum(a["action_id"] == "review" for a in actions()) == 1
            assert (
                project / "shop/shipping.py"
            ).read_text() == "def fee(total):\n    return 40\n"

        scenario("completed")
        scenario("cancelled")
    finally:
        client.revoke_runner(device)


if __name__ == "__main__":
    if len(sys.argv) == 5:
        asyncio.run(
            engine_process(
                sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
            )
        )
    else:
        with TemporaryDirectory() as folder:
            exercise(
                Path(folder).resolve(),
                Path(sys.argv[1]).resolve(),
                Path(sys.argv[2]).resolve(),
            )
