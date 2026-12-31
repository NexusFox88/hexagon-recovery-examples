"""Exercise a private Git fixture, real Pods and kube-coder's board retry policy."""

import base64
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from dispatch import kube
from hexagon import Hexagon


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def prepare():
    git("init", "-q", "-b", "delivery")
    Path(".kc").mkdir()
    Path(".kc/checks.yaml").write_text(
        "checks:\n  - name: cart\n    kind: test\n    run: python3 test_cart.py\n    timeout: 10\n"
    )
    Path("cart.py").write_text("def total(rows):\n    raise NotImplementedError\n")
    Path("test_cart.py").write_text(
        "from cart import total\nassert total([(7, 2), (5, 1)]) == 19\n"
    )
    git("add", ".kc", "cart.py", "test_cart.py")
    git(
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "-qm",
        "cart",
    )


def request(source, phase, edit):
    git("bundle", "create", "source.bundle", "refs/heads/delivery")
    task = {
        "revision": git("rev-parse", "HEAD"),
        "edit": edit,
        "bundle": base64.b64encode(Path("source.bundle").read_bytes()).decode("ascii"),
    }
    Path("request.json").write_text(
        json.dumps({"source": source, "phase": phase, "task": task})
    )


def send(fault="none"):
    cmd = [
        sys.executable,
        str(Path(__file__).with_name("dispatch.py")),
        "request.json",
        fault,
    ]
    proc = subprocess.run(
        cmd, stdout=subprocess.PIPE, text=True, timeout=200, check=False
    )
    if fault != "none":
        assert proc.returncode == 75
        return None
    proc.check_returncode()
    return json.loads(proc.stdout)


def accept(result, changed):
    assert result["parent"] == git("rev-parse", "HEAD")
    Path("update.bundle").write_bytes(base64.b64decode(result["bundle"], validate=True))
    git("fetch", "-q", "update.bundle", "refs/heads/delivery")
    assert git("rev-parse", "FETCH_HEAD") == result["tip"]
    assert git("rev-parse", "FETCH_HEAD^") == result["parent"]
    assert git("diff", "--name-only", "HEAD", "FETCH_HEAD") == changed
    git("merge", "-q", "--ff-only", "FETCH_HEAD")


def main(workspace):
    sys.path.insert(0, str(workspace.resolve()))
    from boards import runs
    from boards.store import JsonRecord

    client = Hexagon.local()
    board = "demo-" + uuid4().hex[:10]
    item = {"id": "story:1", "title": "Respect item quantities"}
    row = runs.new_run_item(item, content_hash=runs.content_hash(item))
    first = runs.new_run(
        runs.make_run_id(100, "aa01"), board, isolate=True, verify=True
    )
    source = runs.item_source(board, first["id"], row["id"])
    prepare()
    request(source, "start", "subtotal")
    send("after")
    (original,) = json.loads(kube("get", "pods", "-o", "json"))["items"]
    failed = send()
    assert failed == send()
    assert original["metadata"]["uid"] == failed["uid"]
    assert failed["state"] == "failed" and failed["exit"] == 1
    accept(failed, "cart.py")
    job = client.track("board-pod", source)
    cursor = client.external_run(job.id)["last_id"]
    row.update(task_id=job.id, disposition="ready")
    first["items"][row["id"]] = row
    record = JsonRecord("board.json")
    record.write(first)
    Path("failure.json").write_text(json.dumps(failed))
    request(source, "check-1", "quantity")

    def verify(mode):
        proc = subprocess.run(
            [
                sys.executable,
                str(Path(__file__).with_name("retry.py")),
                str(workspace),
                mode,
            ],
            timeout=240,
            check=False,
        )
        assert proc.returncode == (75 if mode == "cut" else 0)

    verify("cut")
    assert record.read()["items"][row["id"]]["check_retries"] == 0
    assert not Path("repair.json").exists()
    before = {
        p["metadata"]["uid"]
        for p in json.loads(kube("get", "pods", "-o", "json"))["items"]
    }
    assert len(before) == 2
    verify("recover")
    fixed = json.loads(Path("repair.json").read_text())
    assert fixed["uid"] in before
    verify("verify")
    print(
        "verify_item recovered the same repair Pod, advanced retries from 0 to 1 and passed attempt 2."
    )
    assert fixed == send()
    assert fixed["state"] == "passed" and fixed["exit"] == 0
    accept(fixed, "cart.py")
    job.finish()
    events = client.external_events(job.id, after=cursor)["events"]
    assert [e["data"]["uid"] for e in events if e["type"] == "board.checked"] == [
        fixed["uid"]
    ]

    review = runs.new_run(
        runs.make_run_id(200, "aa02"), board, origin="send_back", isolate=True
    )
    resumed = runs.new_run_item(
        item, content_hash=row["content_hash"], resume={"task_id": job.id}
    )
    new_source = runs.item_source(board, review["id"], resumed["id"])
    request(new_source, "start", "review")
    reviewed = send()
    assert reviewed["state"] == "passed" and reviewed["exit"] == 0
    accept(reviewed, "test_cart.py")
    client.track("board-pod", new_source).finish()
    git("init", "--bare", "-q", "accepted.git")
    git("push", "-q", "accepted.git", "HEAD:refs/heads/delivery")
    assert git("--git-dir=accepted.git", "rev-parse", "delivery") == reviewed["tip"]

    cut = runs.item_source(board, first["id"], "story:2")
    request(cut, "start", "subtotal")
    send("before")
    assert send() == {"state": "unknown"}
    all_pods = json.loads(kube("get", "pods", "-o", "json"))["items"]
    actual = {p["metadata"]["uid"] for p in all_pods}
    assert len(actual) == 3 and actual == {failed["uid"], fixed["uid"], reviewed["uid"]}
    assert all(p["status"]["phase"] == "Succeeded" for p in all_pods)
    assert all(
        p["status"]["containerStatuses"][0]["restartCount"] == 0 for p in all_pods
    )
    lines = ["| Command | Pod UID | Commit | Check |", "|---|---|---|---|"]
    for label, result in zip(
        ("Start", "Repair", "Send back"), (failed, fixed, reviewed)
    ):
        lines.append(
            f"| {label} | {result['uid']} | {result['tip'][:12]} | {result['state']} |"
        )
    lines.append("| Cut before dispatch | none | none | unknown |")
    print("\n".join(lines))
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
            print("\n".join(lines), file=out)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    workspace = Path(sys.argv[1]).resolve()
    with TemporaryDirectory() as tmp:
        os.chdir(tmp)
        main(workspace)
