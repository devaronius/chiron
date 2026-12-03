#!/usr/bin/env python3
"""Tests for commit_rules.py — the subject convention and the repo-root guard."""
from __future__ import annotations

import contextlib
import io
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.core import commit_rules  # noqa: E402


class SubjectProblems(unittest.TestCase):
    def test_a_ticketed_subject_passes(self):
        self.assertEqual(commit_rules.subject_problems('feat(123): add the claim subcommand'), [])

    def test_a_ticketless_subject_passes(self):
        self.assertEqual(commit_rules.subject_problems('docs: update the onboarding steps'), [])

    def test_a_squash_merge_suffix_passes(self):
        self.assertEqual(commit_rules.subject_problems('fix(12): start the page index at 0 #34'), [])

    def test_a_subject_without_a_type_is_refused(self):
        self.assertTrue(commit_rules.subject_problems('Added README.md'))

    def test_an_unknown_type_is_refused(self):
        self.assertTrue(commit_rules.subject_problems('feature: add the claim subcommand'))

    def test_any_scope_passes_by_default(self):
        # chiron's own convention: an area scope where there is no ticket.
        for subject in ('docs(readme): fix the link', 'build: pin json_serializable',
                        'chore(skills): base setup'):
            with self.subTest(subject=subject):
                self.assertEqual(commit_rules.subject_problems(subject), [])

    def test_a_scope_that_is_not_a_ticket_is_refused_where_the_repo_says_so(self):
        types, scope = commit_rules.rules({'commits': {'scope': r'\d+'}})
        self.assertTrue(commit_rules.subject_problems('chore(skills): base setup', types, scope))
        self.assertEqual(commit_rules.subject_problems('chore(12): base setup', types, scope), [])

    def test_a_type_the_repo_does_not_list_is_refused(self):
        types, scope = commit_rules.rules({'commits': {'types': ['feat', 'fix']}})
        self.assertTrue(commit_rules.subject_problems('build: pin it', types, scope))
        self.assertEqual(commit_rules.rules({}), (commit_rules.TYPES, commit_rules.SCOPE))

    def test_a_capitalised_description_is_refused_with_the_rule_it_breaks(self):
        self.assertEqual(commit_rules.subject_problems('chore: Improve claude setup'),
                         ['the description must start lowercase'])

    def test_a_trailing_period_is_refused_with_the_rule_it_breaks(self):
        self.assertEqual(commit_rules.subject_problems('fix: start the page index at 0.'),
                         ['the description must not end with a period'])

    def test_a_description_opening_on_code_passes(self):
        self.assertEqual(commit_rules.subject_problems('fix: `LogEvent` keeps its stack trace'), [])

    def test_git_generated_subjects_pass(self):
        for subject in ('Merge branch development into t3code/x',
                        'Revert "feat: add the claim subcommand"',
                        'fixup! feat: add the claim subcommand',
                        'squash! feat: add the claim subcommand'):
            with self.subTest(subject=subject):
                self.assertEqual(commit_rules.subject_problems(subject), [])


class TheCommitMsgHook(unittest.TestCase):
    """`main(['subject', file])` is what the hook runs: it reads the repo's `commits`."""

    def run_hook(self, subject: str, config: dict) -> tuple[int, str]:
        with tempfile.NamedTemporaryFile('w', suffix='.msg', delete=False) as fh:
            fh.write(subject + '\n')
        self.addCleanup(os.unlink, fh.name)
        out = io.StringIO()
        with unittest.mock.patch.object(commit_rules.Config, 'load', return_value=config), \
                contextlib.redirect_stdout(out):
            return commit_rules.main(['subject', fh.name]), out.getvalue()

    def test_the_repos_scope_is_applied(self):
        self.assertEqual(self.run_hook('chore(skills): base setup', {})[0], 0)
        code, out = self.run_hook('chore(skills): base setup', {'commits': {'scope': r'\d+'}})
        self.assertEqual(code, 1, out)

    def test_a_bad_scope_pattern_is_a_config_error_not_a_crash(self):
        code, out = self.run_hook('chore(x): y', {'commits': {'scope': '('}})
        self.assertEqual(code, 2)
        self.assertIn('commits.scope', out)

    def test_a_breaking_change_marker_passes(self):
        for subject in ('feat!: drop the old flag', 'feat(api)!: drop the old flag'):
            with self.subTest(subject=subject):
                self.assertEqual(commit_rules.subject_problems(subject), [])


class StrayRootFiles(unittest.TestCase):
    def test_a_new_file_at_the_root_is_stray(self):
        self.assertEqual(
            commit_rules.stray_root_files(['test_open_items_helpers.py', 'aiOS/tools/x.py']),
            ['test_open_items_helpers.py'],
        )

    def test_files_below_the_root_are_not_stray(self):
        self.assertEqual(commit_rules.stray_root_files(['aiOS/tools/x.py', '.opencode/a.md']), [])


class RootFilesHook(unittest.TestCase):
    """`root-files` over a real index: what git reports, not a hand-made list."""

    def setUp(self):
        self.repo = tempfile.TemporaryDirectory()
        self.addCleanup(self.repo.cleanup)
        self.git('init', '-q')
        self.git('config', 'user.email', 't@example.com')
        self.git('config', 'user.name', 't')
        pathlib.Path(self.repo.name, 'docs').mkdir()
        pathlib.Path(self.repo.name, 'docs', 'seed.md').write_text('x')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'chore: seed')
        cwd = os.getcwd()
        os.chdir(self.repo.name)
        self.addCleanup(os.chdir, cwd)

    def git(self, *args):
        subprocess.run(['git', *args], cwd=self.repo.name, check=True, capture_output=True)

    def root_files(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = commit_rules.main(['root-files'])
        return code, out.getvalue()

    def test_a_path_with_spaces_below_the_root_passes(self):
        path = pathlib.Path(self.repo.name, 'docs', 'Template, Properties (Kit).md')
        path.write_text('x')
        self.git('add', '-A')
        self.assertEqual(self.root_files()[0], 0)

    def test_a_file_moved_to_the_root_is_refused(self):
        self.git('mv', 'docs/seed.md', 'seed.md')
        code, out = self.root_files()
        self.assertEqual(code, 1)
        self.assertIn('seed.md', out)


if __name__ == '__main__':
    unittest.main()
