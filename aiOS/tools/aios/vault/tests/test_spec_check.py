"""spec_check.survey: what the librarian's spec-vs-code step reads (#151).

The judgment is the model's; these pin the part a script decides: which efforts are
read, which named paths count as code, which efforts are left alone, and which
disagreements are already raised so a rerun does not propose them again.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.core.config import REPO_ROOT  # noqa: E402
from aios.vault import spec_check  # noqa: E402
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault  # noqa: E402


def effort(status: str, body: str) -> str:
    return f'---\nstatus: {status}\n---\n\n# An effort\n\n{body}\n'


class VaultCase(unittest.TestCase):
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


class TestSurvey(VaultCase):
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
            self.assertEqual(spec_check.main([], vault=self.vault,
                                             record=self.repo / 'none.json'), 0)
        self.assertEqual(json.loads(out.getvalue()), self.survey())


class TestTurns(VaultCase):
    """Which effort's turn it is, and what its last comparison found (#158)."""

    CODE = 'Built in `modules/auth/lib/pin.dart`.'
    FOUND = '### Spec vs code: PIN length is six, not four\n- **What:** é\n- **Why:** pin.dart\n'

    def setUp(self):
        super().setUp()
        self.record = self.repo / 'home' / 'spec-checks.json'
        for name in ('a', 'b', 'c'):
            self.write(name, effort('active', self.CODE))

    def run_main(self, *argv, today='2026-12-28', stdin=''):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(sys, 'stdin', io.StringIO(stdin)):
            code = spec_check.main(list(argv), self.vault, record=self.record,
                                   today=dt.date.fromisoformat(today))
        return code, out.getvalue(), err.getvalue()

    def compare(self, name, today, *extra, stdin=''):
        code, _, err = self.run_main('--compared', f'efforts/works/{name}.md', *extra,
                                     today=today, stdin=stdin)
        self.assertEqual((code, err), (0, ''))

    def listed(self):
        code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        return [(pathlib.Path(e['note']).stem, e['compared'], e['found'])
                for e in json.loads(out)['efforts']]

    def test_never_compared_comes_first_then_the_longest_ago(self):
        self.compare('a', '2026-12-24')
        self.compare('b', '2026-12-23')
        self.assertEqual(self.listed(), [('c', None, ''), ('b', '2026-12-23', ''),
                                         ('a', '2026-12-24', '')])

    def test_taking_the_first_each_time_reaches_every_effort(self):
        seen = []
        for day in range(1, 7):
            name = self.listed()[0][0]
            seen.append(name)
            self.compare(name, f'2026-12-0{day}')
        self.assertEqual(seen, ['a', 'b', 'c', 'a', 'b', 'c'])

    def test_an_effort_naming_no_code_never_takes_a_turn(self):
        self.write('a', effort('active', 'Only prose.'))
        self.compare('b', '2026-12-24')
        self.assertEqual([n for n, _, _ in self.listed()], ['c', 'b', 'a'])

    def test_a_finding_is_kept_until_the_effort_is_compared_again(self):
        self.compare('a', '2026-12-23', '--found', '-', stdin=self.FOUND)
        self.compare('b', '2026-12-24')
        self.assertIn(('a', '2026-12-23', self.FOUND.strip()), self.listed())
        self.compare('a', '2026-12-28')
        self.assertIn(('a', '2026-12-28', ''), self.listed())

    def test_a_finding_can_come_from_a_file(self):
        path = self.repo / 'found.md'
        path.write_text(self.FOUND, encoding='utf-8')
        self.compare('a', '2026-12-23', '--found', str(path))
        self.assertIn(('a', '2026-12-23', self.FOUND.strip()), self.listed())

    def test_an_empty_finding_is_refused_and_records_nothing(self):
        # A mistyped heredoc would otherwise record the effort as clean.
        code, _, err = self.run_main('--compared', 'efforts/works/a.md', '--found', '-')
        self.assertEqual(code, 2)
        self.assertIn('empty', err)
        self.assertFalse(self.record.exists())

    def test_only_a_listed_effort_with_code_can_be_recorded(self):
        self.write('prose', effort('active', 'Only prose.'))
        self.write('done', effort('shipped', self.CODE))
        for name in ('prose', 'done', 'nope'):
            code, _, err = self.run_main('--compared', f'efforts/works/{name}.md')
            self.assertEqual(code, 2, name)
            self.assertIn(f'efforts/works/{name}.md', err)
        self.assertFalse(self.record.exists())

    def test_found_without_compared_is_refused(self):
        with self.assertRaises(SystemExit):
            self.run_main('--found', '-')

    def test_an_unreadable_record_starts_the_turns_over(self):
        self.record.parent.mkdir()
        for text in ('{half', '[]', '{"efforts/works/a.md": "2026-12-24"}',
                     '{"efforts/works/a.md": {"compared": 7}}'):
            self.record.write_text(text)
            self.assertEqual(self.listed(), [('a', None, ''), ('b', None, ''), ('c', None, '')],
                             text)
        self.compare('a', '2026-12-24')
        self.assertEqual(self.listed()[-1], ('a', '2026-12-24', ''))

    def test_an_effort_that_is_no_longer_active_leaves_the_record(self):
        self.compare('a', '2026-12-23')
        self.write('a', effort('shipped', self.CODE))
        self.compare('b', '2026-12-24')
        self.assertEqual(list(json.loads(self.record.read_text())), ['efforts/works/b.md'])

    def test_listing_writes_nothing(self):
        self.listed()
        self.assertFalse(self.record.parent.exists())

    def test_the_record_is_outside_the_checkout(self):
        # Inside it, every quiet sweep would leave a change to review.
        self.assertFalse(spec_check.record_path().is_relative_to(REPO_ROOT))


if __name__ == '__main__':
    unittest.main()
