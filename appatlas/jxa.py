"""Apple events through the shared library KiraBridge App Adapters.

Atlas has no driver of its own: what it verifies is the code KiraBridge executes. This module
only translates routes and outcomes, and grants exactly the one permission each call needs.
"""

import time
from functools import lru_cache
from pathlib import Path

from .schema import digest

TIMEOUT = 20
# The files whose behaviour a receipt depends on.
USED = ("core.py", "sdef.py", "transport.py", "adapters/apple_events.py",
        "adapters/apple_driver.js")


class Blocked(Exception):
    """Nothing was executed."""


class Uncertain(Exception):
    """Execution started and its outcome is unknown."""


def library():
    try:
        import kirabridge_app_adapters as shared
        from kirabridge_app_adapters import sdef
        from kirabridge_app_adapters.adapters import apple_events
    except ImportError as exc:
        raise Blocked("KiraBridge App Adapters is not installed (see README): "
                      f"{exc.name}") from exc
    return shared, sdef, apple_events


def fingerprint():
    """Identifies the adapter code in use, or None if the library is absent."""
    try:
        shared, _, _ = library()
    except Blocked:
        return None
    root = Path(shared.__file__).parent
    return digest({name: digest((root / name).read_bytes()) for name in USED})


@lru_cache(maxsize=16)
def adapter(bundle):
    shared, _, apple_events = library()
    try:
        return apple_events.AppleEventsAdapter.for_app(bundle)
    except shared.AdapterError as exc:
        raise Blocked(str(exc)) from exc


def adapter_info(bundle):
    used = adapter(str(bundle))
    return {"library": library()[0].__version__, "adapter": used.id, "version": used.version,
            "sha256": fingerprint()}


def dictionary(bundle):
    """The app's scripting dictionary as the shared parser reads it; empty if it has none."""
    shared, sdef, _ = library()
    try:
        data = sdef.load(bundle)
        return sdef.parse(data) if data else {"classes": {}, "commands": {}}
    except shared.AdapterError as exc:
        raise Blocked(str(exc)) from exc


def properties(known, cls):
    return library()[1].inherited(known, cls, "properties")


def call(bundle, operation, params, timeout=None):
    """One adapter operation, once. Returns {"ok", "value", "error"}."""
    shared, _, _ = library()
    used = adapter(str(bundle))
    wanted = used.operations.get(operation)
    if wanted is None:
        raise Blocked(f"adapter has no operation {operation}")
    result = shared.invoke(used, operation, params, timeout=timeout or TIMEOUT,
                           grants={shared.permission(used, wanted)})
    text = f"{result.error}: {result.detail}"
    if result.status == "ok":
        value = (result.data or {}).get("value")
        if isinstance(value, dict) and set(value) == {"id"}:
            value = value["id"]  # object references come back as their id
        return {"ok": True, "value": value, "error": None}
    if result.error == "target_missing":
        return {"ok": False, "value": None, "error": "no such object"}
    if result.status == "unknown" or result.error == "timeout" or "-1712" in result.detail:
        raise Uncertain(text)
    if result.status in ("rejected", "unavailable"):
        raise Blocked(text)
    return {"ok": False, "value": None, "error": text}


SYSTEM_EVENTS = "com.apple.systemevents"
# Card values are text; the driver needs these as typed dates.
DATES = ("modification date",)


def _system_events_object(cls, values, key="object"):
    """Disk items are named by POSIX path; plist and XML items hang below their file."""
    path = values[key]
    if not path.startswith("/"):
        raise Blocked("System Events objects are addressed by absolute path")

    def named(class_name, name):
        return {"class": class_name, "name": name}

    if cls == "property list item":
        chain = [named("property list file", path)]
        return [*chain, named(cls, values["item"])] if "item" in values else chain
    if cls in ("XML element", "XML attribute"):
        chain = [named("XML file", path), {"class": "XML element", "index": 0}]
        if "element" in values:
            chain.append(named("XML element", values["element"]))
        if "attribute" in values:
            chain.append(named("XML attribute", values["attribute"]))
        return chain
    return [named(cls, path)]


def translate(bundle_id, route, values):
    """Route -> (operation, parameters) for apps the shared translation cannot address."""
    from .apps import TRANSLATORS  # apps import providers, which import this module

    if bundle_id in TRANSLATORS:
        return TRANSLATORS[bundle_id](route, values)
    if bundle_id != SYSTEM_EVENTS:
        return library()[2].from_atlas_route(route, values)
    command, cls = route["command"], route["class"]
    if command == "make":
        properties = {k: v for k, v in values.items() if k != "container"}
        params = {"class": cls, "properties": properties}
        outer = cls if cls in ("property list item", "XML element") else "folder"
        params["at"] = _system_events_object(outer, {"object": values["container"]})
        return command, params
    params = {"object": _system_events_object(cls, values)}
    if command in ("get", "set"):
        params["property"] = route["property"]
    if command == "set":
        value = values["value"]
        params["value"] = {"$date": value} if route["property"] in DATES else value
    if command in ("move", "duplicate") and "container" in values:
        params["to"] = _system_events_object("folder", {"object": values["container"]})
    return command, params


def launch(bundle):
    """Apple events need a running app; launching does not bring it to the front."""
    call(bundle, "launch", {})


def execute(bundle, route, values, timeout=None):
    """Run one apple_event route. Returns (reply, milliseconds)."""
    start = time.perf_counter()  # the caller waits for translation and launch too
    bundle_id = adapter(str(bundle)).bundle_id
    operation = translate(bundle_id, route, values)
    if bundle_id == SYSTEM_EVENTS:
        launch(bundle)  # it quits by itself when idle
    reply = call(bundle, *operation, timeout=timeout)
    return reply, (time.perf_counter() - start) * 1000
