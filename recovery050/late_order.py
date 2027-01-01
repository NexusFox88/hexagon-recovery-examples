"""Run the delayed shop against a disposable Hexagon plane."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from hexagon import Hexagon
from test_late_order import Shop


def submit(job, shop, approval, authorized, *, crash=False):
    def enqueue(grant):
        shop.enqueue(grant["generation"], 500, grant)
        if crash:
            os._exit(73)
        shop.settle(grant["generation"])

    return job.effect(
        approval,
        intent="cart_v1",
        authorize=lambda: authorized,
        execute=enqueue,
        lookup=lambda grant: shop.lookup(grant["generation"], 500),
        max_reads=3,
        delay_ms=0,
    )


def exercise(path, cancel):
    client = Hexagon.local()
    job = client.track("shop", str(uuid4()))
    child = subprocess.run(
        [sys.executable, __file__, job.id, str(path)], check=False, timeout=30
    )
    assert child.returncode == 73
    shop = Shop(path)
    job = client.tracked(job.id)
    key = job.operation("original").read()["generation"]
    assert submit(job, shop, "original", False) == {"outcome": "unknown", "reads": 3}
    assert shop.orders() == []
    if not cancel:
        shop.settle(key)
    final = shop.settle(key, cancel=True)
    receipt = submit(job, shop, "original", False)
    assert receipt["receipt_id"] == final["receipt_id"]
    if cancel:
        assert receipt["outcome"] == "not_applied"
        assert submit(job, shop, "replacement", False)["outcome"] == "blocked"
        assert shop.orders() == []
        replacement = submit(job, shop, "replacement", True)
        assert replacement["outcome"] == "applied" and replacement["reply"] == 1
        assert Shop(path).settle(key) == final
        expected = job.operation("replacement").read()["generation"]
    else:
        assert receipt["outcome"] == "applied" and receipt["reply"] == 1
        expected = key
    assert submit(job, shop, "original", True) == receipt
    assert shop.orders() == [(1, expected, 500)]
    assert job.effect_metrics.snapshot()["execution_attempts"] == int(cancel)
    job.finish()
    print(
        f"Worker exit, 3 misses, original {receipt['outcome']}, one order from {'replacement' if cancel else 'original'}"
    )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    if len(sys.argv) == 3:
        submit(
            Hexagon.local().tracked(sys.argv[1]),
            Shop(Path(sys.argv[2])),
            "original",
            True,
            crash=True,
        )
        raise AssertionError("worker never dispatched")
    for cancel in (False, True):
        with TemporaryDirectory() as tmp:
            exercise(Path(tmp) / "shop.sqlite", cancel)
