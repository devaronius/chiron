#!/usr/bin/env python3
"""contradiction-check — find places where the vault disagrees with itself or the code.

Entry script for `aios.vault.contradiction_check`, which documents it.

Usage:
  python3 aiOS/tools/vault/contradiction-check.py
  python3 aiOS/tools/vault/contradiction-check.py --json
  python3 aiOS/tools/vault/contradiction-check.py --only status,deadline
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

from aios.vault.contradiction_check import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
