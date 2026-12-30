// Only generated text is allowed here. This is a fidelity test, not a production logger.
import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import { once } from 'node:events';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const gateway = await import(pathToFileURL(resolve(process.argv[2], 'server/live-runs.ts')).href);
const id = 'history-example';
const count = 120000;
const original = Object.assign(new EventEmitter(), {
  frames: 0,
  write(frame) {
    this.frames += 1;
    return process.stdout.write(frame);
  },
  end() {}
});
const late = {
  frames: 0, completed: 0,
  write(frame) {
    this.frames += 1;
    if (frame.startsWith('event: response.completed\n')) this.completed += 1;
    return true;
  }
};

try {
  gateway.createRun(id, id);
  assert.equal(gateway.attach(id, original), 'attached');
  gateway.emit(id, { event: 'response.created', data: { id, session_id: id } });
  const parts = [];
  for (let i = 1; i <= count; i++) {
    const text = i + '\u00b7';
    parts.push(text);
    gateway.emit(id, { event: 'response.output_text.delta', data: { text } });
    if (process.stdout.writableNeedDrain) await once(process.stdout, 'drain');
  }
  gateway.emit(id, {
    event: 'response.completed',
    data: { output_text: parts.join(''), usage: null, context: null, reasoning_effort: null }
  });
  gateway.markFinished(id, 'completed');
  const status = gateway.attach(id, late);
  assert.equal(status, 'finished');
  assert.equal(original.frames, count + 2);
  assert.equal(late.frames, 100000);
  assert.equal(late.completed, 0);
  console.error('Gateway replay stopped at frame 100000. The original reader saw 120002.');
} finally {
  gateway.shutdownLiveRuns();
}
