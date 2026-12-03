"""The paths the tools lived at before the aios package still work.

Skills, runbooks, schedules, hooks and a consumer's own `local/` scripts cite these paths,
and an installed vault cannot be asked to rewrite them. Two kinds of shim stand there:

* an entry script — the single bootstrap line, then the module's `main()`;
* an alias, for a path something *imports* — `vault_lib.py` (imported by `local/`
  scripts and by module tools such as `archive-lint.py`) and the inspector's `client`
  package and `grading.py` (imported by `pr.py` before 4.0.0). The module bound is the
  aios module itself, not a copy, so a global read or patched through either name is one
  value.
"""
from __future__ import annotations

import pathlib
import subprocess
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
TOOLS = HERE.parents[1]                      # aiOS/tools
sys.path.insert(0, str(TOOLS))

from aios.inspector import grading  # noqa: E402,F401
from aios.vault import vault_lib  # noqa: E402,F401

# Every Python path under aiOS/tools that chiron 3.1.0 shipped, tests aside. None may go.
SHIPPED_IN_3_1_0 = [
    'inspector/client/__init__.py', 'inspector/client/ado.py', 'inspector/client/core.py',
    'inspector/client/github.py', 'inspector/grading.py', 'inspector/pr.py',
    'vault/contradiction-check.py', 'vault/coverage-gap.py', 'vault/note-review.py',
    'vault/open-items.py', 'vault/research-capture.py', 'vault/vault-lint.py',
    'vault/vault-report.py', 'vault/vault_lib.py', 'vault/verify-claims.py',
    'wiki/wiki-sync.py',
]


def _python(code: str, path_entry: str) -> subprocess.CompletedProcess:
    """Run `code` the way a script in `path_entry` would see the world."""
    return subprocess.run([sys.executable, '-c', f'import sys; sys.path.insert(0, {path_entry!r})\n'
                           + code], capture_output=True, text=True)


class GivenTheOldPaths(unittest.TestCase):
    def test_when_listed_then_every_path_3_1_0_shipped_is_still_there(self):
        missing = [p for p in SHIPPED_IN_3_1_0 if not (TOOLS / p).is_file()]
        self.assertEqual(missing, [], 'a shipped path is cited by skills, runbooks and '
                                      'consumers — keep a shim there')


class GivenTheAliasShims(unittest.TestCase):
    def test_when_vault_lib_is_imported_by_its_old_name_then_it_is_the_aios_module(self):
        proc = _python('import vault_lib, aios.vault.vault_lib as real\n'
                       'assert vault_lib is real, (vault_lib, real)\n'
                       'assert vault_lib.SOURCE_DIR == real.SOURCE_DIR\n'
                       'assert vault_lib.IDEAVERSE_DIR == real.SOURCE_DIR',
                       str(TOOLS / 'vault'))
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_when_the_client_is_imported_by_its_old_names_then_it_is_one_module(self):
        proc = _python('from client import core\nimport client.github, client.ado\n'
                       'import aios.inspector.client.core as real\n'
                       'assert core is real\n'
                       'assert client.github.core is real and client.ado.core is real',
                       str(TOOLS / 'inspector'))
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_when_grading_is_imported_by_its_old_name_then_it_is_the_aios_module(self):
        proc = _python('import grading, aios.inspector.grading as real\nassert grading is real',
                       str(TOOLS / 'inspector'))
        self.assertEqual(proc.returncode, 0, proc.stderr)


class GivenTheEntryScripts(unittest.TestCase):
    def test_when_grading_is_run_by_its_old_path_then_it_grades(self):
        proc = subprocess.run([sys.executable, str(TOOLS / 'inspector' / 'grading.py'), '-'],
                              input='not json', capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1)
        self.assertNotIn('Traceback', proc.stderr)


if __name__ == '__main__':
    unittest.main()
