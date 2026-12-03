#!/usr/bin/env python3
"""vault-report — roll the aiOS analysis tools up into vault-report.md.

Entry script for `aios.vault.vault_report`, which documents it.

Usage:
  python3 aiOS/tools/vault/vault-report.py            # write vault-report.md
  python3 aiOS/tools/vault/vault-report.py --stdout   # print instead of writing
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

from aios.vault.vault_report import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
