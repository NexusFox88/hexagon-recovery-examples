// The application owns replay boundaries. The SDK only sees committed view revisions.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { mobileTimeline } from '@hexagon_ai/sdk/mobile';

const rows = readFileSync(
  process.argv[2] ?? new URL('./observations.jsonl', import.meta.url),
  'utf8',
)
  .split(/\r?\n/)
  .filter((s) => s.startsWith('{"mode":'))
  .map((s) => JSON.parse(s));
const cases = new Map(rows.map((row) => [row.mode, row]));
assert.equal(cases.size, 10);
assert.equal(rows.length, 10);
const first = cases.get('drop');
assert.equal(first.failure, 'transport_error');
assert.equal(first.cancels, 0);
assert.equal(cases.get('stop').cancels, 1);
assert.equal(cases.get('stop').status, 'interrupted');
assert.equal(cases.get('idle-cancelled').status, 'cancelled');
assert.equal(cases.get('stale-idle').status, 'failed');
assert.equal(cases.get('finished').status, 'completed');
const complete = cases.get('fresh-id').text;
assert.equal(complete, 'Got it.');
assert.equal(cases.get('new-id').text, first.text + '\n' + complete);
for (const mode of ['snapshot', 'reset', 'two-chunks'])
  assert.equal(cases.get(mode).text, complete);
console.log('Appending a different ID to the live view:', JSON.stringify(cases.get('new-id').text));

// Model an app that has committed the first fragment, then loses the transport.
// A reconnect starts a fresh projection. Only the newest successful replay can publish it.
const run = 'review-1';
const history = [];
const append = (type, summary) => history.push({ id: String(history.length + 1), type, summary });
append('view.replaced', first.text);
let generation = 0,
  readable = true,
  failSave = false;
const disk = new Map();
const storage = {
  getItem: (key) => disk.get(key) ?? null,
  setItem(key, value) {
    if (failSave) throw new Error('interrupted save');
    disk.set(key, value);
  },
  removeItem: (key) => disk.delete(key),
};
const cursors = [];
const open = () =>
  mobileTimeline({
    scope: 'test/tenant/alice/view-v1',
    run,
    storage,
    async load(after) {
      if (!readable) throw new Error('access revoked');
      cursors.push(after);
      return { run, events: history.slice(Number(after)) };
    },
  });
function beginReplay() {
  const myGeneration = ++generation;
  let finished = false;
  return (state, text) => {
    if (finished || generation !== myGeneration) return;
    finished = true;
    if (state === 'unknown') return;
    assert.equal(state, 'running');
    append('view.replaced', text);
  };
}
const render = (snapshot) =>
  snapshot.events.filter((e) => e.type === 'view.replaced').at(-1)?.summary;
assert.equal(render(await open().resume()), first.text);
const stale = beginReplay();
beginReplay()('unknown');
assert.equal(history.length, 1);
const replay = beginReplay();
replay('running', complete);
stale('running', 'late response');
replay('running', 'duplicate response');
assert.equal(history.length, 2);
failSave = true;
await assert.rejects(open().resume(), /interrupted save/);
failSave = false;
const restored = await open().resume();
assert.equal(restored.terminal, false);
assert.equal(render(restored), complete);
assert.deepEqual(cursors, ['0', '1', '1']);
assert.equal((await open().resume()).changed, false);
readable = false;
await assert.rejects(open().resume(), /access revoked/);
console.log('Latest view:', JSON.stringify(render(restored)));
console.log(
  'Unknown, stale, duplicate, interrupted write, reopen and revoked access checks passed.',
);
