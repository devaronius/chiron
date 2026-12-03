"""Git — one way to run git, in place of four private `_git` helpers.

The helpers disagreed on purpose in one respect, and both answers survive: most
callers need a failure to stop them (`run` raises), while a lookup that has a
sensible fallback wants an empty answer instead (`try_run`).
"""
from __future__ import annotations

import subprocess
from collections.abc import Mapping
from pathlib import Path

from aios.core.config import REPO_ROOT


class GitError(RuntimeError):
    """A git command exited non-zero. The message carries the command and its stderr."""


class Git:
    """Git in one working tree. `root=None` runs in the process's current directory."""

    def __init__(self, root: Path | None = REPO_ROOT):
        self.root = root

    def run(self, *argv: str, env: Mapping[str, str] | None = None,
            cwd: Path | None = None) -> str:
        """stdout of `git <argv>`, stripped. Raises `GitError` on a non-zero exit."""
        proc = subprocess.run(['git', *argv], cwd=cwd or self.root,
                              env=dict(env) if env is not None else None,
                              capture_output=True, text=True)
        if proc.returncode != 0:
            raise GitError(f'git {" ".join(argv)} failed:\n{proc.stderr.strip()}')
        return proc.stdout.strip()

    def try_run(self, *argv: str, timeout: float | None = None) -> str:
        """stdout of `git <argv>`, stripped, or '' when git is missing, times out or fails."""
        try:
            proc = subprocess.run(['git', *argv], cwd=self.root, capture_output=True,
                                  text=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError):
            return ''
        return proc.stdout.strip() if proc.returncode == 0 else ''
