"""Carry existing native evidence over to newer execution code, visibly.

A receipt keeps what it proved, with which code and when. "carried" adds which code it now
also counts for, and why. Only use it when the change cannot alter what the route does; test
new, failed or functionally changed routes instead. The reason is part of the package.
"""

from datetime import datetime, timezone

from . import execpath, fingerprints, jxa, package, runners, schema, status


def carry(data, extra, reason):
    """data: {"card", "receipts"}; extra: further such results whose actions and receipts win.
    Returns the merged package bytes, every receipt carried to the current code."""
    if not reason.strip():
        raise ValueError("a reason is required")
    card = data["card"]
    actions = {a["id"]: a for a in card["actions"]}
    receipts = {(r["action"], r["route"]): r for r in data["receipts"]}
    for item in extra:
        actions.update({a["id"]: a for a in item["card"]["actions"]})
        receipts.update({(r["action"], r["route"]): r for r in item["receipts"]})
    card = {**card, "actions": [actions[k] for k in sorted(actions)]}
    apple = any(r["kind"] == "apple_event" for a in card["actions"] for r in a["routes"])
    adapter = fingerprints.of_card(card, runners.bundle_of(card["app"]["id"])) if apple else None
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    result = []
    for (action_id, route_id), receipt in sorted(receipts.items()):
        route = next(r for r in actions[action_id]["routes"] if r["id"] == route_id)
        current = execpath.fingerprint(route["kind"], *status.apple_app(card, route))
        used = receipt.get("adapter") or {}
        if (card["format"] == schema.FORMAT_2 and route["kind"] == "apple_event"
                and used.get("sha256") == jxa.fingerprint()):
            # Run with exactly the installed library, recorded as its file digest: add the
            # value format 2 readers compare. Nothing about the run changes.
            receipt = {**receipt, "adapter": {**used, "files": used["sha256"], "sha256": adapter}}
        moved = current not in (receipt.get("path"), (receipt.get("carried") or {}).get("path"))
        if route["kind"] == "apple_event":
            if moved or adapter not in status.adapter_values(receipt):
                receipt = {**receipt, "carried": {"path": current, "adapter": adapter,
                                                  "files": jxa.fingerprint(),
                                                  "reason": reason, "utc": now}}
        elif moved and receipt.get("path"):  # format 1 command line receipts bind no code
            receipt = {**receipt, "carried": {"path": current, "reason": reason, "utc": now}}
        result.append(receipt)
    return package.build(card, result)
