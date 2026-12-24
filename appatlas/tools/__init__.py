"""Reviewed program table for `cli` routes. A card names a tool; only this table maps it.

Each module here (one per tool group) exports TOOLS = {platform: {name: absolute path}}.
Never add shells, interpreters or anything that runs code from its arguments or input.
"""

import importlib
import pkgutil

TOOLS = {"macos": {}, "linux": {}, "windows": {}}
for info in pkgutil.iter_modules(__path__):
    for system, table in importlib.import_module(f"{__name__}.{info.name}").TOOLS.items():
        duplicate = set(table) & set(TOOLS[system])
        if duplicate:
            raise RuntimeError(f"tool registered twice: {sorted(duplicate)}")
        TOOLS[system].update(table)
