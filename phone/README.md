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
- The full history matches the two pieces exactly. The reader sees event
  IDs and types only.
- Changed input under the original request ID returns HTTP 409. A different
  installation gets HTTP 404 for the same run.
- There is one file write. The fee at 499, 500 and 501 is 6, 0 and 0.

The test exercises both route names with scripted responses in place of the
ReAct and Claude Code handlers. The DevPilot bridge, authorization dependency,
Hexagon SDK, PostgreSQL and file writes are real. A backend crash in the middle
of an edit requires separate reconciliation.
