"""client.core — moved to `aios.inspector.client.core`; an alias, not a copy.
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

import aios.inspector.client.core  # noqa: E402

sys.modules[__name__] = aios.inspector.client.core
