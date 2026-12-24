"""kb-appcard/1 card folder -> kb-appcard/2. Kinds and collision rules come from the plan."""

import json
from pathlib import Path

from . import schema

# Actions that do the same thing share a name, whichever program does it.
CAPABILITIES = {
    "cp/copy-file": "file.copy", "ditto/copy-file": "file.copy",
    "cp/copy-directory": "directory.copy", "ditto/copy-directory": "directory.copy",
    "mv/rename-file": "file.move", "mv/move-directory": "directory.move",
    "unzip/extract-all": "archive.extract", "ditto/extract-zip": "archive.extract",
}
UNITS = {"width": ("px", 1, 30000), "height": ("px", 1, 30000), "edge": ("px", 1, 30000),
         "percent": ("%", 1, 1000), "dpi": ("dpi", 1, 10000), "bitrate": ("bit/s", 8000, 512000),
         "frames": ("frames", 0, 10**9), "page": ("page", 0, 10000),
         "size": ("pt", 1, 400), "count": (None, 1, 100000)}


def as_list(case):
    return case if isinstance(case, list) else [case]


def action_2(folder, action, plan):
    cases = as_list(plan["positive"])
    params, existing = {}, False
    for name, spec in action["params"].items():
        spec = dict(spec)
        if spec["type"] in ("input_file", "output_file"):
            path = cases[0]["values"][name]
            below = [f for c in cases for f in [*c["files"], *(e["file"] for e in c["expect"])]]
            inside = any(f.startswith(path + "/") for f in below)
            spec["kind"] = "directory" if inside else "file"
            if spec["type"] == "output_file":
                existing = existing or any(
                    f == path or f.startswith(path + "/") for c in cases for f in c["files"])
        if spec["type"] == "integer" and name in UNITS:
            unit, low, high = UNITS[name]
            spec.update(min=low, max=high, **({"unit": unit} if unit else {}))
        params[name] = spec
    program = action["routes"][0].get("tool", folder)
    result = {**action, "params": params, "effect": action.get("effect", "read"),
              "capability": CAPABILITIES.get(f"{program}/{action['id']}",
                                             f"{program}.{action['id']}")}
    if any(s["type"] == "output_file" for s in params.values()):
        result["on_existing"] = "replace" if existing else "fail"
    return result


def folder(path):
    """Rewrites card.json in place. Returns False if it already is version 2."""
    path = Path(path)
    card = json.loads((path / "card.json").read_text(encoding="utf-8"))
    if card["format"] == schema.FORMAT_2:
        return False
    plans = json.loads((path / "plan.json").read_text(encoding="utf-8"))
    card.update(format=schema.FORMAT_2, version=card["version"] + 1,
                actions=[action_2(path.name, a, plans[a["id"]]) for a in card["actions"]])
    schema.validate(card)
    if path.name == "split":  # names its outputs by appending a counter to the prefix
        for plan in plans.values():
            for case in [*as_list(plan["positive"]), plan["negative"]]:
                case["derived"] = "append"
        (path / "plan.json").write_text(json.dumps(plans, indent=1, ensure_ascii=False) + "\n",
                                        encoding="utf-8", newline="\n")
    (path / "card.json").write_text(json.dumps(card, indent=1, ensure_ascii=False) + "\n",
                                    encoding="utf-8", newline="\n")
    return True


if __name__ == "__main__":
    import sys

    for item in sys.argv[1:]:
        print(item, folder(item))
