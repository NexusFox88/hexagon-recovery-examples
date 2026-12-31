"""Keep the fixture's Git bundle private. Commit only its digest with the check."""

import json
import os
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

STORE = Path(".receipts")


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def retain(run, request, result):
    raw = encode(result)
    digest = sha256(raw).hexdigest()
    STORE.mkdir(mode=0o700, exist_ok=True)
    with NamedTemporaryFile(dir=STORE, delete=False) as tmp:
        tmp.write(raw)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, STORE / digest)
    phase = request["phase"]
    summary = {k: result[k] for k in ("tip", "state", "exit", "uid")}
    summary.update(
        phase=phase,
        request_sha=sha256(encode(request)).hexdigest(),
        artifact_sha=digest,
    )
    run.emit("receipt/" + phase, "board.checked", summary)


def restore(client, run_id, request):
    """Return None only if this phase hasn't recorded a result yet."""
    cursor = 0
    end = int(client.external_run(run_id)["last_id"])
    while cursor < end:
        events = client.external_events(run_id, after=str(cursor))["events"]
        if not events:
            return {"state": "unknown"}
        for event in events:
            if event["id"] != str(cursor + 1):
                return {"state": "unknown"}
            cursor += 1
            if (
                event["type"] == "board.checked"
                and event["data"]["phase"] == request["phase"]
            ):
                receipt = event["data"]
                if receipt["request_sha"] != sha256(encode(request)).hexdigest():
                    raise ValueError("Command ID reused for a different request")
                digest = receipt["artifact_sha"]
                if len(digest) != 64 or any(
                    c not in "0123456789abcdef" for c in digest
                ):
                    raise ValueError("Invalid artifact reference")
                try:
                    raw = (STORE / digest).read_bytes()
                except FileNotFoundError:
                    return {"state": "unknown"}
                if sha256(raw).hexdigest() != digest:
                    raise ValueError("Damaged artifact")
                return json.loads(raw)
            if cursor == end:
                break
    return None
