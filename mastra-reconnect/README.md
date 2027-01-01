# The parcel shipped. Why is the chat still waiting for approval?

Open a chat in one tab and approve a shipment in another. The first tab loses its subscription before the approval. On reconnect, its tool card shows a tracking number. What does `isAwaitingToolApproval` say?

This is a browser reproduction for [Mastra #34366](https://github.com/mastra-ai/mastra/issues/34366). It uses the published `@mastra/react@1.19.1` hook and its real HTTP client. A small loopback server sends scripted SSE frames. The warehouse tab is a test fixture. There is no model, shipping service or Mastra server running.

## Check the chat without a control plane

From this directory with Node 24, run the following commands. The lockfile includes the SDK for an optional comparison. The browser check does not import it.

```sh
npm ci --ignore-scripts --legacy-peer-deps
./node_modules/.bin/playwright install chromium --only-shell
node run.mjs
```

[viewer.js](viewer.js) renders the public hook state. [run.mjs](run.mjs) waits for the live approval, closes the first response and sends a new history page on the next subscription. The page has no active run ID. The assertions describe this pinned version, so a fix should change the results.

| Reconnect frame | What the chat shows | Waiting |
| --- | --- | --- |
| Saved result for the same message and tool call | One tracking number | Yes, until a completed run status arrives |
| Empty history | No messages, no older page | Yes |
| Two newer messages | Only the two new messages, older pages available | Yes |
| Saved result and a second outstanding call | Both messages | Yes |
| Saved result followed by a new run in the same write | One result and the new text exactly once | No |

The first row isolates two kinds of state. The stored result has already replaced the pending part in the message. The live approval ID can still survive in the hook. A second pending call needs to survive too. A page that omits an older call tells us little about whether the warehouse acted.

## Replay a stale request

In a fork, open **Actions → Receipt and cursor recovery → Run workflow** and choose **mastra**. The job runs the browser check above and repeats it with a temporary PostgreSQL control plane. You can also run `node run.mjs --with-sdk` against a disposable local Hexagon instance.

For the first row, [receipt.mjs](receipt.mjs) records a shipment and its reply in one SQLite insert. The chat tab deliberately asks the host to retry. The hook never sends this duplicate by itself. A reopened job has no fresh write permission. It returns the original tracking number and receipt ID, and the warehouse still has one row. Reusing the approval for a different parcel fails with `operation_intent_conflict`.

The host fixes one user, one order and one approved parcel. A production host must authenticate the requester and verify that binding before opening a job. The shipment table lives for this test only. This checks a client reconnect, not a database restart.
