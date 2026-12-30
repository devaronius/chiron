#!/usr/bin/env python3
"""evidence — the testbench's client: check a flow's evidence package, then attach it.

Entry script for `aios.testbench.evidence`, which documents it.

Usage:
  python3 aiOS/tools/testbench/evidence.py check  --package <scratchpad>/tb-evidence-<flow>
  python3 aiOS/tools/testbench/evidence.py attach --package <scratchpad>/tb-evidence-<flow>
  python3 aiOS/tools/testbench/evidence.py result --ticket <id> [--commit <full sha>]
"""
import pathlib
import sys

sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents if (p / 'aios' / '__init__.py').is_file()))

from aios.testbench.evidence import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
