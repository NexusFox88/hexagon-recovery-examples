"""Reopen a completed repair in a fresh process after the cluster forgets it."""

import base64
import json
import os
from hashlib import sha256
from pathlib import Path

from check import git, send
from dispatch import deliver, kube, pod

from receipts import STORE, encode


def uids():
    return {
        item["metadata"]["uid"]
        for item in json.loads(kube("get", "pods", "-o", "json"))["items"]
    }


def rejected(path, reason):
    try:
        deliver(path, "none")
    except ValueError as exc:
        assert reason in str(exc)
    else:
        raise AssertionError("Unsafe redelivery")


def check():
    path = "repair-request.json"
    expected = json.loads(Path("repair.json").read_text())
    name = expected["name"]
    before = uids()
    assert len(before) == 7 and expected["uid"] not in before
    assert not pod(name)
    assert not kube("get", "configmap", name, "--ignore-not-found", "-o", "name")
    Path("repair.json").unlink()
    result = send(path=path)
    assert result == expected
    Path("recovered.bundle").write_bytes(
        base64.b64decode(result["bundle"], validate=True)
    )
    git("fetch", "-q", "recovered.bundle", "refs/heads/delivery")
    assert git("rev-parse", "FETCH_HEAD") == result["tip"]
    assert git("rev-parse", "FETCH_HEAD^") == result["parent"]
    changed = json.loads(Path(path).read_text())
    changed["task"]["edit"] = "subtotal"
    Path("changed.json").write_text(json.dumps(changed))
    rejected("changed.json", "different request")
    blob = STORE / sha256(encode(expected)).hexdigest()
    blob.write_bytes(b"broken")
    rejected(path, "Damaged artifact")
    blob.unlink()
    assert send(path=path) == {"state": "unknown"}
    assert uids() == before
    assert not kube("get", "configmap", name, "--ignore-not-found", "-o", "name")
    report = "After GC the original UID and Git commit matched. Changed input and corrupt data were rejected. Missing data stayed unknown. Seven Pods remained."
    print(report)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
            print("\n" + report, file=out)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    os.chdir(os.environ["BOARD_PROOF_DIR"])
    check()
