"""Run a single job beyond Octo's connection limit and recover two Chromium tabs."""

import json
import os
import subprocess
import sys
import threading
import time
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from hexagon import Hexagon
from playwright.sync_api import sync_playwright

from worker import block

# Each tab holds its own history across reconnects, independently of the socket.
WATCH = """(slot) => {
 window.rows = JSON.parse(localStorage.getItem(slot) || '[]');
 window.starts = [];
 window.problem = null;
 let active;
 function connect() {
   const after = rows.length;
   const current = new EventSource('/stream?after=' + after);
   active = current;
   current.addEventListener('connected', event => starts.push(+event.data));
   current.onmessage = event => {
     if (active !== current) return;
     const row = JSON.parse(event.data);
     if (row.position !== rows.length + 1) {
       problem = 'unexpected position ' + row.position;
       current.close();
       return;
     }
     rows.push(row);
     localStorage.setItem(slot,JSON.stringify(rows));
     if (row.kind === 'run.completed') current.close();
   };
   current.onerror = () => {
     current.close();
     if (active === current && !problem && rows.at(-1)?.kind !== 'run.completed')
       setTimeout(connect, 80);
   };
 }
 connect();
}"""


def compact(row):
    return {
        "position": int(row["id"]),
        "kind": row["type"],
        "step": row["data"].get("step", 0),
    }


def start_server(client, run):
    route = "/events/" + uuid4().hex

    class Ledger(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            req = urlsplit(self.path)
            cursor = parse_qs(req.query).get("after", [""])[0]
            if req.path != route or not cursor.isdecimal() or len(cursor) > 8:
                self.send_error(400)
                return
            events = client.external_events(run, after=cursor)["events"]
            body = json.dumps([compact(e) for e in events]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Ledger)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}{route}"


def exercise(browser, base, client, job, key):
    context = browser.new_context()

    def tab(slot):
        page = context.new_page()
        page.set_default_timeout(12000)
        page.route(
            base + "/viewer",
            lambda r: r.fulfill(
                content_type="text/html", body="<title>Progress</title>"
            ),
        )
        page.goto(base + "/viewer")
        page.evaluate(WATCH, slot)
        return page

    def read(page, position):
        page.wait_for_function("n => rows.length >= n || problem", arg=position)
        assert page.evaluate("problem") is None
        return page.evaluate("rows")

    a, b = tab("a"), tab("b")
    start = time.monotonic()
    with subprocess.Popen(
        [sys.executable, str(Path(__file__).with_name("worker.py")), key]
    ) as process:
        saved_a = read(a, 3)
        assert saved_a == read(b, 3)
        a.close()
        saved_b = read(b, 7)
        b.wait_for_function("starts.length >= 2")
        reopens = b.evaluate("starts")
        assert reopens[0] == 0 and any(n > 0 for n in reopens[1:])
        b.close()
        a = tab("a")
        assert read(a, 7)[:7] == saved_b and a.evaluate("starts[0]") == 3
        read(a, 8)
        a.close()
        assert not context.pages and process.poll() is None
        assert process.wait(timeout=20) == 0
    reopened = Hexagon.local().track("octo-browser", key)
    assert reopened.id == job.id
    a, b = tab("a"), tab("b")
    records = client.external_events(job.id)["events"]
    assert (
        records[-1]["data"]["digest"]
        == sha256(b"".join(block(n) for n in range(1, 8))).hexdigest()
    )
    full = [compact(e) for e in records]
    assert [row["step"] for row in full[2:-1]] == list(range(1, 8))
    assert len(full) == 10 and full[-1]["kind"] == "run.completed"
    assert sum(row["kind"] == "agent.claimed" for row in full) == 1
    assert read(a, 10) == read(b, 10) == full
    assert a.evaluate("starts[0]") == 8 and b.evaluate("starts[0]") == 7
    print(
        f"Octo {browser.version}: 1.3 s cap, {time.monotonic() - start:.1f} s elapsed. Tab B cursors {reopens}."
    )
    print(
        "A resumed at 3. Both tabs closed. Final resumes from 8 and 7 matched all 10 events. One claim."
    )
    context.close()


def main(root):
    key = uuid4().hex
    client = Hexagon.local()
    job = client.track("octo-browser", key)
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch()
        server, endpoint = start_server(client, job.id)
        folder = Path(tmp)
        overlay = folder / "overlay.json"
        overlay.write_text(
            json.dumps(
                {
                    "Replace": {
                        str(root / "runtime/connectors/http/reader_trial_test.go"): str(
                            Path(__file__).with_name("reader_test.go").resolve()
                        )
                    }
                }
            )
        )
        cmd = [
            "go",
            "test",
            "-race",
            "-mod=readonly",
            f"-overlay={overlay}",
            "-p",
            "2",
            "-run",
            "^TestTwoBrowserReaders$",
            "-count=1",
            "-timeout=90s",
            "-v",
            "./runtime/connectors/http",
        ]
        env = dict(
            os.environ, READER_TRIAL_DIR=tmp, READER_TRIAL_URL=endpoint, GOMAXPROCS="3"
        )
        with subprocess.Popen(cmd, cwd=root, env=env) as proc:
            try:
                deadline = time.monotonic() + 360
                while (
                    not (folder / "url").exists() or not (folder / "url").stat().st_size
                ):
                    if proc.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError("Octo connector did not start")
                    time.sleep(0.1)
                base = (folder / "url").read_text()
                assert base.startswith("http://127.0.0.1:")
                exercise(browser, base, client, job, key)
            finally:
                browser.close()
                (folder / "done").touch()
                try:
                    proc.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    raise
                finally:
                    server.shutdown()
                    server.server_close()
        if proc.returncode:
            raise RuntimeError("Go test or race detector failed")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
