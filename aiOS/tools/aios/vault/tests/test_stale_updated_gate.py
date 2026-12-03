"""The stale-`updated:` check, run at the PR gate over the notes a PR changes.

The nightly sweep found a note whose `updated:` lagged its last edit and bumped the date
itself, every night, because nothing looked when the PR that edited the note was opened.
`contradiction-check --only stale --changed-since <ref>` is that look. It must fail a PR
that edits a note and leaves the date behind, and it must start green over the backlog
the nightly sweep still owes, so it reads only the notes the PR changes.
"""
from __future__ import annotations

import contextlib
import io
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault import contradiction_check as cc  # noqa: E402
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault  # noqa: E402

BASE = 'main'
GATE = ['--only', 'stale', '--changed-since', BASE]


def text(body: str, updated: str | None) -> str:
    fm = f'updated: {updated}\n' if updated else ''
    return f'---\nup: []\n{fm}---\n{body}\n'


class GateCase(unittest.TestCase):
    """A throwaway repo: `main` holds the notes as they merged, `pr` is the branch under test."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.git('init', '-q', '-b', BASE)
        self.vault = Vault(DEFAULT_CONFIG, repo_root=self.root, aios_dir=self.root / 'aiOS')

    def git(self, *args: str, date: str | None = None):
        env = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
               'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
        if date:
            env['GIT_AUTHOR_DATE'] = env['GIT_COMMITTER_DATE'] = f'{date}T12:00:00'
        subprocess.run(['git', *args], cwd=self.root, env=env, check=True, capture_output=True)

    def commit(self, rel: str, body: str, updated: str | None, date: str):
        path = self.vault.source / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text(body, updated), encoding='utf-8')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', f'{rel} {date}', date=date)

    def commit_wiki(self, rel: str, body: str, updated: str, date: str):
        path = self.vault.wiki / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text(body, updated), encoding='utf-8')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', f'wiki/{rel} {date}', date=date)

    def branch(self):
        self.git('checkout', '-q', '-b', 'pr')

    def gate(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cc.main(list(argv or GATE), vault=self.vault)
        return code, out.getvalue(), err.getvalue()


class GivenAPrEditsANoteAndLeavesItsDateBehind(GateCase):
    def setUp(self):
        super().setUp()
        self.commit('atlas/a.md', 'one', '2026-10-01', '2026-10-01')
        self.branch()
        self.commit('atlas/a.md', 'two', '2026-10-01', '2026-10-10')

    def test_when_the_gate_runs_then_it_fails_and_names_the_note(self):
        code, out, _ = self.gate()
        self.assertEqual(code, 1)
        self.assertIn('atlas/a.md', out)
        self.assertIn('updated: 2026-10-01 but last commit 2026-10-10', out)


class GivenAPrEditsANoteAndBumpsItsDate(GateCase):
    def setUp(self):
        super().setUp()
        self.commit('atlas/a.md', 'one', '2026-10-01', '2026-10-01')
        self.branch()
        self.commit('atlas/a.md', 'two', '2026-10-10', '2026-10-10')

    def test_when_the_gate_runs_then_it_passes(self):
        code, out, _ = self.gate()
        self.assertEqual(code, 0, out)


class GivenAPrEditsANoteTheDayAfterItsDate(GateCase):
    def setUp(self):
        super().setUp()
        self.commit('atlas/a.md', 'one', '2026-10-01', '2026-10-01')
        self.branch()
        self.commit('atlas/a.md', 'two', '2026-10-09', '2026-10-10')

    # The nightly detector tolerates one day of commit lag, so the gate does too: a
    # stricter gate would fail a PR the nightly sweep would then call clean.
    def test_when_the_gate_runs_then_one_day_of_lag_passes(self):
        code, out, _ = self.gate()
        self.assertEqual(code, 0, out)


class GivenAPrEditsANoteWithNoUpdatedField(GateCase):
    def setUp(self):
        super().setUp()
        self.commit('atlas/apis/clip.md', 'one', None, '2026-10-01')
        self.branch()
        self.commit('atlas/apis/clip.md', 'two', None, '2026-10-10')

    def test_when_the_gate_runs_then_it_has_nothing_to_compare_and_passes(self):
        code, out, _ = self.gate()
        self.assertEqual(code, 0, out)


class GivenAnOldNoteAlreadyBehindOnMainAndAPrThatDoesNotTouchIt(GateCase):
    def setUp(self):
        super().setUp()
        self.commit('atlas/old.md', 'one', '2026-09-01', '2026-09-01')
        self.commit('atlas/old.md', 'two', '2026-09-01', '2026-10-01')
        self.commit('atlas/b.md', 'one', '2026-10-01', '2026-10-01')
        self.branch()
        self.commit('atlas/b.md', 'two', '2026-10-10', '2026-10-10')

    def test_when_the_gate_runs_then_the_backlog_does_not_fail_it(self):
        code, out, _ = self.gate()
        self.assertEqual(code, 0, out)

    # The contrast: without the gate's narrowing, the same repo does report the backlog,
    # so the pass above means "only changed notes", not "the check is switched off".
    def test_when_the_nightly_check_runs_then_the_backlog_is_reported(self):
        code, out, _ = self.gate('--only', 'stale')
        self.assertEqual(code, 1)
        self.assertIn('atlas/old.md', out)


class GivenAPrEditsACompiledWikiNoteAndLeavesItsDateBehind(GateCase):
    def setUp(self):
        super().setUp()
        self.commit_wiki('concepts/w.md', 'one', '2026-10-01', '2026-10-01')
        self.branch()
        self.commit_wiki('concepts/w.md', 'two', '2026-10-01', '2026-10-10')

    def test_when_the_gate_runs_then_it_fails_and_names_the_wiki_note(self):
        code, out, _ = self.gate()
        self.assertEqual(code, 1)
        self.assertIn('wiki/concepts/w.md', out)
        self.assertIn('updated: 2026-10-01 but last commit 2026-10-10', out)


class GivenAPrEditsACompiledWikiNoteAndBumpsItsDate(GateCase):
    def setUp(self):
        super().setUp()
        self.commit_wiki('concepts/w.md', 'one', '2026-10-01', '2026-10-01')
        self.branch()
        self.commit_wiki('concepts/w.md', 'two', '2026-10-10', '2026-10-10')

    def test_when_the_gate_runs_then_it_passes(self):
        code, out, _ = self.gate()
        self.assertEqual(code, 0, out)


class GivenAWikiNoteAlreadyBehindOnMainAndAPrThatDoesNotTouchIt(GateCase):
    def setUp(self):
        super().setUp()
        self.commit_wiki('concepts/old.md', 'one', '2026-09-01', '2026-09-01')
        self.commit_wiki('concepts/old.md', 'two', '2026-09-01', '2026-10-01')
        self.commit('atlas/b.md', 'one', '2026-10-01', '2026-10-01')
        self.branch()
        self.commit('atlas/b.md', 'two', '2026-10-10', '2026-10-10')

    def test_when_the_gate_runs_then_the_wiki_backlog_does_not_fail_it(self):
        code, out, _ = self.gate()
        self.assertEqual(code, 0, out)

    # The nightly check reads the vault only: the wiki's backlog (a third of it, once,
    # mostly from one bulk edit) would open it red. The gate, which reads changed notes,
    # is the only place the wiki is checked.
    def test_when_the_nightly_check_runs_then_the_wiki_is_not_read(self):
        code, out, _ = self.gate('--only', 'stale')
        self.assertEqual(code, 0, out)


class GivenTheGateRunsWithoutARef(GateCase):
    """`--changed-since` alone diffs against the configured base, `origin/<baseBranch>`:
    a PR gate need not name the branch, so the same line serves every project."""

    def setUp(self):
        super().setUp()
        self.commit('atlas/a.md', 'one', '2026-10-01', '2026-10-01')
        self.git('update-ref', f'refs/remotes/origin/{BASE}', BASE)
        self.branch()
        self.commit('atlas/a.md', 'two', '2026-10-01', '2026-10-10')

    def test_when_the_gate_runs_then_it_reads_the_configured_base(self):
        code, out, _ = self.gate('--only', 'stale', '--changed-since')
        self.assertEqual(code, 1, out)
        self.assertIn('atlas/a.md', out)

    def test_when_the_base_is_configured_otherwise_then_that_ref_is_read(self):
        config = {**DEFAULT_CONFIG, 'baseBranch': 'trunk'}
        self.vault = Vault(config, repo_root=self.root, aios_dir=self.root / 'aiOS')
        code, out, err = self.gate('--only', 'stale', '--changed-since')
        self.assertEqual(code, 2, out)
        self.assertIn('origin/trunk', err)


class GivenAPrOpenedAgainstARefThatDoesNotExist(GateCase):
    def setUp(self):
        super().setUp()
        self.commit('atlas/a.md', 'one', '2026-10-01', '2026-10-01')

    # A shallow CI clone has no base ref. A gate that cannot see what changed must say
    # so; reading "nothing changed" as a pass is how it would go green over every PR.
    def test_when_the_gate_runs_then_it_refuses_and_names_the_ref(self):
        code, out, err = self.gate('--only', 'stale', '--changed-since', 'origin/nowhere')
        self.assertEqual(code, 2)
        self.assertIn('origin/nowhere', err)
        self.assertEqual(out, '')


if __name__ == '__main__':
    unittest.main()
