#!/usr/bin/env bash
# Run from the repo root with two checked-out projects and a local control plane.
set -euo pipefail
umask 077
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export AURA_HOME="$work/aura"
unset DATABASE_URL TEST_DATABASE_URL
python aura-src/integrations/langgraph/guarded_node.py > "$work/graph"
run=$(python adapters/parcel.py --summary "$AURA_HOME"/sessions/*.summary.json)
python adapters/parcel.py --read "$run" > "$work/reader"

shop=amber-src/examples/weekly-report/otel_export.py
run=$(python "$shop" "$work/captured.json" --record)
python "$shop" "$work/reopened.json" --read "$run"
cd "$work"
cmp captured.json reopened.json
amber init --json > init.json
amber import weekly-report --otel reopened.json --json > trace.json
amber traces ls weekly-report --json > index.json

python - <<'PY'
import json
import os
from pathlib import Path

sessions = list(Path("aura/sessions").glob("*.summary.json"))
assert len(sessions) == 1
report = json.loads(sessions[0].read_text())["audit_report"]
tools = report["scorecard"]["tools"]
assert (tools["calls"], tools["denied"], report["verdict"]) == (1, 1, "fail")
assert Path("reader").read_text().strip() == "aura.tool.result aura.constraint.violated audit=fail"

trace = json.loads(Path("trace.json").read_text())
assert trace["id"] in Path("index.json").read_text()
first, second = trace["events"]
assert (first["tool"], second["tool"]) == ("shop.week_range", "shop.top_products")
assert first["result"]["start"] == second["args"]["since"]
assert first["result"]["end"] == second["args"]["until"]
assert len(second["result"]) == 5

summary = """## What the second process recovered

| Example | Checked against local state |
| --- | --- |
| AURA | One session. Lookup ran once, redirect was denied. The audit still says fail. |
| Amber | Identical OTLP files. Two calls, the same date range and five products. |
"""
print(summary)
if os.environ.get("GITHUB_STEP_SUMMARY"):
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
        print(summary, file=out)
PY
