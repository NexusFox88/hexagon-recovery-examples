# Recover the end of a 120,002-frame stream

On the pinned Gateway revision, a late subscriber got 100,000 frames and a finished status. It never saw `response.completed`. [The first subscriber](capture.mjs) saw all 120,002 frames. That difference matters if a client waits for the final event before it stops spinning.

[This Linux run](https://github.com/NexusFox88/hexagon-recovery-examples/actions/runs/52673401583/job/163009846294) records generated SSE bytes from the first frame into a local Hexagon run. The reader goes away at **Hexagon event 12**, a batch boundary. After the Node process exits, the returning reader and a fresh reader must agree. [The check](history.py) reads two pages and verifies all 8,057,981 bytes, the order of the 120,000 deltas and the single terminal frame. Removing one batch must fail the check.

Recording has to start before the history rolls off. This cannot retrieve bytes already missing from the source. The test deliberately stores complete synthetic payloads to check byte fidelity. Keep real prompts, tool output and customer streams out of it.

## Run it

[Choose Agent37 in a fork](../README.md#agent-recovery-examples) or follow the local setup there. Use Node 24. The commands extract just the Gateway modules used by the test, avoiding its unrelated gitlink.

```sh
src=13a448ba41f07b9014c6231a76e981bdb6e3a8f3
tmp="$(mktemp -d)"
git init -q "$tmp/repo"
git -C "$tmp/repo" fetch --depth=1 https://github.com/agent37-platform/gateway.git "$src"
test "$(git -C "$tmp/repo" rev-parse FETCH_HEAD)" = "$src"
mkdir gateway-src
git -C "$tmp/repo" archive "$src" package.json server/live-runs.ts server/sse.ts | tar -x -C gateway-src
npm install --prefix "$tmp" --ignore-scripts --no-audit --no-fund tsx@4.23.15
python agent37/history.py gateway-src "$tmp/node_modules/tsx/dist/loader.mjs"
```
