"""Verify hand-written card folders natively and put the passing ones into dist/<platform>/.

A card folder holds card.json and plan.json ({action id: {positive, negative}}). Only actions
where every run passes are released, each with its receipt.
"""

from pathlib import Path
import json

from . import discover, package, schema
from .verify import verify

# One successful run publishes as "tested_once"; five make it "reported" or better.
RUNS = 1


def sums(folder):
    lines = [f"{schema.digest(p.read_bytes())}  {p.name}\n"
             for p in sorted(folder.glob("*.kbcard"))]
    (folder / "SHA256SUMS").write_text("".join(lines), encoding="utf-8", newline="\n")


def release(card_dir, dist, version, build, runs=RUNS):
    card_dir = Path(card_dir)
    card = schema.validate(json.loads((card_dir / "card.json").read_text(encoding="utf-8")))
    plans = json.loads((card_dir / "plan.json").read_text(encoding="utf-8"))
    host = discover.host()
    host.update(version=version, build=build)
    actions, receipts, failed = [], [], {}
    for action in card["actions"]:
        kept = []
        for route in action["routes"]:
            result = verify(card, action["id"], route["id"], plans[action["id"]], host, runs)
            cases = result["cases"]
            if result["passed"] == runs and cases.get("negative") == "pass":
                kept.append(route)
                receipts.append(result)
            else:
                failed[f"{action['id']}/{route['id']}"] = cases
        if kept:
            actions.append({**action, "routes": kept})
    report = {"card": card["id"], "verified": len(actions), "failed": failed, "package": None}
    if not actions:
        return report
    folder = Path(dist) / card["platform"]
    folder.mkdir(parents=True, exist_ok=True)
    released = {**card, "actions": actions}
    target = folder / f"{card['id']}-{card['version']}.kbcard"
    if target.exists() and package.read(target)["card"] != released:
        raise schema.CardError(f"{target.name} is released; raise \"version\" in card.json")
    target.write_bytes(package.build(released, receipts))
    sums(folder)
    return {**report, "package": str(target)}
