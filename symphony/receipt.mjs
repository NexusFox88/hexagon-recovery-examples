// A test adapter for the two fixed envelopes in Symphony's lost_start example.
// Run only as a child of check.mjs. Never take grants from a network caller.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { Hexagon } from "hexagon-agent-sdk";

const [executor, envelope] = JSON.parse(readFileSync(0, "utf8"));
const { contract, authorization, call } = envelope;
const { identity: id, request } = call;
assert.deepEqual(contract, { major: 1, minor: 1 });
assert.equal(id.kind, "Start");
assert.deepEqual(id.attempt, authorization.target);
assert.equal(id.configuration, "fixture");
assert.deepEqual(Object.keys(request), [authorization.operation]);
assert.match(executor, /^symphony-[0-9a-f-]{36}$/);

const digest = parts => createHash("sha256").update(JSON.stringify(parts)).digest("hex");
// A new worker gets a new fence, not a new job. Keep the input and runtime
// bound to that job so a conflicting request can't silently open another one.
const { scope, task, id: attempt } = id.attempt;
const external_id = digest([scope.project, scope.board, task, attempt, id.configuration,
  id.kind, id.sequence, id.key]);
const binding = digest([id.input_digest, id.runtime_epoch]);

async function answer() {
  const client = await Hexagon.local();
  let run;
  if (request.Start) {
    assert.equal(request.Start.input.digest, id.input_digest);
    run = await client.createExternalRun({ executor, external_id, workspace_ref: binding });
  } else {
    assert.deepEqual(request.Reconcile, { resource: null });
    const { runs, next_offset } = await client.listExternalRuns({ executor, external_id });
    if (runs.length === 0) return { Unknown: "Visibility" };
    if (runs.length !== 1 || next_offset !== null) return { Unknown: "InvalidReply" };
    [run] = runs;
  }
  if (run.executor !== executor || run.external_id !== external_id ||
      run.workspace_ref !== binding) return { Unknown: "InvalidReply" };
  const resource = {
    attempt: id.attempt, configuration: id.configuration, id: run.id,
    generation: String(id.runtime_epoch),
  };
  return { [request.Start ? "Accepted" : "Found"]: {
    identity: id, resource, evidence: run.id,
  } };
}

// The parent bounds the process lifetime. A lost response is never a negative lookup.
// Count writes too. A second POST with the same key would leave the row count
// unchanged, masking an accidental second start. Never log headers or URLs.
const send = globalThis.fetch;
const methods = [];
globalThis.fetch = (url, init) => {
  if (new URL(url).pathname === "/v1/external-runs") methods.push(init.method);
  return send(url, init);
};
const outcome = await answer().catch(() => ({ Unknown: "ContactLost" }));
assert.deepEqual(methods, [request.Start ? "POST" : "GET"]);
console.log(JSON.stringify({ contract, identity: id, outcome }));
