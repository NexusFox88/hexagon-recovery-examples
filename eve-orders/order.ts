import type { AgentRun, OperationReceipt, OperationSnapshot } from "@hexagon_ai/sdk";

type Order = {
  cents: number;
  trace: { user: string; session: string; turn: string; tool: string; callId: string };
};
type Approval = {
  id: string;
  revision: string;
  user: string;
  session: string;
  turn: string;
  tool: string;
  cents: number;
  writable: boolean;
};
type Shop = {
  commit: (approval: Approval, grant: Readonly<OperationSnapshot>) => void;
  find: (grant: Readonly<OperationSnapshot>) => OperationReceipt<string> | null;
};

// The host has already authenticated the caller and scoped both job and
// approvals to one tenant. A trace alone never proves the caller's identity.
export async function place(
  job: AgentRun, approvals: readonly Approval[], shop: Shop, input: Order,
) {
  const { user, session, turn, tool } = input.trace;
  const matches = approvals.filter(a =>
    a.user === user && a.session === session && a.turn === turn && a.tool === tool
  );
  const approval = matches[0];
  if (matches.length !== 1 || !approval || input.cents !== approval.cents) {
    throw new Error("Expected one matching approval");
  }
  return job.effect(approval.id, {
    intent: approval.revision,
    authorize: () => approval.writable,
    execute: grant => shop.commit(approval, grant),
    lookup: grant => shop.find(grant),
  });
}
