# What did the reader miss?

Two independent checks use the released Python SDK, a fresh control plane and PostgreSQL. The [workflow](../.github/workflows/readers.yml) pins the proposed adapters in [agent-tracedown #72](https://github.com/nbn07/agent-tracedown/pull/72) and [Backchannel #2](https://github.com/yuri-rod/backchannel/pull/2). Neither check needs a model or a cloud account.

* [Check a report](check_runner.py). Pair a runner and stop reading just after the run starts. A Python process checks the report on disk. Repeat with the wrong expected text. The debugger should point to the failed tool and agree with an offline import of the saved timeline. Look for the task name and report text in the export. Both must be absent.
* [Read the delivery reply](check_phone.py). Close the HTTP reader and stop the mirror. A scripted worker checks the free delivery threshold and posts a reply while the reader is gone. Restart the mirror without touching its selector file. Read through the same authenticated loopback HTTP endpoint a phone would use. Check for a single reply and completion, and make sure the other order and private records stayed out.

To reproduce both checks, fork this repository and choose **Actions → Run readers → Run workflow**. The tests use temporary workspaces and synthetic orders. They don't exercise a physical phone or a hosted model.
