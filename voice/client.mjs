// Run through wire_test.py. Read the disposable loopback config from stdin.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const source = resolve(process.argv[2], 'packages/agent-adapter/src/rest-sse-adapter.ts');
const { RestSseAdapter } = await import(pathToFileURL(source).href);
const { url, token, a, b } = JSON.parse(readFileSync(0, 'utf8'));
assert.equal(new URL(url).hostname, '127.0.0.1');
const adapter = new RestSseAdapter({ url, token });
const context = { callId: 'test-call', sessionId: 'test-session' };
const now = new Date().toISOString();
const turn = (turnId) => ({
  ...context, turnId, role: 'user', text: 'When is the next train?',
  startedAt: now, committedAt: now,
});
await adapter.connect(context, AbortSignal.timeout(5000));
try {
  const bargeIn = new AbortController();
  const stopped = [];
  for await (const event of adapter.sendTurn(turn(a), bargeIn.signal)) {
    stopped.push(event.type);
    if (event.type === 'activity') bargeIn.abort();
  }
  assert.deepEqual(stopped, ['run.started', 'activity']);
  const events = [];
  for await (const event of adapter.sendTurn(turn(b), AbortSignal.timeout(10000))) {
    assert.equal(event.turn_id, b);
    events.push(event);
  }
  const chunks = events.filter((event) => event.type === 'text.delta');
  assert.ok(chunks.length > 1);
  assert.equal(chunks.map((event) => event.delta).join(''), 'The next train leaves at 12:15.');
  assert.equal(events.at(-1).type, 'done');
  assert.equal(events.at(-1).status, 'completed');
  console.log('Twring interrupted A at activity. B completed with', chunks.length, 'text deltas.');
} finally {
  await adapter.close();
}
