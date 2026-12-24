"""Card routes of kind "adapter" for the shared PhotoKit adapter (macos.photos).

The helper app is built and signed by the host; its path comes from APPATLAS_PHOTOS_HELPER.
This module never asks for the Photos permission. It is deliberately separate from runners.py,
so that existing evidence stays valid. Not yet wired into the robot: no native receipts exist.
"""

import os
import time

from .runners import Blocked, Uncertain

HELPER = "APPATLAS_PHOTOS_HELPER"
TIMEOUT = 120.0
DIALOG_TIMEOUT = 600.0  # deleting waits for the person at the screen
TYPED = {"limit": int, "hashes": lambda v: str(v).lower() == "true",
         "favorite": lambda v: str(v).lower() == "true"}


def adapter(helper=None):
    helper = helper or os.environ.get(HELPER)
    if not helper:
        raise Blocked(f"no Photos helper app: set {HELPER}")
    try:
        from kirabridge_app_adapters.adapters.photos import PhotosAdapter
    except ImportError as exc:
        raise Blocked("kirabridge-app-adapters 0.5.0 or newer is required") from exc
    return PhotosAdapter(helper)


def fingerprint():
    """The library's execution fingerprint of the Photos adapter; None without it."""
    try:
        from kirabridge_app_adapters.fingerprint import execution_fingerprint

        return execution_fingerprint(adapter("unused"))["fingerprint"]
    except (ImportError, Blocked):
        return None


def arguments(route, values):
    """Route params with their placeholders filled in and typed."""
    def fill(item):
        return values[item[1:-1]]

    result = {}
    for name, value in route["params"].items():
        if isinstance(value, list):
            filled = [fill(item) for item in value]
        elif name in ("ids", "files"):
            filled = [fill(value)]
        else:
            filled = TYPED.get(name, str)(fill(value))
        result[name] = filled
    return result


def run(route, values, helper=None, used=None):
    """One operation, once. {"accepted", "value", "error", "metrics"}; an unclear outcome,
    including a declined system dialog, raises Uncertain and is never retried another way."""
    import kirabridge_app_adapters as shared

    used = used or adapter(helper)
    wanted = used.operations.get(route["operation"])
    if wanted is None:
        raise Blocked(f"adapter has no operation {route['operation']}")
    begun = time.perf_counter()
    result = shared.invoke(used, route["operation"], arguments(route, values),
                           timeout=DIALOG_TIMEOUT if route["operation"].startswith("delete") else TIMEOUT,
                           grants={shared.permission(used, wanted)})
    text = f"{result.error}: {result.detail}"
    if result.status == "unknown":
        raise Uncertain(text)
    if result.status == "unavailable":
        raise Blocked(text)
    return {"accepted": result.status == "ok", "value": result.data,
            "error": None if result.status == "ok" else text,
            "metrics": {"ms": (time.perf_counter() - begun) * 1000}}
