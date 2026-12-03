"""git_last_modified — the date the stale-`updated:` check measures against.

A commit that rewrites only the `updated:` line (a sweep bump) changed no content, so it
must not count as the last modification; counting it makes the check flag the very bump
it asked for, one sweep later.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault.vault_lib import DEFAULT_CONFIG, Vault  # noqa: E402


def body(text: str, updated: str) -> str:
    return f'---\nupdated: {updated}\n---\n{text}\n'


class TestGitLastModified(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.note = self.root / 'note.md'
        self.git('init', '-q')
        self.vault = Vault(DEFAULT_CONFIG, repo_root=self.root, aios_dir=self.root / 'aiOS')

    def git(self, *args: str, date: str | None = None):
        env = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
               'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
        if date:
            env['GIT_AUTHOR_DATE'] = env['GIT_COMMITTER_DATE'] = f'{date}T12:00:00'
        subprocess.run(['git', *args], cwd=self.root, env=env, check=True, capture_output=True)

    def commit(self, text: str, updated: str, date: str):
        self.note.write_text(body(text, updated))
        self.git('add', 'note.md')
        self.git('commit', '-q', '-m', date, date=date)

    def test_a_content_edit_is_the_last_modification(self):
        self.commit('one', '2026-10-01', '2026-10-01')
        self.commit('two', '2026-10-01', '2026-10-05')
        self.assertEqual(self.vault.git_last_modified(self.note), '2026-10-05')

    def test_an_updated_only_commit_is_not_a_modification(self):
        self.commit('one', '2026-10-01', '2026-10-01')
        self.commit('two', '2026-10-05', '2026-10-05')
        self.commit('two', '2026-10-09', '2026-10-22')
        self.assertEqual(self.vault.git_last_modified(self.note), '2026-10-05')

    def test_a_note_never_edited_beyond_updated_has_no_modification(self):
        self.commit('one', '2026-10-01', '2026-10-01')
        self.commit('one', '2026-10-09', '2026-10-22')
        self.assertIsNone(self.vault.git_last_modified(self.note))


if __name__ == '__main__':
    unittest.main()
