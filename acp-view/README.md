# Would you keep the half-written reply?

A review starts with `Got `. The connection drops. The next transcript contains the entire answer, `Got it.`, with a different message ID. Appending the transcript to the old view can leave both pieces on screen.

This is a test for a proposed reconnect flow in [T3 Code discussion 70379](https://github.com/pingdotgg/t3code/discussions/70379). The adapter and the mobile reader run separately. No T3 Code installation or provider account is needed to try the reader.

```sh
cd acp-view
npm ci --ignore-scripts
npm test
```

## What the probes measure

[Ten extra cases](registry.inc.ts) run inside the [registry adapter suite at 61bc81b](https://github.com/pingdotgg/t3code/blob/61bc81bcd0e9591d705ad2bd7802268724123983/apps/server/src/orchestration-v2/Adapters/AcpRegistryAdapter.test.ts). They use its generic local command setting, fake v2 runtime and test clock. Dropping the runtime during a reply fails the turn with a transport error. No second prompt, replacement runtime or continuation appears in five simulated minutes. Stop interrupts the turn. A provider cancellation yields cancelled. A completed turn stays completed.

The text cases inject live updates to test a proposed merge rule. They do not exercise a real SSH reconnect or claim that the current UI duplicates a message. The same ID works for two chunks, a replacement, or a reset followed by chunks. A changed ID on the existing view creates a second message. A fresh view with that changed ID contains only the complete answer. See [ACP v2 session setup](https://agentclientprotocol.com/protocol/v2/session-setup) for replay semantics.

## What the application owns

[The reader test](check.mjs) consumes the observations. It models one short reply. The app discards stale attempts, stages a fresh view and commits a replacement only after a successful replay. Only the app's ordered view revisions go into the Hexagon mobile reader. The UI renders the latest replacement. A failed save must retry from the last persisted revision. Revoking read permission must hide even a cached view.

The reader cannot resume an ACP process, infer a successful completion from a disconnect, or authorize a new prompt. The in-memory fixture models those boundaries. No production login or durable database is involved.

[Linux workflow](../.github/workflows/acp-view.yml) rebuilds the observations from a pinned checkout in a disposable workspace, then tests the reader again using that run's output.
