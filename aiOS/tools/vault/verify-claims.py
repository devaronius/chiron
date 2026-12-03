#!/usr/bin/env python3
"""Re-measure the things a document claims, and report the ones that have moved.

Entry script for `aios.vault.verify_claims`, which documents it.
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

from aios.vault.verify_claims import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
