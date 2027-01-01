import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { DatabaseSync } from 'node:sqlite';
import { Hexagon } from '@hexagon_ai/sdk';

// A single authenticated fixture user can approve one fixed shipment.
// The backend owns this binding. No browser message supplies the grant.
export async function shipment() {
  const db = new DatabaseSync(':memory:');
  db.exec('CREATE TABLE shipments (generation TEXT, receipt TEXT)');
  const rows = () => db.prepare('SELECT * FROM shipments').all();
  const client = await Hexagon.local();
  const job = await client.track('warehouse', randomUUID());
  const approval = 'dispatch-1';
  const revision = 'order-73-parcel-1-v1';
  const effect = (handle, allowed, intent = revision) => handle.effect(approval, {
    intent,
    authorize: () => allowed,
    execute: grant => {
      const reply = { tracking: randomUUID() };
      const receipt = { ...grant, outcome: 'applied', reply, receipt_id: randomUUID(), stop_id: randomUUID() };
      db.prepare('INSERT INTO shipments VALUES (?, ?)').run(grant.generation, JSON.stringify(receipt));
      return reply;
    },
    lookup: grant => {
      const matches = rows().filter(row => row.generation === grant.generation);
      return matches.length === 1 ? JSON.parse(matches[0].receipt) : null;
    },
  });
  return {
    async approve() {
      const result = await effect(job, true);
      assert.equal(result.outcome, 'applied');
      assert.equal(rows().length, 1);
      return result.reply;
    },
    async checkStaleRequest(original) {
      const reopened = await client.tracked(job.id);
      const replay = await effect(reopened, false);
      assert.equal(replay.outcome, 'applied');
      assert.deepEqual(replay.reply, original);
      assert.equal(replay.receipt_id, JSON.parse(rows()[0].receipt).receipt_id);
      await assert.rejects(effect(reopened, false, 'order-73-parcel-2-v2'), /operation_intent_conflict/);
      assert.equal(rows().length, 1);
      console.log('Stale request: one shipment, original tracking number. Changed parcel rejected.');
    },
    async close() {
      db.close();
      await job.finish();
    },
  };
}
