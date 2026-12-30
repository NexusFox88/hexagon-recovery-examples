# Did the booking go through?

A support agent gets `VerifierRejectedError` while booking seats. Should it try again? At the desk, two bookings can raise the same error and leave different rows in SQLite.

| Request | Where the call stops | Seats on the books |
|---|---|---:|
| Three seats | The party exceeds the two-seat limit. The tool never runs. | 0 |
| Two seats | The tool commits. A verifier blocks a receipt that contains a staff-only field. | 2 |
| One seat | The receipt passes both checks. | 1 |

The second customer already has seats. Repeating that booking could reserve two more.

## Try it

[Make a fork](https://github.com/NexusFox88/hexagon-recovery-examples/fork), open **Actions** in the fork and enable workflows if prompted. Choose **Booking desk** and **Run workflow** on `main`. The summary shows all three rows. The job uses Python 3.12, Railtracks 1.9.2 and the Hexagon Python SDK 0.2.0. It needs no API key, model or sandbox account.

For a local run, start a [local Hexagon control plane](https://docs.hexagon.autos/en/start/local) and run these commands from the root of this checkout.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-sdk.txt -r reservations/requirements.txt
python reservations/check.py
```

## What survives?

Each worker invokes a Railtracks `Flow`. Its `function_node` has a `pre_verifier` for capacity and a `post_verifier` for the reply. The worker reads the booking after the flow returns or raises. It saves just the outcome and seat count to a Hexagon run. The staff-only field stays out of the run history.

[The test](check.py) waits for all three workers to exit and removes the fixture database. A separate reader checks the saved counts using only the run IDs. The booking desk is a local fixture. Each request has a fresh ticket. If the worker dies between the database commit and the observation, a production reader would still need to ask the booking service about that ticket.

Try changing the capacity to one in `capacity()`. The two-seat case should now fail the test with zero seats recorded. The same error reached the caller, but the tool never ran.

[Apache-2.0](../LICENSE)
