# Open the run from a second process

[Fork this repo](https://github.com/NexusFox88/hexagon-recovery-examples/fork), enable Actions
in the fork if needed and select **Actions → Adapter replay → Run workflow**.
The [workflow](../.github/workflows/adapters.yml) checks out two examples
at fixed commits and starts a temporary Hexagon control plane.
There are no API keys, model calls, or real parcels.

- [AURA and LangGraph](https://github.com/NexusFox88/aura/tree/55f0d3747a872557b010c3c308f4588b7b14afbc/integrations/langgraph).
  A parcel lookup succeeds and a redirect is denied. The graph writes its
  normal session files and exits. It has no Hexagon integration.
  Our [separate reader](parcel.py) checks the JSONL chain with the AURA CLI
  and matches the events to the synthetic session. It copies two event types
  and the audit verdict into a fresh run. Each import is a new observation.
  The original session ID, tool arguments and responses stay in the fixture.
  Another process reads the saved result without invoking the graph.
- [Amber and OpenTelemetry](https://github.com/enestanerr/Amber/pull/11).
  The seeded shop looks up a week and its five best selling products.
  Another process exports the recorded spans without running the tools.
  Compare the files byte for byte, import the second file and check the
  date range on both calls.

The [checks](check.sh) stop on the first mismatch. These are contributor
branches. Neither project needs to merge a change for you to try it.
