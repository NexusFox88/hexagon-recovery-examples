# The seat was booked after the checkpoint

The booking tool times out. Flight status comes back on time. AgentHatch saves the turn. At that instant there are zero tickets in the shop. Would you retry the reservation?

[Run the comparison in a fork](../recovery050/#run-one-case). Choose `agenthatch`. Compare the two tables in the run summary. The first step runs without Hexagon installed. The second uses a disposable local control plane and PostgreSQL with the published Python SDK 0.5.0. No airline, model, or sandbox account needed.

| Test | At checkpoint | After releasing the tool | After retry | Which ticket came back? |
| --- | ---: | ---: | ---: | --- |
| One booking call | 0 | 1 | 2 | The second |
| Booking and flight status in parallel | 0 | 1 | 2 | The second |
| One booking with a claim | 0 | 1 | 1 | The first |
| Both tools with a claim on booking | 0 | 1 | 1 | The first |

## Reproduce the timing without Hexagon

From this repository's root on macOS or Linux, with Git and Python 3.12, use a fresh directory for the checkout and environment.

```sh
git init hatch-src
git -C hatch-src fetch --depth=1 https://github.com/agenthatch/agenthatch.git cd008f68cd3fb27e416966da96a6f8039f808084
git -C hatch-src checkout --detach FETCH_HEAD
python3.12 -m venv .hatch-test
.hatch-test/bin/python -m pip install -r agenthatch-timeout/requirements.txt
PYTHONPATH="$PWD/hatch-src/agenthatch-core/src" .hatch-test/bin/python agenthatch-timeout/run.py
```

Both lines should say `bookings=0 -> 1 -> 2`. The [script](run.py) uses the upstream [ConversationLoop](https://github.com/agenthatch/agenthatch/blob/cd008f68cd3fb27e416966da96a6f8039f808084/agenthatch-core/src/agenthatch_core/loop/agent_loop.py#L124-L141), CapBus, hooks and checkpoint writer. A scripted model requests a seat and ends the turn after receiving the timeout. The test shortens the route timeout from 120 seconds to two and holds the booking thread at a gate. It reads the saved JSON and checks the post-tool hook **before** letting the thread insert the ticket.

## What does the second caller know?

A timeout tells us the caller stopped waiting. The booking thread is still alive. In the SDK comparison a second caller checks while that thread is paused. It gets `pending`. After the insert, a fresh loop submits the same request with a new tool call ID. The shop returns the first ticket.

This fixture has one approved seat per Run. The host supplies the approval ID and checks the seat at the registered tool. Only the first invocation can start a booking. The shop stores the booking and receipt binding in the same SQLite row. The control plane sees an operation reference, not the passenger's data. Real integrations need a stable approval for each separate purchase and an authoritative way to look up the original ticket.

The retry here is explicit. The test does not load a saved conversation or start an automatic supervisor. It exercises the synchronous turn loop, including its parallel tool path. Neither path calls a live model.
