# Did the worker get as far as creating the ticket?

In [DeepSeek Harness discussion 17047](https://github.com/deepseek-ai/deepseek-harness/discussions/17047), a phone approves a ticket after the worker that asked for it has gone away. There's a second window to test. Suppose the answer is on disk, but the next worker vanishes before it saves a tool result. How can its replacement tell whether to send the ticket?

## Inspect the session repair step

With Node 24.2 or newer in this directory, run:

```sh
npm ci --ignore-scripts
node repair.mjs
```

[repair.mjs](repair.mjs) calls the published `interruptedTurnClosers` from `@deepseek-ai/dsh-session@0.4.0-rc.2`. You can run it without a server, a model or credentials. It uses small synthetic tails like the project's [repair tests](https://github.com/deepseek-ai/deepseek-harness/blob/c66d0951286d8351e85186dc50d660ae2703ba4c/packages/core/session/tests/repair.spec.ts).

| Last record in the test | Synthetic tool result |
| --- | --- |
| Assistant requests a tool | `TOOL_NOT_STARTED` |
| `tool/call` | `TOOL_OUTCOME_UNKNOWN` |
| `approval/asked` | `TOOL_OUTCOME_UNKNOWN` |
| `approval/decided` with `allowed-once` | `TOOL_OUTCOME_UNKNOWN` |
| Matching `tool/result` | None |

Every row closes the open step and turn. Running repair on the closed sequence adds nothing. This is useful behavior for an interrupted turn. A host that needs to *continue* a suspended step would have to recognize the checkpoint before committing those closers. An approval alone can't establish that the tool ran.

## Move the crash across the write

Fork the repository. In **Actions**, select **Receipt and cursor recovery**, choose **Run workflow** and set **scenario** to **approval**. The job starts a temporary PostgreSQL database and a Hexagon control plane on the runner. No provider secrets are needed. Check your runner allowance first.

[restart.mjs](restart.mjs) uses the same projected session tail in a separate host experiment. The host keeps a private checkpoint and the ticket service writes a ticket and its receipt in one SQLite transaction. A new worker reads the saved approval using Hexagon SDK 0.5.0. There is no second prompt. The ticket table accepts duplicates so a second dispatch would show up.

| Stop the worker here | What the next worker sees | Expected |
| --- | --- | --- |
| After saving the decision, before claiming | Approved | Claim once and create one ticket |
| After claiming, before the insert | Active, no receipt | Leave it open even after a second lookup |
| After the insert, before confirming it | Active with one receipt | Return the saved ticket ID without another insert |

The middle row is deliberately uncomfortable. The test knows the insert never ran. A worker that can only see a missing receipt cannot know that. A remote request could still be queued.

The checks also race two decisions and two claimants, reject a stale approval after revocation, and change the target while keeping the tool name and arguments. The fixture assumes a trusted, immutable host checkpoint. The local test uses the control plane owner for both roles. A production host must authenticate the reviewer, scope each lookup to the right tenant and enforce current authority at the destination.

These are session repair and host delivery tests. They don't resume a live DSH model loop, edit a session file or install a plugin. The final tool result is a projection into the repair function. Continuing the same turn at the next model step would still require loop support.
