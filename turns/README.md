# Which answer belonged to which question?

A customer asks about the delivery fee at 499, then at 500. Both questions
belong to the same session. Import the two replies into Fuseki, then import
the first reply again. A SPARQL query should return two pairs in one session.

| Order amount | Delivery fee |
| ---: | ---: |
| 499 | 6 |
| 500 | 0 |

Fork this repository, then select **Actions → Session turns → Run workflow**.
The [workflow](../.github/workflows/turns.yml) pins the proposed
[session-graph parser](https://github.com/NexusFox88/session-graph/blob/d9ba302603f32643598b9d3f92de8794c83b22a0/pipeline/hexagon_to_rdf.py).

[The worker](verify.mjs) uses the real run store and HTTP server with a
fresh test database. It calculates each fee in code. The sandbox and model
connections are fixtures. [The importer check](verify.py) invokes the CLI
using the released Python SDK, reads back the Turtle files and asks Fuseki
for the parent of each answer. No model account or existing conversations
are needed. Use the workflow's disposable database and in-memory dataset.
