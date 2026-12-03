"""vault-report's optional tools: a vault opts out of one by deleting its entry script.

The modules all ship inside the `aios` package, so importing one always succeeds; what a
vault controls is whether `aiOS/tools/<group>/<tool>.py` is there. Reading presence off
the import would make every optional tool permanent, and its section with it.
"""
from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault import vault_report as vr  # noqa: E402
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault  # noqa: E402


class OptionalToolCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.aios = self.root / 'aiOS'
        (self.aios / 'tools' / 'vault').mkdir(parents=True)
        self.vault = Vault(DEFAULT_CONFIG, repo_root=self.root, aios_dir=self.aios)


class TestAnOptionalToolFollowsItsEntryScript(OptionalToolCase):
    def test_a_deleted_entry_script_skips_the_tool(self):
        self.assertIsNone(vr.load_script('coverage-gap', self.vault, required=False))

    def test_a_present_entry_script_loads_the_module(self):
        (self.aios / 'tools' / 'vault' / 'coverage-gap.py').write_text('')
        self.assertIsNotNone(vr.load_script('coverage-gap', self.vault, required=False))

    def test_the_skipped_section_says_so(self):
        lines, total = vr.render_coverage(None, self.vault)
        self.assertEqual(total, 0)
        self.assertIn('not installed in this vault', '\n'.join(lines))


class TestARequiredToolIgnoresItsEntryScript(OptionalToolCase):
    def test_a_required_tool_loads_without_its_entry_script(self):
        self.assertIsNotNone(vr.load_script('vault-lint', self.vault))


if __name__ == '__main__':
    unittest.main()
