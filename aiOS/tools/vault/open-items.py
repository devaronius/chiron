#!/usr/bin/env python3
"""open-items — scan the vault for open items and compile the open-items ledger.

Entry script for `aios.vault.open_items`, which documents it.

Usage:
  python3 aiOS/tools/vault/open-items.py                 # write open-items.md
  python3 aiOS/tools/vault/open-items.py --today 2026-07-08   # pin "today" (aging)
  python3 aiOS/tools/vault/open-items.py --check         # print, don't write (exit 1 if changed)
  python3 aiOS/tools/vault/open-items.py --include-done   # also list done items
  python3 aiOS/tools/vault/open-items.py --lane           # ripe items owed a disposition
  python3 aiOS/tools/vault/open-items.py --lane --all     # the whole human lane
  python3 aiOS/tools/vault/open-items.py --lane --json    # the same, for a hook or the queue
  python3 aiOS/tools/vault/open-items.py --lane agent --json   # the agent queue's input
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

from aios.vault.open_items import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
