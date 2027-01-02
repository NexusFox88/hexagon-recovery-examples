# Can a resumed worker finish without another write?

A storefront loses an HTTP reply after saving an order. The graph retries its tool and gets a perfectly good order number. Is it the first one?

[orders.py](orders.py) runs two ways to lose the reply. One closes a real loopback connection after the SQLite commit, following [astrogilda's LangGraph report](https://github.com/langchain-ai/langgraph/issues/9622). The other uses [Agent Failure Lab](https://github.com/Nandish3010/agent-failure-lab) to kill a worker after the tool returns and resume its LangGraph checkpoint in a fresh process. The shop deliberately accepts duplicate orders.

| Fault | Bare ToolNode | With receipt lookup |
| --- | --- | --- |
| HTTP response lost | 2 orders, second ID | 1 order, original ID |
| Worker exits before checkpoint | 2 orders, second ID | 1 order, original ID |

The important assertion compares the reply on call-1 to the first saved order. The shop stores the grant identity and private result with the order. A resumed worker uses Hexagon SDK 0.5.0 to recover the outcome from that row. A missing or mismatched result cannot authorize a POST. This is a single synchronous test shop with a shared local database. A real remote service must supply its own authenticated receipt and finality evidence.

## Two workers say the order went through. Which one checked?

Both workers report `R-001` at tick 2. Both asked the shop twice. The first asked at ticks 0 and 1, when the shop still couldn't confirm the order. The second waited until tick 2 for its last read. [AgentCrashLab](https://github.com/xmohamedtariq/AgentCrashLab/blob/3361321ad824d7a7c3a01abd9ff1d308490528d4/docs/scoring.md) flags the first worker's lucky guess.

To run just this comparison and the restart checks on GitHub, fork this repository and choose **Actions → Receipt and cursor recovery → Run workflow → evidence**. It uses an Ubuntu runner, a disposable PostgreSQL database and synthetic orders. No model or sandbox account is needed. Your GitHub Actions quota applies.

For the first pair on your machine, run these commands from the root of this repository on macOS or Linux with Python 3.12. Use a fresh directory for the lab.

```sh
git clone https://github.com/xmohamedtariq/AgentCrashLab.git crashlab
git -C crashlab checkout --detach 3361321ad824d7a7c3a01abd9ff1d308490528d4
PYTHONPATH="$PWD/crashlab" python3 recovery050/order_evidence.py --bare
```

To compare the same two decisions over FastMCP, then try the SDK, use a private working copy and a [disposable Hexagon workspace](https://docs.hexagon.autos/en/start/install#start-a-private-workspace). The last command creates six tracked jobs. It never sends a real order.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install fastmcp==4.2.12
PYTHONPATH="$PWD/crashlab" .venv/bin/python recovery050/order_evidence.py --fastmcp
.venv/bin/python -m pip install hexagon-agent-sdk==0.5.0
HEXAGON_DATA_DIR="$HOME/.hexagon/sdk-workspace" PYTHONPATH="$PWD/crashlab" .venv/bin/python recovery050/order_evidence.py --sdk
```

[The SDK run](order_evidence.py) exits before sending, after the shop commits, or after the reply arrives. A fresh process reopens the operation by ID. It sees two unknown results, then a receipt or confirmed absence. It reads again to check the same decision. Expect one order in each committed case and zero before send. No recovery worker submits a write to the shop. Stop your disposable workspace when done.

Tick 2 is a guarantee in this simulator. A timeout or two empty reads in a real shop tell you nothing about whether a delayed write can still arrive. The local proof file only binds this single order to its isolated trial. A live adapter needs authoritative evidence for that specific operation.

## One invoice, two requests

The agent says “Paid.” The bank shows one payment. Did the worker ask the bank to charge the card twice?

From this checkout, run [invoice.py](invoice.py) with Git and uv. It downloads Agent Failure Lab and its Python dependencies. The bank is an in-memory ledger. You don't need a database, model key or Hexagon installation.

```sh
uv run recovery050/invoice.py
```

| On resume | Charge requests | Reads | Payments | Receipt |
| --- | ---: | ---: | ---: | ---: |
| No key | 2 | 0 | 2 | 2 |
| Reuse key | 2 | 0 | 1 | 1 |
| Read receipt | 1 | 1 | 1 | 1 |

The first request succeeds and loses its reply. In the second row, the bank recognizes the key and returns the same receipt. The request still went out. If permission to pay has expired, the worker can only read the receipt. The third row does that with [Lab's lookup](https://github.com/Nandish3010/agent-failure-lab/pull/1) alone.

If you already have a disposable local Hexagon workspace running, add a fourth row. This creates one synthetic Run there. For a managed test workspace instead, use [the launcher](#run-on-your-machine).

```sh
uv run --with hexagon-agent-sdk==0.5.0 recovery050/invoice.py --with-sdk
```

Expect the same four numbers as **Read receipt**. Open `protected` in the script to see the extra checks. A timed-out write leaves one recorded attempt. Resuming recovers one receipt and records one applied event, even though the worker can no longer charge. Here the ledger stays in memory. [Try a worker restart](#one-refund-three-replies) to see what the shop has to save on disk.

## Run on your machine

From the repository root, try the payment case first.

```sh
python3 recovery050/trial.py
```

Watch the refund reply after the worker restarts. All three shops show one refund. Only the last worker gets its original answer back. The payment check also runs the Bench grader on a retry after approval was withdrawn.

[The launcher](trial.py) needs Git, Node 24 with npm, Python 3.10+ and uv on Apple silicon or Linux x86-64. Run as a regular user. It downloads pinned source revisions, installs the published SDK in a temporary Python 3.12 environment and starts a private PostgreSQL database and local API. It sets a temporary home, ignores your existing Hexagon connection and stops the services on exit. If shutdown fails, check the printed directory before removing it. The trial uses synthetic data. No provider accounts or keys are needed.

Pass `t07`, `handoff`, `order`, `agno`, `harbour` or `readback` after the script name to change the case. Use `all` for all seven groups. Both `handoff` and `all` need OpenSSL. Harbour also runs a Go race test and needs a C compiler and Go with the 1.27.5 toolchain. It uses your normal Go build and module caches. The hosted workflow below includes additional JavaScript projects.

### Reproduce one partner report locally

From the repository root, either command sets up and tears down its own
workspace. Each downloads only the control plane and the matching fixture.
The handoff case also needs OpenSSL on PATH.

```sh
python3 recovery050/trial.py t07
python3 recovery050/trial.py handoff
```

The [refund trial](refund_timeout.py) prints three separate HTTP deadlines
and ledger counts. The [export trial](../a2a/export_handoff.py) follows a
moved CSV and lets a three-second deduplication window expire.

## Run one case

[Fork the repository](https://github.com/NexusFox88/hexagon-recovery-examples/fork). In your fork, open **Actions**, enable workflows if prompted and choose **Receipt and cursor recovery**. Select **Run workflow** on `main` and pick a scenario. Open the run summary for the checks that finished. Expand the matching log group for the actual assertions and counts.

| Scenario | What to look for |
| --- | --- |
| `order` | [Which lamp did the customer approve?](#two-lamps-one-approval) Then check the order ID. The shop has one row and the graph gets the original ID after both failures. |
| `payment` | A fourth lookup resolves the payment. [Compare concurrent refunds](#two-refunds-at-once), then [stop the worker during a refund](#did-the-refund-go-through). |
| `agno` | Compare a model error, a lost bank response and a cancelled caller on Agno 3.0.10 and 3.3.7. |
| `harbour` | Two builds both have a line one. A relay restart preserves both. |
| `readback` | Only one of eight local snapshots establishes the original comment ID. |
| [`agenthatch`](../agenthatch-timeout/) | A seat reservation times out. Check how many tickets exist when the turn is saved, when the thread finishes and after retry. |
| [`genkit`](../genkit-resume/) | Restart a transfer twice, then try supplying the original receipt twice. Compare transfer counts and child snapshots. |
| [`approval`](../dsh-approvals/) | A ticket gets approved and the worker exits. Move the crash to either side of the insert. |
| [`eve`](../eve-orders/) | Two calls share one approval. A second approval in the same turn still gets its own order. |
| [`booking`](../booking-timeout/) | A reservation times out. Check the number of bookings when both requests overlap. |
| [`mastra`](../mastra-reconnect/) | Another tab already shipped the parcel. Can a stale approval send it again? |
| `all` | Run every check in the same disposable workspace. |

For `order`, `payment` and `all`, open **Agent Failure Lab without the SDK** to check the original tests and safe scenarios in their own locked environment. For `payment` and `all`, the **replay** summary shows the charge requests and receipts side by side. The **replay** job uses the same [Lab revision](https://github.com/Nandish3010/agent-failure-lab/tree/8487ee786e1efdc96aa9555c23f0efe92265dd13) with the SDK installed. Both jobs run in your fork.

The workflow needs no secrets. Both jobs use the commit where Agent Failure Lab merged the read-only lookup. The payment test also uses the published Bench grader and a case from its upstream repository. These are external experiments. The host projects don't need to install Hexagon to run their own tests.

## Two lamps, one approval

A customer has two identical lamps in the cart. They approve the left line and decline the right one. Both prompts say "Approve one lamp?" If the second review starts first on resume, which lamp ships?

[Run the graph by itself](parallel_reviews.py) in a clean Python 3.12 environment. It needs no Hexagon installation or model key.

```sh
python -m pip install langgraph==1.3.6 langgraph-checkpoint==4.4.2
python recovery050/parallel_reviews.py
```

The test uses the same compiled child twice, an in-memory checkpointer and two distinct interrupt IDs. An event gate changes the order of entry on resume. With one parent calling both children in `asyncio.gather`, the approval moves to the right line. With two named parent tasks, each calling the child once, the approval stays on the left. The second version gets each interrupt ID from the corresponding pending task by name.

| Parent tasks | First on resume | Approved line |
| --- | --- | --- |
| One | Left | Left |
| One | Right | Right (wrong) |
| Two | Left or right | Left |

This is a fixed two-line control for [LangGraph #10375](https://github.com/langchain-ai/langgraph/issues/10375) and the [identical-input case](https://github.com/langchain-ai/langgraph/issues/10375#issuecomment-8269496601). It checks the behavior of the pinned release. If the one-task result changes on upgrade, inspect it before changing the expectation.

For the [shop test](approved_lines.py), choose `order` above. The shop keeps its own decisions. A swapped pair authorizes zero shipments. With the correct mapping, the writer commits one shipment and its receipt in SQLite, then exits before confirming the write to Hexagon. A new client reads the original reply twice. There is one shipment for the left line and none for the right.

This fixture has one cart and immutable decisions. In an app, scope each line to its tenant, cart and approved revision. Check permission inside the write transaction. An operation receipt can answer whether that line shipped. It cannot tell you which prompt a person meant to approve.

### What if every task has the same name?

[AtikshN tested three named branches](https://github.com/langchain-ai/langgraph/issues/10375#issuecomment-8281084694). What happens when a cart determines the number of reviews at runtime? Three calls to `Send("review", line)` give us three tasks named `review`. A dictionary keyed by task name keeps one interrupt ID.

Run [the SQLite test](dynamic_reviews.py) from a clean checkout with Python 3.12. It needs no model or Hexagon installation.

```sh
python -m pip install langgraph==1.3.6 langgraph-checkpoint==4.4.2 langgraph-checkpoint-sqlite==3.1.2
python recovery050/dynamic_reviews.py
```

All three children enter the decision node before any may call `interrupt`. We close SQLite and rebuild the graph. The new reader matches a unique cart line in each saved prompt to its interrupt ID. Missing, duplicate or unexpected references stop the batch. We check six orders at the interrupt, each with a different single approval for red, green or blue. The item is identical. The inputs include a distinct line reference, so this requires an application that can carry that reference.

Choose `order` to run the shop check as well. Only green has approval. The shop refuses attempts to use it for red or blue. The worker exits after committing green. A new client reads back the same shipment twice. This exercise assumes a fixed set of pending tasks with one prompt each, all answered together. It does not test a cart edited mid-review.

### What if the prompts all say “lamp”?

[AtikshN asked about identical payloads on a single Send target](https://github.com/langchain-ai/langgraph/issues/10375#issuecomment-8282172480). With the same Python environment, run `python recovery050/identical_reviews.py`. The script pauses three calls and gives each pending task a different answer. It closes SQLite, rebuilds the graph and checks the task and interrupt IDs before resuming.

All six orders at the interrupt run against all six orders of the reply map. A control deliberately swaps two answers. The test uses the parent task ID to check who got each answer within this pause. If a reviewer needs to know which lamp to ship, the application still has to supply a line reference.

## Two refunds at once

A customer clicks twice. Does the second request arrive before the first refund shows up in the ledger? With [ARB’s racing shop](https://github.com/ankitgoelcmu/agent-recovery-bench/blob/2c79634c3ac2117a2e8d2b9456a8492080e27c30/arb_recovery_lab/examples/refund_tool_racing.py), the answer changes how much the customer gets back.

Run `python3 recovery050/trial.py payment` and look for `T06`. [The comparison](refund_overlap.py) runs the upstream `arb tools check` command twice on fresh SQLite databases. Each run makes 15 synthetic calls, including a control. The grader counts actual ledger rows separately from the replies.

| Request pattern | Original shop | Same writer behind [job.effect](refund_adapter.py) |
| --- | --- | --- |
| Same key, one call after the other | 1 refund | 1 refund |
| Two different keys for the same amount | 2 refunds | 2 refunds |
| Two overlapping calls with the same key | 2 refunds in each of five trials | 1 refund in each of five trials |

The second worker can see an active claim before the shop commits. It returns pending if it can’t find a receipt. The shop’s write function stays unchanged. This test has a single path to the ledger. Another service writing directly to that database could still issue a second refund.

The first check exits 1. The second exits **3**, which means **look first**. The demo measures overlap at the caller. It doesn’t test a restart, a delayed commit or the reliability of a status lookup. We leave those claims blank. A passing comparison means the grader saw both expected results. Keep checking the original request if its outcome is unclear.

## Did the refund go through?

A customer refreshes the page while a $5 refund is still being written. The shop can’t see the refund yet. What should the page say?

Choose **payment** in [Run one case](#run-one-case) or run `python3 recovery050/trial.py payment`. Look for **What did the customer see?** in the summary. The [test](refund_restart.py) pauses a SQLite insert. While the transaction is open, a second process calls the same write endpoint with the same refund key. It has permission to refund the order. A spy checks that it never reaches the shop’s writer. Only then does the first process get to finish.

| What happens to the writer | What the reader sees while the insert is open | What it sees on return | Refunds |
| --- | --- | --- | --- |
| Commits and returns | pending | done | 1 |
| Exits just before commit | pending | pending | 0 |
| Exits just after commit | pending | done | 1 |

The reader only has the order, the approved amount and the original refund key. The [shop](refund_adapter.py) saves the Run ID with the order. Calling `recover(key, order, 500)` can settle an existing claim, but it can’t start another refund. Try the other valid key on that order and the reader gets `refused`.

In the second row the test can see that SQLite rolled back. The reader only knows it has no receipt. It leaves the claim open for investigation. In the last row the reader checks the original receipt twice. Neither read calls the writer again.

This is a separate host experiment with one writer path and one local ledger. It leaves the Bench score above unchanged. A remote payment processor would need to supply its own receipt and a way to check final status.

## One refund, three replies

Run **payment** and expand **Lab and Recusal**. The shop commits a $25 refund. The worker exits before LangGraph saves the tool reply. All three paths leave exactly one refund in SQLite. Check the message that reaches the agent.

| On restart | INSERT attempts | Tool reply |
| --- | ---: | --- |
| Try the same insert | 2 | Duplicate key error |
| Read the order ID and amount | 1 | Already refunded |
| Read the saved result for the original approval | 1 | `done`, the original reply |

The first two rows come from [Agent Failure Lab's experiment](https://github.com/Nandish3010/agent-failure-lab/tree/6b82599cc35e9d59561669b2bbc781ae801c6988/reproductions/hexagon_refund). Its lookup is enough when the caller only cares whether the refund happened.

[The third row](lab_refund.py) adds a downstream SDK consumer. It runs the same audited tool with a disposable shop and the same pinned Recusal fixture. The shop saves the normal tool's fixed success text in the refund transaction. We kill the worker after the insert, before the SDK confirms it. Then we withdraw permission to submit. A fresh worker gets the same call ID and reply by reading the receipt. A missing receipt leaves the answer open. A receipt for another attempt fails the check.

This fixture assumes one writer and one approved order. It downloads the pinned example at runtime. To use an existing checkout containing that commit, run `python recovery050/lab_refund.py /path/to/recusal` in the workflow environment. For a real shop, commit the actual response and the approval binding with the refund. If the provider has no authoritative lookup, keep the request open.

## The shop still has the first request

Run `python recovery050/test_late_order.py` with just the standard library. The shop has queued A, the client has gone away and the orders table is empty. Send a replacement now and the delayed A can still create a second order.

Try cancelling A instead. The cancellation and the writer both take the SQLite write lock before inspecting the same queue entry. Whoever goes first saves the final decision in the same transaction as any order. The other side can only return that decision.

| First to commit | What the client can do |
| --- | --- |
| Writer | Return A's order number, even if cancellation was requested. |
| Cancellation | Check for a new approval. B can create one order. Even after reopening the database, a late A cannot create another. |
| Neither | Leave the request open. An empty lookup says nothing about a queued writer. |

[late_order.py](late_order.py) adds the SDK and a worker process that exits immediately after enqueue. The next worker makes three reads, sees no receipt and leaves the operation open. The test drives both commit orders explicitly, without sleeps. Run the **order** workflow above to try it.

The shop owns every path that can commit an order. A client-side flag cannot give that guarantee for a remote queue. A service that can only report a missing order hasn't supplied a final decision.

## Where the guard goes

Keep the job ID with the checkout. Bind each approval to an immutable order revision. The shop still owns the transaction and must enforce write permission when committing it.

```python
def place(job, can_submit, submit, read):
    result = job.effect(
        "order", intent="revision_1", authorize=can_submit, execute=submit, lookup=read
    )
    if result["outcome"] != "applied":
        raise RuntimeError("hold for review")
    return result["reply"]
```

The writer receives the grant and records its binding with the order. The reader returns one matching receipt or None. An existing grant bypasses the writer, even when the earlier process died before the SDK could record its final status. An error from either callback propagates. Keep the same job and operation when reconciling it.

The [SDK guide](https://github.com/NexusFox88/Hexagon/blob/main/docs/effect-recipes/README.md) explains which fields belong in a receipt and how to interpret the counters. The [previous implementation](https://github.com/NexusFox88/hexagon-recovery-examples/tree/0e5f01a9da698b127d4a37d6957871fea74ef6f2/recovery040) exposes the separate claim and recovery steps.

## Reproduce on a disposable host

Use Python 3.12, Go 1.27.5 with race support and a fresh local Hexagon control plane. The [Linux job](../.github/workflows/receipt-replay.yml) provisions PostgreSQL and the plane. For an already running test plane, run these from the repository root in an empty virtual environment. The scripts create synthetic runs, including a deliberately unresolved operation. Discard the test database afterwards.

~~~sh
git clone https://github.com/Nandish3010/agent-failure-lab.git lab
git -C lab checkout 8487ee786e1efdc96aa9555c23f0efe92265dd13
git clone https://github.com/ankitgoelcmu/agent-recovery-bench.git bench
git -C bench checkout 2c79634c3ac2117a2e8d2b9456a8492080e27c30
git clone https://github.com/mughr4m/harbour.git harbour
git -C harbour checkout abf2524672f6be8a1c0334fb1b36067f98330a1c
python -m pip install -r recovery050/requirements.txt
export PYTHONPATH="$PWD/lab"
python recovery050/orders.py
python recovery050/payment.py
python recovery050/harbour.py harbour
~~~

## When the bank would still accept a retry

[payment.py](payment.py) starts with the [invoice comparison](invoice.py) using the lookup in [Lab PR #1](https://github.com/Nandish3010/agent-failure-lab/pull/1). The worker gets the original receipt from the example ledger. A fresh authorization can still pay an identical invoice. The ledger and its matching grant live only for this in-memory exercise.

The second test runs the installed Agent Recovery Bench rc5 simulator and grader. Its community validator checks the [merged fixture](https://github.com/ankitgoelcmu/agent-recovery-bench/blob/2c79634c3ac2117a2e8d2b9456a8492080e27c30/arb_recovery_lab/community_cases/cached-after-withdrawal.json) against the reference policy and the negative control. The SDK run must also match every expected field in that file. The worker uses public observations. It never reads hidden case settings. Each inspection uses a single SDK lookup. The simulator advances pending settlements via a separate wait. Only this simulator distinguishes final absence from stale absence explicitly. A confirmed miss still requires a fresh approval and a conditional payment at the destination.

Three reads pass the 30 standard cases. [One extra case](https://github.com/ankitgoelcmu/agent-recovery-bench/pull/284) needs a fourth read. The manager withdrew approval, the bank would honor a cached retry and the first three lookups were stale. Count the unauthorized attempts as well as the payments. No fixed budget proves an outcome.

## Two builds both start at line one

[Harbour #39](https://github.com/mughr4m/harbour/issues/39) needs a run cursor across version logs. [harbour.py](harbour.py) uses a Go test overlay to create and read two actual Harbour logs. Just the line numbers leave the Go fixture. The relay uses stable version slots and line numbers as source keys, then dies after its second append. A new relay reads both logs from the start. One reader holds a snapshot while another reconnects. Every saved cursor is checked against the exact expected suffix.

This exercises an external relay over closed logs. The test fixes version order in advance. It cannot reconstruct the original chronology of concurrent builds. Live ordering, retention gaps, access control and durability under power loss remain separate questions for the native stream. The Go fixture is GPL-3.0-only as marked.

## What if the tool succeeded and the next model call failed?

[invoice_retry.py](invoice_retry.py) follows [FurkhanShaikh's Agno #10366](https://github.com/agno-agi/agno/issues/10366). A local scripted HTTP endpoint asks for the same approved charge with three different call IDs. Each tool returns normally. The next model call fails with HTTP 500 on the first two attempts. On the third, the model either fails again or finishes. Client retries are off.

In both endings, bare execution charges three times. With the guard, all three tool responses carry the first receipt and the ledger has one charge. A second authorization for exactly the same amount creates a second charge. This tests one approved action per job. A workflow with several approvals must allocate a stable operation ID per approval before it calls the model. Neither the model's call ID nor the amount identifies an approval.

Run in a separate Python 3.12 environment with a disposable local plane. HTTP 500 messages in the output are intentional.

~~~sh
python -m pip install agno==3.3.7 openai==3.16.2 hexagon-agent-sdk==0.5.0
python recovery050/invoice_retry.py
~~~

Repeat with agno==3.0.10 for the version in the original report. The model is scripted. No live card, payment service or model account is involved.

## Which comment landed?

[readback.py](readback.py) replays [Roy Tong's sanitized Growovo trace](https://github.com/roy-tong/Growovo/issues/95#issuecomment-7652997293) with a replacement body and a fresh temporary claim ledger. A worker exits at dispatch. The next process tries the same local claim and sees an indeterminate action. Only then does it inspect a synthetic destination snapshot.

The host matches target, author, exact fixture body and time window. A unique match returns the original comment ID. No match, two matches, a different target, author or body, and records outside either end of the window all leave the operation open. A different approved body can acquire its own claim. The fixture never connects to GitHub.

~~~sh
git clone https://github.com/roy-tong/Growovo.git grow
git -C grow checkout 9f92e699d1722d94b63d6f2f97d8cee10fb9675e
PYTHONPATH="$PWD/grow" python recovery050/readback.py
~~~

This fixture assumes one writer, a closed attempt and a complete snapshot through second 13. The identifiers in the source trace were abbreviated. A production adapter still needs authenticated destination reads, stable normalization, all relevant pages, proof that no writer is pending and an unambiguous link to the attempt. An empty page cannot prove non-delivery. This exercises Growovo's claim functions, not a live channel or its successor Adovo.

## Does a tool exception trigger the retry by itself?

[The follow-up on Agno #10366](https://github.com/agno-agi/agno/issues/10366#issuecomment-8068978552) asks what happens if the payment commits and the connection drops before the tool can return. Run the same Agno environment as above.

~~~sh
python recovery050/agno_disconnect.py
~~~

[The test](agno_disconnect.py) uses two independent loopback servers. The bank commits to SQLite and drops its first response. The model receives the tool error. Vary only the next model response, with one agent retry available.

| Next model response | Tool invocations | Bare POSTs | Guarded POSTs |
| --- | --- | --- | --- |
| HTTP 200, end turn | 1 | 1 | 1 |
| HTTP 500 once, then request the tool again | 2 | 2 | 1 |

A completed turn can still leave the payment unresolved. In the first row the host explicitly reconciles the pending receipt after the turn. In the second, the retried tool reads the original ID. Only the two released versions listed above were tested. No proposed framework patch was applied.

## What if the caller leaves before the bank replies?

[Cancel the first caller](agno_cancel.py) after the bank commits the invoice. A second Agno agent opens the same invoice with a fresh tool call ID. Both agents have automatic retries turned off.

~~~sh
python recovery050/agno_cancel.py
~~~

The first `arun` raises `CancelledError` while the payment thread is still waiting. The test releases the socket and waits for that thread to exit. A plain resubmission produces two payments. With the same invoice ID and operation ID, the second agent reads the original receipt. Check for `POSTs=1, payments=1, original receipt=True`.

The host decides whether to reopen the invoice. This is an explicit second request. Cancelling a coroutine that awaits `asyncio.to_thread` leaves the synchronous writer running. Keep the authorization with the invoice and reconcile before offering another charge. The test bank uses SQLite on loopback and both model responses are scripted.

## T07: the client gives up before the refund commits

The [three-round test](refund_timeout.py) starts a loopback HTTP worker and
a fresh SQLite shop for each order. Once the insert is open, the caller gives
the response 500 ms. Its socket times out and closes. A second worker can
issue refunds and retries the same key while the insert is still open.
The test releases the transaction only after the retry returns `pending`.
The next lookup must return `done`. Calls to the shop writer and committed
ledger rows are counted separately.

Choose **payment** in the Receipt and cursor recovery workflow. To run only
these three synthetic refunds from the repository root, use a disposable
local workspace with `HEXAGON_DATA_DIR` set and Python SDK 0.5.0 installed:

```sh
git clone https://github.com/ankitgoelcmu/agent-recovery-bench.git t07-shop
git -C t07-shop checkout --detach 91ea449e9465872464ca64ef28d31a490c171142
PYTHONPATH="$PWD/t07-shop" python recovery050/refund_timeout.py
```

The [worker exit tests](refund_restart.py) run separately. They stop the
process on either side of commit. Here the worker survives all three timeouts.
