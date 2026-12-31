"""Run the CLI in the isolated home supplied by the two-turn fixture."""

import os
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

home = Path.home()
assert home == Path(os.environ["HEXAGON_DATA_DIR"])
assert home.name.startswith("hexagon-turns-")
assert not (home / ".clicodelog").exists()


def check(ids):
    for run_id in [*ids, ids[0]]:
        subprocess.run(
            [sys.executable, "-m", "clicodelog.import_hexagon", run_id],
            check=True,
            timeout=15,
        )
    from clicodelog import fts, sync
    from clicodelog.app import app

    assert sync.sync_data("hexagon", silent=True)
    client = TestClient(app)

    def read(path, **params):
        response = client.get(path, params={"source": "hexagon", **params})
        response.raise_for_status()
        assert b"private-" not in response.content
        return response

    projects = read("/api/projects").json()
    assert len(projects) == 1
    path = "/api/projects/" + projects[0]["id"] + "/sessions"
    turns = read(path).json()["sessions"]
    assert len(turns) == 2
    assert {turn["id"] for turn in turns} == set(ids)
    print("Three imports. One project. Two turns.")
    for run_id, amount, fee in zip(ids, [499, 500], [6, 0], strict=True):
        turn = path + "/" + run_id
        messages = read(turn).json()["messages"]
        expected = [
            f"How much is delivery at {amount}?",
            f"The delivery fee for this order is {fee}.",
        ]
        assert [m["role"] for m in messages] == ["user", "assistant"]
        assert [m["content"] for m in messages] == expected
        raw = read(turn + "/export-raw").text
        assert len(raw.splitlines()) == 2
        markdown = read(turn + "/export", fmt="md").text
        for value in expected:
            assert value in markdown
            assert value in raw
    print("Both quotes match. No artifact names or routing data reached either export.")
    progress = fts.build_index("hexagon")
    print("FTS index:", progress["state"])
    assert len(fts.search_content("delivery", "hexagon")) == 2
    assert len(fts.search_content("499", "hexagon")) == 1
    assert not fts.search_content("private", "hexagon")
    print("Both turns are searchable. Only one mentions 499.")


if __name__ == "__main__":
    check(sys.argv[1:])
