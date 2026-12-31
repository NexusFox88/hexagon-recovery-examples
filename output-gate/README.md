# The refund reply was blocked. Did the lookup run?

The customer should see "I couldn't verify the refund status." An operator
looking into the incident has a different question. Did the lookup finish
before the reply was blocked?

Fork this repo and run **Actions → Output gate → Run workflow** on main.
The job starts a local Hexagon control plane with PostgreSQL, then runs a
LangChain refund agent with a real tool and scripted responses. It needs
no model key. The order is synthetic.

The first process exits after writing a lookup receipt and a gate decision.
Two new processes import the same run into one private Athar database. Both
must see the same five nodes. The SDK timeline must still contain exactly one
lookup and one blocked decision. Athar displays the decision as a custom event
and leaves the private details in the original workspace.

A second check closes the reader after three events. Another 503 arrive while
it is away. The reader needs two pages to catch up. Read the final count in
the workflow log.

The job checks out the proposed changes in
[Agents Kit #16](https://github.com/ahmedmribai/agents-kit/pull/16) and
[Athar #7](https://github.com/Abdur-Rafay-AR/athar/pull/7) at fixed commits.
The changes are under review. Installing those projects from their default
branches may give you different code.
