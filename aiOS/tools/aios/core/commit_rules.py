"""commit_rules.py — the commit-subject convention and the repo-root guard.

One home for both rules, so a repo's `commit-msg` and `pre-commit` git hooks (through an
entry script) and any tool that writes a PR title cannot drift apart. It lives in `core`
because hooks and tracker tooling, in different domains, both use it.

Whether a subject *should* carry a ticket is not checkable here: a convention may leave
it out for tooling and docs work, and only the author knows which this is. A tool that
writes the title makes that an explicit choice instead.
"""
from __future__ import annotations

import pathlib
import re
import subprocess
import sys

from aios.core.config import Config

# The Conventional Commits types, and any scope: a repo narrows either in aios.config.toml
# under `[commits]` — `types = [...]` and `scope = '\d+'` make the scope a ticket number.
TYPES = ('build', 'chore', 'ci', 'docs', 'feat', 'fix', 'perf', 'refactor', 'revert',
         'style', 'test')
SCOPE = r'[\w./-]+'


def subject_re(types=TYPES, scope: str = SCOPE) -> re.Pattern:
    """`<type>(<scope>)!: <description>` — scope and `!` (a breaking change) optional —
    plus the ` #<pr>` a squash merge appends."""
    return re.compile(rf'^(?:{"|".join(map(re.escape, types))})(?:\((?P<ticket>{scope})\))?!?: '
                      rf'(?P<desc>.+?)(?: #\d+)?$')


SUBJECT_RE = subject_re()


def rules(config) -> tuple[tuple[str, ...], str]:
    """(types, scope pattern) from a config's `commits` section, defaults where unset."""
    commits = (config or {}).get('commits') or {}
    return tuple(commits.get('types') or TYPES), commits.get('scope') or SCOPE

# Subjects git writes itself; they are not ours to reshape.
GIT_GENERATED = ('Merge ', 'Revert "', 'fixup! ', 'squash! ', 'amend! ')


def subject_problems(subject: str, types=TYPES, scope: str = SCOPE) -> list[str]:
    """Why [subject] breaks the commit convention; empty when it does not."""
    if subject.startswith(GIT_GENERATED):
        return []
    match = subject_re(types, scope).match(subject)
    if not match:
        return [f"not '<type>(<scope>): <description>' with type one of {', '.join(types)}"]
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
        try:
            found = subject_problems(subject, *rules(Config.load(defaults={})))
        except re.error as exc:
            print(f'commit-msg: `commits.scope` in aios.config.toml is not a valid pattern ({exc})')
            return 2
        if found:
            print(f'commit-msg: {subject!r}')
            for reason in found:
                print(f'  - {reason}')
            print("  Shape: 'feat(123): add the claim subcommand'.")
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

