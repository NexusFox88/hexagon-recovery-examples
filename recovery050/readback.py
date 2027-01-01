"""Replay the sanitized Growovo #95 timeline offline. No GitHub write client."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from core import action_claims as claims
from hexagon import Hexagon

TARGET = "org-a/repo-x#42"
AUTHOR = "agent-bot"
BODY = "synthetic first reply"
KEY = claims.stable_key("github", "reply", TARGET, BODY, AUTHOR)
MATCH = {
    "id": 9001002003,
    "target": TARGET,
    "author": AUTHOR,
    "body": BODY,
    "second": 1,
}


def dispatch(folder, run):
    claims.claim(folder, key=KEY)
    job = Hexagon.local().tracked(run)

    def post(grant):
        claims.phase(folder, key=KEY, phase="dispatching")
        # The offline fixture uses one synthetic single-writer endpoint with a
        # final snapshot. Production requires independent evidence of finality.
        (folder / "binding").write_text(
            json.dumps(
                dict(grant, claim=KEY, stop_id=str(uuid4()), receipt_id=str(uuid4()))
            )
        )
        os._exit(71)

    job.effect(
        "comment",
        intent="reply_v1",
        authorize=lambda: claims.claims(folder)[-1]["status"] == "claimed",
        execute=post,
        lookup=lambda _: None,
    )


def trial(records, expected):
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        job = Hexagon.local().track("readback", str(uuid4()))
        child = subprocess.run(
            [sys.executable, __file__, tmp, job.id], timeout=20, check=False
        )
        assert child.returncode == 71
        try:
            claims.claim(folder, key=KEY)
        except claims.DuplicateAction as error:
            assert error.state == "indeterminate"
        else:
            raise AssertionError("a second dispatch was allowed")
        binding = json.loads((folder / "binding").read_text())
        assert binding["claim"] == KEY

        def lookup(_snapshot):
            matches = [
                r
                for r in records
                if -5 <= r["second"] <= 13
                and claims.stable_key(
                    "github", "reply", r["target"], r["body"], r["author"]
                )
                == binding["claim"]
            ]
            if len(matches) != 1:
                return None
            return dict(binding, outcome="applied", reply=matches[0]["id"])

        def recover():
            return (
                Hexagon.local()
                .tracked(job.id)
                .effect(
                    "comment",
                    intent="reply_v1",
                    authorize=lambda: False,
                    execute=lambda _: raise_dispatch_error(),
                    lookup=lookup,
                )
            )

        def raise_dispatch_error():
            raise AssertionError("unexpected dispatch")

        result = recover()
        assert result["outcome"] == expected
        if expected == "applied":
            assert result["reply"] == MATCH["id"]
            # Simulate losing the result before the host records its final status.
            assert recover() == result
            claims.finish(folder, key=KEY, result="committed")
            job.finish()
        else:
            assert (
                "reply" not in result
                and job.operation("comment").read()["state"] == "active"
            )
            claims.finish(folder, key=KEY, result="indeterminate")
        assert claims.claims(folder)[-1]["status"] == (
            "committed" if expected == "applied" else "indeterminate"
        )
        assert sum(e["type"] == "operation.applied" for e in job.replay()) == int(
            expected == "applied"
        )
        assert all(
            text not in json.dumps(list(job.replay()))
            for text in (TARGET, BODY, str(MATCH["id"]))
        )
        other = claims.stable_key(
            "github", "reply", TARGET, "another approved reply", AUTHOR
        )
        assert claims.claim(folder, key=other)["status"] == "claimed"
        claims.finish(folder, key=other, result="not_dispatched")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    if len(sys.argv) == 3:
        dispatch(Path(sys.argv[1]), sys.argv[2])
    trial([MATCH], "applied")
    for rows in (
        [],
        [MATCH, dict(MATCH, id=9001002004)],
        [dict(MATCH, target="other")],
        [dict(MATCH, author="another")],
        [dict(MATCH, body="changed")],
        [dict(MATCH, second=-6)],
        [dict(MATCH, second=14)],
    ):
        trial(rows, "unknown")
    print(
        "Growovo: one receipt recovered, seven inconclusive snapshots held, separate claims allowed"
    )
