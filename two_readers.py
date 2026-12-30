"""Stop two readers one message apart. Reopen both without calling the worker again."""

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from hexagon import Hexagon


def check(directory):
    key = uuid4().hex
    job = Hexagon.local().track("two-readers", key)
    job.claim()
    left, right = directory / "left.sqlite", directory / "right.sqlite"

    # The run and the claim take the first two IDs. Each reader has its own file.
    with closing(job.watch(left)) as a, closing(job.watch(right)) as b:
        first = [next(a), next(a)]
        second = [next(b), next(b)]
        for step in range(5):
            job.emit(f"step/{step}", "check.progress", {"step": step})
            first.append(next(a))
            second.append(next(b))
        if first != second or first[-1]["id"] != "7":
            raise RuntimeError("Readers diverged before the disconnect")
        a.close()
        job.emit("step/5", "check.progress", {"step": 5})
        second.append(next(b))
        if second[-1]["id"] != "8":
            raise RuntimeError("The second reader missed event 8")
    job.finish()

    # watch() yields saved history first. Replace the view on reopen.
    reopened = Hexagon.local().track("two-readers", key)
    if reopened.id != job.id:
        raise RuntimeError("The job identity changed")
    rows = list(reopened.watch(left))
    if rows != list(reopened.watch(right)) or rows[:8] != second:
        raise RuntimeError("Replaying changed the history")
    if [row["id"] for row in rows] != [str(i) for i in range(1, 10)]:
        raise RuntimeError("Missing or repeated event")
    if rows[-1]["type"] != "run.completed":
        raise RuntimeError("Missing terminal receipt")
    if sum(row["type"] == "agent.claimed" for row in rows) != 1:
        raise RuntimeError("Expected one execution claim")
    steps = [row["data"]["step"] for row in rows if row["type"] == "check.progress"]
    if steps != list(range(6)):
        raise RuntimeError("The work was duplicated or reordered")
    print("Readers closed at 7 and 8. Both recovered events 1 through 9 with one claim.")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        check(Path(temp))
