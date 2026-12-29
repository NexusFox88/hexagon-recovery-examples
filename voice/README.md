# Interrupt a LangGraph turn with Twring

What happens when a caller cuts in while an agent is looking up a train time?

The first lookup in [the wire test](wire_test.py) waits on a gate. Twring's own TypeScript client receives an activity event and aborts the request. The test requires the graph node to observe cancellation. The next turn on the same call must still stream an answer.

## Try it without a phone

From the repository root, use a fresh Python 3.12 environment.

```sh
python -m pip install -r voice/requirements.txt
python -m unittest discover -s voice -v
```

This starts a real aiohttp server on loopback. The graph runs an async timetable lookup and a scripted LangChain chat model. Its chunks are deterministic, so you can check the exact text without a provider account. It doesn't call a live model, transcribe audio or place a phone call.

## Check the upstream client

Use Node 24 and an empty `twring` directory name. These commands install only the dependencies needed for the reader. The checkout stays at the revision used in CI.

```sh
git clone https://github.com/saasagelabs/twring.git twring
git -C twring checkout --detach 9298cade1d3637a2ca5f681dbf0ec86783afbd8e
npm ci --prefix voice/reader --ignore-scripts --no-audit --no-fund
mkdir -p voice/reader/node_modules/@twring
ln -s "$PWD/twring/packages/contracts" voice/reader/node_modules/@twring/contracts
ln -s "$PWD/voice/reader/node_modules" twring/node_modules
python voice/wire_test.py twring
```

Expect `Twring interrupted A at activity. B completed with 31 text deltas.` The count comes from the scripted model. The test checks the joined answer and the final status. It doesn't assume a real provider would use these chunk boundaries.

## Connect the endpoint

Set a fresh private bearer token in `VOICE_TOKEN` and run `python voice/agent.py`. The endpoint listens on `http://127.0.0.1:8789/cord/turns`. Use the test gateway on the same machine or a trusted HTTPS reverse proxy with response buffering disabled. Twring's production gateway requires a reachable HTTPS URL. The phone's loopback address points to the phone.

In Twring choose **Connect Agent**, **Web service**, enter the endpoint and the same token, then choose **Continue**. Ask about the next train. The example always looks up one fictional departure. The phone setup follows [Twring's Python example](https://github.com/saasagelabs/twring/tree/9298cade1d3637a2ca5f681dbf0ec86783afbd8e/examples/python-rest-agent). The automated checks stop at the REST adapter.

## Why the close matters

[Twring's REST protocol](https://github.com/saasagelabs/twring/blob/9298cade1d3637a2ca5f681dbf0ec86783afbd8e/docs/AGENT_ADAPTER_SPEC.md#21-cord-rest1-wire-protocol-as-built) uses request closure as cancellation. The server enables `handler_cancellation` and closes the LangGraph stream on exit. A tool that already committed a change would need separate reconciliation. This test uses a cancellable read. It doesn't undo writes or kill blocking threads.

The graph emits an activity when lookup starts. The messages stream supplies text deltas as the model yields them. To try your own model, replace the scripted model in `answer` with a streaming LangChain chat model and pass it both the question and the lookup result. Keep tools on the agent side.

## Optional persistent receipts

With the [local Hexagon setup](../README.md#what-happens-if-the-reader-goes-away) running, add `--record` to either the server or the wire test. The SDK stays on the server. Run `python voice/wire_test.py twring --record` to check that A ends in `run.cancelling` then `run.cancelled`, B ends in `run.completed`, and a second claim fails for both. Only the graph's exit authorizes a stop receipt. The example does not write the question, tool result or answer into the timeline.

This is a single-user fixture. It refuses duplicate turn IDs, attachments and more than 4,096 accepted turns per process. Without recording, restarting forgets those IDs. Use separate application identities and durable, tenant-scoped keys before serving multiple users. No changes to Twring are required.
