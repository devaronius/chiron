#!/usr/bin/env python3
"""wiki-sync — detect vault source changes that need (re)compiling into the wiki.

Entry script for `aios.vault.wiki_sync`, which documents it.

Usage:
  python3 aiOS/tools/wiki/wiki-sync.py            # check; exits 1 on drift or a LOST page
  python3 aiOS/tools/wiki/wiki-sync.py --update   # re-snapshot the manifest (new baseline); append code identifiers to catalog aliases
  python3 aiOS/tools/wiki/wiki-sync.py --update --force   # baseline even with uncompiled NEW / NOT RECONCILED sources or LOST pages
  python3 aiOS/tools/wiki/wiki-sync.py --quiet    # only print the summary line
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

from aios.vault.wiki_sync import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
