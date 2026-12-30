// Compile as a spiral-exec example. "read" uses only the read-only trace API.
use serde_json::json;
use spiral_core::{intake::IntakeJob, runner::RunnerHome, span::ItemRef, task_chat::run_status_of};
use spiral_exec::{
    agent::{AgentError, AgentExit, AgentRunner, StepTuning},
    github::FakeGitHub,
    runner::{RunnerConfig, run_one},
};
use spiral_store::trace::{TraceStore, TraceStoreReader};
use std::{
    env, fs,
    path::Path,
    process::Command,
    time::{Instant, SystemTime, UNIX_EPOCH},
};

fn read(home: &str, name: &str, run: u64) {
    let item: ItemRef = name.parse().expect("expected owner/repo#number");
    let reader = TraceStoreReader::open(home);
    // A fleet finish has no item. Reject ambiguous ownership in this store.
    for other in reader.list_items().expect("cannot list items") {
        if other == item {
            continue;
        }
        let foreign = reader
            .read_item_strict(&other)
            .expect("cannot verify run ownership");
        assert!(
            !foreign
                .spans
                .iter()
                .any(|s| s.run == Some(run) && s.kind == "run_started"),
            "run number belongs to multiple items"
        );
    }
    let trace = reader.read_item_strict(&item).expect("cannot read item");
    assert!(
        trace.spans.iter().all(|s| s.item.as_ref() == Some(&item)),
        "misfiled item"
    );
    let starts: Vec<_> = trace
        .spans
        .iter()
        .filter(|s| s.kind == "run_started" && s.run == Some(run))
        .collect();
    assert_eq!(starts.len(), 1, "ambiguous or missing start");
    let start = starts[0];
    let mut fleet = vec![];
    for day in reader.fleet_dates() {
        for event in reader
            .read_fleet_strict(&day)
            .expect("cannot read fleet")
            .spans
        {
            if event.kind == "run_finished"
                && event.run == Some(run)
                && event.ts_key() >= start.ts_key()
            {
                assert!(
                    event.item.is_none()
                        && event.attrs.get("ownership_epoch") == start.attrs.get("ownership_epoch"),
                    "owner changed"
                );
                fleet.push(event);
            }
        }
    }
    assert!(fleet.len() <= 1, "ambiguous completion");
    let mut spans: Vec<_> = trace
        .spans
        .into_iter()
        .filter(|s| s.run == Some(run))
        .collect();
    if !fleet.is_empty() {
        assert!(
            !spans.iter().any(|s| s.kind == "run_finished"),
            "two outcome sources"
        );
        spans = spiral_exec::run_control::with_finish(spans, &item, &fleet);
    }
    let state = run_status_of(&spans, run).expect("missing run");
    let mut rows = Vec::new();
    for span in spans.iter() {
        let kind = match span.kind.as_str() {
            "run_started" | "run_finished" | "stage_started" | "stage_finished"
            | "context_assembled" | "skill_decision" | "model_retry" | "permission_check"
            | "attempt_started" | "attempt_finished" => span.kind.as_str(),
            _ => "span",
        };
        rows.push(json!({"id":span.id,"kind":kind}));
    }
    println!("{}", json!({"state":state,"rows":rows}));
}

struct Check(bool);
impl AgentRunner for Check {
    fn complete(&self, _: &str, _: &str, _: u64) -> Result<String, AgentError> {
        unreachable!()
    }
    fn run_build(
        &self,
        dir: &Path,
        _: &str,
        _: &str,
        _: &str,
        _: u64,
        _: StepTuning<'_>,
    ) -> Result<AgentExit, AgentError> {
        println!("checking");
        let mut line = String::new();
        std::io::stdin().read_line(&mut line).unwrap();
        assert_eq!(line.trim(), "go");
        let start = Instant::now();
        let status=Command::new("python3").current_dir(dir).args(["-I","-c",
            "import pathlib, sys; sys.exit(0 if pathlib.Path('answer').read_text() == '42' else 1)"]).status().unwrap();
        let code = status.code().unwrap();
        assert_eq!(code, if self.0 { 0 } else { 1 });
        Ok(AgentExit {
            code: code.into(),
            terminating_signal: None,
            terminator: None,
            session: None,
            log: String::new(),
            duration_s: start.elapsed().as_secs_f64(),
        })
    }
}

fn now() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_secs_f64()
}

fn demo(home: &str, pass: bool) {
    assert!(
        fs::read_dir(home).unwrap().next().is_none(),
        "use an empty temporary directory"
    );
    let checkout = tempfile::tempdir().unwrap();
    fs::write(
        checkout.path().join("answer"),
        if pass { "42" } else { "41" },
    )
    .unwrap();
    let store = TraceStore::open(home).unwrap();
    let config = RunnerConfig {
        home: RunnerHome {
            repos: [(
                "example/changes".to_owned(),
                checkout.path().to_str().unwrap().to_owned(),
            )]
            .into(),
            login: "worker".into(),
            label: "agent-run".into(),
            marker: spiral_core::runner::DEFAULT_MARKER.into(),
            opencode_path: String::new(),
            workspace_runners: Default::default(),
            runner_default: String::new(),
        },
        chain: vec!["check".into()],
        run_minutes: 1,
        command_deadline_seconds: 30,
        quota_retries: 0,
        template: "Check the answer.".into(),
        factory_version: "local-check".into(),
        plugin_refs: Default::default(),
        plugin_catalog: None,
        identity_factory: None,
        identity_targets: Default::default(),
        identity_settings: None,
        scheduling: Default::default(),
        runbook: None,
        hold_resume: Default::default(),
        proxy: None,
        permissions: Default::default(),
        merge_manifest: None,
        catalog: None,
        efforts: Default::default(),
        effort: None,
        advisor: None,
        advisors: Default::default(),
        assignment: None,
        rotation: None,
        context: Default::default(),
        image_variant_name: None,
        image_compressed_size_bytes: None,
        skills: Default::default(),
        diff_guard: Default::default(),
        owner_directory: None,
        runner_selection: None,
        commit_attribution: None,
        delivery: Default::default(),
        backend: None,
        scan_mode: spiral_core::factory::Mode::Off,
        credential_binding: Default::default(),
        credit_ledger_home: None,
        usage_windows: vec![],
    };
    let job = IntakeJob {
        item: "example/changes#1".parse().unwrap(),
        event: "issues".into(),
        action: "opened".into(),
        delivery: "local-1".into(),
        queued_epoch: now(),
        payload: None,
        owner: None,
        force_start: false,
        stage: String::new(),
        step: String::new(),
        model: None,
        runner: None,
    };
    run_one(
        &FakeGitHub::new(),
        &Check(pass),
        &store,
        &config,
        None,
        None,
        &job,
        7,
        None,
        &mut now,
    );
}

fn main() {
    let args: Vec<_> = env::args().skip(1).collect();
    match args.as_slice() {
        [cmd, home, item, run] if cmd == "read" => read(home, item, run.parse().unwrap()),
        [cmd, home, result] if cmd == "demo" && matches!(result.as_str(), "pass" | "fail") => {
            demo(home, result == "pass")
        }
        _ => panic!("use read HOME ITEM RUN or demo EMPTY_DIR pass|fail"),
    }
}
