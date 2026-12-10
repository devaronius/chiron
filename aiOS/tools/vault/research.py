#!/usr/bin/env python3
"""research — the researcher's verbs on an open `research` item.

Entry script for `aios.vault.research`. `publish` posts to a tracker, which a vault module
may not import: a project that has one defines `publish(**kwargs)` in
`aiOS/tools/vault/local/research_publish.py`, its own file, and leaves this one alone.
Without one, `publish` says so and exits 1, and `show` works as ever.

Usage:
  python3 aiOS/tools/vault/research.py show --item <id>
  python3 aiOS/tools/vault/research.py publish --item <id> --review <id> --slug <slug> \\
      --note <vault>/vault/calendar/research/<note>.md --title "<the question, short>" \\
      [--description "<what you found>"]
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

from aios.vault.research import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
