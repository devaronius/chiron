#!/usr/bin/env python3
"""finish-research — the librarian's finish for a researcher's branch.

Entry script for `aios.vault.finish_research`.

Usage:
  python3 aiOS/tools/vault/finish-research.py list
  python3 aiOS/tools/vault/finish-research.py prepare research/49389-attention-pass <dir>
  python3 aiOS/tools/vault/finish-research.py publish research/49389-attention-pass <dir>
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

from aios.vault.finish_research import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
