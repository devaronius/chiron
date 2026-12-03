#!/usr/bin/env python3
"""wiki-find — search the wiki catalog by id, title, aliases and desc.

Entry script for `aios.vault.wiki_find`, which documents the output.

Usage:
  python3 aiOS/tools/wiki/wiki-find.py '<regex>'   # exits 1 if nothing matches
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

from aios.vault.wiki_find import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
