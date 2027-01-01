import assert from 'node:assert/strict';
import { interruptedTurnClosers } from '@deepseek-ai/dsh-session';

// A projected tail like the session repair unit tests, not a serialized session.
export const call = {
  turn: 7, step: 2, callId: 'call-7', name: 'create_ticket',
  arguments: JSON.stringify({ title: 'Replace printer' }),
};
const event = (seq, type, data) => ({ seq, time: 100 + seq, type, data });
const requested = [
  event(1, 'turn/start', { turn: 7 }),
  event(2, 'step/start', { turn: 7, step: 2 }),
  { ...event(3, 'assistant/message', {
    turn: 7, step: 2, stream: [],
    message: { role: 'assistant', content: [
      { type: 'tool-call', id: call.callId, name: call.name, arguments: call.arguments },
    ] },
  }), surfaceOp: 'append' },
];
const started = [...requested, event(4, 'tool/call', call)];
const asked = [...started, event(5, 'approval/asked', {
  id: 'approval-7', toolName: call.name, callId: call.callId,
})];
export const approved = [...asked, event(6, 'approval/decided', {
  id: 'approval-7', outcome: 'allowed-once',
})];

export function projectedResult(ticket) {
  return {
    ...event(7, 'tool/result', {
      turn: 7, step: 2,
      message: {
        role: 'tool', toolCallId: call.callId, source: { kind: 'tool', callId: call.callId },
        content: [{ type: 'text', text: ticket }],
      },
    }),
    surfaceOp: 'append', sourceEventSeqs: [4],
  };
}

export function checkRepair() {
  for (const [label, prefix, code] of [
    ['assistant request only', requested, 'TOOL_NOT_STARTED'],
    ['call recorded', started, 'TOOL_OUTCOME_UNKNOWN'],
    ['waiting for approval', asked, 'TOOL_OUTCOME_UNKNOWN'],
    ['decision recorded', approved, 'TOOL_OUTCOME_UNKNOWN'],
    ['result recorded', [...approved, projectedResult('T1')], null],
  ]) {
    const tail = interruptedTurnClosers(prefix);
    assert.deepEqual(tail.map(e => e.type),
      [...(code ? ['tool/result'] : []), 'step/end', 'turn/end']);
    if (code) {
      assert.equal(tail[0].data.error.code, code);
      assert.equal(tail[0].data.message.toolCallId, call.callId);
    }
    assert.deepEqual(interruptedTurnClosers([...prefix, ...tail]), []);
    console.log(label, code ?? 'no synthetic reply', 'step closed, turn closed');
  }
}
if (import.meta.main) checkRepair();
