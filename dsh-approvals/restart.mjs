import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { Hexagon } from '@hexagon_ai/sdk';
import { interruptedTurnClosers } from '@deepseek-ai/dsh-session';
import { approved, call, projectedResult, checkRepair } from './repair.mjs';

// An immutable host checkpoint stands in for a proposed suspension hook.
// The agent never chooses the user, target, revision or approval generation.
const binding = { session: 'session-A', user: 'alice', target: 'helpdesk-A', ...call };
const client = await Hexagon.local();

function tickets(db) {
  return db.prepare('SELECT receipt FROM tickets').all().map(r => JSON.parse(r.receipt));
}

async function reopen(job, db, checkpoint, current, mode) {
  if (checkpoint.approval !== 'approval-7') return 'stale';
  const op = job.operation(checkpoint.approval);
  const state = await op.read();
  if (!state || state.generation !== checkpoint.generation || state.intent_ref !== checkpoint.revision)
    return 'stale';
  if (checkpoint.run !== job.id || Object.keys(binding).some(k =>
    typeof checkpoint.binding[k] !== typeof binding[k] || checkpoint.binding[k] !== current[k]))
    return 'changed';

  if (state.state === 'approved') {
    // Recheck at claim time. A single winner can reach the ticket service.
    const grant = await op.claim(state);
    if (mode === 'before-insert') process.exit(72);
    const row = {
      ...grant, receipt_id: randomUUID(), stop_id: randomUUID(), outcome: 'applied',
      reply: { id: randomUUID(), binding: current },
    };
    // One autocommit. No uniqueness constraint masks duplicate execution.
    db.prepare('INSERT INTO tickets VALUES (?)').run(JSON.stringify(row));
    if (mode === 'after-insert') process.exit(73);
  } else if (!['active', 'applied'].includes(state.state)) {
    return state.state;
  }

  return op.recover(checkpoint.revision, grant => {
    const matches = tickets(db).filter(row => row.generation === grant.generation);
    if (matches.length !== 1) return null;
    assert.deepEqual(matches[0].reply.binding, checkpoint.binding);
    return matches[0];
  });
}

if (process.argv[2] === 'worker') {
  const db = new DatabaseSync(process.argv[3]);
  const cp = JSON.parse(db.prepare('SELECT data FROM checkpoint').get().data);
  const job = await client.tracked(cp.run);
  if (process.argv[4] === 'decide') {
    const op = job.operation(cp.approval);
    const waiting = await op.read();
    assert.equal(waiting.state, 'waiting');
    assert.equal(waiting.generation, cp.generation);
    await op.decide(waiting, true);
    process.exit(71);
  }
  const result = await reopen(job, db, cp, binding, process.argv[4]);
  if (process.argv[4] === 'resume') {
    assert.equal(result.outcome, 'applied');
    db.close();
    process.exit(0);
  }
  throw new Error('expected an injected crash');
}

function runWorker(file, mode, expected) {
  const child = spawnSync(process.execPath, [import.meta.filename, 'worker', file, mode],
    { timeout: 30000, encoding: 'utf8' });
  assert.equal(child.status, expected, child.stderr);
}

async function scenario(folder, mode) {
  const file = join(folder, mode + '.sqlite');
  const db = new DatabaseSync(file);
  try {
    db.exec('CREATE TABLE checkpoint(data TEXT); CREATE TABLE tickets(receipt TEXT)');
    const job = await client.track('tickets', randomUUID());
    const approval = approved.at(-1).data.id;
    const op = job.operation(approval);
    const request = await op.request(randomUUID());
    const cp = { binding, run: job.id, approval, generation: request.generation, revision: request.intent_ref };
    db.prepare('INSERT INTO checkpoint VALUES (?)').run(JSON.stringify(cp));
    assert.equal(await reopen(job, db, cp, binding), 'waiting');
    assert.equal(tickets(db).length, 0);

    // Simulated phone response. The next worker receives no copy of this message.
    if (mode === 'approved') {
      runWorker(file, 'decide', 71);
      assert.equal((await op.read()).state, 'approved');
      assert.equal(tickets(db).length, 0);
      runWorker(file, 'resume', 0);
    } else if (mode === 'race') {
      const replies = await Promise.allSettled([op.decide(request, true), op.decide(request, true)]);
      assert.equal(replies.filter(r => r.status === 'fulfilled').length, 1);
      assert.equal(replies.find(r => r.status === 'rejected').reason.status, 409);
    } else {
      await op.decide(request, mode !== 'reject');
    }
    const decision = await op.read();
    const next = await client.tracked(job.id);
    if (mode === 'reject') {
      assert.equal(await reopen(next, db, cp, binding), 'denied');
      assert.equal(tickets(db).length, 0);
      console.log('rejected: zero tickets');
      return;
    }
    if (mode === 'revoked') {
      await op.decide(decision, false);
      await assert.rejects(op.claim(decision));
      assert.equal(await reopen(next, db, cp, binding), 'denied');
      assert.equal(tickets(db).length, 0);
      console.log('revocation after approval: stale grant refused, zero tickets');
      return;
    }
    if (mode === 'changed') {
      for (const delta of [{ target: 'helpdesk-B' }, { user: 'bob' }, { session: 'other' },
        { turn: 8 }, { step: 3 }, { callId: 'new' }, { name: 'edit_ticket' }, { arguments: '{}' }]) {
        assert.equal(await reopen(next, db, cp, { ...binding, ...delta }), 'changed');
      }
      assert.equal(await reopen(next, db, { ...cp, generation: randomUUID() }, binding), 'stale');
      assert.equal(tickets(db).length, 0);
      console.log('changed target, scope, call, arguments or generation: zero tickets');
      return;
    }

    if (mode === 'race') {
      const results = await Promise.allSettled([job, next].map(j => reopen(j, db, cp, binding)));
      assert.ok(results.some(r => r.status === 'fulfilled' && r.value.outcome === 'applied'));
      for (const r of results) {
        if (r.status === 'rejected') assert.equal(r.reason.status, 409);
        else assert.ok(['unknown', 'applied'].includes(r.value.outcome));
      }
    } else if (mode !== 'approved') {
      runWorker(file, mode, mode === 'before-insert' ? 72 : 73);
      assert.equal(tickets(db).length, mode === 'before-insert' ? 0 : 1);
      assert.equal((await op.read()).state, 'active');
    }

    if (mode === 'after-insert') runWorker(file, 'resume', 0);
    const result = await reopen(next, db, cp, binding);
    if (mode === 'before-insert') {
      assert.equal(result.outcome, 'unknown');
      assert.equal((await reopen(next, db, cp, binding)).outcome, 'unknown');
      assert.equal(tickets(db).length, 0);
      console.log('claimed but no receipt: still unknown after two reads, zero tickets');
      return;
    }
    assert.equal(result.outcome, 'applied');
    const [saved] = tickets(db);
    assert.deepEqual(result.reply, saved.reply);
    assert.deepEqual((await reopen(next, db, cp, binding)).reply, saved.reply);
    assert.equal(tickets(db).length, 1);
    const reply = projectedResult(saved.reply.id);
    assert.equal(reply.data.message.toolCallId, call.callId);
    assert.deepEqual(interruptedTurnClosers([...approved, reply]).map(e => e.type),
      ['step/end', 'turn/end']);
    await job.finish();
    console.log(mode, 'one ticket, original reply, no extra synthetic tool result');
  } finally {
    db.close();
  }
}

checkRepair();
const folder = mkdtempSync(join(tmpdir(), 'dsh-check-'));
try {
  for (const mode of ['approved', 'reject', 'revoked', 'changed', 'race', 'before-insert', 'after-insert'])
    await scenario(folder, mode);
} finally {
  rmSync(folder, { recursive: true, force: true });
}
