"""Which code turns a route into an effect. A receipt is only worth as much as this stays equal."""

import re
import sys
from functools import lru_cache
from pathlib import Path

from . import jxa
from .schema import digest

ROOT = Path(__file__).parent
FILES = {"cli": ("runners.py", "flags.py", "tools/*.py"),
         "apple_event": ("runners.py", "jxa.py"),
         "adapter": ("runners.py", "photokit.py")}


def app_files(app_id):
    """The module that addresses this app, and the sibling modules it builds on."""
    from .apps import PROVIDERS

    provider = PROVIDERS.get(app_id)
    if not provider or not provider.__module__.startswith(__package__ + ".apps."):
        return []
    found, waiting = [], [Path(sys.modules[provider.__module__].__file__)]
    while waiting:
        path = waiting.pop()
        if path not in found:
            found.append(path)
            names = re.findall(r"^from \.(\w+) import", path.read_text(encoding="utf-8"), re.M)
            waiting += [path.with_name(f"{name}.py") for name in names]
    return sorted(found)


@lru_cache(maxsize=None)
def fingerprint(kind, app_id=None):
    """Atlas' own execution files, plus the shared adapter library for Apple events. For
    ``cli`` routes ``app_id`` is the tool, for
    ``adapter`` routes the adapter."""
    patterns = FILES.get(kind, ("runners.py",))
    if (kind, app_id) == ("adapter", "macos.logic"):
        patterns = ("logic.py",)
    if (kind, app_id) == ("adapter", "macos.logic.live"):
        patterns = ("logic_adapter.py", "logic_live.py", "logic_write.py", "logic_tracks.py",
                    "logic_automation.py", "logic_project.py", "logic_routing.py", "logic_effects.py", "logic_timeline.py", "logic_render.py")
    if kind == "cli":
        from .tools.inspect import TOOLS as later

        if any(app_id in table for table in later.values()):
            patterns += ("tools/inspect/__init__.py",)
    files = {p.relative_to(ROOT).as_posix(): digest(p.read_bytes().replace(b"\r\n", b"\n"))
             for pattern in patterns for p in sorted(ROOT.glob(pattern))}
    if kind == "apple_event":
        # One app's translation must not void the evidence for the others.
        files.update({p.relative_to(ROOT).as_posix():
                      digest(p.read_bytes().replace(b"\r\n", b"\n")) for p in app_files(app_id)})
        files["shared"] = jxa.fingerprint()
    return digest(files)
