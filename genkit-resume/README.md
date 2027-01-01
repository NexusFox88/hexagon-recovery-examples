# One approval, two replies

A customer approves a $1 transfer. The worker posts it and exits before the agent sees the receipt. The app still has the paused snapshot. What should it send when the customer reconnects?

This exercise uses Genkit 1.45.0, a scripted model, a SQLite bank and a fresh Node process on each attempt. It follows [Genkit #7780](https://github.com/genkit-ai/genkit/issues/7780). The bank has no uniqueness constraint to hide a second transfer.

## Try just Genkit

Use Node 24 in this directory.

```sh
npm ci --ignore-scripts --legacy-peer-deps --omit=optional --omit=dev
node run.mjs --bare
```

No model key, Hexagon SDK or server is needed. The lockfile pins the schema validator because this Genkit release imports it even with optional packages omitted. Node may print a warning about its experimental SQLite module.

| Starting from the same paused snapshot | Transfers | What the model sees |
| --- | ---: | --- |
| Send the approved call twice with `resume.restart` | 2 | Two different receipt IDs |
| Exit just before the insert and check for a receipt | 0 | No reply. The host leaves the outcome open. |
| Exit just after the insert and send the stored reply twice with `resume.respond` | 1 | The original receipt ID on both branches. The tool never runs again. |

Both double submissions produce **two child snapshots**. The store has `rejectBranchingSessions: true`. Loading by the original snapshot ID works twice. Only the later lookup by session ID reports competing leaves. If your UI needs a single continuation, decide who owns that continuation separately.

## Run the SDK comparison

[Open the workflow instructions](../recovery050/#run-one-case) and select **genkit**. The runner starts a disposable control plane. You can also use a local test plane with these commands.

```sh
npm ci --ignore-scripts --legacy-peer-deps --omit=optional
node run.mjs
```

The first three checks repeat. On the second pass, a saved approval identifies a single transfer. The second restart gets the first receipt from `job.effect`. You should still see two child snapshots, this time with one transfer. After a crash, the host calls `recover` with read access alone. A missing receipt stays unresolved even though the test can see that the worker died before posting. Use a throwaway workspace. The test leaves that operation open for inspection.

## Where the reply comes from

The host saves the paused snapshot, session, original tool name and ref, approved amount and recipient. The bank stores the transfer and its receipt together. The test checks the result that reaches the model on the original tool ref. A missing or mismatched receipt must never turn into a success message.

The fixture has one trusted user and a fixed recipient. In a real handler, authorize access to the saved approval before loading a snapshot. Build the reply on the server from the matching bank record. Never let a browser supply the receipt. The bank remains authoritative if a worker dies between a transfer and a checkpoint. A local claim alone cannot tell you whether the money moved.
