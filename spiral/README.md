# One reader stays online while the other reconnects

A run has two observers. The first disconnects at event 3. The other keeps watching until the producer finishes. Can the first rebuild the same view without making another execution claim?

[Run the safe workflow](../README.md#try-it-from-github) in your fork. In the **reader** job, look for these lines.

```text
Spiral success: one live reader, one resumed at 3. Both reached 6 (completed).
Spiral interrupted: one live reader, one resumed at 3. Both reached 6 (failed).
```

This is an independent integration exercise. It uses [Spiral's Rust store](https://github.com/masoudghanbarii/spiral/blob/e103f457a4b9a46a67845ff8ca23c15b48693344/rust/crates/spiral-store/src/trace.rs) and [run status calculation](https://github.com/masoudghanbarii/spiral/blob/e103f457a4b9a46a67845ff8ca23c15b48693344/rust/crates/spiral-core/src/stage_history.rs) with synthetic spans in a temporary directory. It never opens your Spiral home. The Rust program processes the inputs first. The two readers are live on the Hexagon side.

## Why three positions matter

- A late span sorts ahead of the first one when the trace is read back. Taking the last row of that sorted list after each append would miss it.
- The store rejects a duplicate, and a finish for run 8 belongs to a different execution. Neither gets an event in the view for run 7.
- The producer sends each accepted span ID as a deduplication key with the status Spiral computed. Hexagon assigns the next sequence. Each reader saves its own progress in a separate SQLite file.

For this exercise, an interrupted run has a failed terminal receipt and the original interrupted status stays visible. A reader closing has no effect on the outcome. The example creates a fresh trial key each time. For a real bridge, the caller needs a stable key scoped to the tenant, work item and run, plus a durable handoff from the producer. This fixture only checks reader recovery.

## Run locally on Linux or macOS

Use Python 3.12 with the [recording dependencies](../requirements-record.txt), a running local Hexagon control plane, Git and Rust with rustup. From the root of this checkout run the following in a shell. The checkout is disposable. No code goes into your own Spiral workspace.

```sh
work=$(mktemp -d)
git clone --no-checkout https://github.com/masoudghanbarii/spiral.git "$work/spiral"
git -C "$work/spiral" checkout --detach e103f457a4b9a46a67845ff8ca23c15b48693344
rust="$work/spiral/rust"
mkdir -p "$rust/crates/spiral-store/examples"
cp spiral/reader_fixture.rs "$rust/crates/spiral-store/examples/"
(cd "$rust" && cargo build --locked -p spiral-store --example reader_fixture)
python spiral/two_views.py "$rust/target/debug/examples/reader_fixture"
```

[Report a difference](https://github.com/NexusFox88/hexagon-recovery-examples/issues/new?template=replay.md) with the first missing number, the final status, and whether you tried the fixture or your own producer. Please omit private traces.
