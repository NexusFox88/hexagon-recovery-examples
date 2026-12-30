# Open the run from a second process

[Fork this repo](https://github.com/NexusFox88/hexagon-recovery-examples/fork), enable Actions
in the fork if needed and select **Actions → Adapter replay → Run workflow**.
The [workflow](../.github/workflows/adapters.yml) checks out both proposed
integrations at fixed commits and starts a temporary Hexagon control plane.
There are no API keys, model calls, or real parcels.

- [AURA and LangGraph](https://github.com/ARPAHLS/aura/pull/108). A parcel
  lookup succeeds. The policy blocks a redirect. Open the saved progress
  in a second process and compare it with the local audit report. There
  should still be just one session. A failed audit is the expected result.
- [Amber and OpenTelemetry](https://github.com/enestanerr/Amber/pull/11).
  The seeded shop looks up a week and its five best selling products.
  Another process exports the recorded spans without running the tools.
  Compare the files byte for byte, import the second file and check the
  date range on both calls.

The [checks](check.sh) stop on the first mismatch. These are contributor
branches. Neither project needs to merge a change for you to try it.
