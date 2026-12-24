"""Providers per app. Each module here exports PROVIDERS = (class, ...) and, if the shared route
translation cannot address its app, TRANSLATORS = {bundle id: translate(route, values)}.
"""

import importlib
import pkgutil

from ..providers import PROVIDERS as BUILT_IN

PROVIDERS = dict(BUILT_IN)
TRANSLATORS = {}
for info in pkgutil.iter_modules(__path__):
    module = importlib.import_module(f"{__name__}.{info.name}")
    for provider in module.PROVIDERS:
        if provider.app_id in PROVIDERS:
            raise RuntimeError(f"provider registered twice: {provider.app_id}")
        PROVIDERS[provider.app_id] = provider
    TRANSLATORS.update(getattr(module, "TRANSLATORS", {}))
