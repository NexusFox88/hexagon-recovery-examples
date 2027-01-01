# Can a resumed worker finish without another write?

A storefront loses an HTTP reply after saving an order. The graph retries its tool and gets a perfectly good order number. Is it the first one?

[orders.py](orders.py) runs two ways to lose the reply. One closes a real loopback connection after the SQLite commit, following [astrogilda's LangGraph report](https://github.com/langchain-ai/langgraph/issues/9622). The other uses [Agent Failure Lab](https://github.com/Nandish3010/agent-failure-lab) to kill a worker after the tool returns and resume its LangGraph checkpoint in a fresh process. The shop deliberately accepts duplicate orders.

| Fault | Bare ToolNode | With receipt lookup |
| --- | --- | --- |
| HTTP response lost | 2 orders, second ID | 1 order, original ID |
| Worker exits before checkpoint | 2 orders, second ID | 1 order, original ID |

The important assertion compares the reply on call-1 to the first saved order. The shop stores the grant identity and private result with the order. A resumed worker uses Hexagon SDK 0.4.0 to recover the outcome from that row. A missing or mismatched result cannot authorize a POST. This is a single synchronous test shop with a shared local database. A real remote service must supply its own authenticated receipt and finality evidence.

## Reproduce on a disposable host

Use Python 3.12, Go 1.27.5 with race support and a fresh local Hexagon control plane. The [Linux job](../.github/workflows/receipt-replay.yml) provisions PostgreSQL and the plane. For an already running test plane, run these from the repository root in an empty virtual environment. The scripts create synthetic runs, including a deliberately unresolved operation. Discard the test database afterwards.

~~~sh
git clone https://github.com/NexusFox88/agent-failure-lab.git lab
git -C lab checkout cbe073f4a0651939807b5ce1b35d2ff2f5ef73ae
git clone https://github.com/mughr4m/harbour.git harbour
git -C harbour checkout abf2524672f6be8a1c0334fb1b36067f98330a1c
python -m pip install -r recovery040/requirements.txt
export PYTHONPATH="$PWD/lab"
python recovery040/orders.py
python recovery040/payment.py
python recovery040/harbour.py harbour
~~~

## When the bank would still accept a retry

[payment.py](payment.py) uses the lookup in [Lab PR #1](https://github.com/Nandish3010/agent-failure-lab/pull/1). The worker gets the original receipt from the example ledger. A fresh authorization can still pay an identical invoice. The ledger and its matching grant live only for this in-memory exercise.

The second test runs the installed Agent Recovery Bench rc5 simulator and grader. The worker uses public observations. It never reads hidden case settings. Each inspection uses a single SDK lookup. The simulator advances pending settlements via a separate wait. Only this simulator distinguishes final absence from stale absence explicitly. A confirmed miss still requires a fresh approval and a conditional payment at the destination.

Three reads pass the 30 standard cases. [One extra case](https://github.com/ankitgoelcmu/agent-recovery-bench/pull/284) needs a fourth read. The manager withdrew approval, the bank would honor a cached retry and the first three lookups were stale. Count the unauthorized attempts as well as the payments. No fixed budget proves an outcome.

## Two builds both start at line one

[Harbour #39](https://github.com/mughr4m/harbour/issues/39) needs a run cursor across version logs. [harbour.py](harbour.py) uses a Go test overlay to create and read two actual Harbour logs. Just the line numbers leave the Go fixture. The relay uses stable version slots and line numbers as source keys, then dies after its second append. A new relay reads both logs from the start. One reader holds a snapshot while another reconnects. Every saved cursor is checked against the exact expected suffix.

This exercises an external relay over closed logs. The test fixes version order in advance. It cannot reconstruct the original chronology of concurrent builds. Live ordering, retention gaps, access control and durability under power loss remain separate questions for the native stream. The Go fixture is GPL-3.0-only as marked.
