# Which order did the customer approve?

A customer approves two $5 orders in one turn. The first reaches the shop, but the worker exits before returning the receipt. When a model asks for that order again it can use a different call ID. What should the shop do with the second order?

I used the [question about Eve connection tools](https://github.com/vercel/eve/discussions/8453) to build a small test. Try keeping a set of keys for these four calls.

| Request | Turn | Call ID | Host approval |
| --- | --- | --- | --- |
| First order | 1 | call_0 | A |
| Model asks again | 1 | call_1 | A |
| Other order | 1 | call_2 | B |
| New order after a reset | 2 | call_0 | C |

A session plus call ID admits A twice and drops C. A session plus turn drops B. Both bugs can hide behind plausible totals. Check which order IDs were saved and which receipt the model gets back.

## Run it

[Fork the examples](https://github.com/NexusFox88/hexagon-recovery-examples/fork), open Actions, enable workflows if needed and choose **Receipt and cursor recovery**. Run the workflow on main with **eve** selected. No model, payment credentials or cloud sandbox required.

The test runs Eve's [argument resolver](https://github.com/vercel/eve/blob/0bd496c1b12e44d40a86bded1a5850e09e651d8b/packages/eve/src/connections/runtime/provided-arguments.ts) and context code directly from a pinned checkout. The input sequence is scripted. There is no running Eve server, MCP transport or model here. This tests how a destination handles those inputs. It cannot establish when Eve reuses an ID.

A Node worker writes A to SQLite and exits with code 73. A new handle on the same Hexagon job reads A after the host withdraws write permission. Both a changed and an unchanged call ID must return the original receipt. The shop accepts B and C once each. The test rejects changed amounts, an unknown user, an unknown turn, overlapping approvals and a disabled writer.

## What belongs in the app

[order.ts](order.ts) is the adapter. The shop matches the authenticated user, session, turn and tool to exactly one approval in a tenant-scoped list. In this fixture two distinct tools identify the two slots in turn one. The trace that the model attempts to supply gets overwritten by [provided arguments](connection.mjs). The call ID stays available for debugging.

If the same tool can place two identical orders in one turn, the host needs another trusted way to distinguish them, such as two independently approved cart records. If a retry crosses turns, explicitly map it to the old authorization in the backend. Never infer new permission from a new turn, a changed call ID or an amount.

This single-tenant shop runs inside the worker. For a remote shop, authenticate the connection, check access to the order on reads, and enforce permission and finality in the destination transaction. Never trust identity fields in a public request. Keep the receipt private.

## Local run

Use Node 24, an empty local Hexagon test plane with PostgreSQL, and the example repository root. The [workflow](../.github/workflows/receipt-replay.yml) provisions the plane on a clean runner.

~~~sh
git clone --filter=blob:none --no-checkout https://github.com/vercel/eve.git eve-src
git -C eve-src sparse-checkout set packages/eve/src
git -C eve-src checkout 0bd496c1b12e44d40a86bded1a5850e09e651d8b
npm ci --prefix eve-orders --ignore-scripts
npx --yes esbuild@0.28.2 eve-orders/connection.mjs --conditions=eve-source --platform=node --bundle --format=esm --outfile=eve-orders/runtime.mjs
node eve-orders/run.mjs
~~~
