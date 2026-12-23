#!/usr/bin/env python3
"""pr — the inspector's pull-request client: the verbs its runbook's mode 2 asks for.

Entry script for `aios.inspector.pr`, which documents it.

Usage:
  python3 aiOS/tools/inspector/pr.py show   --pr 207
  python3 aiOS/tools/inspector/pr.py story  --ticket 206
  python3 aiOS/tools/inspector/pr.py diff   --pr 207 [--name-only]
  python3 aiOS/tools/inspector/pr.py tree   --pr 207
  python3 aiOS/tools/inspector/pr.py body   --pr 207
  python3 aiOS/tools/inspector/pr.py policy --pr 207
  python3 aiOS/tools/inspector/pr.py threads --pr 207 [--full]
  python3 aiOS/tools/inspector/pr.py sync   --pr 207 --report <scratchpad>/findings-207.json
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

from aios.inspector.pr import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
