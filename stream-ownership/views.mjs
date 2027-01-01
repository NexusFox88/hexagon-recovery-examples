// Supply a local reader via checkViews(open) to exercise the same sequence.
import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';

const first = { customer: 'alpha', user: 'alice', feed: 'progress', run: '42' };
const variants = {
  run: { run: '43' },
  user: { user: 'bob' },
  customer: { customer: 'beta' },
  feed: { feed: 'review' },
};
const records = (label, count) => Array.from({ length: count }, (_, i) => ({
  id: String(i + 1), type: 'review.progress', summary: label + (i + 1),
}));

async function exercise(open, dimension, change, clear) {
  const disk = new Map();
  const storage = {
    getItem: key => disk.get(key) ?? null,
    setItem: (key, value) => disk.set(key, value),
    removeItem: key => disk.delete(key),
  };
  const reads = [];
  function view(label, edits, count) {
    const { customer, user, feed, run } = { ...first, ...edits };
    const scope = JSON.stringify(['app.test', customer, user, feed]);
    return open({
      storage, scope, run,
      async load(after) {
        reads.push([label, after]);
        return { run, events: records(label, count).slice(Number(after)) };
      },
    });
  }

  const a = view('A', {}, 7);
  const b = view('B', change, 3);
  assert.deepEqual((await a.resume()).events, records('A', 7));
  if (clear) {
    await b.clear();
  } else {
    const other = await b.resume();
    assert.deepEqual(reads, [['A', '0'], ['B', '0']], dimension + ' reused another cursor');
    assert.deepEqual(other.events, records('B', 3));
  }

  const reopened = view('A', {}, 9);
  const result = await reopened.resume();
  assert.deepEqual(reads.at(-1), ['A', '7'], dimension + ' changed A');
  assert.deepEqual(result.events, records('A', 9));
  assert.deepEqual((await reopened.resume()).events, result.events);
  assert.deepEqual(reads.at(-1), ['A', '9']);
  assert.deepEqual((await view('B', change, 5).resume()).events, records('B', 5));
  assert.deepEqual(reads.at(-1), ['B', clear ? '0' : '3']);
}

export async function checkViews(open) {
  const failures = [];
  for (const [name, change] of Object.entries(variants)) {
    for (const clear of [false, true]) {
      try {
        await exercise(open, name, change, clear);
      } catch (cause) {
        failures.push(new Error(name + (clear ? ' cleared' : ' saved'), { cause }));
      }
    }
  }
  if (failures.length) throw new AggregateError(failures, 'View isolation failed');
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const { mobileTimeline } = await import('@hexagon_ai/sdk/mobile');
  // A deliberately broken app adapter uses the same scope for everyone.
  await assert.rejects(
    checkViews(opts => mobileTimeline({ ...opts, scope: 'shared' })),
    error => error instanceof AggregateError &&
      error.errors.map(e => e.message).join(',') ===
        'user saved,user cleared,customer saved,customer cleared,feed saved,feed cleared' &&
      error.errors.every(e => e.cause.message.includes(
        e.message.endsWith('saved') ? 'reused another cursor' : 'changed A'
      )),
  );
  console.log('With one scope, B inherited cursor 7 in 3 cases and cleared it in 3 others.');
  await checkViews(mobileTimeline);
  console.log('Separate scopes passed all 8 checks. A resumed after 7, even after clearing B.');
}
