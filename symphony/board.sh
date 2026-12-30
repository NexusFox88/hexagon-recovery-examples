#!/usr/bin/env bash
# Only for the workflow's disposable, pinned checkout.
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
export TRIAL_ADAPTER="$PWD/symphony/receipt.mjs"
export TRIAL_NAMESPACE="symphony-$(node -p 'crypto.randomUUID()')"
cd upstream
test "$(git rev-parse HEAD)" = bd445fa6f4e3f927e8eea2c01a22c00d5aa05179
src=crates/tasks/tests/store/execution.rs
git diff --quiet HEAD -- "$src"
file=crates/tasks/tests/store/execution/hexagon_trial.rs
test ! -e "$file"
cp ../symphony/board.rs "$file"
trap 'git restore --worktree "$src"; rm -f "$file"' EXIT
printf '\nmod hexagon_trial;\n' >> "$src"
tools/cargo.sh test --locked -p symphony-board --test store \
  execution::hexagon_trial::recover_from_the_board -- --exact --nocapture | tee "$RUNNER_TEMP/board.log"
grep -F 'PostgreSQL board: unknown -> starting, same key and resource, newer fence' \
  "$RUNNER_TEMP/board.log" >> "$GITHUB_STEP_SUMMARY"
grep -F 'test result: ok. 1 passed' "$RUNNER_TEMP/board.log"
