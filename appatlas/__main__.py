"""Command line. Every command prints JSON; exit 1 means refused or not passed."""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from . import catalog, discover, frameworks, inventory, jxa, package, pathway, release, robot, runners, schema, status, walk
from .library import Library
from .verify import verify


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def parser():
    p = argparse.ArgumentParser(prog="appatlas")
    p.add_argument("--library", default=str(Path.home() / ".kirabridge-app-atlas"))
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("inventory", help="functions of an installed app (static, read-only)")
    s.add_argument("app")
    s.add_argument("--handbook", help="JSON with documented functions and sources")
    s = sub.add_parser("build", help="read documentation, try every candidate, build the card")
    s.add_argument("app", nargs="+", help="installed .app bundles")
    s.add_argument("--out", required=True)
    s.add_argument("--runs", type=int, default=1)
    s.add_argument("--offline", action="store_true", help="do not fetch the user guide")
    s.add_argument("--only", action="append", help="limit to these action ids")
    s = sub.add_parser("auto", help="build cards for every supported app that lacks a current one")
    s.add_argument("--out", required=True)
    s.add_argument("--runs", type=int, default=1)
    s.add_argument("--offline", action="store_true")
    s = sub.add_parser("run", help="execute one action of an installed card")
    s.add_argument("card_id")
    s.add_argument("action")
    s.add_argument("--param", action="append", default=[], metavar="NAME=VALUE")
    s = sub.add_parser("path", help="app and intent: find, resolve, run, confirm (five steps)")
    s.add_argument("app")
    s.add_argument("intent", help="action id or words, German or English")
    s.add_argument("--param", action="append", default=[], metavar="NAME=VALUE")
    s.add_argument("--dist", default="dist/macos", help="folder with packages")
    s = sub.add_parser("verify", help="native trial on generated test files")
    s.add_argument("card")
    s.add_argument("plan")
    s.add_argument("--version", required=True, help="installed app version")
    s.add_argument("--build", required=True, help="installed app build")
    s.add_argument("--runs", type=int, default=1)
    s.add_argument("--out", required=True, help="folder for the receipts")
    s = sub.add_parser("release", help="verify card folders and add them to the shared catalog")
    s.add_argument("card_dirs", nargs="+")
    s.add_argument("--dist", default="dist")
    s.add_argument("--version", required=True, help="installed version (system tools: macOS)")
    s.add_argument("--build", required=True)
    s.add_argument("--runs", type=int, default=release.RUNS)
    s = sub.add_parser("pack")
    s.add_argument("card")
    s.add_argument("--receipts")
    s.add_argument("--icon")
    s.add_argument("--out", required=True)
    s = sub.add_parser("import")
    s.add_argument("package")
    sub.add_parser("list")
    s = sub.add_parser("select", help="usable routes for one installed app build")
    for name in ("app-id", "version", "build"):
        s.add_argument(f"--{name}", required=True)
    s = sub.add_parser("rollback")
    s.add_argument("card_id")
    s = sub.add_parser("publish", help="reviewer: add to a signed platform catalog")
    s.add_argument("directory")
    s.add_argument("packages", nargs="*")
    s.add_argument("--platform", required=True, choices=schema.PLATFORMS)
    s.add_argument("--key", required=True)
    s.add_argument("--revoke", action="append", default=[], metavar="ID:VERSION")
    s = sub.add_parser("update", help="apply revocations and fetch cards for chosen apps")
    s.add_argument("source")
    s.add_argument("--signers", required=True)
    s.add_argument("--identity", required=True)
    s.add_argument("--app-id", action="append", default=[])
    return p


def run_action(library, host, args):
    """Refuses cards that are revoked, outdated or without evidence on this host."""
    found = next((i for i in library.cards(host["platform"])
                  if "card" in i and i["card"]["id"] == args.card_id), None)
    if not found:
        raise schema.CardError("card not installed")
    card = found["card"]
    bundle = runners.bundle_of(card["app"]["id"])
    app = discover.macos_app(bundle)[0]
    host.update(app_id=app["id"], version=app["version"], build=app["build"],
                adapter=jxa.fingerprint())
    action = next((a for a in card["actions"] if a["id"] == args.action), None)
    if not action:
        raise schema.CardError("card has no such action")
    given = dict(p.split("=", 1) for p in args.param)
    if set(given) != set(action["params"]):
        raise schema.CardError(f"parameters required: {sorted(action['params'])}")
    for name, spec in action["params"].items():
        if spec["type"] == "integer":
            given[name] = int(given[name])
        elif spec["type"] == "boolean":
            given[name] = {"true": True, "false": False}[given[name]]
    trust = {"revoked": found["revoked"], "trusted": found["trusted"]}
    best = status.rank(card, action, found["receipts"], host, **trust)[0]
    if best["status"] not in ("tested_once", "reported", "native_verified", "approved"):
        raise schema.CardError(f"not executable here: {best['status']}")
    route = next(r for r in action["routes"] if r["id"] == best["route"])
    for name, spec in action["params"].items():
        if spec["type"] in ("input_file", "output_file") and not Path(given[name]).is_absolute():
            raise schema.CardError(f"{name}: absolute path required")
    # Programs start in an empty folder, so a bare file name in a card reaches nothing.
    with tempfile.TemporaryDirectory(prefix="atlas-run-") as folder:
        result = runners.run(card, route, given, Path(folder), bundle)
    return {"status": best["status"], **result}, result["accepted"]


def walk_path(args, host):
    """The five steps against the packages in a folder."""
    items = walk.cards_in(args.dist)

    def runner(card, route, values):
        if route["kind"] == "apple_event":
            spec = next(a for a in card["actions"] if route in a["routes"])["params"]
            convert = {"integer": int, "boolean": lambda v: str(v).lower() == "true"}
            values = {k: convert.get(spec.get(k, {}).get("type"), lambda v: v)(v)
                      for k, v in values.items()}
        with tempfile.TemporaryDirectory(prefix="atlas-path-") as folder:
            return runners.run(card, route, values, Path(folder))

    def call_for(app_id):
        bundle = runners.bundle_of(app_id)
        jxa.launch(bundle)
        return lambda operation, params: jxa.call(bundle, operation, params)

    found = pathway.find_app(items, args.app)[0]["card"]
    if all(r["kind"] == "cli" for a in found["actions"] for r in a["routes"]):
        version, build = (subprocess.run(["/usr/bin/sw_vers", flag], capture_output=True,
                                         text=True).stdout.strip()
                          for flag in ("-productVersion", "-buildVersion"))
    else:
        app = discover.macos_app(runners.bundle_of(found["app"]["id"]))[0]
        version, build = app["version"], app["build"]
    host.update(app_id=found["app"]["id"], version=version, build=build, adapter=jxa.fingerprint())
    return pathway.run(items, host, args.app, args.intent,
                       dict(p.split("=", 1) for p in args.param), runner, call_for,
                       lambda app_id: jxa.dictionary(runners.bundle_of(app_id)))


def execute(args):
    library = Library(args.library)
    host = discover.host()
    if args.command == "inventory":
        app, parts, gaps = discover.discover(args.app)
        handbook = load_json(args.handbook) if args.handbook else None
        result = inventory.merge(app, parts, handbook)
        routes = frameworks.evaluate(args.app) if host["platform"] == "macos" else []
        return {**result, "gaps": gaps, "coverage": inventory.coverage(result),
                "route_candidates": routes}, True
    if args.command in ("build", "auto"):
        reports = []
        apps = args.app if args.command == "build" else robot.stale_apps(library)
        for app in apps:
            out = Path(args.out) / Path(app).stem.replace(" ", "-")
            reports.append(robot.build(app, out, library, args.runs, not args.offline,
                                       log=lambda t: print(t, file=sys.stderr, flush=True),
                                       only=getattr(args, "only", None)))
        return reports, all(r["verified"] and not r["cleanup_error"] for r in reports)
    if args.command == "run":
        return run_action(library, host, args)
    if args.command == "path":
        try:
            done = walk_path(args, host)
        except pathway.Stop as stop:
            done = {"ok": False, "step": stop.step, "blocker": stop.blocker,
                    "choices": stop.choices}
        return done, done["ok"]
    if args.command == "verify":
        card, plans = schema.validate(load_json(args.card)), load_json(args.plan)
        host.update(version=args.version, build=args.build)
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        receipts = []
        for action in card["actions"]:
            for route in action["routes"]:
                receipt = verify(card, action["id"], route["id"], plans[action["id"]], host,
                                 args.runs)
                (out / f"{action['id']}--{route['id']}.json").write_text(
                    json.dumps(receipt, indent=2), encoding="utf-8")
                receipts.append(receipt)
        ok = all(r["cases"].get("negative") == "pass" and r["passed"] == r["runs"]
                 for r in receipts)
        return receipts, ok
    if args.command == "release":
        reports = [release.release(d, args.dist, args.version, args.build, args.runs)
                   for d in args.card_dirs]
        return reports, all(r["verified"] and not r["failed"] for r in reports)
    if args.command == "pack":
        folder = Path(args.receipts) if args.receipts else None
        receipts = [load_json(f) for f in sorted(folder.glob("*.json"))] if folder else []
        icon = Path(args.icon).read_bytes() if args.icon else None
        data = package.build(load_json(args.card), receipts, icon)
        Path(args.out).write_bytes(data)
        return {"package": args.out, "sha256": schema.digest(data)}, True
    if args.command == "import":
        card = library.add(Path(args.package).read_bytes())
        return {"imported": card["id"], "version": card["version"], "trusted": False}, True
    if args.command == "list":
        rows = [i if "error" in i else
                {"id": i["card"]["id"], "version": i["card"]["version"],
                 "app": i["card"]["app"]["id"], "trusted": i["trusted"], "revoked": i["revoked"]}
                for i in library.cards(host["platform"])]
        return rows, not any("error" in r for r in rows)
    if args.command == "select":
        host.update(app_id=args.app_id, version=args.version, build=args.build,
                    adapter=jxa.fingerprint())
        rows = library.select(host)
        return rows, not any("error" in r for r in rows)
    if args.command == "rollback":
        return {"active": library.rollback(host["platform"], args.card_id)}, True
    if args.command == "publish":
        revoked = [(r.rpartition(":")[0], int(r.rpartition(":")[2])) for r in args.revoke]
        packages = [Path(f).read_bytes() for f in args.packages]
        return catalog.publish(args.directory, args.platform, packages, args.key, revoked), True
    installed = catalog.update(library, args.source, host["platform"], args.signers,
                               args.identity, args.app_id)
    return {"installed": installed}, True


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result, ok = execute(args)
    except (ValueError, OSError, KeyError, TypeError, StopIteration,
            subprocess.SubprocessError, runners.Blocked, runners.Uncertain, RuntimeError) as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
