"""Find the policy regression without repeating the lookup."""

import argparse

from agentbisect.adapter import RunnerAdapter
from agentbisect.agent.fake import FakeAgent
from agentbisect.driver import run_bisection
from agentbisect.oracle import AssertionOracle
from agentbisect.types import AgentConfig, Candidate

from timeline import run


def check(emit):
    revisions = ["Explain the refund policy.", "Explain the policy.", "Keep it short."]
    candidates = [
        Candidate(
            axis="prompt",
            ref=f"v{i}",
            order=i,
            config=AgentConfig(
                system_prompt=text,
                model="scripted",
                params={
                    "program": [{"tool": "kb", "args": {"q": "policy"}}],
                    "final": "refund={prompt_has:refund}",
                },
            ),
        )
        for i, text in enumerate(revisions)
    ]
    calls = []

    def lookup(tool, args):
        if calls:
            raise RuntimeError("replay called the real executor")
        calls.append(tool)
        return "synthetic policy"

    adapter = RunnerAdapter(FakeAgent(), lookup)
    bundle = adapter.capture(candidates[0])
    emit("check.captured")
    oracle = AssertionOracle(lambda t, _: t.final_output == "refund=yes")
    result = run_bisection(adapter, bundle, candidates, oracle).result
    if result.first_bad != candidates[1] or calls != ["kb"]:
        raise RuntimeError("unexpected bisection result")
    print(f"First bad prompt: {result.first_bad.ref}. Executor calls: {len(calls)}.")
    emit("check.isolated")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--record", action="store_true")
    run("prompt-check", check, record=parser.parse_args().record)
