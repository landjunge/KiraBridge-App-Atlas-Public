"""Independent expectations for file results, judged without the tool under test.

Each module here exports ORACLES = {kind: check(path, expect, root) -> bool}. `path` exists
and is a regular file. Parse results with the standard library, never with the tested tool.
"""

import importlib
import pkgutil

ORACLES = {}
for info in pkgutil.iter_modules(__path__):
    table = importlib.import_module(f"{__name__}.{info.name}").ORACLES
    if set(table) & set(ORACLES):
        raise RuntimeError(f"oracle registered twice: {sorted(set(table) & set(ORACLES))}")
    ORACLES.update(table)
