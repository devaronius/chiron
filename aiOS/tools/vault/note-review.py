#!/usr/bin/env python3
"""note-review — review a single vault note for quality and completeness.

Entry script for `aios.vault.note_review`, which documents it.

Usage:
  python3 aiOS/tools/vault/note-review.py <path-to-note.md>
  python3 aiOS/tools/vault/note-review.py --json <path-to-note.md>
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

from aios.vault.note_review import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
