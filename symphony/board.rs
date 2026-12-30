// Downstream test compiled as a child of Symphony's execution tests in a disposable checkout.
use super::{admit, answered, board, read, scope, worker};
use std::io::Write;
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::time::Instant;
use symphony_board::execution::{Coordinator, Dispatch};
use symphony_plugin::execution::{
    Adapter, Authorization, Call, CallLimit, Capabilities, Operation, Outcome, Profile, Unknown,
    wire::{Answer, Envelope},
};

struct Trial {
    namespace: String,
    calls: Mutex<Vec<(Operation, String, u64, String)>>,
}

impl Adapter for Trial {
    fn execute(&self, call: &Call, grant: &Authorization, deadline: Instant) -> Outcome {
        let ms = u32::try_from(
            deadline
                .saturating_duration_since(Instant::now())
                .as_millis(),
        )
        .expect("the kit bounds a call");
        let envelope = Envelope::new(grant.clone(), call.clone(), CallLimit::new(ms).unwrap());
        let input = serde_json::to_vec(&(&self.namespace, &envelope)).unwrap();
        let mut process = Command::new("timeout")
            .arg("--signal=KILL")
            .arg(format!(
                "{}s",
                ms.saturating_sub(100).max(1) as f64 / 1000.0
            ))
            .arg("node")
            .arg(std::env::var_os("TRIAL_ADAPTER").unwrap())
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        process.stdin.take().unwrap().write_all(&input).unwrap();
        let output = process.wait_with_output().unwrap();
        assert!(
            output.status.success(),
            "the fixture worker did not return a reply"
        );
        let reply: Answer = serde_json::from_slice(&output.stdout).unwrap();
        let outcome = envelope.accept(&profile(), reply);
        let receipt = match &outcome {
            Outcome::Accepted(r) | Outcome::Found(r) => r,
            other => panic!("unexpected provider answer {other:?}"),
        };
        let op = call.request.operation();
        self.calls.lock().unwrap().push((
            op,
            call.identity.key.clone(),
            call.identity.fencing_epoch,
            receipt.resource.id.value().clone(),
        ));
        // Lose only the first reply on its way back to the coordinator.
        if op == Operation::Start {
            Outcome::Unknown(Unknown::ContactLost)
        } else {
            outcome
        }
    }
}

fn profile() -> Profile {
    let mut capabilities = Capabilities::default();
    capabilities.operations = vec![Operation::Start, Operation::Reconcile];
    Profile::new(scope(), "fixture".into(), capabilities)
}

#[test]
fn recover_from_the_board() {
    let f = board();
    let provider = Trial {
        namespace: std::env::var("TRIAL_NAMESPACE").unwrap(),
        calls: Mutex::new(Vec::new()),
    };
    let id = {
        let first = Coordinator::new(&f.store, profile(), &provider, worker()).unwrap();
        let attempt = admit(&first, "order-check");
        let (operation, outcome) = answered(first.step(&attempt.id));
        assert_eq!(operation, Operation::Start);
        assert!(matches!(outcome, Outcome::Unknown(Unknown::ContactLost)));
        let state = read(&first, &attempt.id).state;
        assert_eq!(state.dispatch, Dispatch::Unknown);
        assert!(state.resource.is_none());
        assert!(state.pending.unwrap().sent);
        attempt.id
    };

    let next = Coordinator::new(&f.store, profile(), &provider, worker()).unwrap();
    let (operation, outcome) = answered(next.step(&id));
    assert_eq!(operation, Operation::Reconcile);
    assert!(matches!(outcome, Outcome::Found(_)));
    let state = read(&next, &id).state;
    assert_eq!(state.dispatch, Dispatch::Starting);
    assert!(state.pending.is_none());
    let calls = provider.calls.lock().unwrap();
    assert_eq!(calls.len(), 2);
    assert_eq!(calls[0].0, Operation::Start);
    assert_eq!(calls[1].0, Operation::Reconcile);
    assert_eq!(calls[0].1, calls[1].1);
    assert!(calls[1].2 > calls[0].2);
    assert_eq!(calls[0].3, calls[1].3);
    assert_eq!(state.resource.unwrap().id, calls[0].3);
    println!("PostgreSQL board: unknown -> starting, same key and resource, newer fence");
}
