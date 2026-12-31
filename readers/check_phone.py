"""Follow a real external run through a separate mirror and a token-protected HTTP reader."""

import secrets
import subprocess
import sys
import time
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from uuid import uuid4

from backchannel import server
from backchannel.config import load
from hexagon import Hexagon


def check(tmp):
    client = Hexagon.local()
    job = client.track("delivery", uuid4().hex)
    job.claim()
    other = client.track("delivery", uuid4().hex)
    other.claim()
    other.emit("elsewhere", "backchannel.assistant", {"text": "foreign order"})
    other.finish()
    job.emit("phone", "backchannel.user", {"text": "Is delivery free at 500?"})
    sel = tmp / "order.run"
    sel.write_text(job.id + "\n")
    stamp = sel.stat().st_mtime_ns
    conf = tmp / "backchannel.toml"
    conf.write_text(f'''[bridge]
agent = "hexagon"
workspace = "{sel}"
[server]
share_root = "{tmp}/share"
token_file = "{tmp}/token"
strict_auth = true
[mirror]
timezone = "UTC"
poll_seconds = 0.25
''')
    config = load(conf)
    config.inbox.mkdir(parents=True)
    token = secrets.token_urlsafe(24)
    http = server.build_server(config, token=token, port=0)
    Thread(target=http.serve_forever, daemon=True).start()

    def read(auth=True):
        conn = HTTPConnection("127.0.0.1", http.server_port, timeout=5)
        try:
            conn.request(
                "GET",
                "/transcript.txt",
                headers={"Authorization": "Bearer " + token} if auth else {},
            )
            result = conn.getresponse()
            assert result.status == (200 if auth else 404)
            return result.read().decode()
        finally:
            conn.close()

    cmd = [
        sys.executable,
        "-c",
        "from backchannel.cli import main; raise SystemExit(main())",
        "--config",
        str(conf),
        "mirror",
    ]
    proc = subprocess.Popen(cmd)
    try:
        for _ in range(100):
            if config.transcript_file.is_file():
                break
            if proc.poll() is not None:
                raise RuntimeError("mirror exited")
            time.sleep(0.05)
        assert config.transcript_file.is_file()
        assert "Is delivery free at 500?" in read()
        assert "delivery free" not in read(False)
        print(
            "Viewer closed after the request. Unauthenticated read refused.", flush=True
        )
        proc.terminate()
        proc.wait(timeout=10)
        fees = [0 if subtotal >= 500 else 25 for subtotal in (499, 500, 501)]
        assert fees == [25, 0, 0]
        job.emit(
            "lookup", "agent.tool_result", {"text": "private tool output", "fees": fees}
        )
        job.emit(
            "reply",
            "backchannel.assistant",
            {"text": "Yes. I checked 499, 500 and 501."},
        )
        proc = subprocess.Popen(cmd)
        for _ in range(80):
            if "I checked" in read():
                break
            time.sleep(0.1)
        assert "Run completed." not in read() and "I checked" in read()
        job.finish(data={"summary": "private receipt"})
        for _ in range(80):
            if "Run completed." in read():
                break
            time.sleep(0.1)
        final = read()
        assert all(
            final.count(s) == 1
            for s in ("Run started.", "delivery free", "I checked", "Run completed.")
        )
        assert all(
            s not in final
            for s in (
                "foreign order",
                "private tool output",
                "private receipt",
                job.id,
                other.id,
            )
        )
        assert stamp == sel.stat().st_mtime_ns
        assert config.transcript_file.stat().st_mode & 0o777 == 0o600
        subprocess.run([*cmd, "--once"], check=True, timeout=15)
        assert read() == final
        print(
            "Mirror restarted. Same selector. One reply. One finish. No private or foreign content."
        )
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        http.shutdown()
        http.server_close()


with TemporaryDirectory() as folder:
    check(Path(folder).resolve())
