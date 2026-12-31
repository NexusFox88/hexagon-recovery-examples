# Did the worker get my follow-up?

A board worker gets a failing check. The dispatcher sends the fix request, loses the reply and restarts. What distinguishes a second delivery of that request from the next fix the worker should actually make?

I tried this with [kube-coder's board code](https://github.com/imran31415/kube-coder/tree/4bfccac225c487e144f89766593ff47e166ef845/charts/workspace/boards). The board already gives a build a source with a board ID, run ID and item ID. A check retry inside that build needs one more field. Here I use the next check number. Each child process reopens the same Hexagon external run for the source and claims one phase. The parent reads back the events after a saved cursor.

| What happened | New queue entries |
| --- | ---: |
| First start reached the queue, then the sending process exited | 1 |
| Two fresh processes tried to confirm that start | 0 |
| A failed check asked for a repair and the repair was delivered twice | 1 |
| The old start arrived after the run closed | 0 |
| A reviewer sent the same item back in a new board run | 1 |
| Another process exited after claiming a different item, before sending | 0 |

In the last case the new process finds no receipt and returns `unknown`. A lookup can miss an in-flight write. If the receiver enforces a stable request key, it can safely accept a resend with that key. Otherwise the caller needs to reconcile the outcome.

## Run it

Fork this repository and run [Board dispatch](../.github/workflows/factory.yml) in Actions. For a local run, start a disposable local Hexagon control plane and use a Python 3.12 virtual environment from this repository's root.

```sh
python -m pip install -r requirements-sdk.txt
git clone --filter=blob:none --sparse https://github.com/imran31415/kube-coder.git board-src
git -C board-src sparse-checkout set charts/workspace/boards
git -C board-src checkout --detach 4bfccac225c487e144f89766593ff47e166ef845
python factory/check.py --workspace board-src/charts/workspace
```

The [test](check.py) calls the project's item, source and retry helpers. SQLite stands in for a remote queue and has no uniqueness constraint on the request key. Every delivery attempt runs in a separate Python process. A successful run prints `{"accepted": ["start", "check-1", "start"], "cut": "unknown"}`. Each invocation uses fresh synthetic IDs and leaves one unresolved example in the disposable control plane.

This is a runner contract experiment for [the backend discussion](https://github.com/imran31415/kube-coder/issues/1106). It doesn't launch a Pod, run a model, or modify kube-coder. A real dispatcher also needs to persist the command ID before it sends the request and keep it stable through retries.
