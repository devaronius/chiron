#!/usr/bin/env python3
"""vault-lint — vault structural health check & lint.

Entry script for `aios.vault.vault_lint`, which documents it.

Usage:
  python3 aiOS/tools/vault/vault-lint.py              # full report (exit 1 if issues)
  python3 aiOS/tools/vault/vault-lint.py --quiet      # summary line only
  python3 aiOS/tools/vault/vault-lint.py --fix        # auto-fix what's fixable
  python3 aiOS/tools/vault/vault-lint.py --categories # print category coverage table
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

from aios.vault.vault_lint import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
