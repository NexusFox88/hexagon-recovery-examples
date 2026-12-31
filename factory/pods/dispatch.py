"""One caller per process. Keep cluster access and the Hexagon SDK outside the worker."""

import base64
import json
import os
import subprocess
import sys
import time
from hashlib import sha256
from pathlib import Path

from hexagon import Hexagon, HexagonError

from receipts import restore, retain

IMAGE = "board-worker:local"


def kube(*args, body=None):
    return subprocess.check_output(
        ["kubectl", "--context", "kind-board-demo", "-n", "board-proof", *args],
        input=json.dumps(body) if body else None,
        text=True,
        timeout=45,
    ).strip()


def pod(name):
    value = kube("get", "pod", name, "--ignore-not-found", "-o", "json")
    return json.loads(value) if value else None


def launch(name, task):
    kube(
        "create",
        "-f",
        "-",
        body={
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {"name": name},
            "immutable": True,
            "data": {"input": json.dumps(task)},
        },
    )
    kube(
        "create",
        "-f",
        "-",
        body={
            "apiVersion": "v1",
            "kind": "Pod",
            "metadata": {"name": name},
            "spec": {
                "automountServiceAccountToken": False,
                "enableServiceLinks": False,
                "restartPolicy": "Never",
                "activeDeadlineSeconds": 120,
                "securityContext": {
                    "runAsNonRoot": True,
                    "runAsUser": 10001,
                    "seccompProfile": {"type": "RuntimeDefault"},
                },
                "containers": [
                    {
                        "name": "worker",
                        "image": IMAGE,
                        "imagePullPolicy": "Never",
                        "securityContext": {
                            "allowPrivilegeEscalation": False,
                            "readOnlyRootFilesystem": True,
                            "capabilities": {"drop": ["ALL"]},
                        },
                        "resources": {
                            "requests": {"memory": "48Mi", "cpu": "150m"},
                            "limits": {"memory": "256Mi", "cpu": "1"},
                        },
                        "volumeMounts": [
                            {"mountPath": "/task", "name": "task", "readOnly": True},
                            {"mountPath": "/tmp", "name": "scratch"},
                        ],
                    }
                ],
                "volumes": [
                    {"name": "task", "configMap": {"name": name}},
                    {"name": "scratch", "emptyDir": {"sizeLimit": "64Mi"}},
                ],
            },
        },
    )


def deliver(path, fault):
    request = json.loads(Path(path).read_text())
    source, phase, task = request["source"], request["phase"], request["task"]
    name = "work-" + sha256(json.dumps([source, phase]).encode()).hexdigest()[:24]
    client = Hexagon.local()
    run = client.track("board-pod", source)
    saved = restore(client, run.id, request)
    if saved is not None:
        return saved
    try:
        run.claim(phase)
    except ValueError as exc:
        if str(exc) != "agent_not_running":
            raise
        return restore(client, run.id, request) or {"state": "unknown"}
    except HexagonError as exc:
        if exc.status != 409:
            raise
        # Reconcile the original request. Absence is not permission to start another Pod.
        existing = pod(name)
        if not existing:
            return restore(client, run.id, request) or {"state": "unknown"}
        stored = json.loads(kube("get", "configmap", name, "-o", "json"))["data"][
            "input"
        ]
        if json.loads(stored) != task:
            raise ValueError("Command ID reused for a different request")
    else:
        if fault == "before":
            os._exit(75)
        launch(name, task)
        if fault == "after":
            os._exit(75)

    deadline = time.monotonic() + 130
    while time.monotonic() < deadline:
        current = pod(name)
        if not current:
            return {"state": "unknown"}
        status = current["status"]["phase"]
        if status == "Succeeded":
            break
        if status == "Failed":
            raise RuntimeError(f"Worker {name} failed")
        time.sleep(1)
    else:
        raise TimeoutError(name)

    uid = current["metadata"]["uid"]
    result = json.loads(kube("logs", name))
    if result["parent"] != task["revision"] or result["state"] not in {
        "failed",
        "passed",
    }:
        raise ValueError("Invalid check receipt")
    if not base64.b64decode(result["bundle"], validate=True):
        raise ValueError("No Git delivery")
    result.update(uid=uid, name=name)
    retain(run, request, result)
    return result


if __name__ == "__main__":
    print(json.dumps(deliver(sys.argv[1], sys.argv[2])))
