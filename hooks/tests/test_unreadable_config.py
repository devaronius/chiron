"""Both scope hooks fail closed on a config that exists and cannot be read.

Read as empty, a config the hook cannot parse lifts what the project configured — the
researcher's `protectedPaths` and its vault path — so an agent could write where the team
fenced it off. Since the config became TOML this happens on any interpreter older than
3.11, which lacks `tomllib`: macOS's own `/usr/bin/python3` among them. So a call the
hook would judge is refused, naming the reason; a vault with no config at all is unchanged.
"""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

from _harness import HOOKS_DIR

#: Each hook, its agent, and a call it allows under a readable config.
HOOKS = (('researcher-scope.py', 'researcher', 'ls'),
         ('inspector-scope.py', 'inspector', 'git status'),
         ('testbench-scope.py', 'testbench', 'git status'))

#: Runs the hook as Python older than 3.11 does: `import tomllib` fails.
NO_TOMLLIB = ('import runpy, sys; sys.modules["tomllib"] = None; '
              'runpy.run_path(sys.argv[1], run_name="__main__")')


class TestAnUnreadableConfigRefuses(unittest.TestCase):
    def run_hook(self, name, agent, command, config: str | None, *, old_python=False):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / '.claude' / 'hooks').mkdir(parents=True)
            (root / 'aiOS').mkdir()
            shutil.copy(HOOKS_DIR / name, root / '.claude' / 'hooks' / name)
            if config is not None:
                (root / 'aiOS' / 'aios.config.toml').write_text(config, encoding='utf-8')
            hook = str(root / '.claude' / 'hooks' / name)
            argv = [sys.executable, '-c', NO_TOMLLIB, hook] if old_python else [sys.executable, hook]
            payload = json.dumps({'agent_type': agent, 'tool_name': 'Bash', 'cwd': str(root),
                                  'tool_input': {'command': command}})
            return subprocess.run(argv, input=payload, capture_output=True, text=True,
                                  cwd=root)

    def test_a_readable_config_allows_the_call(self):
        for name, agent, command in HOOKS:
            with self.subTest(hook=name):
                done = self.run_hook(name, agent, command, 'vaultDir = "docs"\n')
                self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_config_that_does_not_parse_refuses_it(self):
        for name, agent, command in HOOKS:
            with self.subTest(hook=name):
                done = self.run_hook(name, agent, command, 'vaultDir = [unclosed\n')
                self.assertEqual(done.returncode, 2)
                self.assertIn('cannot be read', done.stderr)

    def test_an_interpreter_without_tomllib_refuses_it_and_says_why(self):
        for name, agent, command in HOOKS:
            with self.subTest(hook=name):
                done = self.run_hook(name, agent, command, 'vaultDir = "docs"\n',
                                     old_python=True)
                self.assertEqual(done.returncode, 2)
                self.assertIn('needs Python 3.11', done.stderr)

    def test_with_no_config_at_all_nothing_changes(self):
        for name, agent, command in HOOKS:
            with self.subTest(hook=name):
                done = self.run_hook(name, agent, command, None, old_python=True)
                self.assertEqual(done.returncode, 0, done.stderr)

    def test_another_agents_call_is_never_blocked(self):
        for name, _, command in HOOKS:
            with self.subTest(hook=name):
                done = self.run_hook(name, 'someone-else', command, 'vaultDir = [unclosed\n')
                self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == '__main__':
    unittest.main()
