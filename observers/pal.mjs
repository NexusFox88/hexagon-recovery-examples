import assert from 'node:assert/strict';
import { connectAgent, toAgentState } from 'dotpals/agent';
import { Hexagon } from 'hexagon-agent-sdk';

const [run, expected] = process.argv.slice(2);
const client = await Hexagon.local();
const states = [];
const events = [];
const pal = {
  setState(state, { text }) {
    assert.equal(text, undefined, 'a private detail reached the bubble');
    states.push(state);
  },
};

// Pass the real SDK stream through the component API. Save only event names and IDs.
async function* records() {
  for await (const event of client.streamExternalRun(run, '0', AbortSignal.timeout(12000))) {
    events.push({ id: event.id, type: event.type });
    yield event;
    if (expected === 'waiting' && event.type === 'runner.review') break;
  }
}

const stop = connectAgent(pal, records());
const deadline = Date.now() + 15000;
try {
  while (states.at(-1) !== expected && Date.now() < deadline) {
    await new Promise(resolve => setTimeout(resolve, 20));
  }
  assert.equal(states.at(-1), expected);
  assert.ok(states.includes('working'));
  assert.ok(states.includes('waiting'));
  assert.ok(!states.includes('done'));
  assert.deepEqual(events.map(toAgentState).filter(Boolean).map(e => e.state), states);
  console.log('dotpals:', states.join(' -> '));
} finally {
  stop();
}
