#!/usr/bin/env python3
"""spec-check — what the librarian's spec-vs-code step reads.

Entry script for `aios.vault.spec_check`.

Usage:
  python3 aiOS/tools/vault/spec-check.py
  python3 aiOS/tools/vault/spec-check.py --compared <note> [--found <file>|-]
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

from aios.vault.spec_check import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
