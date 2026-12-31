# Which quote did the customer see?

A shop charges 6 for delivery on orders below 500. A customer asks twice,
first at 499 and then at 500. The answers need to stay attached to the
right questions, even when the first import runs twice.

[Run the check on GitHub](https://github.com/NexusFox88/hexagon-recovery-examples/actions/workflows/logs.yml).
The [workflow](../.github/workflows/logs.yml) checks out the proposed
clicodelog importer at a fixed commit. It runs the upstream tests before
installing the Hexagon SDK.

The [two-turn fixture](../turns/verify.mjs) writes scripted replies using
a local control plane and PostgreSQL. It starts the [import check](check.py)
in an empty home directory. The test invokes the import CLI three times,
syncs the backup, then reads the project and both conversations through
the FastAPI test client. It checks the Markdown and raw exports, builds
the SQLite full-text index and searches for the first order amount.

The test fails if a quote changes sides, a duplicate turn appears or a
fixture's routing label or artifact name leaks into an export. Prompts
and final replies are intentionally retained. Use synthetic inputs for
this test.
