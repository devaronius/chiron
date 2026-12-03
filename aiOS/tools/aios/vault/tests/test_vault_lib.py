"""Vault — where the vault is, derived from config instead of module globals."""
from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.core.config import REPO_ROOT  # noqa: E402
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault, unresolved_targets  # noqa: E402


def _config(**overrides) -> dict:
    return {**DEFAULT_CONFIG, **overrides}


class VaultCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = pathlib.Path(self.tmp.name)
        self.aios = self.repo / 'aiOS'

    def write(self, rel: str, text: str = '# x\n') -> pathlib.Path:
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path


class GivenAVaultUnderDocs(VaultCase):
    def setUp(self):
        super().setUp()
        self.vault = Vault(_config(briefingNote='brief', rootNotes=['extra']),
                           repo_root=self.repo, aios_dir=self.aios)

    def test_when_built_then_its_folders_sit_under_docs(self):
        self.assertEqual((self.vault.root, self.vault.source, self.vault.wiki),
                         (self.repo / 'docs', self.repo / 'docs' / 'vault',
                          self.repo / 'docs' / 'wiki'))
        self.assertEqual(self.vault.scan_roots,
                         (self.vault.source, self.vault.wiki, self.aios))

    def test_when_built_then_root_notes_add_the_briefing_and_configured_roots(self):
        self.assertEqual(self.vault.root_notes,
                         {'vault-map', 'skill-map', 'open_item', 'index', 'brief', 'extra'})

    def test_when_a_path_is_written_for_a_reader_then_it_is_repo_relative(self):
        self.assertEqual(self.vault.rel('vault', 'a.md'), 'docs/vault/a.md')

    def test_when_resolving_then_every_scan_root_and_every_top_level_note_counts(self):
        self.write('docs/vault/atlas/a.md')
        self.write('docs/wiki/concepts/b.md')
        self.write('aiOS/maps/c.md')
        self.write('docs/README.md')
        self.write('docs/vault/.obsidian/hidden.md')
        self.write('elsewhere/d.md')
        self.assertEqual(self.vault.resolvable_basenames(), {'a', 'b', 'c', 'README'})

    def test_when_loading_notes_then_they_come_from_the_vault_only(self):
        self.write('docs/vault/atlas/a.md', '---\nup: ["[[b]]"]\n---\nbody\n')
        self.write('docs/wiki/concepts/b.md')
        notes = self.vault.load_notes()
        self.assertEqual([(n['path'], n['basename'], n['body']) for n in notes],
                         [('atlas/a.md', 'a', 'body')])
        self.assertEqual(notes[0]['frontmatter'], {'up': ['[[b]]']})

    def test_when_a_link_is_spelled_from_the_vault_folder_then_it_is_not_unresolved(self):
        note = {'frontmatter': {}, 'body': '[[docs/x]] [[missing]]'}
        self.assertEqual(self.vault.unresolved_targets(note, set()), ['missing'])


class GivenAVaultAtTheRepoRoot(VaultCase):
    def setUp(self):
        super().setUp()
        self.vault = Vault(_config(vaultAtRepoRoot=True, briefingNote='brief'),
                           repo_root=self.repo, aios_dir=self.aios)

    def test_when_built_then_the_repo_root_is_the_vault(self):
        self.assertEqual(self.vault.root, self.repo)
        self.assertEqual(self.vault.rel('vault'), 'vault')

    def test_when_resolving_then_only_framework_top_level_notes_count(self):
        for name in ('README.md', 'brief.md', 'open-items.md', 'vault-report.md'):
            self.write(name)
        self.assertEqual(self.vault.resolvable_basenames(),
                         {'brief', 'open-items', 'vault-report'})


class GivenTheLinkRules(unittest.TestCase):
    def test_when_a_link_names_the_given_vault_folder_then_it_is_skipped_and_others_are_not(self):
        note = {'frontmatter': {}, 'body': '[[docs/x]] [[vault/y]]'}
        self.assertEqual(unresolved_targets(note, set(), 'vault'), ['docs/x'])


class GivenThisRepository(unittest.TestCase):
    def test_when_the_default_vault_is_built_then_it_is_this_repos_configured_vault(self):
        vault = Vault.default()
        if vault.config['vaultAtRepoRoot']:
            self.assertEqual(vault.root, REPO_ROOT)
        else:
            self.assertEqual(vault.root, REPO_ROOT / vault.config['vaultDir'])
        self.assertIn(vault.config['briefingNote'], vault.root_notes)


class GivenAGitHistory(VaultCase):
    def test_when_a_file_was_never_modified_then_its_last_modification_is_none(self):
        import subprocess
        self.write('docs/vault/a.md')
        for argv in (['init', '-q'], ['add', '-A'],
                     ['-c', 'user.email=t@x', '-c', 'user.name=t', 'commit', '-qm', 'seed']):
            subprocess.run(['git', *argv], cwd=self.repo, check=True)
        vault = Vault(_config(), repo_root=self.repo, aios_dir=self.aios)
        self.assertIsNone(vault.git_last_modified(self.repo / 'docs' / 'vault' / 'a.md'))


if __name__ == '__main__':
    unittest.main()
