"""Test the ordinary CLI and verify the two answers through SPARQL."""

from pathlib import Path
import os
import subprocess
import sys
from tempfile import TemporaryDirectory

import requests
from rdflib import Graph

base = f"http://127.0.0.1:{int(os.environ['FUSEKI_PORT'])}/devkg"
with TemporaryDirectory() as work:
    for run in [*sys.argv[1:], sys.argv[1]]:
        path = Path(work, "turn.ttl")
        subprocess.run(
            [sys.executable, "-m", "pipeline.hexagon_to_rdf", run, str(path)],
            check=True,
            timeout=18,
        )
        graph = Graph().parse(path, format="turtle")
        assert len(graph) > 10
        assert "private-" not in path.read_text()
        requests.post(
            base + "/data?default",
            data=path.read_bytes(),
            headers={"Content-Type": "text/turtle"},
            timeout=10,
        ).raise_for_status()
query = """
PREFIX dev: <http://devkg.local/ontology#>
PREFIX sioc: <http://rdfs.org/sioc/ns#>
SELECT ?session ?question ?answer WHERE {
  ?session a dev:Session ; dev:hasSourcePlatform "hexagon" .
  ?a dev:usedInSession ?session ; dev:hasParentMessage ?q ; sioc:content ?answer .
  ?q dev:usedInSession ?session ; sioc:content ?question .
}
"""
response = requests.get(
    base + "/query",
    params={"query": query},
    headers={"Accept": "application/sparql-results+json"},
    timeout=10,
)
response.raise_for_status()
rows = response.json()["results"]["bindings"]
assert len(rows) == 2 and len({row["session"]["value"] for row in rows}) == 1
assert {(r["question"]["value"], r["answer"]["value"]) for r in rows} == {
    ("How much is delivery at 499?", "The delivery fee for this order is 6."),
    ("How much is delivery at 500?", "The delivery fee for this order is 0."),
}
print("Fuseki returned one session and two matching replies after three imports.")
print("499 costs 6. 500 costs 0. No private artifact or channel was exported.")
