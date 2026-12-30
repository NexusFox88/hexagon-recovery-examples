// Run as a spiral-store example in a temporary checkout. Only fixture data leaves the store.
use serde_json::json;
use spiral_core::span::{ItemRef, Span, Stage, span_id};
use spiral_core::task_chat::run_status_of;
use spiral_store::trace::{AppendStatus, TraceStore};

fn main() {
    let mut args = std::env::args().skip(1);
    let outcome = args.next().unwrap();
    let pause = args.next().as_deref() == Some("--pause");
    assert!(matches!(outcome.as_str(), "success" | "interrupted"));
    let dir = tempfile::tempdir().unwrap();
    let mut store = TraceStore::open(dir.path()).unwrap();
    let item = ItemRef::parse("fixture/job#1").unwrap();
    // The second span arrives late. Its earlier timestamp moves it ahead
    // of the first span on a sorted read. Run 8 is unrelated to our run.
    let mut committed = Vec::new();
    for (second, run, kind) in [
        (2, 7, "run_started"),
        (1, 7, "stage_started"),
        (1, 7, "stage_started"),
        (3, 8, "run_finished"),
        (4, 7, "run_finished"),
    ] {
        if pause && second == 4 {
            // Leave run 7 open until the caller has reconciled the writer.
            // Even with a finish on run 8, a fresh read has no outcome for 7.
            let mut command = String::new();
            std::io::stdin().read_line(&mut command).unwrap();
            assert_eq!(command.trim(), "inspect");
            drop(store);
            store = TraceStore::open(dir.path()).unwrap();
            let trace = store.read_item_strict(&item).unwrap();
            assert_eq!(trace.parse_errors, 0);
            println!(
                "{}",
                json!({ "state": run_status_of(&trace.spans, 7).unwrap() })
            );
            command.clear();
            std::io::stdin().read_line(&mut command).unwrap();
            assert_eq!(command.trim(), "finish");
        }
        let id = span_id("fixture", &format!("{run}/{second}"));
        let mut attrs = serde_json::Map::new();
        if kind == "run_finished" {
            attrs.insert(
                "status".into(),
                json!(if run == 7 { &outcome } else { "success" }),
            );
        }
        let span = Span::new(
            id.clone(),
            format!("2026-01-01T00:00:0{second}Z"),
            Some(item.clone()),
            Some(run),
            Stage::Run,
            kind,
            "fixture",
            "1",
            attrs,
        );
        span.validate().unwrap();
        match store.append(&span).unwrap() {
            AppendStatus::Duplicate => {
                assert_eq!(committed.last(), Some(&id));
                continue;
            }
            AppendStatus::Superseded => panic!("unexpected ownership change"),
            AppendStatus::Appended => {}
        }
        if run != 7 {
            continue;
        }
        let trace = store.read_item_strict(&item).unwrap();
        assert_eq!(trace.parse_errors, 0);
        if second == 1 {
            assert_eq!(trace.spans[0].id, id);
        }
        let state = run_status_of(&trace.spans, run).unwrap();
        // Exclude raw attributes, repository names and messages.
        println!("{}", json!({ "id": id, "state": state }));
        committed.push(id);
    }
    assert_eq!(committed.len(), 3);
}
