# Recover a run from Spiral's own traces

I first read the item trace alone. Both checks still looked active after the worker had exited. On [this revision](https://github.com/masoudghanbarii/spiral/tree/b8c8d006ef8ef132594e7dd53d95f9576bafe2ea), `run_one` writes the start to the item and the finish to `_fleet`. [The reader](run_bridge.rs) checks the run number, time and ownership epoch before calling Spiral's `with_finish`. It refuses to guess when two items claim the same run number.

[See the Linux run](https://github.com/NexusFox88/hexagon-recovery-examples/actions/runs/52673401583/job/163009846830) or [choose the Spiral trial](../README.md#agent-recovery-examples) in a fork. The worker checks a file with Python. Spiral runs the task and writes the spans. The GitHub client is a test double.

## Run both outcomes

Follow the [local setup](../README.md#agent-recovery-examples). With Rust and Cargo installed, build the reader in a disposable checkout.

```sh
git clone --no-checkout https://github.com/masoudghanbarii/spiral.git spiral-src
git -C spiral-src checkout --detach b8c8d006ef8ef132594e7dd53d95f9576bafe2ea
mkdir -p spiral-src/rust/crates/spiral-exec/examples
cp spiral/run_bridge.rs spiral-src/rust/crates/spiral-exec/examples/
(cd spiral-src/rust && CARGO_PROFILE_DEV_DEBUG=0 cargo build --locked -p spiral-exec --example run_bridge)
binary=spiral-src/rust/target/debug/examples/run_bridge
python spiral/project.py "$binary"
```

A reader leaves after the second Hexagon event. The worker finishes, then [project.py](project.py) imports the final snapshot twice. A fresh reader and the returning reader must agree. Our pass case produced five spans and `run.completed`. The failed check produced six and `run.failed`. The second import added zero events.

## Try a run you own

Use a private, consistent copy of the Spiral home including both trace locations. Start with a read-only check. Replace the path, item and run number below. This step needs the Python package and compiled reader only.

```sh
python spiral/project.py "$binary" --source /path/to/copy 'owner/repo#123' 7
```

Compare the printed span count and outcome with Spiral. To write to your isolated local Hexagon workspace, repeat that command with `--import-local`. The reader leaves the source alone. Keep the copy at the same path for a repeat import. The key includes the resolved path, item and run number. Moving the copy creates a different key.

The example sends hashed identifiers, span kinds and the outcome. It doesn't copy prompts or trace bodies. An interruption produces a failed receipt with `interrupted` in its data. An active run stays open until you import a later snapshot. No background watcher runs. Please keep the source files private.

## One reader stays online while the other reconnects

The following checks use the older, synthetic trace fixture in the separate **Recovery** workflow.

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

For this exercise, an interrupted run has a failed terminal receipt and the original interrupted status stays visible. A reader closing has no effect on the outcome. The example creates a fresh trial key each time. For a real bridge, the caller needs a stable key scoped to the tenant, work item and run, plus a durable handoff from the producer. The check above covers the readers. The next one drops the writer.

## The writer died. Did the second span make it?

[writer_exit.py](writer_exit.py) starts a separate Python process. It writes one status, then exits just before or just after writing the second. In both cases the parent sees exit code 23. The run still looks active when the Rust fixture reopens the store. A finish belonging to run 8 tells us nothing about run 7.

The parent opens the same Hexagon job and checks the second span's source ID against the committed events. It projects the missing status once or verifies the existing receipt. Only then does the fixture supply a separate interruption decision for run 7.

```text
Writer exited before write. Receipt absent. One claim, three spans, one finish.
Writer exited after write. Receipt present. One claim, three spans, one finish.
```

This small example fits on one page and has a single writer. The parent holds both source spans in memory. A production bridge needs a durable source and a way to verify that the entire history was read. Never repeat a tool call because a status record is missing. The example makes no decision about whether to stop a live agent.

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
python spiral/writer_exit.py "$rust/target/debug/examples/reader_fixture"
```

[Report a difference](https://github.com/NexusFox88/hexagon-recovery-examples/issues/new?template=replay.md) with the first missing number, the final status, and whether you tried the fixture or your own producer. Please omit private traces.
