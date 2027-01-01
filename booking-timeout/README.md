# One row matches. Whose booking is it?

A receptionist books room 4 at 10:00. The request times out. A second receptionist books the same slot while the first request is still in flight. The database now shows a single new row for room 4 at 10:00.

Would you tell the first receptionist the booking went through?

This is a test case for [Verilays #199](https://github.com/yinoni/verilays/issues/199). The shop deliberately accepts overlapping bookings. It uses a private PostgreSQL cluster and the [upstream worker](https://github.com/yinoni/verilays/blob/4cb589fe2cdc91b8012260d1428a05049ddac81f/verilays/worker.py). No requests go to a booking service.

## Reproduce it without Hexagon

Use Python 3.12 and PostgreSQL 16 or 17 on Linux or macOS. Run as a regular user in a clean shell without webhook or tracing settings. Start in the root of this repository.

```sh
export PATH="$(pg_config --bindir):$PATH"
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r booking-timeout/requirements.txt
git clone --filter=blob:none --no-checkout https://github.com/yinoni/verilays.git .venv/verilays-src
git -C .venv/verilays-src checkout --detach 4cb589fe2cdc91b8012260d1428a05049ddac81f
export PYTHONPATH="$PWD/.venv/verilays-src"
python booking-timeout/run.py --bare
```

The first test commits the insert, raises a timeout and lets the caller retry. PostgreSQL holds two bookings. Verilays records a failed action and a verified one. There is no duplicate link.

The next two tests hold the first transaction open. We let an unrelated writer commit a matching record after the call started. Both times a search by room, time and creation window finds exactly one row. It belongs to the other request. The tests use a separate room for each run.

| First transaction | Rows visible at timeout follow-up | Rows after settlement | Verilays action |
| --- | ---: | ---: | --- |
| Commits later | 1 | 2 | failed |
| Rolls back | 1 | 1 | failed |

The second receptionist writes directly to PostgreSQL. Excluding rows already claimed by other tracked actions would still leave that row. The field search is a proposed recovery heuristic we test here. Verilays itself skips failed calls in this revision.

## Repeat with a receipt

Use a disposable [local Hexagon control plane](https://docs.hexagon.autos/en/start/install) with workspace access. This test creates two external run records in that workspace. It uses no sandbox or model. The temporary booking database disappears on exit.

```sh
python -m pip install hexagon-agent-sdk==0.5.0
python booking-timeout/run.py
```

Alternatively, run **Receipt and cursor recovery** in a fork under Actions. Pick **booking** for the isolated Linux test. It creates its own control plane.

The shop stores the Run, operation, generation and intent revision on the booking itself, in the same transaction. The reader checks all four and the requested fields. A fresh client reopens the job with write permission withdrawn.

| First transaction | While open | After settlement | Writer calls |
| --- | --- | --- | ---: |
| Commits later | unknown | applied, with the first receptionist's ID | 1 |
| Rolls back | unknown | unknown | 1 |

Only the test harness sees the rollback. An absent receipt gives the reader no proof that the writer has stopped. A second read must return the same answer. The original Verilays action stays failed in both cases. The SDK reads a separate business receipt and leaves that history alone.

A service that can't store or return a stable request reference needs a different source of evidence. If all you have is room and time, the two cases look identical when you have to decide whether to retry.
