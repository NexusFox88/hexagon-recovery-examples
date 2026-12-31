# A review outlives the workflow process

A shop offers free shipping at 500. The first patch uses `> 500`. A test
for exactly 500 catches it. Can the workflow that requested the patch
restart and pick up the corrected result?

[Run the check on GitHub](https://github.com/NexusFox88/hexagon-recovery-examples/actions/workflows/stepwise.yml).
The [workflow](../.github/workflows/stepwise.yml) pins the example branch
by commit. It runs Stepwise's poll and recovery tests before installing
the optional SDK.

[check.py](check.py) pairs a runner and starts a Stepwise job and exits the process when
the poll suspends. While Stepwise is down, the fixture repeats the dispatch
against the local control plane, then
makes explicit review decisions on a disposable checkout.

* The first patch fails one test. A deterministic repair changes the
  comparison to `>= 500`. We approve the new revision, verify all three
  tests and keep the result without changing the original checkout.
* A second job receives a rejection. Its remote run ends as cancelled.
  A new Stepwise process opens the same SQLite file. The workflow must
  fail and the dispatch count must stay at one.

Both cases use real runner processes and PostgreSQL. The review decisions
are scripted. No model calls, hosted runners for the patch, or writes to a
remote Git service are needed.
