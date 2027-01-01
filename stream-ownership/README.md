# Which stream owns the cursor?

A progress page has received seven updates. A second view opens in the same app. Should it ask for everything after seven?

Try this with Node 20 or later in a scratch directory. The commands download the script and the published SDK. The check runs offline with synthetic events and an in-memory store.

```sh
curl -fsSLO https://raw.githubusercontent.com/NexusFox88/hexagon-recovery-examples/main/stream-ownership/views.mjs
npm install --prefix . --ignore-scripts --no-audit --no-fund @hexagon_ai/sdk@0.5.0
node views.mjs
```

The first pass deliberately uses one scope for every reader. B starts after seven and skips all three of its own rows. Clearing B in a separate trial wipes A's position. Changing the run ID alone already works because the reader includes it in the key.

The second pass gives each server, customer, user and feed its own scope. A reopens after seven and gets rows eight and nine. The next read after nine adds nothing. All eight checks pass.

## Check your reader

Import `checkViews` from [views.mjs](views.mjs) and pass your own reader factory. This is the reference call.

```js
import { checkViews } from './views.mjs';
import { mobileTimeline } from '@hexagon_ai/sdk/mobile';

await checkViews(mobileTimeline);
```

The factory takes `{ scope, run, storage, load }` and returns a reader with `resume()` and `clear()`. Resume calls `load(after)` with the last saved decimal ID or `'0'` and returns a snapshot with an `events` array. Use the supplied storage for all reads and writes. A failure names the dimension and whether the second reader saved or cleared its view.

Already have the [offline replay kit](https://hexagon.autos/try/event-replay/Hexagon-Replay-Kit.zip)? Put the kit's `reader.mjs` beside `views.mjs`. Save the following as `check-reader.mjs` and run `node check-reader.mjs`.

```js
import { checkViews } from './views.mjs';
import { openReview } from './reader.mjs';

await checkViews(({ storage, scope, run, load }) => openReview({
  storage, scope, run, fetchPage: (_, after) => load(after)
}));
console.log('All eight checks passed.');
```

These keys keep cached views separate. Your server still has to authenticate each read and check access to the run. Use sample data only. The test doesn't cover two writers racing on the same key.

## A separate test for MCP clients

A listener gets `get-7` on an open GET. A ping completes on its own POST stream. When the first connection closes, which ID does the next GET send?

I ran [tower-mcp at fcd9c01](https://github.com/joshrotenberg/tower-mcp/tree/fcd9c01106f0ddd1af17659efa7bfbdcfff9c3f6) on loopback. The [test](overlap.rs) waits for the notification before sending the ping, then waits for the reply before closing the first GET. The server reads the actual request header. [Three runs](https://github.com/NexusFox88/hexagon-recovery-examples/actions/runs/53145195889) gave the same results.

| ID on the ping stream | Listener's next Last-Event-ID |
| --- | --- |
| No ID field | get-7 |
| post-3 on the reply | post-3 |
| Empty ID on the reply | absent |
| post-3 in a block before the reply | post-3 |
| Empty ID in a block before the reply | absent |

The [MCP transport spec](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports#resumability-and-redelivery) lets a server use the ID to identify the original stream. The [design question](https://github.com/joshrotenberg/tower-mcp/issues/1821) is how the listener should retain its position while a different request settles. A pending request handed off for retry is a separate case.

To reproduce from the root of this repository, use Rust and a disposable checkout. The script adds a test and a switch to the existing test server. It leaves the production client untouched.

```sh
git clone --filter=blob:none --no-checkout https://github.com/joshrotenberg/tower-mcp.git tower
git -C tower checkout --detach fcd9c01106f0ddd1af17659efa7bfbdcfff9c3f6
python3 stream-ownership/fixture.py tower
cd tower
cargo test --locked -p tower-mcp --features http-client --lib sse_resume_cursor -- --nocapture
```

Expect three existing tests to pass and one new test to fail on this revision. The [workflow](../.github/workflows/stream-ownership.yml) checks for that exact failure including all five headers. The MCP run uses opaque IDs and has no Hexagon dependency. The app example above uses ordered decimal rows. Don't convert MCP IDs to numbers.
