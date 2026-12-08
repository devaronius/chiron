"""Config — `aiOS/aios.config.toml`, read through one loader.

Four scripts used to read it four ways: one merged defaults and swallowed a missing
file, the others raised. Both behaviours are legitimate and both stay — the choice
is the caller's, made explicit by passing `defaults` or not.

The config was JSON until 4.0.0. An upgrade converts it, but a vault whose `null` or
other value TOML cannot hold keeps its `aios.config.json` until a person fixes it, so
with no TOML file the JSON one is read instead — the tools keep working meanwhile.
"""
from __future__ import annotations

import json
import tomllib
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

# aiOS lives at the repo root and this file is aiOS/tools/aios/core/config.py, so the
# operating layer and the repo are both derived from __file__.
AIOS_DIR = Path(__file__).resolve().parents[3]
REPO_ROOT = AIOS_DIR.parent
CONFIG_PATH = AIOS_DIR / 'aios.config.toml'
LEGACY_CONFIG_PATH = AIOS_DIR / 'aios.config.json'

# What a config that cannot be read raises, beyond OSError: both decoders' errors are
# ValueErrors, and a value nested past the parser's limit is a RecursionError.
UNREADABLE = (ValueError, RecursionError)


def config_path(aios_dir: Path = AIOS_DIR) -> Path:
    """The config this aiOS reads: the TOML one, or a not-yet-converted JSON one."""
    toml, legacy = aios_dir / CONFIG_PATH.name, aios_dir / LEGACY_CONFIG_PATH.name
    return legacy if not toml.exists() and legacy.exists() else toml


def parse(path: Path) -> Any:
    """The file at `path`, decoded by its suffix: JSON for `.json`, TOML otherwise."""
    if path.suffix == '.json':
        return json.loads(path.read_text(encoding='utf-8'))
    return tomllib.loads(path.read_text(encoding='utf-8'))


class Config(Mapping):
    """The parsed config, read-only. `path` is where it came from, when it came from a file."""

    def __init__(self, data: Mapping[str, Any], path: Path | None = None):
        self._data = dict(data)
        self.path = path

    @classmethod
    def load(cls, path: Path | str | None = None,
             defaults: Mapping[str, Any] | None = None) -> Config:
        """Read `path`, or this aiOS's config (`config_path()`) when none is given.

        Without `defaults` a missing or malformed file raises (`OSError`, or a
        `ValueError` — `tomllib.TOMLDecodeError`, `json.JSONDecodeError`): a guard that
        runs on an absent config must not pass. With `defaults` the file's top-level keys
        are laid over them, and an unreadable file yields the defaults alone — an
        unconfigured vault still runs.
        """
        path = config_path() if path is None else Path(path)
        if defaults is None:
            return cls(parse(path), path)
        data = dict(defaults)
        try:
            data.update(parse(path))
        except (OSError, *UNREADABLE):
            pass
        return cls(data, path)

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)
