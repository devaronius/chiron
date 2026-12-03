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


BOOTSTRAP = ("sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents"
             " if (p / 'aios' / '__init__.py').is_file()))")


class GivenTheOldPaths(unittest.TestCase):
    def test_when_listed_then_every_path_3_1_0_shipped_is_still_there(self):
        missing = [p for p in SHIPPED_IN_3_1_0 if not (TOOLS / p).is_file()]
        self.assertEqual(missing, [], 'a shipped path is cited by skills, runbooks and '
                                      'consumers — keep a shim there')

    def test_when_read_then_every_old_path_is_still_the_shim(self):
        # An upgrade keeps a consumer's edit of one of these as CONFLICT. For a script the
        # edit still runs; for vault_lib, grading or the client nothing loads it any more —
        # the tools import the aios module — so the edit is silently inert. Either way it
        # is a fork of code that now lives in aios/, and this names it until reconciled.
        forks = [p for p in SHIPPED_IN_3_1_0 if (TOOLS / p).is_file()
                 and BOOTSTRAP not in (TOOLS / p).read_text(encoding='utf-8')]
        self.assertEqual(forks, [], 'these hold their own code, not the shim: move the edit into '
                                    'its aios module (or local/), then take upstream\'s shim')


class GivenTheAliasShims(unittest.TestCase):
    def test_when_vault_lib_is_imported_by_its_old_name_then_it_is_the_aios_module(self):
        proc = _python('import vault_lib, aios.vault.vault_lib as real\n'
                       'assert vault_lib is real, (vault_lib, real)\n'
                       'assert vault_lib.SOURCE_DIR == real.SOURCE_DIR\n'
                       'assert vault_lib.IDEAVERSE_DIR == real.SOURCE_DIR\n'
                       # The 3.1 calls a local/ script makes, before `Vault` (#25 QA).
                       'assert vault_lib.CONFIG_PATH.name == "aios.config.json"\n'
                       'assert vault_lib.unresolved_targets('
                       '{"frontmatter": {}, "body": "[[nowhere]]"}, set()) == ["nowhere"]\n'
                       'assert vault_lib.load_notes() == vault_lib.load_notes(vault_lib.SOURCE_DIR)\n'
                       'assert isinstance(vault_lib.CONFIG, dict) and callable(vault_lib.markdown_files)',
                       str(TOOLS / 'vault'))
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_when_the_client_is_imported_by_its_old_names_then_it_is_one_module(self):
        proc = _python('from client import core\nimport client.github, client.ado\n'
                       'import aios.inspector.client as pkg\n'
                       'assert core is pkg.core\n'
                       # sys.modules, not attributes: loading a duplicate `client.github`
                       # would also rebind pkg.github to it, and an `is` on those passes.
                       "m = sys.modules\n"
                       "for n in ('ado', 'core', 'github'):\n"
                       "    assert m[f'client.{n}'] is m[f'aios.inspector.client.{n}'], n\n"
                       'assert client.github.core is pkg.core and client.ado.core is pkg.core',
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
