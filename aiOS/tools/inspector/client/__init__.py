"""client — moved to `aios.inspector.client`; this path stays so `from client import …` still works.

An alias, not a copy. Every submodule is imported and aliased here too, so `client.core`
and `aios.inspector.client.core` are one module — two copies would hold two different
`InspectorError` classes, and an `except` on one would miss the other.
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

import aios.inspector.client  # noqa: E402
import aios.inspector.client.ado  # noqa: E402
import aios.inspector.client.core  # noqa: E402
import aios.inspector.client.github  # noqa: E402

for _name in ('ado', 'core', 'github'):
    sys.modules[f'{__name__}.{_name}'] = getattr(aios.inspector.client, _name)

sys.modules[__name__] = aios.inspector.client
