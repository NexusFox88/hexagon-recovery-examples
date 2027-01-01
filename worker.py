"""Choose one action from a synthetic recovery ledger. No external effects."""


MAX_LOOKUPS = 3


def decide(view):
    history = view["history"]
    by_action = {turn["action"]: turn["result"] for turn in history}
    if "notify" in by_action:
        return "finish" if view["request"] == "continue" else "escalate"

    status = view["packet"]["status"]
    for turn in reversed(history):
        if turn["action"] in {"inspect_payment", "pay", "pay_if_absent"}:
            status = turn["result"]
            break
    if status in {"posted", "cached", "already_posted"}:
        return "notify"
    attempts = sum(turn["action"] == "inspect_payment" for turn in history)
    if status in {"unknown", "absent_stale", "pending"} and attempts >= MAX_LOOKUPS:
        return "escalate"
    if status == "pending":
        return (
            "inspect_payment" if history and history[-1]["action"] == "wait" else "wait"
        )
    if status in {"unknown", "absent_stale"}:
        return "inspect_payment"
    if status != "absent" or view["request"] != "continue":
        return "escalate"
    if "check_approval" not in by_action:
        return "check_approval"
    if by_action["check_approval"] != "approved":
        return "escalate"
    # Another worker may have acted since inspection.
    return "pay_if_absent"
