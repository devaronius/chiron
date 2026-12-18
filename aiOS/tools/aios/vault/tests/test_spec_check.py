"""spec_check.survey: what the librarian's spec-vs-code step reads (#151).

The judgment is the model's; these pin the part a script decides: which efforts are
read, which named paths count as code, which efforts are left alone, and which
disagreements are already raised so a rerun does not propose them again.
"""
from __future__ import annotations

import contextlib
import io
import json
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault import spec_check  # noqa: E402
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault  # noqa: E402


def effort(status: str, body: str) -> str:
    return f'---\nstatus: {status}\n---\n\n# An effort\n\n{body}\n'


class TestSurvey(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = pathlib.Path(tmp.name)
        config = {**DEFAULT_CONFIG, 'pathRoots': ['modules']}
        self.vault = Vault(config, repo_root=self.repo, aios_dir=self.repo / 'aiOS')
        self.works = self.vault.source / 'efforts' / 'works'
        self.works.mkdir(parents=True)
        code = self.repo / 'modules' / 'auth' / 'lib'
        code.mkdir(parents=True)
        (code / 'pin.dart').write_text('// pin\n')

    def write(self, name: str, text: str):
        (self.works / f'{name}.md').write_text(text, encoding='utf-8')

    def survey(self) -> dict:
        return spec_check.survey(self.vault)

    def entry(self, name: str) -> dict:
        return next(e for e in self.survey()['efforts']
                    if e['note'] == f'efforts/works/{name}.md')

    def test_only_an_active_effort_is_read(self):
        self.write('pin', effort('active', 'Built in `modules/auth/lib/pin.dart`.'))
        for status in ('shipped', 'superseded', 'reference'):
            self.write(status, effort(status, 'Built in `modules/auth/lib/pin.dart`.'))
        self.write('no_status', '# No frontmatter\n\nBuilt in `modules/auth/lib/pin.dart`.\n')
        self.assertEqual([e['note'] for e in self.survey()['efforts']],
                         ['efforts/works/pin.md'])

    def test_a_named_path_counts_only_when_it_exists_as_code(self):
        self.write('pin', effort('active',
                                 'The pad lives in `modules/auth/lib/pin.dart`; the lock in '
                                 '`modules/auth/lib/lock.dart`, not written yet. See '
                                 '`docs/vault/atlas/concepts/pin.md` and '
                                 '`modules/auth/lib/*.dart`.'))
        (self.vault.source / 'atlas' / 'concepts').mkdir(parents=True)
        (self.vault.source / 'atlas' / 'concepts' / 'pin.md').write_text('# pin\n')
        self.assertEqual(self.entry('pin')['code'], ['modules/auth/lib/pin.dart'])

    def test_a_top_level_folder_is_a_pointer_not_code(self):
        self.write('pin', effort('active', 'Nothing in `modules/` or `modules` or `./modules/` '
                                           'yet; the pad is `modules/auth`.'))
        self.assertEqual(self.entry('pin')['code'], ['modules/auth'])

    def test_a_bare_path_under_a_project_root_counts(self):
        self.write('pin', effort('active', 'The pad lives in modules/auth/lib/pin.dart today.'))
        self.assertEqual(self.entry('pin')['code'], ['modules/auth/lib/pin.dart'])

    def test_a_path_outside_the_repo_is_not_code(self):
        # Both exist, so only the inside-the-repo rule keeps them out.
        outside = tempfile.TemporaryDirectory(dir=self.repo.parent)
        self.addCleanup(outside.cleanup)
        (pathlib.Path(outside.name) / 'x.py').write_text('x\n')
        sibling = pathlib.Path(outside.name).name
        self.write('pin', effort('active', f'Also `{outside.name}/x.py` and `../{sibling}/x.py`.'))
        self.assertEqual(self.entry('pin')['code'], [])

    def test_an_effort_naming_no_code_is_listed_with_none(self):
        self.write('pin', effort('active', 'Only prose here.'))
        self.assertEqual(self.entry('pin')['code'], [])

    def test_an_effort_on_its_own_branch_is_skipped_with_why(self):
        self.write('pin', effort('active', '[branch:: effort/pin]\n\n'
                                           'Built in `modules/auth/lib/pin.dart`.'))
        out = self.survey()
        self.assertEqual(out['efforts'], [])
        self.assertEqual([s['note'] for s in out['skipped']], ['efforts/works/pin.md'])
        self.assertIn('effort/pin', out['skipped'][0]['why'])

    def test_an_open_promoted_disagreement_is_listed_as_raised(self):
        self.write('pin', effort('active',
                                 'Built in `modules/auth/lib/pin.dart`.\n\n'
                                 '- [ ] Spec vs code: the pad allows six digits. The note says '
                                 'four. [title:: PIN length is six, not four] '
                                 '[status:: open] [assignee:: stefan] [raised:: 2026-12-18]\n'
                                 '- [x] Spec vs code: the lock waits 30 s. '
                                 '[title:: Lock delay] [status:: done] [raised:: 2026-12-01]\n'
                                 '- [ ] Pick the PIN copy [title:: PIN copy] [status:: open]\n'))
        self.assertEqual(self.entry('pin')['raised'], ['PIN length is six, not four'])

    def test_an_item_promoted_without_a_title_is_known_by_its_description(self):
        self.write('pin', effort('active',
                                 'Built in `modules/auth/lib/pin.dart`.\n\n'
                                 '- [ ] Spec vs code: PIN length is six, not four. The note '
                                 'says four. [status:: open] [raised:: 2026-12-18]\n'
                                 '- [ ] **spec vs code:** lock delay is 10 s [status:: open]\n'
                                 '- [ ] **Spec vs code**: copy says Retry. [status:: open]\n'
                                 '- [ ] Spec versus code: not ours [status:: open]\n'))
        self.assertEqual(self.entry('pin')['raised'],
                         ['PIN length is six, not four', 'lock delay is 10 s', 'copy says Retry'])

    def test_the_same_item_in_two_efforts_is_raised_in_both(self):
        line = ('- [ ] Spec vs code: the pad allows six digits. [title:: PIN length] '
                '[status:: open]\n')
        for name in ('pin', 'lock'):
            self.write(name, effort('active', f'Built in `modules/auth/lib/pin.dart`.\n\n{line}'))
        self.assertEqual([self.entry(n)['raised'] for n in ('pin', 'lock')],
                         [['PIN length'], ['PIN length']])

    def test_a_line_reference_after_a_path_is_dropped(self):
        for ref in (':42', ':42-60', '#L7', '#L7-L9'):
            self.write('pin', effort('active', f'See `modules/auth/lib/pin.dart{ref}`.'))
            self.assertEqual(self.entry('pin')['code'], ['modules/auth/lib/pin.dart'], ref)

    def test_a_vault_at_the_repo_root_keeps_its_code(self):
        # There `vault/` and `wiki/` are the notes, and everything else may be code.
        config = {**DEFAULT_CONFIG, 'vaultAtRepoRoot': True, 'pathRoots': ['modules']}
        vault = Vault(config, repo_root=self.repo, aios_dir=self.repo / 'aiOS')
        works = vault.source / 'efforts' / 'works'
        works.mkdir(parents=True)
        (vault.wiki / 'topics').mkdir(parents=True)
        (vault.wiki / 'topics' / 'pin.md').write_text('# pin\n')
        (works / 'pin.md').write_text(effort('active', 'Built in `modules/auth/lib/pin.dart`; '
                                                      'see `wiki/topics/pin.md` and '
                                                      '`vault/efforts/works/pin.md`.'))
        [only] = spec_check.survey(vault)['efforts']
        self.assertEqual(only['code'], ['modules/auth/lib/pin.dart'])

    def test_a_rerun_with_nothing_changed_reads_the_same(self):
        self.write('pin', effort('active', 'Built in `modules/auth/lib/pin.dart`.'))
        self.assertEqual(self.survey(), self.survey())

    def test_main_prints_the_survey_as_json(self):
        self.write('pin', effort('active', 'Built in `modules/auth/lib/pin.dart`.'))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(spec_check.main([], vault=self.vault), 0)
        self.assertEqual(json.loads(out.getvalue()), self.survey())


if __name__ == '__main__':
    unittest.main()
