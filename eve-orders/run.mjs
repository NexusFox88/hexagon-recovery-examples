import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { Hexagon } from "@hexagon_ai/sdk";
import { visible, request } from "./runtime.mjs";
import { place } from "./order.ts";

const common = { revision: "cart_v1", user: "alice", session: "session1", cents: 500 };
const approvals = [
  { ...common, id: "A", turn: "turn1", tool: "first", writable: true },
  { ...common, id: "B", turn: "turn1", tool: "second", writable: true },
  { ...common, id: "C", turn: "turn2", tool: "first", writable: true },
];

function shop(db, exitAfterCommit = false) {
  return {
    commit(approval, grant) {
      assert.ok(approval.writable);
      const receipt = { ...grant, outcome: "applied", reply: randomUUID(),
                        stop_id: randomUUID(), receipt_id: randomUUID() };
      // One auto-committed insert is the order and its receipt. No unique
      // constraint masks a second dispatch in this single-writer fixture.
      db.prepare("INSERT INTO orders VALUES (?, ?, ?, ?)").run(
        approval.id, grant.generation, approval.cents, JSON.stringify(receipt)
      );
      if (exitAfterCommit) process.exit(73);
    },
    find(grant) {
      const rows = db.prepare("SELECT receipt FROM orders WHERE generation = ?")
        .all(grant.generation);
      return rows.length === 1 ? JSON.parse(rows[0].receipt) : null;
    },
  };
}

const client = await Hexagon.local();
if (process.argv[2] === "worker") {
  const db = new DatabaseSync(process.argv[3]);
  await place(await client.tracked(process.argv[4]), approvals, shop(db, true),
    await request("first", "call_0"));
  throw new Error("expected worker exit");
}

const dir = mkdtempSync(join(tmpdir(), "eve-order-"));
const file = join(dir, "orders.sqlite");
const db = new DatabaseSync(file);
try {
  db.exec("CREATE TABLE orders (approval TEXT, generation TEXT, cents INTEGER, receipt TEXT)");
  assert.deepEqual(Object.keys(visible.properties), ["cents"]);
  assert.deepEqual(visible.required, ["cents"]);
  const first = await request("first", "call_0");
  const retry = await request("first", "call_1");
  const second = await request("second", "call_2");
  const third = await request("first", "call_0", { turn: 2 });
  assert.deepEqual(first.trace, {
    user: "alice", session: "session1", turn: "turn1", tool: "first", callId: "call_0"
  });
  // Compare which writes would be accepted with two common key choices.
  function accepted(key) {
    const seen = new Set();
    return [first, retry, second, third].filter(({ trace }) => {
      const id = key(trace);
      if (seen.has(id)) return false;
      seen.add(id);
      return true;
    });
  }
  assert.deepEqual(accepted(t => [t.session, t.callId].join("/")), [first, retry, second]);
  assert.deepEqual(accepted(t => [t.session, t.turn].join("/")), [first, third]);
  const { id } = await client.track("storefront", randomUUID());
  const child = spawnSync(process.execPath, [process.argv[1], "worker", file, id],
                          { timeout: 30000, stdio: "inherit" });
  assert.equal(child.status, 73);
  const original = JSON.parse(db.prepare("SELECT receipt FROM orders").get().receipt);
  const job = await client.tracked(id);
  const store = shop(db);
  approvals[0].writable = false;
  const send = input => place(job, approvals, store, input);
  for (const input of [retry, first]) {
    const result = await send(input);
    assert.equal(result.outcome, "applied");
    assert.equal(result.reply, original.reply);
    assert.equal(result.receipt_id, original.receipt_id);
  }
  for (const options of [{ cents: 501 }, { user: "mallory" }, { turn: 3 }]) {
    await assert.rejects(send(await request("first", "call_3", options)), /matching approval/);
  }
  await assert.rejects(place(job, [...approvals, approvals[0]], store, retry), /matching approval/);
  approvals[1].writable = false;
  assert.equal((await send(second)).outcome, "blocked");
  approvals[1].writable = true;
  const b = await send(second);
  const c = await send(third);
  assert.equal(b.outcome, "applied");
  assert.equal(c.outcome, "applied");
  assert.equal(new Set([original.reply, b.reply, c.reply]).size, 3);
  assert.deepEqual(db.prepare("SELECT approval, cents FROM orders ORDER BY rowid")
    .all().map(row => [row.approval, row.cents]), [["A", 500], ["B", 500], ["C", 500]]);
  assert.equal(job.effectMetrics.snapshot().execution_attempts, 2);
  await job.finish();
  console.log("A replay returned the first receipt. B in the same turn and C with a reused call ID each wrote once.");
} finally {
  db.close();
  rmSync(dir, { recursive: true, force: true });
}
