#!/usr/bin/env python3
"""research-capture — validate and place a new note before it enters the vault.

Entry script for `aios.vault.research_capture`, which documents it.

Usage:
  python3 aiOS/tools/vault/research-capture.py check vault/atlas/concepts/foo.md
  python3 aiOS/tools/vault/research-capture.py suggest "the retry budget is three attempts"
  python3 aiOS/tools/vault/research-capture.py exists "retry budget"
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

from aios.vault.research_capture import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
