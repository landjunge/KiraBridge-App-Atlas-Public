"""Documentation-first function inventory with sources and honest coverage.

`kb-inventory/1`: every function starts as `documented`; only a passing native
receipt lets it count as `verified`.
"""

FORMAT = "kb-inventory/1"


def merge(app, parts, handbook=None):
    """Combine discovery results and hand-collected handbook entries by function id."""
    sources, functions = [], {}
    for part in [*parts, *([handbook] if handbook else [])]:
        sources += part["sources"]
        for f in part["functions"]:
            entry = functions.setdefault(f["id"], {**f, "sources": [], "state": "documented"})
            entry["sources"] = sorted({*entry["sources"], *f["sources"]})
            entry["state"] = f.get("state", entry["state"])
    return {"format": FORMAT, "app": app, "sources": sources,
            "functions": [functions[k] for k in sorted(functions)]}


def coverage(inventory, card=None, receipts=()):
    ids = {f["id"] for f in inventory["functions"]}

    def known(action):
        # A scenario such as script.make.note verifies the command script.make for one class.
        parent = action.rsplit(".", 1)[0]
        return parent if action not in ids and parent.startswith("script.") else action

    mapped = {known(a["id"]) for a in card["actions"]} if card else set()
    proven = {known(r["action"]) for r in receipts
              if r.get("mode") == "native" and r.get("runs") and r.get("passed") == r.get("runs")
              and set(r.get("cases", {}).values()) == {"pass"}}
    unreachable = {f["id"] for f in inventory["functions"] if f["state"] == "unreachable"}
    return {"total": len(ids), "verified": sorted(ids & proven),
            "mapped_unverified": sorted((ids & mapped) - proven),
            "unreachable": sorted(unreachable),
            "open": len(ids - mapped - proven - unreachable),
            "not_in_inventory": sorted(mapped - ids),
            "handbook_read": any(s["kind"] == "handbook" for s in inventory["sources"])}


def diff(old, new):
    """What to re-check after an app update."""
    a = {f["id"]: f for f in old["functions"]}
    b = {f["id"]: f for f in new["functions"]}
    changed_app = old["app"] != new["app"]
    return {"app_changed": changed_app,
            "added": sorted(set(b) - set(a)), "removed": sorted(set(a) - set(b)),
            "changed": sorted(k for k in set(a) & set(b)
                              if a[k].get("detail") != b[k].get("detail")),
            "recheck": sorted(set(a) & set(b)) if changed_app else []}
