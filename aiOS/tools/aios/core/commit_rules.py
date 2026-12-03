"""commit_rules.py — the commit-subject convention and the repo-root guard.

One home for both rules, so `.githooks/commit-msg`, `.githooks/pre-commit` (through
the `repo/commit_rules.py` entry script) and `aiOS/tools/ado/create_pr.py` cannot
drift apart. It lives in `core` because the hooks and the `ado` domain both use it.

Whether a subject *should* carry a ticket is not checkable here: AGENTS.md leaves it
out for tooling and docs work, and only the author knows which this is. `create_pr.py`
makes that an explicit choice instead.
"""
from __future__ import annotations

import pathlib
import re
import subprocess
import sys

TYPES = ('feat', 'fix', 'docs', 'refactor', 'chore', 'perf', 'test', 'style', 'ci')

# `<type>(<ticket>): <description>`, plus the ` #<pr>` a squash merge appends.
SUBJECT_RE = re.compile(rf'^(?:{"|".join(TYPES)})(?:\((?P<ticket>\d+)\))?: (?P<desc>.+?)(?: #\d+)?$')

# Subjects git writes itself; they are not ours to reshape.
GIT_GENERATED = ('Merge ', 'Revert "', 'fixup! ', 'squash! ', 'amend! ')


def subject_problems(subject: str) -> list[str]:
    """Why [subject] breaks the AGENTS.md commit convention; empty when it does not."""
    if subject.startswith(GIT_GENERATED):
        return []
    match = SUBJECT_RE.match(subject)
    if not match:
        return [f"not '<type>(<ticket>): <description>' with type one of {', '.join(TYPES)}"]
    found = []
    desc = match.group('desc')
    if desc[0].isupper():
        found.append('the description must start lowercase')
    if desc.endswith('.'):
        found.append('the description must not end with a period')

    return found


def stray_root_files(added: list[str]) -> list[str]:
    """The paths in [added] that sit at the repo root."""
    return [path for path in added if '/' not in path]


def main(argv: list[str]) -> int:
    """`subject <commit-msg-file>` or `root-files`; exit 1 with the reasons on a breach."""
    if argv[:1] == ['subject'] and len(argv) == 2:
        lines = pathlib.Path(argv[1]).read_text(encoding='utf-8').splitlines()
        subject = next((line for line in lines if line.strip() and not line.startswith('#')), '')
        found = subject_problems(subject)
        if found:
            print(f'commit-msg: {subject!r}')
            for reason in found:
                print(f'  - {reason}')
            print("  Shape: 'feat(47887): add the claim subcommand' (AGENTS.md → Commit messages).")
            return 1
        return 0
    if argv == ['root-files']:
        # NUL-separated, so a path with spaces stays one path; renames and copies
        # count, so `git mv` cannot carry a file to the root unnoticed.
        added = [path for path in subprocess.run(
            ['git', 'diff', '--cached', '--name-only', '-z', '--diff-filter=ACR'],
            capture_output=True, text=True, check=True,
        ).stdout.split('\0') if path]
        found = stray_root_files(added)
        if found:
            print('pre-commit: new file(s) at the repo root:')
            for path in found:
                print(f'  - {path}')
            print('  Tools go under aiOS/tools/<domain>/, their tests in its tests/,'
                  ' scratch files in the session scratchpad.')
            print('  A root file that truly belongs there: commit it with --no-verify.')
            return 1
        return 0
    print(__doc__.split('\n')[0], file=sys.stderr)
    return 2

