// Adapter observations only. Snapshot probes inject updates on a live turn.
// The new-id case is a negative control for appending a replay into stale client state.
describe("Remote v2 connection loss", () => {
  it.effect.each([
    "drop",
    "stop",
    "finished",
    "stale-idle",
    "two-chunks",
    "snapshot",
    "reset",
    "new-id",
    "fresh-id",
    "idle-cancelled",
  ] as const)("records the original turn after %s", (mode) =>
    Effect.gen(function* () {
      let sent = 0;
      let cancels = 0;
      const accepting = yield* Deferred.make<void>();
      const reg = yield* openRegistryHarness({
        settings: { source: "local", commandPath: "generic-remote", commandArgs: ["--acp"] },
        runtime: {
          initializeResult: defaultAcpInitializeResult({
            protocolVersion: 2,
            agentInfo: { name: "generic-remote", version: "1" },
            agentCapabilities: { loadSession: true },
          }),
          onPrompt: (_p, _o, ctrl) =>
            Effect.gen(function* () {
              sent++;
              yield* emit(
                ctrl,
                u.user("u1", "review"),
                u.state("running"),
                ...(mode === "fresh-id" ? [] : [u.chunk("Got ", "m1")]),
              );
              yield* Deferred.succeed(accepting, undefined);
              return END_TURN;
            }),
          onCancel: (ctrl) =>
            Effect.gen(function* () {
              cancels++;
              yield* emit(ctrl, u.idle("cancelled"));
            }),
        },
      });
      const turn = yield* reg.thread.startTurn("review");
      yield* Deferred.await(accepting);
      yield* reg.awaitMarker("first fragment");
      yield* TestClock.adjust("1 second");
      assert.equal(reg.harness.assistantText(turn), mode === "fresh-id" ? "" : "Got ");
      assert.lengthOf(reg.harness.terminals(), 0);
      const ctrl = reg.controller();
      if (mode === "stop") yield* turn.interrupt();
      if (mode !== "stop" && mode !== "drop" && mode !== "stale-idle") {
        if (mode === "snapshot" || mode === "new-id" || mode === "fresh-id") {
          yield* emit(ctrl, {
            sessionUpdate: "agent_message",
            messageId: mode === "snapshot" ? "m1" : "m2",
            content: [{ type: "text", text: "Got it." }],
          });
        }
        if (mode === "reset") {
          yield* emit(
            ctrl,
            { sessionUpdate: "agent_message", messageId: "m1", content: [] },
            u.chunk("Got ", "m1"),
            u.chunk("it.", "m1"),
          );
        }
        if (mode === "two-chunks") yield* emit(ctrl, u.chunk("it.", "m1"));
        yield* emit(ctrl, u.idle(mode === "idle-cancelled" ? "cancelled" : "end_turn"));
        yield* turn.awaitTerminal();
      }
      yield* ctrl.terminate(acpTransportError("connection lost"));
      const result = yield* turn.awaitTerminal();
      if (mode === "stale-idle") yield* emit(ctrl, u.idle());
      yield* TestClock.adjust("5 minutes");
      console.error(
        JSON.stringify({
          mode,
          status: result.status,
          failure: result.failure?.class,
          text: reg.harness.assistantText(turn),
          sent,
          cancels,
          runtimes: reg.spawnCount(),
          offers: reg.offers.length,
          terminals: reg.harness.terminals().length,
        }),
      );
      assert.equal(sent, 1);
      assert.equal(reg.spawnCount(), 1);
      assert.equal(reg.offers.length, 0);
      assert.lengthOf(reg.harness.terminals(), 1);
      if (mode === "drop" || mode === "stale-idle") {
        assert.equal(result.status, "failed");
        assert.equal(result.failure?.class, "transport_error");
      } else {
        assert.equal(
          result.status,
          mode === "stop" ? "interrupted" : mode === "idle-cancelled" ? "cancelled" : "completed",
        );
      }
      assert.equal(cancels, mode === "stop" ? 1 : 0);
      if (["two-chunks", "snapshot", "reset", "fresh-id"].includes(mode)) {
        assert.equal(reg.harness.assistantText(turn), "Got it.");
      }
      if (mode === "new-id") assert.equal(reg.harness.assistantText(turn), "Got \nGot it.");
    }).pipe(Effect.provide(layerTest)),
  );
});
