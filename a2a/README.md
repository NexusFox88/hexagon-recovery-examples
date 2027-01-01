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
