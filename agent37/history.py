"""Lossless replay of an isolated, generated Agent37 stream through Hexagon."""

import base64
import hashlib
import json
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from hexagon import Hexagon

SIZE = 12289  # Force frame, UTF-8 and terminal payload splits.


def rebuild(rows):
    result = bytearray()
    for row in rows:
        if row["type"] == "gateway.bytes":
            if len(result) != row["data"]["offset"]:
                raise ValueError("Missing or reordered batch")
            result.extend(base64.b64decode(row["data"]["chunk"], validate=True))
    return bytes(result)


def check_frames(raw):
    text = []
    frames = raw.decode().split("\n\n")
    assert len(frames) == 120003 and frames.pop() == ""
    for n, frame in enumerate(frames):
        name, data = frame.split("\n")
        obj = json.loads(data.removeprefix("data: "))
        if n == 0:
            assert name == "event: response.created"
        elif n <= 120000:
            assert (
                name == "event: response.output_text.delta"
                and obj["text"] == str(n) + "\u00b7"
            )
            text.append(obj["text"])
        else:
            assert name == "event: response.completed"
            assert obj["output_text"] == "".join(text)


def trial(checkout, loader, directory):
    key = uuid4().hex
    job = Hexagon.local().track("gateway-replay", key)
    job.claim()
    digest = hashlib.sha256()
    offset = 0
    cache = directory / "reader.sqlite"
    # Subprocess accepts only a Gateway checkout. Never give it a customer stream.
    src = Path(__file__).with_name("capture.mjs")
    with subprocess.Popen(
        ["node", "--import", str(loader), str(src), str(checkout)],
        stdout=subprocess.PIPE,
    ) as proc:
        while block := proc.stdout.read(SIZE):
            data = {"offset": offset, "chunk": base64.b64encode(block).decode()}
            job.emit(f"bytes/{offset}", "gateway.bytes", data)
            digest.update(block)
            offset += len(block)
            if offset == 10 * SIZE:
                with closing(job.watch(cache)) as first:
                    partial = [next(first) for _ in range(12)]
                    assert hashlib.sha256(rebuild(partial)).digest() == digest.digest()
        if proc.wait(timeout=20):
            raise RuntimeError("Gateway capture failed")
    job.finish("completed", {"bytes": offset, "digest": digest.hexdigest()})
    # The source no longer exists. Resume the local reader and fetch a fresh
    # view independently, including every page beyond the first 500 rows.
    other = Hexagon.local()
    same = other.track("gateway-replay", key)
    assert same.id == job.id
    rows = list(same.watch(cache))
    cursor = "0"
    pages = 0
    fresh = []
    while True:
        page = other.external_events(job.id, after=cursor)["events"]
        if not page:
            break
        pages += 1
        for row in page:
            assert int(row["id"]) == int(cursor) + 1
            fresh.append({k: row[k] for k in ("id", "type", "data")})
            cursor = row["id"]
    assert pages > 1 and fresh == rows
    assert sum(row["type"] == "agent.claimed" for row in rows) == 1
    assert rows[-1]["type"] == "run.completed"
    full = rebuild(rows)
    assert (
        len(full) == offset
        and hashlib.sha256(full).hexdigest() == rows[-1]["data"]["digest"]
    )
    check_frames(full)
    try:
        rebuild(rows[:10] + rows[11:])
    except ValueError:
        pass
    else:
        raise AssertionError("Missing batch went undetected")
    print(
        f"Agent37: 120002 frames, {offset} bytes, {pages} pages. Resumed at 12 after source exit."
    )
    print(
        f"One terminal frame. Every delta in order. Missing batch rejected. SHA-256 {digest.hexdigest()}"
    )


if __name__ == "__main__":
    with TemporaryDirectory() as work:
        trial(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(work))
