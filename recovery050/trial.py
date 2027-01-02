"""Run one recovery experiment in a disposable local workspace."""

import argparse
import os
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPOS = {
    "plane": ("NexusFox88/Hexagon", "e6cda8f083788fcc1fe37423b1cb286ff812cdc6"),
    "lab": (
        "Nandish3010/agent-failure-lab",
        "8487ee786e1efdc96aa9555c23f0efe92265dd13",
    ),
    "bench": (
        "ankitgoelcmu/agent-recovery-bench",
        "2c79634c3ac2117a2e8d2b9456a8492080e27c30",
    ),
    "t07-shop": (
        "ankitgoelcmu/agent-recovery-bench",
        "91ea449e9465872464ca64ef28d31a490c171142",
    ),
    "handoff-checks": (
        "szymonsheng2045/agent-cost-checks",
        "425d59c16a1425622d8097f994c7aed22baa503d",
    ),
    "harbour": ("mughr4m/harbour", "abf2524672f6be8a1c0334fb1b36067f98330a1c"),
    "grow": ("roy-tong/Growovo", "9f92e699d1722d94b63d6f2f97d8cee10fb9675e"),
}
SOURCES = {
    "payment": ["lab", "bench"],
    "order": ["lab"],
    "t07": ["t07-shop"],
    "handoff": ["handoff-checks"],
    "agno": [],
    "harbour": ["harbour"],
    "readback": ["grow"],
}


def run_trial(case, root):
    home = root / "home"
    home.mkdir(mode=0o700)
    plane = root / "plane"
    data = home / ".hexagon/sdk-workspace"
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "LANG": "C",
        "LC_ALL": "C",
        "GIT_TERMINAL_PROMPT": "0",
        "HEXAGON_TELEMETRY": "0",
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    cases = list(SOURCES) if case == "all" else [case]
    if "harbour" in cases:
        for key in ("GOMODCACHE", "GOCACHE"):
            env[key] = subprocess.check_output(["go", "env", key], text=True).strip()

    def run(*cmd, cwd=root, output=None, **extra):
        try:
            result = subprocess.run(
                cmd,
                check=True,
                cwd=cwd,
                env={**env, **extra},
                capture_output=bool(output),
                text=True,
            )
        except subprocess.CalledProcessError as exc:
            if output:
                print(exc.stdout or "", end="")
                print(exc.stderr or "", file=sys.stderr, end="")
            raise
        if output == "agno":
            # Expected model failures can generate hundreds of traceback lines.
            lines = [
                line
                for line in result.stdout.splitlines()
                if line.startswith(
                    (
                        "agent failed protected",
                        "agent completed protected",
                        "tool EOF,",
                        "cancel=",
                    )
                )
            ]
            print("\n".join(lines) if lines else result.stdout + result.stderr)

    for name in dict.fromkeys(["plane"] + [n for c in cases for n in SOURCES[c]]):
        repo, ref = REPOS[name]
        print(f"Fetching {repo} at {ref[:10]}", flush=True)
        folder = root / name
        run("git", "init", "-q", folder)
        run(
            "git",
            "fetch",
            "-q",
            "--depth=1",
            "https://github.com/" + repo + ".git",
            ref,
            cwd=folder,
        )
        run("git", "checkout", "-q", "--detach", ref, cwd=folder)
    print("Installing the local API and test dependencies", flush=True)
    run(
        "npm",
        "ci",
        "--ignore-scripts",
        "--no-fund",
        "--no-audit",
        "--registry=https://registry.npmjs.org",
        "--replace-registry-host=always",
        "--fetch-timeout=60000",
        cwd=plane,
    )
    py = root / "venv/bin/python"
    install = ["uv", "pip", "install", "--quiet", "--python"]
    if case != "agno":
        run("uv", "venv", "--python", "3.12", root / "venv")
        if "payment" in cases or "order" in cases:
            run(*install, py, "-r", HERE / "requirements.txt")
        else:
            run(*install, py, "hexagon-agent-sdk==0.5.0")

    def check(name, *args, source="lab", python=py):
        print(f"\nRunning {name}", flush=True)
        run(
            python,
            HERE / name,
            *args,
            HEXAGON_DATA_DIR=str(data),
            PYTHONPATH=str(root / source),
            output="agno" if python != py else None,
        )

    def workspace(action):
        print(
            "Starting a private API and PostgreSQL"
            if action == "start"
            else "Stopping the private workspace",
            flush=True,
        )
        run(
            "npm",
            "run",
            "--silent",
            "workspace",
            "--",
            action,
            cwd=plane,
            output="workspace",
        )

    try:
        workspace("start")
        if "payment" in cases:
            check("payment.py")
            check("lab_refund.py")
            check("refund_overlap.py", source="bench")
            check("refund_restart.py", source="bench")
        if "t07" in cases:
            check("refund_timeout.py", source="t07-shop")
        if "handoff" in cases:
            checks = root / "handoff-checks"
            print("\nRunning export_handoff.py", flush=True)
            run(
                py,
                HERE.parent / "a2a" / "export_handoff.py",
                PYTHONPATH=os.pathsep.join(map(str, (checks, checks / "tests"))),
                HEXAGON_DATA_DIR=str(data),
            )
        if "order" in cases:
            check("parallel_reviews.py")
            check("dynamic_reviews.py")
            check("approved_lines.py")
            check("orders.py")
            check("late_order.py")
        if "agno" in cases:
            for version in ("3.0.10", "3.3.7"):
                print(
                    f"\nAgno {version}: expect a dropped connection and synthetic HTTP 500s. Compare payment counts.",
                    flush=True,
                )
                path = root / ("agno-" + version)
                run("uv", "venv", "--python", "3.12", path)
                agent = path / "bin/python"
                run(
                    *install,
                    agent,
                    "agno==" + version,
                    "openai==3.16.2",
                    "hexagon-agent-sdk==0.5.0",
                )
                for name in (
                    "invoice_retry.py",
                    "agno_disconnect.py",
                    "agno_cancel.py",
                ):
                    check(name, python=agent, source="empty")
        if "readback" in cases:
            check("readback.py", source="grow")
        if "harbour" in cases:
            check("harbour.py", root / "harbour", source="empty")
    finally:
        workspace("stop")


def stopped(data):
    # The workspace CLI retains service.pid after it verifies process exit.
    if (data / "postgres/postmaster.pid").exists() or (
        data / "quickstart.lock"
    ).exists():
        return False
    try:
        pid = int((data / "service.pid").read_text())
        if pid <= 1:
            return False
        os.kill(pid, 0)
    except (FileNotFoundError, ProcessLookupError):
        return True
    except (OSError, OverflowError, ValueError):
        return False
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=[*SOURCES, "all"], nargs="?", default="payment")
    case = parser.parse_args().case
    if (sys.platform, platform.machine()) not in (
        ("darwin", "arm64"),
        ("linux", "x86_64"),
    ) or os.getuid() == 0:
        parser.error("Use a non-root account on Apple silicon or Linux x86-64.")
    tools = ["git", "npm", "node", "uv"]
    if case in ("harbour", "all"):
        tools.append("go")
    if case in ("handoff", "all"):
        tools.append("openssl")
    for tool in tools:
        if not shutil.which(tool):
            parser.error(f"Install {tool} first.")
    root = Path(tempfile.mkdtemp(prefix="hx-", dir="/tmp"))
    print(f"Disposable workspace: {root}", flush=True)
    try:
        run_trial(case, root)
    finally:
        data = root / "home/.hexagon/sdk-workspace"
        if not stopped(data):
            raise SystemExit(f"Check service shutdown before removing {root}.")
        shutil.rmtree(root)
    print(f"Passed {case}. Removed the disposable workspace.")


if __name__ == "__main__":
    try:
        signal.signal(signal.SIGTERM, signal.default_int_handler)
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(f"{exc.cmd[0]} exited with status {exc.returncode}.")
