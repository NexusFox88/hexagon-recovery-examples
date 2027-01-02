# Agent recovery examples

A checkout worker dies after the shop saves an order. The customer sees a spinner. When the worker comes back, does the shop get a second order?

[Run the receipt tests](recovery050/) with Hexagon SDK 0.5.0. The tests use a disposable database, local HTTP servers and scripted model replies. No payment account or model key is needed.

Have Git and uv? Run `uv run recovery050/invoice.py` from this checkout. [Count the payment requests](recovery050/#one-invoice-two-requests) before adding a database or SDK.

Run `python3 recovery050/trial.py` to see three different replies to the same refund. [Local setup](recovery050/#run-on-your-machine) · [Run in a fork](recovery050/#run-one-case)

| Start here | What to watch for |
| --- | --- |
| [A refund that arrives late](recovery050/#reproduce-one-partner-report-locally) | Run `python3 recovery050/trial.py t07` to count writer calls and committed refunds separately. |
| [A missing export](a2a/#did-the-consumer-already-take-the-file) | Run `python3 recovery050/trial.py handoff` to follow a moved file and an expired key. |
| [A2A sender receipts](a2a/#can-the-sender-account-for-each-attempt) | If a second send succeeds, can you still spot the first missing reply? |
| [Two views in one app](stream-ownership/) | If you clear the second view, can the first one still reopen after row seven? |
| [A seat booked after the checkpoint](agenthatch-timeout/) | Can AgentHatch finish a turn while a timed-out tool is still working? |
| [Two identical cart lines](recovery050/#two-lamps-one-approval) | If two reviews resume in the other order, which lamp ships? |
| [Order recovery](recovery050/orders.py) | Can LangGraph return the first order ID after the worker dies before its checkpoint? |
| [Booking timeout](booking-timeout/) | The only row we found matches the room and time. Whose booking is it? |
| [Mastra reconnect](mastra-reconnect/) | The parcel shipped in a second tab. Why does the first tab still show a pending approval? |
| [Genkit approval](genkit-resume/) | If we send the same tool result twice, do we get two transfers or two conversation branches? |
| [Ticket approval after restart](dsh-approvals/) | The phone approved the ticket. Did the worker send it before it stopped? |
| [Two refunds at once](recovery050/#two-refunds-at-once) | Sequential retries pass. What does the ledger say when the two calls overlap? |
| [Refund after restart](recovery050/#one-refund-three-replies) | One refund in all three runs. Which worker gives the agent its original reply? |
| [Withdrawn approval](recovery050/payment.py) | Can a bank return the right receipt for a request the worker had no right to send? |
| [Eve connection tools](eve-orders/) | The call ID changes during recovery. Which of two identical orders was approved? |
| [Agno tools](recovery050/agno_disconnect.py) | The bank drops the connection after charging the card. Does the next tool call charge it again? |
| [Stepwise restart](stepwise/) | A patch fails a boundary test while the workflow is down. Can the next process recover a repair or a rejection? |
| [Late readers](observers/) | Does a snapshot change when a worker fails later? Does an old patch review ring twice? |
| [Run readers](readers/) | What can a phone see after a restart? Which failed command can a debugger identify without the task logs? |
| [Phone reconnect](phone/) | The phone disconnects before the delivery fee edit. Can it recover the result without making the edit twice? |
| [Local log import](logs/) | Can you search two quotes after importing one twice? Which fields reach the export? |
| [Session turns](turns/) | Two delivery quotes in one conversation. Do the replies stay paired when one turn is imported twice? |
| [Board Pods](factory/pods/) | The dispatcher dies right after Kubernetes accepts a Pod. Does the board start another worker? |
| [Booking desk](reservations/) | Railtracks rejects two calls. Which customer still has a booking? |
| [Quote replay](https://github.com/NexusFox88/monorepo/tree/496a7558c97cc263bd9b7d1459c5af43b1abad1c/examples/own-agent-framework) | Can a second process read the cheapest quote without contacting the providers again? |
| [Brief citations](https://github.com/NexusFox88/execscout-data/blob/4b147f84cb983f4cdaebc50ffffa6f879e334e55/examples/mcp_langchain.py) | Does a saved ExecScout brief still have its source links after the MCP adapter is uninstalled? |
| [Board dispatch](factory/) | The same board item gets a duplicate start, a check retry and a reviewer send-back. Which ones should the queue accept? |
| [Refunds](refunds/) | The refund committed and the worker died. How many writes does its replacement send? |
| [Symphony](symphony/) | A worker loses its start receipt. Can another find the same job without a second POST? |
| [Amber and AURA](adapters/) | A second process reopens an order report and a denied parcel redirect. |
| [Output gate](output-gate/) | A refund reply was blocked. Did the tool still run? Reopen the receipt in Athar. |
| [Expense bot](expenses/) | The bot says it paid a claim. Test that statement against SQLite, then compare both runs in agentest. |
| [Spiral](spiral/) | The start and finish land in different traces. Read a run twice and check that the second import adds nothing. |
| [Octo](octo/) | Two tabs close at different offsets. The worker finishes with both tabs closed. |
| [Agent37](agent37/) | The late subscriber stops at frame 100,000. Can it still recover the last 20,002 frames? |

[Inspect the Linux results](https://github.com/NexusFox88/hexagon-recovery-examples/actions/runs/52673401583) or [fork this repo](https://github.com/NexusFox88/hexagon-recovery-examples/fork). In your fork, open **Actions**, enable workflows if prompted, then choose a workflow and click **Run workflow** on `main`:

- **Receipt and cursor recovery** runs the [host scenarios](recovery050/#run-one-case) together or separately.
- **Booking desk** checks the reservation after the worker and its SQLite fixture are gone.
- **Quote replay** submits one Pactlane job twice and compares the reads.
- **Brief citations** reads the public ExecScout MCP service. Coverage changes with the daily brief.
- **Refund after restart** checks write counts and sends a fresh trace and an edited copy through agentest.
- **Expense replay** compares a bot's claim with the two SQLite outcomes in agentest.
- **Adapter replay** checks the saved shop report and the denied parcel redirect.
- **Recovery trials** lets you pick `spiral`, `octo`, `agent37` or `all`.

No secrets or sandbox account needed. The jobs use disposable data.

For local runs, start a [local Hexagon control plane](https://docs.hexagon.autos/en/start/local) in an isolated workspace. Use a Python 3.12 virtual environment in this repo and run `python -m pip install -r requirements-sdk.txt`. Each guide below starts at the repo root. The examples write test history to the selected local workspace.

[Report a result](https://github.com/NexusFox88/hexagon-recovery-examples/issues/new?template=replay.md) if a step fails or you tried your own integration. The first unexpected event number or status is enough. Keep traces and private identifiers local.

## The retry both smoke tests missed

Two workers check the same missing receipt. Both see that the payment is absent. Both have approval. By the time the second worker writes, its answer is out of date.

I wanted a regression test that catches the second write. The two starter cases in [Agent Recovery Bench](https://github.com/ankitgoelcmu/agent-recovery-bench) pass with either implementation. Two of the 30 cases in the full suite catch the difference.

## Try it from GitHub

[See a run that caught the duplicate](https://github.com/NexusFox88/hexagon-recovery-examples/actions/runs/52502697510) or [inspect a passing run with the voice client](https://github.com/NexusFox88/hexagon-recovery-examples/actions/runs/52529956750).

To run it yourself without a local install, [fork this repo](https://github.com/NexusFox88/hexagon-recovery-examples/fork). Review the [workflow](.github/workflows/recovery.yml) and enable Actions in your fork if needed. Open **Actions → Recovery → Run workflow**, leave the scenario on `safe` and run it on `main`. No secrets or model accounts are required.

In the **reader** job, look for the two lines that start with `Reopened the same run twice`. Each should show five ordered events. In the voice check, the interrupted turn ends in `run.cancelled` and the next one in `run.completed`. Choose `race` on a second run to see the two duplicate writes fail the check.

[Share the first difference you saw](https://github.com/NexusFox88/hexagon-recovery-examples/issues/new?template=replay.md). A single line about where the result changed helps. Keep private logs out of the issue.

## Two readers disconnect at 7 and 8

Open [two_readers.py](two_readers.py) or run the **safe** workflow above. One job has two live readers with separate SQLite files. Close the first at 7. The second gets 8 before it disconnects. Finish the job while both are away, then reopen each view using its own file.

Both views should show events 1 through 9, six progress updates and one execution claim. The SDK returns each saved prefix before the missing tail, so replace the view on reopen. Appending the full result would duplicate the prefix.

The job uses Hexagon's Python SDK 0.2.0 with a local control plane and PostgreSQL. With that setup running, use `python two_readers.py`. To compare a native browser's automatic reconnect header with the IDs its listener saw, try the separate [EventSource probe](https://gist.github.com/NexusFox88/dcd12b04578c10303a62bd6f3c126b23).

[Keep one reader online](spiral/README.md) to try the same check with Spiral’s Rust trace store. A late span, a duplicate and a finish from a different run test which events should reach each reader.

## Reproduce the race

Use Python 3.12 in a clean virtual environment. All payments, notifications and approvals are simulated. There are no model calls.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python gate.py --scenario race
```

Expect exit code **1**. The two failures are `competing-worker` and `competing-worker-same`. The race fixture changes just the final conditional write in a temporary copy of [worker.py](worker.py).

```sh
python gate.py
python -m unittest -v test_gate
```

Expect exit code **0**. The worker asks the simulator to check absence at the write. That leaves 20 completed cases and 10 justified escalations. The test also rejects a successful command with no output and a 30-row report that counts one case twice. [cases.txt](cases.txt) pins the required names from ARB 1.0.0rc4.

To test your own recovery policy, change `decide(view)` in [worker.py](worker.py) and run `python gate.py`. The race mutation is specific to this example. Use only trusted Python adapters. Each run creates fresh reports, verifies the saved lab evidence in a separate process and discards the temporary files.

## What happens if the reader goes away?

The optional [timeline example](timeline.py) starts one job using the [Hexagon Python SDK](https://github.com/NexusFox88/Hexagon/releases/tag/sdk-v0.2.0). It reads one event and closes the stream while the job is still running. The worker finishes with no listener. A new client then reopens the same job twice and checks every event ID and the terminal state.

Use a disposable local control plane matching `sdk-v0.2.0`. The [CI workflow](.github/workflows/recovery.yml) shows the full setup with PostgreSQL. Install the optional dependencies in the same environment.

```sh
python -m pip install -r requirements-record.txt
python gate.py --record
python prompt_check.py --record
```

The second command records the recovery check. The third runs a separate offline refund example using a [proposed agentbisect adapter](https://github.com/NexusFox88/agentbisect/tree/d6f32af087a3490406c68126d17ecfb97208dcb6). It isolates prompt v1 and calls the lookup once, even though several prompts are evaluated. You can also run `python prompt_check.py` without a control plane.

The recorded examples send structural event names to your local control plane. They keep prompts, tool results and benchmark reports out of those events. Each invocation creates a fresh job. A disconnected reader and a crashed worker are different experiments. This one stops the reader only.

## If a caller hangs up during a tool call

The [Twring and LangGraph example](voice/) exercises the opposite case. The voice protocol treats the closed request as a stop signal. Hold a lookup open, interrupt it with Twring’s TypeScript client, then ask a second question on the same call. The second turn should finish. The optional Hexagon recorder checks the two receipts independently.

## Reproduce in CI

The default [workflow](https://github.com/NexusFox88/hexagon-recovery-examples/actions/workflows/recovery.yml) runs the passing implementation and the reader tests. A manual run with `scenario=race` deliberately fails the offline job at the release check. No API keys or cloud sandbox accounts are needed.

If your reader behaves differently, [share a minimal reproduction](https://github.com/NexusFox88/hexagon-recovery-examples/issues). Please keep private traces and credentials out of the issue.

Maintained by Mikhail from Hexagon. This is an independent integration example. The upstream projects haven't endorsed it.
