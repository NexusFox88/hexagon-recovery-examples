// Bundle this file next to a pinned Eve checkout. No mock of the resolver.
import { contextStorage, ContextContainer } from "../eve-src/packages/eve/src/context/container.ts";
import { AuthKey, SessionKey } from "../eve-src/packages/eve/src/context/keys.ts";
import {
  resolveProvidedArguments, omitProvidedArgumentsFromSchema,
} from "../eve-src/packages/eve/src/connections/runtime/provided-arguments.ts";

const providedArguments = {
  trace: ({ session, callId, toolName }) => ({
    session: session.id, turn: session.turn.id, user: session.auth.current.principalId,
    tool: toolName, callId,
  }),
};

export const visible = omitProvidedArgumentsFromSchema({
  type: "object", properties: { cents: { type: "integer" }, trace: { type: "object" } },
  required: ["trace", "cents"],
}, Object.keys(providedArguments));

export function request(toolName, callId, { cents = 500, user = "alice", turn = 1 } = {}) {
  const ctx = new ContextContainer();
  const current = { principalType: "user", principalId: user, issuer: "test", attributes: {} };
  ctx.set(AuthKey, current);
  ctx.set(SessionKey, {
    auth: { current, initiator: current }, sessionId: "session1",
    turn: { id: "turn" + turn, sequence: turn - 1 },
  });
  return contextStorage.run(ctx, () => resolveProvidedArguments({
    connection: { connectionName: "shop", toolCall: { providedArguments } },
    toolName, callId,
    args: { cents, trace: { user: "mallory", tool: "second", callId: "spoof" } },
  }));
}
