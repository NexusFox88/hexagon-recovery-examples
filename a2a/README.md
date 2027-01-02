# Which task did the first send start?

A client sends a message. Its gateway waits for the task, then disappears before the client gets a reply. On reconnect the client still has its original message ID. Can it get the task back?

This test extends [the execution counter in A2A discussion 2753](https://github.com/a2aproject/A2A/discussions/2753). It runs the A2A Python SDK's default handler in memory with a fresh store for each send. A probe inside the executor records each invocation separately. The gateway never reads that counter. An [independent checker](https://github.com/szymonsheng2045/agent-cost-checks/tree/929c9e360d18e30cf3dd18685d3c4aac231910cc/a2a) grades the observations.

| What we do | What to check |
| --- | --- |
| Send twice and observe the first result twice | Three observations, two task IDs, two executor calls |
| Exit after committing the receipt, then read three times | Three observations, one original task ID, one executor call |
| Reuse the message ID as another sender | Two independent tasks across the two senders |
| Exit after the executor runs but before the receipt commits | Two reads return unknown. No second send. |

## Where the mapping lives

Before dispatch, the app saves a row keyed by the authenticated agent, tenant, sender and original message ID. That row points to an opaque Hexagon job. This fixture has one immutable request per row. The gateway records the completed A2A task, including its ID, with the grant in SQLite before returning to the client. A fresh process opens the original job and calls the read-only recovery method. The stored receipt stays in the app.

There is a gap between the executor doing work and the gateway learning the result. Kill the process there and the gateway has nothing it can safely return. A real system needs a destination lookup or a human decision. An empty lookup alone cannot authorize another send.

This exercises a blocking send with a synthetic executor. There is no remote transport, real authentication, streaming, model or bill. Use an authenticated scope from your backend. Verify permissions on each read and bind the immutable request to an approval before dispatch. Reusing a message ID with different content must fail before this example's gateway.

## Run it

Use a disposable local [Hexagon control plane](https://github.com/NexusFox88/Hexagon/tree/sdk-v0.5.0) and Python 3.11. The example creates test job records there. Run these commands from the root of this example repository.

```sh
git clone https://github.com/szymonsheng2045/agent-cost-checks.git checks
git -C checks checkout --detach 929c9e360d18e30cf3dd18685d3c4aac231910cc
python3.11 -m venv .venv
.venv/bin/python -m pip install a2a-sdk==1.4.1 hexagon-agent-sdk==0.5.0
.venv/bin/python a2a/replay.py checks/check.py
```

[Linux workflow](../.github/workflows/a2a-return.yml) starts a fresh control plane and PostgreSQL instance. The child deliberately exits with code 73 at each fault. The parent verifies the exit and the recovered task IDs. Keep assertions enabled.

## Can the sender account for each attempt?

The gateway used to save one approved job per sender and message, then one receipt if the call returned. That lets a reader find the task. It can't tell you how many times the sender tried to reach the agent.

[The checker author asked us to test that gap](https://github.com/a2aproject/A2A/discussions/2753#discussioncomment-20978483). [audit.py](audit.py) runs the same gateway with their [local recorder](https://github.com/szymonsheng2045/agent-cost-checks/blob/ec43b31cd974bc830c96d457fdbe929f721aa797/journal.py). The original example above keeps its original checker. With the same disposable plane and virtual environment, run these commands from the repository root.

```sh
git clone https://github.com/szymonsheng2045/agent-cost-checks.git audit-checks
git -C audit-checks checkout --detach ec43b31cd974bc830c96d457fdbe929f721aa797
.venv/bin/python a2a/audit.py audit-checks
```

| Where the gateway stops | Executor calls | What the sender can prove after restart |
| --- | ---: | --- |
| After recording the attempt, before dispatch | 0 | One attempt has no receipt |
| Inside the executor, before the gateway gets a task ID | 1 | One attempt has no receipt |
| After receiving the task, before saving the reply | 1 | One attempt has no receipt |
| After saving the reply, before the audit sees it | 1 | Three reads match the same attempt |
| Deliberately bypass the guard after a lost reply and send again | 2 | The second attempt has a task. The first still has no receipt |

Only the test harness sees the middle column. In the first three rows a recovery read gets the same answer. Keep the send on hold until the destination can confirm the outcome or a person can investigate. The checker never authorizes a resend.

In [dispatch](replay.py), the recorder commits a fresh attempt ID just before the blocking call. The app saves that reference **with** the returned task. After a restart, the gateway validates the receipt against the operation, then uses the saved reference for every observation. If it crashes after saving the reply but before updating the audit, the next read fills the gap. A second sender can reuse the original message ID and still see only their own result.

This fixture uses one handler call per dispatch, with no hidden transport retries. A wrapper above a retry loop can miss attempts. A prepared send row alone can't establish that a request reached the agent. No model or payment provider is involved. The journal contains identifiers. The test uses temporary synthetic records and prints counts only. Keep real journals private.

## Can the sender recover from a copy of the gateway database?

The gateway dies just after it commits the receipt. The sender still has an
open attempt. This time the test asks Hexagon to validate the stored grant
and takes a SQLite backup. It runs the [watcher's SQL view](https://github.com/szymonsheng2045/agent-cost-checks/blob/dbfef6b7d360c0468018bec76f81800d31ab0fe6/examples/incidents/hexagon_view.sql)
on that copy and leaves the sender journal for the watcher to reconcile.

The same message ID appears in two scopes. Only the original sender should
recover a receipt. Reopening the watcher must leave the journal at one
observation. The application receipt tells us the send completed. It cannot
tell us whether a separate charge went through.

Use the disposable workspace and Python environment above. The checker runs
locally. No hosted account or notification channel is involved.

```sh
git clone https://github.com/szymonsheng2045/agent-cost-checks.git receipt-checks
git -C receipt-checks checkout --detach dbfef6b7d360c0468018bec76f81800d31ab0fe6
.venv/bin/python a2a/receipt_copy.py receipt-checks
```

## Did the consumer already take the file?

For a fresh workspace run `python3 recovery050/trial.py handoff` from the
[repository root](../recovery050/README.md#reproduce-one-partner-report-locally).
To reuse the disposable workspace above, follow the steps below. It uses the
[agent-cost-checks](https://github.com/szymonsheng2045/agent-cost-checks/tree/425d59c16a1425622d8097f994c7aed22baa503d)
loopback HTTPS fixture, its local handoff report, and two Hexagon runs.
You need OpenSSL on PATH. All files and database rows are synthetic.

```sh
git clone https://github.com/szymonsheng2045/agent-cost-checks.git handoff-checks
git -C handoff-checks checkout --detach 425d59c16a1425622d8097f994c7aed22baa503d
PYTHONPATH="$PWD/handoff-checks:$PWD/handoff-checks/tests" .venv/bin/python a2a/export_handoff.py
```

- **Moved CSV.** The consumer moves the file and saves the import and its
  acknowledgement in one SQLite transaction. The empty source path leaves
  the sender on hold. Even a one-byte change to a same-length request fails
  the match. Reading the original acknowledgement resolves the operation
  and the watcher suppresses a repeat.
- **Expired key.** The destination remembers a key for three seconds. A
  matching guarantee makes a retry a candidate for review. It never grants
  permission to send. Reopening the report after expiry puts it on hold,
  even before another poll. A control on a separate database copy repeats
  the write after expiry and leaves two rows. The guarded path has one.

The consumer owns the acknowledgement in this example. The watcher only
reads evidence. No hosted monitoring or notification service is involved.
