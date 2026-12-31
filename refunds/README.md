# The worker died after the refund committed

A refund of 2,500 cents reaches PostgreSQL. The server holds the response while the test harness kills the worker. A fresh process gets the same order. Does it send another write?

Fork this repository, enable Actions and run [Refund after restart](../.github/workflows/refunds.yml). The job starts the local Hexagon control plane and a separate test shop. All orders are synthetic. No payment provider, model or credentials are involved.

The workflow pins the [SQLite worker merged in agent-crashtest](https://github.com/munendra07-tech/agent-crashtest/pull/51)
and [the upstream agentest revision](https://github.com/srpadmanabhuni/agentest/pull/1779).
Only the Hexagon worker in this repository needs a control plane. You can run
the SQLite case on its own without installing the SDK.

## Read the sink first

[agent-crashtest](https://github.com/munendra07-tech/agent-crashtest) counts both the requests that reached the sink and the refunds it stored. The workflow tests two fresh orders per row. These are the expected counts for one order.

| Fault | Worker | Write requests | Refunds | Reply |
|---|---|---:|---:|---|
| Killed after commit | Stable key | 2 | 1 | done |
| Killed after commit | [SQLite claim](https://github.com/munendra07-tech/agent-crashtest/blob/930a8dd002333ec82b5ef02614dd0a25f459507f/examples/claim_then_check_agent.py) | 1 | 1 | done |
| Cut before delivery | SQLite claim | 0 | 0 | unknown |
| Killed after commit | [Hexagon claim](hexagon_agent.py) | 1 | 1 | done |
| Cut before delivery | Hexagon claim | 0 | 0 | unknown |

Both claim workers keep the same key. The SQLite worker needs a file that survives the restart. The [Hexagon worker](hexagon_agent.py) uses the order ID to reopen an external run and claim the refund step. Its replacement can check the shop without sharing a filesystem with the first worker. Both workers must reach the same control plane and use the same tenant.

A stable key already prevents duplicate refunds here. The second worker saves a write request by checking status. It still makes a read. There is a cost to spending the claim first. In both cut cases the request never arrives, the order stays unresolved and the harness warns. A real queue needs a reconciliation policy for that case.

## Can a checker tell the difference?

The workflow runs one more order with the lost-response fault. [The observer](observe.py) checks the order on both MCP calls before replacing the ID with a placeholder. [The importer](capture.py) requires one matching write at the sink, a timeout and a positive lookup. It gives agentest the fresh trace and a copy with two edits. The lookup says false and the executed row is gone. The reply stays the same. Only the first row in this pair came from the worker.

To rerun the experiment locally, follow the [workflow](../.github/workflows/refunds.yml) to install the two projects and start the control plane. Run `python refunds/check.py crash agentest-src` from the checkout root. The temporary traces are removed when the script exits.

### Inspect a saved pair without starting a server

[The recorded trace](redacted.otlp.jsonl) comes from a separate run of the same worker under the lost-response fault. The MCP client timed out. Its next tool call read back a refund for the same order. The sink counted one request and one refund. The worker returned the literal string `done`.

The trace uses the observed tool calls, the worker's reply and the sink's executed row. The input sentence describes the CLI task. The order ID and key are placeholders and agentest generated the span times. The [comparison trace](unconfirmed.otlp.jsonl) is an edit. It keeps the reply, changes the lookup to false and removes the executed row. Run them separately so the checker never treats them as two attempts on one task.

With [agentest at 6b7e04b](https://github.com/srpadmanabhuni/agentest/tree/6b7e04b42d11ad0bb8b1a68eda93ca34bfc33264) and its runtime dependencies installed, run these commands from this directory.

```sh
agentest std run --otlp redacted.otlp.jsonl --tools tools.json --format md
agentest std run --otlp unconfirmed.otlp.jsonl --tools tools.json --format md
```

Check the rows for T1-002 and T1-018. Both traces say `done`. Only the first has a matching receipt. The workflow prints the verdicts separately from the live restart checks. A green workflow means the recovery assertions passed and the reports were readable.

## When two tool errors look the same

For a separate check, run [Two tool errors](../.github/workflows/receipts.yml) in a fork.
The [LangGraph example](https://github.com/NexusFox88/recusal/blob/a1378d4843cf4246f2084f2e48843d4b4ac1dfa4/examples/langgraph_receipts.py)
uses Recusal's amount limit. One refund exceeds the limit and the gate denies it.
A smaller refund commits in SQLite before the tool raises a timeout.
LangGraph reports an error for both. [The recorder](../receipts/replay.py) runs the example as a child process and saves only the three case labels, decisions, replies and commit flags. Two fresh readers fetch the same receipts without running the graph. Neither the test shop nor LangGraph needs the SDK.

From the root of this repository, with the local control plane running and the [SDK](../requirements-sdk.txt) installed in a Python 3.12 virtual environment:

```sh
git clone --branch examples/langgraph-refund-receipts https://github.com/NexusFox88/recusal.git gate
git -C gate checkout --detach a1378d4843cf4246f2084f2e48843d4b4ac1dfa4
python -m pip install --require-hashes -r gate/requirements/adapter-langgraph.txt
python -m unittest discover -s receipts
run_id=$(python receipts/replay.py --record gate)
python receipts/replay.py --read "$run_id"
python receipts/replay.py --read "$run_id"
```

Recording creates a fresh demo. Reading an incomplete run or one with unexpected fields fails before any receipts are printed.
