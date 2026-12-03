"""Git — `run` stops on a failure, `try_run` answers '' instead."""
from __future__ import annotations

import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.core.git import Git, GitError  # noqa: E402


class GivenARepository(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        subprocess.run(['git', 'init', '-q', '-b', 'main'], cwd=self.root, check=True)
        self.git = Git(self.root)

    def test_when_a_command_succeeds_then_run_returns_stripped_stdout(self):
        self.assertEqual(self.git.run('symbolic-ref', '--short', 'HEAD'), 'main')

    def test_when_a_command_fails_then_run_raises_with_the_command_and_stderr(self):
        with self.assertRaises(GitError) as caught:
            self.git.run('rev-parse', '--verify', 'nope')
        self.assertTrue(str(caught.exception).startswith('git rev-parse --verify nope failed:\n'))
        self.assertEqual(str(caught.exception).split('\n', 1)[1], 'fatal: Needed a single revision')

    def test_when_a_command_fails_then_try_run_returns_empty(self):
        self.assertEqual(self.git.try_run('rev-parse', '--verify', 'nope'), '')

    def test_when_a_command_succeeds_then_try_run_returns_stripped_stdout(self):
        self.assertEqual(self.git.try_run('config', '--get', 'core.bare'), 'false')

    def test_when_run_is_given_an_env_then_git_sees_only_that_env(self):
        out = self.git.run('var', 'GIT_AUTHOR_IDENT',
                           env={'GIT_AUTHOR_NAME': 'Envy', 'GIT_AUTHOR_EMAIL': 'e@x',
                                'PATH': '/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin',
                                'HOME': self.tmp.name})
        self.assertTrue(out.startswith('Envy <e@x>'))

    def test_when_run_is_given_a_cwd_then_it_runs_there(self):
        other = pathlib.Path(self.tmp.name, 'sub')
        other.mkdir()
        self.assertEqual(pathlib.Path(self.git.run('rev-parse', '--show-prefix', cwd=other)),
                         pathlib.Path('sub'))


class GivenNoRepository(unittest.TestCase):
    def test_when_try_run_cannot_find_one_then_it_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(Git(pathlib.Path(tmp)).try_run('rev-parse', 'HEAD'), '')


if __name__ == '__main__':
    unittest.main()
