import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { setTimeout as poll } from "node:timers/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { Hexagon } from "hexagon-agent-sdk";

const bin = resolve(process.argv[2]);
const probe = join(bin, "examples/lost_start");
const adapter = fileURLToPath(new URL("receipt.mjs", import.meta.url));
const [start, lookup] = JSON.parse(run(probe, []).stdout);
const client = await Hexagon.local();

function run(command, args, options = {}, expected = 0) {
  const child = spawnSync(command, args, {
    timeout: 30000, killSignal: "SIGKILL", encoding: "utf8", ...options,
  });
  if (child.error) throw child.error;
  assert.equal(child.status, expected, child.stderr || "unexpected child exit");
  return child;
}

function ask(executor, envelope) {
  const reply = run(process.execPath, [adapter], {
    timeout: envelope.limit, input: JSON.stringify([executor, envelope]),
  });
  return JSON.parse(reply.stdout);
}

// The project owns the command and the receipt. No argument or command comes
// from a wire request. Keep the job separate from the short Start call.
async function testOrder(id, folder, red) {
  const job = await client.tracked(id);
  await job.claim();
  const cwd = folder;
  run("git", ["init", "-q"], { cwd });
  writeFileSync(join(cwd, "order.test.mjs"), `
    import { appendFileSync } from "node:fs";
    import assert from "node:assert/strict";
    import test from "node:test";
    test("two items at 350 cents", () => {
      appendFileSync("invocations", "order\\n");
      assert.equal([350, 350].reduce((sum, item) => sum + item, 0), ${red ? 750 : 700});
    });
  `);
  const days = join(cwd, "days");
  const env = {
    PATH: process.env.PATH, HOME: cwd, TASKS_WORK: join(cwd, "work"),
    SYMPHONY_MACHINE_DIR: join(cwd, "machine"), SYMPHONY_RUNS: days,
  };
  run(join(bin, "tasks"), ["run", "--phase", "test", "--pipeline", "test",
    "--label", "order totals", "--", process.execPath, "--test", "order.test.mjs"],
    { cwd, env }, red ? 1 : 0);
  // On macOS the recorder can outlive the command. A start alone tells us
  // nothing about its result. Take the first end for that run, as Symphony does.
  const stop = performance.now() + 30000;
  let end;
  while (!end) {
    const lines = readdirSync(days).filter(file => file.endsWith(".jsonl")).sort()
      .flatMap(file => readFileSync(join(days, file), "utf8").split("\n").slice(0, -1).map(JSON.parse));
    assert.ok(lines.length && lines.every(line => line.run === lines[0].run));
    end = lines.find(line => line.end)?.end;
    if (end) break;
    assert.ok(performance.now() < stop, "no final Symphony record");
    await poll(25);
  }
  assert.equal(end, red ? "red" : "green");
  await job.emit("test/end", "symphony.test", { end });
  await job.finish(red ? "failed" : "completed");
}

async function exercise(folder, red) {
  const executor = "symphony-" + randomUUID();
  assert.deepEqual(ask(executor, lookup).outcome, { Unknown: "Visibility" });
  assert.deepEqual((await client.listExternalRuns({ executor })).runs, []);
  // Only the test harness retains the first answer. The replacement process
  // gets its own request and the provider namespace. No receipt, no run ID.
  const first = ask(executor, start);
  assert.ok(first.outcome.Accepted);
  const [record] = (await client.listExternalRuns({ executor })).runs;
  assert.equal(record.state, "running");
  const before = ask(executor, lookup);
  run(probe, ["check"], { input: JSON.stringify([first, before]) });
  await testOrder(record.id, folder, red);
  const recovered = ask(executor, lookup);
  run(probe, ["check"], { input: JSON.stringify([first, recovered]) });
  assert.deepEqual(recovered, before);
  assert.equal(recovered.outcome.Found.resource.id, record.id);
  assert.deepEqual(ask(executor, lookup), recovered);
  for (const field of ["input_digest", "runtime_epoch"]) {
    const changed = structuredClone(lookup);
    changed.call.identity[field] = field === "runtime_epoch" ? 2 : "other";
    assert.deepEqual(ask(executor, changed).outcome, { Unknown: "InvalidReply" });
  }
  const otherBoard = structuredClone(lookup);
  otherBoard.call.identity.attempt.scope.board = "other";
  otherBoard.authorization.target.scope.board = "other";
  assert.deepEqual(ask(executor, otherBoard).outcome, { Unknown: "Visibility" });
  const { runs } = await client.listExternalRuns({ executor });
  assert.equal(runs.length, 1);
  assert.equal(runs[0].state, red ? "failed" : "completed");
  const { events } = await client.externalEvents(record.id);
  assert.deepEqual(events.map(e => e.type), [
    "run.started", "agent.claimed", "symphony.test", "run." + runs[0].state,
  ]);
  assert.deepEqual(events[2].data, { end: red ? "red" : "green" });
  assert.equal(readFileSync(join(folder, "invocations"), "utf8"), "order\n");
  console.log(events[2].data.end, "->", runs[0].state, "| one command, one run, same generation");
}

for (const red of [false, true]) {
  const folder = mkdtempSync(join(tmpdir(), "order-check-"));
  try { await exercise(folder, red); }
  finally { rmSync(folder, { recursive: true, force: true, maxRetries: 4 }); }
}
