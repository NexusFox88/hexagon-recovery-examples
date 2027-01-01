"""Extend the upstream test server in a disposable checkout. Leave production code alone."""
from pathlib import Path
import sys

source = Path(sys.argv[1]) / "crates/tower-mcp/src/client/http.rs"
original = source.read_bytes().decode()
prefix, marker, tests = original.partition("    mod sse_resume_cursor {")
assert marker and "#[cfg(test)]" in prefix
signature = "        async fn serve(get_chunks: Vec<Vec<u8>>, post_chunks: Vec<Vec<u8>>) -> Server {"
release = "                                release.notified().await;"
before = "        #[tokio::test]\n        async fn get_stream_cursor_is_sent_on_the_next_get()"
for anchor in (signature, release, before):
    if tests.count(anchor) != 1:
        sys.exit("Upstream fixture changed. Review the anchors first.")
tests = tests.replace(signature, signature + """
            serve_with_note(get_chunks, post_chunks, false).await
        }

        async fn serve_with_note(
            get_chunks: Vec<Vec<u8>>,
            post_chunks: Vec<Vec<u8>>,
            prime: bool,
        ) -> Server {""")
tests = tests.replace(release, r'''                                if prime {
                                    let note = format!("id: get-7\ndata: {NOTE}\n\n");
                                    let chunk = format!("{:x}\r\n{note}\r\n", note.len());
                                    stream.write_all(chunk.as_bytes()).await.unwrap();
                                    stream.flush().await.unwrap();
                                }
''' + release)
case = Path(__file__).with_name("overlap.rs").read_text()
tests = tests.replace(before, case + "\n" + before)
source.write_bytes((prefix + marker + tests).encode())
