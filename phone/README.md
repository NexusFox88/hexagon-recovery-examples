# The phone disconnected. Did the file change?

A shop offers free delivery at 500. The checkout code charges a fee at exactly
500. The phone asks for a fix, sees the tool call and drops the connection
before the laptop writes the file.

Fork this repository and run **Actions → Phone reconnect → Run workflow**.
The workflow pins the proposed routes in
[DevPilot #60](https://github.com/itsmeavanish/Neo--DevPilot-Agent/pull/60).
The route changes are under review. No model account or phone is needed.

The test starts a real HTTP server on loopback and closes the SSE stream
while a scripted handler waits on a file. A duplicate request reuses the same
run. The handler then makes the edit while the reader is away. Once the job
finishes, the test restarts the backend and checks the following.

- The old cursor returns the tool result, the final reply and the completion
  event in order. Reading from the end returns HTTP 204.
- Drop the last row saved on the phone, then clear its history entirely.
  The first restore starts after the last row on disk. The second starts
  from the beginning. Both must match all six events, in order.
- The full history matches the two pieces exactly. The reader sees event
  IDs and types only.
- Changed input under the original request ID returns HTTP 409. A different
  installation gets HTTP 404 for the same run.
- There is one file write. The fee at 499, 500 and 501 is 6, 0 and 0.

The test exercises both route names with scripted responses in place of the
ReAct and Claude Code handlers. The DevPilot bridge, authorization dependency,
Hexagon SDK, PostgreSQL and file writes are real. A backend crash in the middle
of an edit requires separate reconciliation.

## Compare the phone with a snapshot

[TracePress #107](https://github.com/Ziems/tracepress/pull/107) reads the same
run through the Python SDK in a separate process. At the disconnect the phone
has three events, ending at the tool call. Check each ID and type against
[the snapshot](compare.py). After the restart, a second snapshot must match
all six events. The workflow sets `TRACEPRESS_PYTHON` to the interpreter
with the reader installed.

## Inspect the same run from two other readers

At the disconnect, [Athar](https://github.com/Abdur-Rafay-AR/athar/pull/7)
has a tool call and no result. We close its SQLite connection. On reopening,
the next node should identify the tool result. Reading again should leave
six nodes in total, with no prompt or tool payload.

[Backchannel](https://github.com/yuri-rod/backchannel/pull/2) reads that same
run. The DevPilot bridge doesn't publish any messages for phone display, so
the only two lines it can show are “Run started.” and “Run completed.”
The workflow pins the three proposals independently.

## What if the SDK isn't installed?

**Actions → Reader compatibility** checks both proposed changes in their
own environments before any SDK install. It runs DevPilot's backend suite on
Python 3.12 and 3.14 and TracePress's suite on 3.10 and 3.13. The workflow
verifies the optional module is absent. These are independent checks on
the pinned forks. Upstream maintainers control their own CI.

## What if the laptop process dies after writing the file?

The second case pauses the scripted tool after the file closes and before
it reports the result. The test kills its own backend process, restarts
the API with the same installation ID and sends the original request again.

The file has changed once. The last recorded event is still the tool call.
Both the phone and TracePress can see that event. Neither has a receipt
for the write. The run still says `running` even though the worker is gone.

The test waits for the backend process to exit, checks the exact file
contents and counts the edits. It keeps both records on the laptop.
An admin submits their IDs at the original checkpoint. The workflow
ends as `failed`, and the edit shows up as `applied`. The phone and
TracePress now see a fourth event. Restarting again and resending
the same confirmation adds no event and changes no file.

The adapter trusts the admin to check the evidence. This fixture owns
the only writer. In a pool, fence every writer before confirming a
stop. A missing receipt leaves the job open. A fresh job ID could
repeat the edit.

## Native ReAct history

The phone workflow also runs `native.py` inside the pinned DevPilot test suite.
It opens a native run, posts the same request to a new backend instance and
checks both timelines. DevPilot records one tool call. Hexagon keeps its type
and cursor. The private arguments stay in DevPilot. Changing the device or
message fails before a second dispatch. The test uses the upstream scripted
provider and an isolated control plane.
