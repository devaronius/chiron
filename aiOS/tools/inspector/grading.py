#!/usr/bin/env python3
"""grading — check an inspector report before anyone reads it as a review.

Entry script for `aios.inspector.grading`, which documents it. Imported rather than run, it
is that module itself — an alias, not a copy — so an `import grading` keeps working.

Usage:
  python3 aiOS/tools/inspector/grading.py <findings.json>
  python3 aiOS/tools/inspector/grading.py <findings.json> --pr 812
  python3 aiOS/tools/inspector/grading.py - < findings.json
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

import aios.inspector.grading  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(aios.inspector.grading.main())
sys.modules[__name__] = aios.inspector.grading
