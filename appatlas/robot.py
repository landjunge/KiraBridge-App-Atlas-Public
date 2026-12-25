"""Documentation -> candidates -> native trials -> card. Only passing candidates get in."""

import json
from pathlib import Path

from . import (discover, execpath, fingerprints, frameworks, handbook, inventory, jxa, package,
               pathway, schema, status)
from .apps import PROVIDERS
from .verify import NAMES, receipt, series

VALUE_TYPES = {"text": "text", "boolean": "boolean", "integer": "integer"}


def document(app_bundle, locale, cache, fetch):
    """Inventory from the scripting dictionary, App Intents and the user guide."""
    app, parts, gaps = discover.macos_app(app_bundle)
    dictionary = jxa.dictionary(app_bundle)
    source = "scripting dictionary"
    functions = []
    for cls in dictionary["classes"]:
        for prop, spec in jxa.properties(dictionary, cls).items():
            for verb in ("get", "set") if spec["writable"] else ("get",):
                functions.append({"id": discover.slug(verb, cls, prop), "title":
                                  f"{verb} {cls}.{prop}", "detail": spec["type"],
                                  "sources": [source]})
    functions += [discover.function("script", name, source) for name in dictionary["commands"]]
    parts = [p for p in parts if p["sources"][0]["kind"] != "scripting_dictionary"]
    parts.append({"sources": [{"kind": "scripting_dictionary", "name": source}],
                  "functions": functions})
    guide, gap = handbook.load(app, locale, discover.host()["os"], cache, fetch)
    if gap:
        gaps.append(gap)
    return app, dictionary, inventory.merge(app, parts, guide), gaps


def action_for(identifier, route, params, effect):
    title = " ".join(filter(None, (route["command"], route["class"], route.get("property"))))
    capability = ".".join(filter(None, (route["class"], route["command"], route.get("property"))))
    action = {"id": identifier, "title": title, "effect": effect, "params": params,
            "capability": capability.replace(" ", "-"),
            "routes": [{"id": "jxa", "kind": "apple_event", **route}]}
    if any(spec["type"] == "output_file" for spec in params.values()):
        action["on_existing"] = "fail"
    return action


def as_values(ref):
    """A provider names an object by one string, or by several parameters for nested items."""
    return dict(ref) if isinstance(ref, dict) else {"object": ref}


def _property_plans(provider, cls, prop, spec, plans, skipped):
    """The get and set plan of one property. Asking the provider may call the app."""
    obj = {"type": "app_object"}
    get_id = discover.slug("get", cls, prop)
    if provider.expected(cls, prop, provider.fresh(cls)) is None:
        skipped[get_id] = "no independent expectation for this property"
    else:
        def read(number, cls=cls, prop=prop):
            ref = provider.fresh(cls)
            match, _ = provider.expected(cls, prop, ref)
            return as_values(ref), lambda reply: match(reply["value"])
        route = {"command": "get", "class": cls, "property": prop}
        oracle = provider.expected(cls, prop, provider.fresh(cls))[1]
        params = {key: obj if key == "object" else {"type": "text"}
                  for key in as_values(provider.fresh(cls))}
        plans.append((action_for(get_id, route, params, "read"), read, oracle))
    if not spec["writable"]:
        return
    set_id = discover.slug("set", cls, prop)
    kind = VALUE_TYPES.get(spec["type"])
    if not kind or provider.change(cls, prop, provider.scratch(cls), 0) is None:
        skipped[set_id] = f"no automatic write scenario (type {spec['type']})"
        return

    def write(number, cls=cls, prop=prop):
        ref = provider.scratch(cls)
        value, holds = provider.change(cls, prop, ref, number)
        if holds():
            raise RuntimeError("expected state already holds before the call")
        return {**as_values(ref), "value": value}, lambda reply: holds()
    route = {"command": "set", "class": cls, "property": prop}
    params = {key: obj if key == "object" else {"type": "text"}
              for key in as_values(provider.scratch(cls))}
    params["value"] = {"type": kind}
    oracle = provider.write_oracle
    plans.append((action_for(set_id, route, params, "write"), write, oracle))


def candidates(provider, dictionary):
    """Yields (action, prepare(n) -> (values, check(reply)), oracle) and collects skips."""
    skipped = {}
    plans = []
    for cls in provider.classes:
        if cls not in dictionary["classes"]:
            continue
        for prop, spec in jxa.properties(dictionary, cls).items():
            try:
                _property_plans(provider, cls, prop, spec, plans, skipped)
            except (OSError, RuntimeError, jxa.Blocked, jxa.Uncertain) as exc:
                # One slow or failing preparation must not abort the whole build.
                planned = {action["id"] for action, _, _ in plans}
                for verb in ("get", "set") if spec["writable"] else ("get",):
                    identifier = discover.slug(verb, cls, prop)
                    if identifier not in planned:
                        skipped[identifier] = f"test preparation failed: {exc}"
    for identifier, route, params, prepare, effect, oracle in provider.scenarios():
        plans.append((action_for(identifier, route, params, effect), prepare, oracle))
    for action, _, _ in plans:
        skipped.pop(action["id"], None)  # a scenario covers what the automatic loop could not
    for name in dictionary["commands"]:
        identifier = discover.slug("script", name)
        if not any(a["id"] == identifier or a["id"].startswith(identifier + ".")
                   for a, _, _ in plans):
            skipped[identifier] = provider.excluded.get(name, "no automatic test scenario")
    return plans, skipped


def trial(provider, bundle, action, prepare, runs, execute=jxa.execute):
    """Returns (series result, reason for failure or None)."""
    route = action["routes"][0]
    notes = []
    # Providers of powerful apps refuse every object they did not create, before the call.
    guard = getattr(provider, "guard", lambda values: None)

    # Providers that name their objects get a different, realistic name in every run.
    varies, used = hasattr(provider, "suffix"), []

    def once(number):
        if varies:
            provider.suffix = NAMES[number % len(NAMES)]
        used.append(provider.suffix if varies else "")
        values, check = prepare(number + 1)
        guard(values)
        before = provider.snapshot()
        try:
            reply, ms = execute(bundle, route, values)
        except jxa.Blocked as exc:
            notes.append(str(exc))
            return "blocked", {}, True
        except jxa.Uncertain as exc:
            notes.append(str(exc))
            return "uncertain", {}, True
        try:
            ok = reply["ok"] and check(reply)
        except (OSError, RuntimeError, TypeError) as exc:
            notes.append(f"check failed: {type(exc).__name__}: {exc}")
            ok = False
        if not reply["ok"]:
            notes.append(reply["error"])
        elif not ok and not notes:
            notes.append("result differs from the expected state")
        if provider.snapshot() != before:
            notes.append("control object changed")
            ok = False
        return ("pass" if ok else "fail"), {"ms": ms}, True

    def negative():
        """Same call on an object that does not exist must be refused and change nothing."""
        cls = route["class"]
        if varies:
            provider.suffix = ""
        values, _ = prepare(runs + 1)
        key = "object" if "object" in values else "container"
        values[key] = provider.missing("folder" if key == "container" else cls)
        guard(values)
        before = provider.snapshot()
        try:
            reply, _ = execute(bundle, route, values)
        except (jxa.Blocked, jxa.Uncertain) as exc:
            notes.append(f"negative: {exc}")
            return "uncertain", {}, True
        refused = not reply["ok"] or (route["command"] == "exists" and reply["value"] is False)
        unchanged = provider.snapshot() == before
        if not (refused and unchanged):
            notes.append("negative case was not refused cleanly")
        return ("pass" if unchanged and refused else "fail"), {}, refused

    result = series(once, negative, runs)
    result["variants"] = len(set(used[:result["passed"]]))
    result["path"] = execpath.fingerprint("apple_event", provider.app_id) if hasattr(
        provider, "app_id") else execpath.fingerprint("apple_event")
    if notes and varies and result["passed"] < runs:
        notes[0] += f" (object name suffix {used[-1]!r})"
    passed = result["passed"] == runs and result["cases"].get("negative") == "pass"
    return result, None if passed else (notes[0] if notes else "did not pass")


def current(library, provider):
    """True if the installed card already covers this app build, language and architecture."""
    if not Path(provider.bundle).exists():
        return True
    app = discover.macos_app(provider.bundle)[0]
    host = discover.host()
    host.update(version=app["version"], build=app["build"], app_id=app["id"],
                adapter=jxa.fingerprint())
    # Outdated also means: verified with adapter code that has changed since.
    return any(
        status.route_status(item["card"], action, route, item["receipts"], host) in ("tested_once", "reported")
        for item in library.cards("macos") if "card" in item and not item["revoked"]
        for action in item["card"]["actions"] for route in action["routes"])


def stale_apps(library):
    """Supported apps whose card is missing or outdated after an update."""
    return [p.bundle for p in PROVIDERS.values() if not current(library, p)]


def checkpoint(out, card, receipts):
    """Evidence survives an interrupted or unpackageable build: {"card", "receipts"} on disk,
    the same form appatlas.carry reads."""
    out.mkdir(parents=True, exist_ok=True)
    part = out / "partial.json.tmp"
    part.write_text(json.dumps({"card": card, "receipts": receipts}, ensure_ascii=False),
                    encoding="utf-8")
    part.replace(out / "partial.json")


def build(app_bundle, out, library, runs=1, fetch=True, provider=None, log=lambda text: None,
          only=None):
    """Runs the whole loop for one app and installs the resulting card."""
    out = Path(out)
    host = discover.host()
    if host["platform"] != "macos":
        raise schema.CardError("the app robot currently runs on macOS only")
    app, dictionary, listing, gaps = document(app_bundle, host["locale"], out / "cache", fetch)
    if provider is None:
        if app["id"] not in PROVIDERS:
            raise schema.CardError(f"no test-object provider for {app['id']}; "
                                   "documentation was read, nothing can be verified safely")
        provider = PROVIDERS[app["id"]]()
    host.update(version=app["version"], build=app["build"], app_id=app["id"])
    card = {
        "format": schema.FORMAT_2, "id": "macos." + app["id"].lower(), "version": 1,
        "platform": "macos", "app": {"id": app["id"], "name": app["name"]},
        "compat": {"builds": [{"version": app["version"], "build": app["build"]}],
                   "archs": [host["arch"]], "locales": [host["locale"]]},
        "layers": [], "actions": [],
        "origin": {"author": "KiraBridge App Atlas robot",
                   "sources": [s["name"] for s in listing["sources"]] or ["installed bundle"]},
    }
    card["version"] = library.next_version("macos", card["id"])
    receipts, failed = [], {}
    jxa.launch(provider.bundle)
    used = jxa.adapter_info(provider.bundle)
    used = {**used, "files": used["sha256"], "sha256": fingerprints.execution(provider.bundle)}
    provider.setup()
    cleanup_error = None
    try:
        plans, skipped = candidates(provider, dictionary)
        if only:
            plans = [p for p in plans if p[0]["id"] in only]
        for index, (action, prepare, oracle) in enumerate(plans, 1):
            try:
                result, reason = trial(provider, provider.bundle, action, prepare, runs)
            except (OSError, RuntimeError, jxa.Blocked, jxa.Uncertain) as exc:
                result, reason = None, f"test preparation failed: {exc}"
            log(f"{index}/{len(plans)} {action['id']}: {reason or 'ok'}")
            if reason:
                failed[action["id"]] = reason
                continue
            card["actions"].append(action)
            plan = {"action": action["id"], "runs": runs, "negative": "missing object"}
            proof = receipt(card, action, action["routes"][0], host, result, "native", plan,
                            oracle)
            receipts.append({**proof, "adapter": used})
            checkpoint(out, card, receipts)
    finally:
        try:
            provider.cleanup()
        except (OSError, RuntimeError, jxa.Blocked, jxa.Uncertain) as exc:
            cleanup_error = str(exc)
            log(f"CLEANUP FAILED: {exc}")
    coverage = inventory.coverage(listing, card, receipts)
    report = {"app": app, "verified": len(card["actions"]), "failed": failed, "skipped": skipped,
              "gaps": gaps, "cleanup_error": cleanup_error,
              # Kira's path is binding: every missing step is named per function.
              "path_gaps": {f"{step} {pathway.STEPS[step]}": actions for step, actions
                            in sorted(pathway.audit(card, receipts).items())},
              "route_candidates": frameworks.evaluate(app_bundle),
              "inventory": {"total": coverage["total"], "verified": len(coverage["verified"]),
                            "open": coverage["open"]}}
    out.mkdir(parents=True, exist_ok=True)
    for name, value in (("inventory", listing), ("report", report), ("card", card)):
        (out / f"{name}.json").write_text(json.dumps(value, ensure_ascii=False, indent=2),
                                          encoding="utf-8")
    if card["actions"]:
        data = package.build(card, receipts)
        (out / f"{card['id']}-{card['version']}.kbcard").write_bytes(data)
        library.add(data)
        report["package_sha256"] = schema.digest(data)
    return report
