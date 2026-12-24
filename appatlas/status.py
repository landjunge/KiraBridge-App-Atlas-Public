"""Status is computed from receipts and host facts. A package cannot declare it."""

from . import execpath, schema

MIN_REPEATS = 5
MIN_VARIANTS = 3
REQUIRED = ("positive", "negative", "control_unchanged")
GUI_REQUIRED = ("wrong_window", "restart", "layout_change")
# Routes that act on a window. CLI and Apple events address files and objects directly.
GUI_KINDS = ("hotkey", "menu", "accessibility", "visual")
# "tested_once": every case passed, but in fewer than MIN_REPEATS runs.
ORDER = ("blocked", "incompatible", "recheck", "unverified", "tested_once", "reported",
         "native_verified", "approved")


def compatibility(card, host):
    """host: platform, arch, locale, app_id, version, build."""
    if card["platform"] != host["platform"] or card["app"]["id"] != host["app_id"]:
        return "incompatible"
    if host["arch"] not in card["compat"]["archs"]:
        return "incompatible"
    if host["locale"] not in card["compat"]["locales"]:
        return "incompatible"
    exact = {"version": host["version"], "build": host["build"]} in card["compat"]["builds"]
    return "ok" if exact else "recheck"


def adapter_values(receipt):
    """Every recorded value for the adapter code this receipt counts for. Format 2 stores the
    library's execution fingerprint as sha256 and the digest over its files beside it."""
    used, carried = receipt.get("adapter") or {}, receipt.get("carried") or {}
    return [v for v in (used.get("sha256"), used.get("files"), carried.get("adapter"),
                        carried.get("files")) if v]


def apple_app(card, route):
    """What execpath.fingerprint needs besides the route kind."""
    if route["kind"] == "cli":
        return (route["tool"],)
    if route["kind"] == "adapter":
        return (route["adapter"],)
    return (card["app"]["id"],) if route["kind"] == "apple_event" else ()


def covers(receipt, key, current):
    """Proven with this code, or carried over to it by a recorded maintainer decision."""
    carried = receipt.get("carried") or {}
    return current in (receipt.get(key), carried.get(key))


def passes(receipt, card, action, route, host, mode, once=False):
    try:
        required = REQUIRED + (GUI_REQUIRED if route["kind"] in GUI_KINDS else ())
        return (
            receipt["format"] == "kb-receipt/1"
            and receipt["mode"] == mode
            and receipt["digest"] == schema.action_digest(card, action, route)
            and receipt["host"]["build"] == host["build"]
            and receipt["host"]["arch"] == host["arch"]
            and receipt["host"]["locale"] == host["locale"]
            # Apple events run through the shared adapter library: same code, or recheck.
            and (route["kind"] != "apple_event"
                 or host.get("adapter") in adapter_values(receipt))
            # Other library adapters: the receipt must name the code installed now.
            and (route["kind"] != "adapter"
                 or host.get("adapters", {}).get(route["adapter"]) in adapter_values(receipt))
            and all(receipt["cases"].get(name) == "pass" for name in required)
            # Version 2 also binds Atlas' own translation and asks for differing situations.
            and (card.get("format") != schema.FORMAT_2
                 or (covers(receipt, "path",
                            execpath.fingerprint(route["kind"], *apple_app(card, route)))
                     and receipt["variants"] >= (1 if once else MIN_VARIANTS)))
            and receipt["runs"] >= (1 if once else MIN_REPEATS)
            and receipt["passed"] == receipt["runs"]
        )
    except (KeyError, TypeError, AttributeError):
        return False


def route_status(card, action, route, receipts, host, revoked=False, trusted=False):
    """trusted: the package digest is listed in a signature-checked catalog."""
    if revoked:
        return "blocked"
    state = compatibility(card, host)
    if state != "ok":
        return state
    if not any(passes(r, card, action, route, host, "native") for r in receipts):
        once = any(passes(r, card, action, route, host, "native", once=True) for r in receipts)
        return "tested_once" if once else "unverified"
    # Receipts are claims of whoever built the package until a reviewer signs it.
    if not trusted:
        return "reported"
    if not any(passes(r, card, action, route, host, "kirabridge") for r in receipts):
        return "native_verified"
    return "approved"


def missing_evidence(card, receipts):
    """Actions without a native receipt that passed at least once for a declared build, arch
    and language."""
    hosts = [{**build, "arch": arch, "locale": lang} for build in card["compat"]["builds"]
             for arch in card["compat"]["archs"] for lang in card["compat"]["locales"]]
    def proven(action):
        for receipt in receipts:
            used = receipt.get("adapter") if isinstance(receipt, dict) else None
            code = used.get("sha256") if isinstance(used, dict) else None
            if any(passes(receipt, card, action, route,
                          {**host, "adapter": code,
                           "adapters": {route.get("adapter"): code}}, "native", once=True)
                   for route in action["routes"] for host in hosts):
                return True
        return False

    return [a["id"] for a in card["actions"] if not proven(a)]


def rank(card, action, receipts, host, **trust):
    """Best usable routes first: status, then reliability, p95, CPU, memory."""
    rows = []
    for route in action["routes"]:
        state = route_status(card, action, route, receipts, host, **trust)
        best = [r for r in receipts
                if passes(r, card, action, route, host, "native", once=True)]
        metrics = best[-1].get("metrics") if best else None
        metrics = metrics if isinstance(metrics, dict) else {}
        numbers = {k: metrics[k] for k in ("p50_ms", "p95_ms", "cpu_ms", "max_rss_kb")
                   if type(metrics.get(k)) in (int, float)}
        rows.append({"route": route["id"], "kind": route["kind"], "status": state,
                     "runs": best[-1]["runs"] if best else 0,
                     "carried": bool(best and best[-1].get("carried")),
                     "ack_reliable": bool(best and best[-1].get("ack_reliable") is True),
                     **numbers})
    big = float("inf")
    # Beyond the required repeats, more runs say nothing about which route is better.
    rows.sort(key=lambda r: (-ORDER.index(r["status"]), r.get("p95_ms", big),
                             r.get("cpu_ms", big), r.get("max_rss_kb", big)))
    return rows
