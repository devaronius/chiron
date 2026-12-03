#!/usr/bin/env python3
"""coverage-gap — find what the vault does not yet document.

Entry script for `aios.vault.coverage_gap`, which documents it.

Usage:
  python3 aiOS/tools/vault/coverage-gap.py
  python3 aiOS/tools/vault/coverage-gap.py --json        # machine-readable
  python3 aiOS/tools/vault/coverage-gap.py --code        # code-anchored gaps only
  python3 aiOS/tools/vault/coverage-gap.py --calendar    # calendar gaps only
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

from aios.vault.coverage_gap import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
