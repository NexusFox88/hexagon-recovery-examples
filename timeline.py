"""Record structural events only. Both examples use a fresh synthetic job."""

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4


def run(executor, work, *, record=False):
    if not record:
        return work(lambda kind: None)

    from hexagon import Hexagon

    key = uuid4().hex
    job = Hexagon.local().track(executor, key)
    job.claim()
    sent = []

    def emit(kind):
        job.emit(f"step/{len(sent)}", kind)
        sent.append(kind)

    with TemporaryDirectory() as private:
        db = Path(private) / "reader.sqlite"
        # Disconnect while the job is still running. No work has started yet.
        with closing(job.watch(db)) as reader:
            prefix = [next(reader)]
        passed = work(emit)
        terminal = "completed" if passed else "failed"
        job.finish(terminal)

        reopened = Hexagon.local().track(executor, key)
        if reopened.id != job.id:
            raise RuntimeError("reopening the same job created a second run")
        rows = list(reopened.watch(db))
        if rows[: len(prefix)] != prefix or rows != list(reopened.watch(db)):
            raise RuntimeError("the reopened timeline changed")
        if [r["id"] for r in rows] != [str(i + 1) for i in range(len(rows))]:
            raise RuntimeError("gap or duplicate")
        if [r["type"] for r in rows if r["type"].startswith("check.")] != sent:
            raise RuntimeError("recorded steps differ")
        if rows[-1]["type"] != f"run.{terminal}":
            raise RuntimeError("missing terminal receipt")
        print(f"Reopened the same run twice. {len(rows)} ordered events, {terminal}.")
    return passed
