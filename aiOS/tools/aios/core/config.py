"""Config — `aiOS/aios.config.json`, read through one loader.

Readers disagree on purpose about a missing file: the vault tools merge defaults and
run unconfigured, while a guard must not pass on an absent config. Both behaviours are
legitimate and both stay — the choice is the caller's, made explicit by passing
`defaults` or not.
"""
from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

# aiOS lives at the repo root and this file is aiOS/tools/aios/core/config.py, so the
# operating layer and the repo are both derived from __file__.
AIOS_DIR = Path(__file__).resolve().parents[3]
REPO_ROOT = AIOS_DIR.parent
CONFIG_PATH = AIOS_DIR / 'aios.config.json'


class Config(Mapping):
    """The parsed config, read-only. `path` is where it came from, when it came from a file."""

    def __init__(self, data: Mapping[str, Any], path: Path | None = None):
        self._data = dict(data)
        self.path = path

    @classmethod
    def load(cls, path: Path | str = CONFIG_PATH,
             defaults: Mapping[str, Any] | None = None) -> Config:
        """Read `path`.

        Without `defaults` a missing or malformed file raises (`OSError`,
        `json.JSONDecodeError`): a guard that runs on an absent config must not pass.
        With `defaults` the file's top-level keys are laid over them, and an unreadable
        file yields the defaults alone — an unconfigured vault still runs.
        """
        path = Path(path)
        if defaults is None:
            return cls(json.loads(path.read_text(encoding='utf-8')), path)
        data = dict(defaults)
        try:
            data.update(json.loads(path.read_text(encoding='utf-8')))
        except (OSError, json.JSONDecodeError):
            pass
        return cls(data, path)

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)
