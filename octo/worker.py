"""A slow, finite job. The UI has no handle for stopping or restarting it."""

import sys
import time
from hashlib import sha256

from hexagon import Hexagon


def block(n):
    return (n.to_bytes(1, "big") + b"test-data") * 100000


def work(key):
    job = Hexagon.local().track("octo-browser", key)
    job.claim()
    digest = sha256()
    for n in range(1, 8):
        # Pace the computation so the connector hits several age limits.
        time.sleep(1.5 if n == 7 else 0.85)
        digest.update(block(n))
        job.emit(f"progress/{n}", "task.progress", {"step": n})
    job.finish("completed", {"digest": digest.hexdigest()})


if __name__ == "__main__":
    work(sys.argv[1])
