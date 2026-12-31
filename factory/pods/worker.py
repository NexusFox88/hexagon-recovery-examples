"""Run one fixed coding exercise and the repository's checks inside a Pod."""

import base64
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

import check_registry


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def work(folder):
    os.chdir(folder)
    request = json.loads(Path(os.environ.get("TASK_FILE", "/task/input")).read_text())
    phase = request["edit"]
    bundle = Path("input.bundle").resolve()
    bundle.write_bytes(base64.b64decode(request["bundle"], validate=True))
    git("clone", "-q", "-b", "delivery", str(bundle), "work")
    os.chdir("work")
    if git("rev-parse", "HEAD") != request["revision"]:
        raise ValueError("Unexpected branch tip")

    # Scripted edits make the failure and its repair reproducible without a model.
    path = Path("cart.py")
    if phase == "subtotal":
        path.write_text(
            "def total(rows):\n    return sum(price for price, qty in rows)\n"
        )
    elif phase == "quantity":
        path.write_text(
            path.read_text().replace("sum(price for", "sum(price * qty for")
        )
    elif phase == "review":
        with Path("test_cart.py").open("a") as tests:
            tests.write("assert total([]) == 0\n")
    elif phase == "boundary":
        qty = request["qty"]
        assert type(qty) is int and 0 <= qty <= 4
        with Path("test_cart.py").open("a") as tests:
            tests.write(f"assert total([(3, {qty})]) == {3 * qty}\n")
        # Leave enough time to measure scheduling overlap on a small CI runner.
        time.sleep(12)
    else:
        raise ValueError("Unknown exercise")
    git("add", "cart.py", "test_cart.py")
    git(
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "-qm",
        phase,
    )
    tip = git("rev-parse", "HEAD")
    checks, _, error = check_registry.load_repo_checks(os.getcwd())
    if error or not checks:
        raise RuntimeError("Missing .kc/checks.yaml")
    result = check_registry.run_checks(checks, os.getcwd(), revision=tip)
    output = Path("../output.bundle")
    git("bundle", "create", str(output), "refs/heads/delivery")
    return {
        "parent": request["revision"],
        "tip": tip,
        "state": result["state"],
        "checks": result,
        "exit": result["results"][0]["exit_code"],
        "bundle": base64.b64encode(output.read_bytes()).decode("ascii"),
    }


if __name__ == "__main__":
    if Path("/var/run/secrets/kubernetes.io/serviceaccount/token").exists():
        raise RuntimeError("Unexpected service account token")
    with tempfile.TemporaryDirectory() as root:
        print(json.dumps(work(root)))
