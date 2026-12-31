# Did the board already send this item to Kubernetes?

The dispatcher dies immediately after the API server accepts a Pod. A replacement
process has the board item and the attempt number, but no Pod UID. Starting a
second worker here would give two processes a chance to edit the same revision.

## Try it

Fork this repo and run **Actions → Board Pods → Run workflow** on main. The
workflow builds a worker image and a disposable kind cluster on Ubuntu. Look at
the job summary for eight different Pod UIDs across two exercises.

| Board action | Expected result |
| --- | --- |
| Start | A scripted cart edit drops the quantity. The check fails. The replacement dispatcher finds the original Pod by name. |
| Repair | kube-coder allows one more attempt. A new Pod receives the failed commit and fixes the subtotal. Delivering that request twice returns the same receipt. |
| Send back | A new board run adds a regression test on top of the repair. The accepted tip must reach the delivery branch in a temporary bare repository. |
| Exit before sending a different item | The claim exists but no Pod can be found. The result stays unknown. A retry must leave this item without a worker. |

## Lose the repair receipt

The upstream `factory_ops.verify_item` function builds the repair prompt and
calls `send_followup`. Kill that process after the repair finishes, just before
it can acknowledge delivery. At that point the board's `JsonRecord` still says
zero retries. A fresh process has to find the same Pod, save exactly one retry
and verify the repaired commit as attempt two. The server callbacks come from
[the test harness](retry.py). The decision and retry mutation come from
kube-coder.

## Delete the worker before the next lookup

The dispatcher writes the returned Git bundle and check result to a private
directory, then commits the request and artifact digests in a `board.checked`
event. The cluster owner deletes the repair Pod and its input ConfigMap. The
dispatcher still has no delete permission.

A [new process](after_gc.py) discards the board's copy and requests the repair
again. It checks the original Pod UID, fetches the recovered Git bundle and
verifies both commits. A changed request must fail. A damaged artifact must
fail too. If it is missing, return `unknown` and leave the seven remaining
Pod UIDs alone. This only covers results recorded before cleanup.

## Dispatch five items together

Five workers start from the same accepted commit. Each adds a different cart
quantity test. The dispatcher fetches each Git bundle separately, checks the
parent and patch, and looks up the Pod UID in the right run. The delivery
branch must stay where it was. Each worker deliberately pauses for 12 seconds.
The test compares container start and finish timestamps to check overlap.
This is a scheduling check, not a throughput measurement.

The dispatcher records attempts through the Hexagon Python SDK. The workflow pins
[kube-coder](https://github.com/imran31415/kube-coder/tree/4bfccac225c487e144f89766593ff47e166ef845/charts/workspace)
for board identity, retry decisions and the check registry. The worker runs the
fixture's actual checks. A failed check is a valid worker result, so all eight
Pods should reach Succeeded with zero container restarts.

## Scope

Only use this with the bundled, trusted fixture in an empty cluster. A short-lived
dispatcher identity can create Pods and ConfigMaps in one namespace. The worker
runs without a service account token. The job deletes the cluster on exit.

The tiny Git bundles travel through a ConfigMap and the Pod log. Anyone with
access to those can read the fixture. The first read needs retained logs and
a trusted cluster. Later reads depend on the private directory surviving. For real repositories use private artifact storage with
integrity checks and enforce workload admission policy. The edits here are
scripted. The test exercises the board modules outside the upstream server.
