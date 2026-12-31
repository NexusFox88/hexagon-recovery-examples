"""Read a real device review through Agentling without giving it the patch."""

import os
import subprocess as sp
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from hexagon import Hexagon


def exercise(folder, example, pet):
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
    state = folder / "state"
    monitor = None
    try:
        run = client.track("code-review", uuid4().hex, workspace=ref)
        env = {**os.environ, "AGENTLING_STATE_DIR": str(state)}

        def watch():
            return sp.Popen(
                ["node", str(pet / "scripts/watch-hexagon.js"), run.id], env=env
            )

        def expect(wanted):
            for _ in range(200):
                if monitor.poll() is not None:
                    raise RuntimeError("Watcher exited early")
                path = state / ("hexagon__" + run.id)
                if path.is_file() and path.read_text() == wanted:
                    break
                time.sleep(0.05)
            else:
                print([e["type"] for e in client.external_events(run.id)["events"]])
                raise AssertionError(wanted)
            out = sp.check_output(
                [
                    "node",
                    "-e",
                    "const {StateWatcher}=require('./src/main/state-watcher'); const w=new StateWatcher({dir:process.env.AGENTLING_STATE_DIR}); w.poll();console.log(w.state)",
                ],
                cwd=pet,
                env=env,
                text=True,
            )
            assert out.strip() == wanted
            assert list(state.iterdir()) == [path]
            print("StateWatcher:", wanted, flush=True)

        monitor = watch()
        expect("thinking")
        client.dispatch_action(
            run.id, runner_id=device, task="verify", action_id="first"
        )
        expect("working")
        sp.run([*runner, "once"], check=True, timeout=45)
        action = client.runner_actions(run.id)["actions"][-1]
        assert action["state"] == "review"
        expect("attention")

        def inspect_pal(state):
            sp.run(
                ["node", str(Path(__file__).with_name("pal.mjs")), run.id, state],
                check=True,
                timeout=22,
            )

        inspect_pal("waiting")
        monitor.terminate()
        assert monitor.wait(timeout=12) == 0
        assert not list(state.iterdir())
        monitor = watch()
        expect("attention")
        client.decide_action(
            run.id,
            "first",
            {"decision": "reject", "revision": action["proposal"]["revision"]},
        )
        assert monitor.wait(timeout=12) == 0
        assert not list(state.iterdir())
        assert client.external_run(run.id)["state"] == "cancelled"
        inspect_pal("idle")
        assert len(client.runner_actions(run.id)["actions"]) == 1
        assert (
            project / "shop/shipping.py"
        ).read_text() == "def fee(total):\n    return 40\n"
        assert (
            sp.run(
                ["node", str(pet / "scripts/watch-hexagon.js"), run.id],
                env=env,
                timeout=15,
            ).returncode
            == 0
        )
        assert not list(state.iterdir())
        print(
            "One action. Rejection cleared the review. The original source file is unchanged."
        )
    finally:
        if monitor and monitor.poll() is None:
            monitor.terminate()
            monitor.wait(timeout=12)
        client.revoke_runner(device)


with TemporaryDirectory() as folder:
    exercise(
        Path(folder).resolve(), Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    )
