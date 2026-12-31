# What does a late reader see?

Fork this repo, then choose **Actions → Observer checks → Run workflow**.
The [workflow](../.github/workflows/observers.yml) uses a fresh local control
plane, PostgreSQL and the released Python and Node SDKs. It pins the proposed
readers in [TracePress #107](https://github.com/Ziems/tracepress/pull/107)
and [Agentling #15](https://github.com/mariovasco24/agentling/pull/15).

## The order shipped, but the worker failed

[Take a snapshot](check_snapshot.py) after the tool call. Commit a single
dispatch to SQLite and record the tool result. Append 503 private warehouse
events, then fail the job. The original snapshot must stop at the call.
A fresh snapshot must show 509 events and distinguish them from a second,
successful run. Compare group counts after shuffling and duplicating events.
Look for one dispatch, even after replay.

## The patch is waiting for review

[Pair a runner](check_review.py) in a temporary Git repository. Watch one
shipping fee change from Agentling. The reader should move from thinking to
working to attention. Stop the watcher, start it again and check the pending
review is visible. Reject the patch from the authorized client. The alert
should clear and stay gone when the watcher restarts. There should be one
action and no change to the shop's source file.

The check exercises Agentling's state reader without launching Electron.
It uses a local Git remote. No order leaves the fixture and no model or
external account is required.

[The component check](pal.mjs) passes the same SDK stream to dotpals.
A patch waiting for review should leave the component in `waiting`.
Rejecting it should leave the component in `idle`, with no success message.
The test captures calls to the component's state setter without a browser.
