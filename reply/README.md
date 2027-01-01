# A booking survived the crash. Can the next worker return the same answer?

Python commits seat 12B and exits before it can report success. Two fresh Node
processes recover the same generated booking reference. The test checks both
answers against the only row in SQLite and checks the reference never appears
in the event log.

Use a running local Hexagon control plane, Python 3.12 and Node 24. No model,
sandbox account or actual reservation is involved. Run from this directory.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install hexagon-agent-sdk==0.4.0
npm install --ignore-scripts --no-save @hexagon_ai/sdk@0.4.0
.venv/bin/python write.py
```

Expected output is `One booking. Both fresh readers returned the original reply.`
The temporary database is removed on exit. One synthetic run remains in your Console.

This is a single-writer experiment. The worker has no remote requests queued
and both readers use a read-only connection. In a real service, scope every
lookup to the authenticated tenant, bind each receipt to the original request
and obtain a writer fence from that service. Keep the evidence available for as
long as callers can resume. A missing lookup must never trigger a new booking.
See the [recovery contract](https://github.com/NexusFox88/Hexagon/blob/sdk-v0.4.0/docs/operation-recovery.md).
