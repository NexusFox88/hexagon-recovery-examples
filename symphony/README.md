# Did the order test run twice?

The worker that opened a job has gone away. All its replacement has is
a Symphony reconciliation request. There's no run ID in it.

[Symphony's execution contract](https://github.com/heavenstudio/symphony/blob/236eca665b08e5cbfeb28b12a34f45cbc3516a71/docs/engineering/EXECUTION_ADAPTER.md)
leaves the provider to the project. This example uses a Hexagon external run
as the job record. The project still runs the command.

## Run the check

Fork this repository and choose **Actions → Symphony lost start → Run workflow**.
Enable Actions in the fork if needed. The [workflow](../.github/workflows/symphony.yml)
builds the actual Symphony recorder and the proposed Rust
[wire example](https://github.com/NexusFox88/symphony/blob/bd445fa6f4e3f927e8eea2c01a22c00d5aa05179/crates/symphony-plugin/examples/lost_start.rs).
It starts a temporary control plane with PostgreSQL and installs the released
Node SDK. No provider account or model needed.

Two items cost 350 cents each. One test expects 700, another deliberately
expects 750. In both cases the test appends one line to a file when it runs.
The check counts those lines independently of the SDK.

```text
green -> completed | one command, one run, same generation
red -> failed | one command, one run, same generation
```

[The test host](check.mjs) saves the first answer for the Rust comparison
only. Each subsequent lookup starts a fresh [adapter process](receipt.mjs)
with a new worker fence and the original operation key. It reads the job
before and after Symphony records the test. A second POST could return the
same ID, so the check counts HTTP methods as well as jobs. The Rust example
checks both answers against their grants and compares resource generations.

An empty lookup stays unknown. A different board cannot find this job.
A changed input digest or runtime epoch cannot claim it. Only the test outcome
goes into the progress event. Commands and logs stay in the scratch checkout.

## What the board saved

The [board test](board.rs) runs against a separate PostgreSQL 18 scratch board.
The first coordinator admits a task. Its adapter gets a real Hexagon receipt,
then reports lost contact. The board must remember an unknown attempt with a
sent operation and no resource ID.

A second coordinator takes a new lease. Its adapter has to find the original
run by key. The board must now hold that run ID and clear the pending operation.
The dispatch state is `Starting`. The receipt says nothing about task completion.

The [test script](board.sh) adds this one test to a disposable checkout to
reuse Symphony's own task and database fixtures. The SDK and the test adapter
live here. The worker calls use trusted test grants over private pipes.
Neither exercise authenticates remote callers, dispatches cloud work or
approves a task on a live board.
