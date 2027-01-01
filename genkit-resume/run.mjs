// Run with Node 24. The model and bank stay on this machine.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { genkit, FileSessionStore, z } from 'genkit/beta';

const [action, directory, variant] = process.argv.slice(2);
const main = !directory;
if (main && action && action !== '--bare') throw new Error('Expected --bare or no arguments');
const folder = directory ?? mkdtempSync(join(tmpdir(), 'genkit-replay-'));
const db = new DatabaseSync(join(folder, 'fixture.sqlite'));
const read = key => JSON.parse(db.prepare('SELECT value FROM checkpoint WHERE key=?').get(key).value);
const save = (key, value) => db.prepare('INSERT INTO checkpoint VALUES (?,?)').run(key, JSON.stringify(value));
const rows = () => db.prepare('SELECT receipt FROM transfers ORDER BY rowid').all().map(row => JSON.parse(row.receipt));
const post = receipt => db.prepare('INSERT INTO transfers VALUES (?)').run(JSON.stringify(receipt));

async function runChild() {
  const ai = genkit({});
  const client = variant === 'sdk' ? await (await import('@hexagon_ai/sdk')).Hexagon.local() : null;
  const job = client && (action === 'pause'
    ? await client.track('bank', randomUUID())
    : await client.tracked(read('approval').job));
  const modelReplies = [];
  let resumedTools = 0;
  ai.defineModel({ name: 'scripted' }, async ({ messages }) => {
    const result = messages.at(-1).content.find(part => part.toolResponse)?.toolResponse;
    if (result) modelReplies.push(result);
    return { finishReason: 'stop', message: { role: 'model', content: result
      ? [{ text: result.output.id }]
      : [{ toolRequest: { name: 'transfer', ref: 'call_1', input: { cents: 100 } } }] } };
  });

  // A single trusted host owns this fixture. Bind a stored approval to the
  // precise pause. Never take its job, amount or recipient from a resume POST.
  function lookup(grant) {
    const hits = rows().filter(row => row.binding.id === read('approval').id &&
      (!grant || row.generation === grant.generation));
    if (hits.length !== 1) return null;
    assert.deepEqual(hits[0].binding, read('approval'));
    return hits[0];
  }
  const transfer = ai.defineTool({
    name: 'transfer', description: 'Pay the approved invoice',
    inputSchema: z.object({ cents: z.number() }),
  }, async ({ cents }, { interrupt, resumed }) => {
    if (!resumed) interrupt({ question: 'Pay this invoice?' });
    resumedTools++;
    const approved = read('approval');
    assert.equal(cents, approved.cents);
    function commit(grant = {}) {
      if (action === 'before') process.exit(71);
      const reply = { id: randomUUID() };
      // One insert in this toy bank persists the transfer and the exact reply.
      post({ ...grant, binding: approved, outcome: 'applied', receipt_id: randomUUID(),
        stop_id: randomUUID(), reply });
      if (action === 'after') process.exit(72);
      return reply;
    }
    if (!job) return commit();
    const result = await job.effect(approved.id, {
      intent: approved.revision,
      authorize: () => action === 'before' || action === 'after' || action === 'first',
      execute: commit,
      lookup,
    });
    assert.equal(result.outcome, 'applied');
    return result.reply;
  });

  const bank = ai.defineAgent({ name: 'bank', model: 'scripted', tools: [transfer],
    store: new FileSessionStore(join(folder, 'snapshots'), { rejectBranchingSessions: true }) });
  if (action === 'pause') {
    const paused = await bank.chat().send('Pay one dollar');
    assert.equal(paused.interrupts.length, 1);
    const interrupt = paused.interrupts[0];
    assert.equal(interrupt.ref, 'call_1');
    assert.equal(interrupt.name, 'transfer');
    assert.equal(interrupt.input.cents, 100);
    assert.ok(paused.snapshotId && paused.sessionId);
    save('approval', { session: paused.sessionId, snapshot: paused.snapshotId,
      tool: interrupt.name, ref: interrupt.ref, cents: interrupt.input.cents,
      customer: 'alice', recipient: 'shop', id: randomUUID(), revision: randomUUID(), job: job?.id });
    save('restart', { ...interrupt.restart(), metadata: { resumed: true } });
    return;
  }
  const cp = read('approval');
  const chat = await bank.loadChat({ snapshotId: cp.snapshot });
  assert.equal(chat.sessionId, cp.session);
  assert.equal(chat.snapshotId, cp.snapshot);
  const request = read('restart').toolRequest;
  assert.deepEqual(request, { name: cp.tool, ref: cp.ref, input: { cents: cp.cents } });
  const recovering = action === 'recover' || action === 'redeliver';
  let resume;
  if (recovering) {
    // The host can inspect the bank but can no longer initiate a transfer.
    // The bare path has a single bank and no grant. It can still answer from
    // an exact receipt. No evidence means the host must withhold a reply.
    const recovered = job
      ? await job.operation(cp.id).recover(cp.revision, lookup)
      : lookup(null) ?? { outcome: 'unknown' };
    if (recovered.outcome === 'unknown') {
      assert.equal(rows().length, 0);
      assert.equal(modelReplies.length, 0);
      assert.equal(resumedTools, 0);
      save('result', 'unknown');
      return;
    }
    assert.equal(recovered.outcome, 'applied');
    resume = { respond: [{ toolResponse: { name: cp.tool, ref: cp.ref, output: recovered.reply } }] };
  } else {
    resume = { restart: [read('restart')] };
  }
  const answer = await chat.send({ resume });
  assert.equal(answer.sessionId, cp.session);
  assert.notEqual(answer.snapshotId, cp.snapshot);
  const expected = rows().at(-1).reply;
  assert.equal(answer.text, expected.id);
  assert.equal(resumedTools, recovering ? 0 : 1);
  assert.equal(modelReplies.length, 1);
  assert.equal(modelReplies[0].name, cp.tool);
  assert.equal(modelReplies[0].ref, cp.ref);
  assert.deepEqual(modelReplies[0].output, expected);
  if (action === 'repeat' || action === 'redeliver') {
    await assert.rejects(bank.loadChat({ sessionId: cp.session }), /branching snapshots/);
  }
  save(action === 'redeliver' ? 'again' : action === 'first' ? 'first' : 'result', { id: answer.text, snapshot: answer.snapshotId });
}

function start(mode, step, expected = 0) {
  const child = spawnSync(process.execPath, [import.meta.filename, step, folder, mode],
    { encoding: 'utf8', timeout: 30000 });
  assert.equal(child.status, expected, child.stderr || String(child.error));
}

try {
  if (!main) {
    await runChild();
  } else {
    db.exec('CREATE TABLE checkpoint(key TEXT PRIMARY KEY, value TEXT); CREATE TABLE transfers(receipt TEXT)');
    function pause(mode) {
      db.exec('DELETE FROM checkpoint; DELETE FROM transfers');
      start(mode, 'pause');
      assert.equal(rows().length, 0);
    }
    for (const mode of action === '--bare' ? ['bare'] : ['bare', 'sdk']) {
      pause(mode);
      start(mode, 'first');
      const original = read('first');
      assert.equal(original.id, rows()[0].reply.id);
      start(mode, 'repeat');
      assert.notEqual(original.snapshot, read('result').snapshot);
      assert.equal(rows().length, mode === 'bare' ? 2 : 1);
      assert.equal(original.id === read('result').id, mode === 'sdk');
      console.log(mode, 'two restarts, two branches, transfers:', rows().length);
      for (const step of ['before', 'after']) {
        pause(mode);
        start(mode, step, step === 'before' ? 71 : 72);
        const original = rows();
        assert.equal(original.length, step === 'before' ? 0 : 1);
        start(mode, 'recover');
        assert.deepEqual(rows(), original);
        if (step === 'before') {
          assert.equal(read('result'), 'unknown');
          console.log(mode, 'before insert: unresolved, no model reply, zero transfers');
        } else {
          assert.equal(read('result').id, original[0].reply.id);
          start(mode, 'redeliver');
          assert.deepEqual(rows(), original);
          assert.notEqual(read('result').snapshot, read('again').snapshot);
          assert.equal(read('again').id, original[0].reply.id);
          console.log(mode, 'after insert: two responses, two branches, one receipt, zero tool restarts');
        }
      }
    }
  }
} finally {
  db.close();
  if (main) rmSync(folder, { recursive: true, force: true });
}
