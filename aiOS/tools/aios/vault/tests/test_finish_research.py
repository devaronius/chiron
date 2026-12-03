"""finish_research: what the librarian adds to a researcher's branch so it can merge.

A researcher writes one note and never compiles the wiki, so its branch arrives with an
orphan and wiki drift, and CI blocks both. The librarian finishes it: the effort the note
names in `up:` gains a link back, and the wiki entry is compiled. These tests pin the
deterministic half, the backlink and which branches are still open.
"""
from __future__ import annotations

import pathlib
import subprocess
import sys
import tempfile
import unittest
from datetime import date

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault import finish_research as finish  # noqa: E402
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault, load_notes  # noqa: E402
from aios.vault.vault_lint import check_orphans  # noqa: E402

BODY = 'A body long enough to pass the empty-note check, and then some more.\n'
TODAY = date(2026, 11, 9)


class BacklinkCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        repo = pathlib.Path(self._dir.name)
        self.vault = Vault(DEFAULT_CONFIG, repo_root=repo, aios_dir=repo / 'aiOS')

    def write(self, relative: str, up: str = '[]', related: str = '[]',
              body: str = BODY) -> pathlib.Path:
        path = self.vault.source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'---\nup: {up}\ntags: []\nrelated: {related}\n'
                        f'created: 2026-11-07\nupdated: 2026-11-07\n---\n\n{body}')
        return path

    def research(self, up: str = '["[[board]]"]') -> pathlib.Path:
        return self.write('calendar/research/attention.md', up=up)


class TestTheBacklink(BacklinkCase):
    def test_the_effort_named_in_up_gains_the_note_in_related(self):
        effort = self.write('efforts/works/board.md', related='["[[claim]]"]')
        changed = finish.backlink(self.research(), self.vault, TODAY)
        self.assertEqual(changed, [effort])
        self.assertIn('related: ["[[claim]]", "[[attention]]"]', effort.read_text())

    def test_the_effort_records_the_day_it_changed(self):
        effort = self.write('efforts/works/board.md')
        finish.backlink(self.research(), self.vault, TODAY)
        self.assertIn('updated: 2026-11-09', effort.read_text())

    def test_the_note_is_no_longer_an_orphan(self):
        self.write('efforts/works/board.md')
        finish.backlink(self.research(), self.vault, TODAY)
        orphans = check_orphans(load_notes(self.vault.source), set())
        self.assertFalse([o for o in orphans if 'attention' in o], orphans)

    def test_an_effort_that_already_links_the_note_is_left_alone(self):
        effort = self.write('efforts/works/board.md', body=f'See [[attention]].\n{BODY}')
        before = effort.read_text()
        self.assertEqual(finish.backlink(self.research(), self.vault, TODAY), [])
        self.assertEqual(effort.read_text(), before)

    def test_a_note_with_no_up_is_refused_rather_than_guessed(self):
        with self.assertRaises(finish.FinishError) as caught:
            finish.backlink(self.research(up='[]'), self.vault, TODAY)
        self.assertIn('names no effort in `up:`', str(caught.exception))

    def test_an_up_that_names_no_note_is_refused(self):
        with self.assertRaises(finish.FinishError) as caught:
            finish.backlink(self.research(), self.vault, TODAY)
        self.assertIn("'board' is not a note", str(caught.exception))

    def test_a_related_list_it_cannot_edit_in_place_is_refused(self):
        self.write('efforts/works/board.md', related='\n  - "[[claim]]"')
        with self.assertRaises(finish.FinishError) as caught:
            finish.backlink(self.research(), self.vault, TODAY)
        self.assertIn('no one-line `related:`', str(caught.exception))


class TestTheBranch(unittest.TestCase):
    def test_the_ticket_comes_from_the_branch_name(self):
        self.assertEqual(finish.ticket('research/49389-attention-literature-pass'), '49389')

    def test_an_open_item_branch_has_no_ticket_so_its_commits_carry_none(self):
        # A researcher working an open item names its branch after the item (#48064).
        self.assertEqual(finish.ticket('research/ae8de405-code-lifetime'), '')

    def test_a_branch_that_is_not_a_research_branch_is_refused(self):
        with self.assertRaises(finish.FinishError):
            finish.ticket('docs/49387-command-levels')


class GitCase(unittest.TestCase):
    """A bare `origin` and a clone of it, with an effort note on development that
    two research branches both serve. Merges are squashes, as this repo's are."""

    EFFORT = 'docs/vault/efforts/works/board.md'

    def git(self, *args: str, cwd: pathlib.Path | None = None) -> str:
        return subprocess.run(['git', '-C', str(cwd or self.repo), *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        root = pathlib.Path(self._dir.name)
        origin, self.repo, self.scratch = root / 'origin.git', root / 'repo', root / 'scratch'
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'development', str(origin)],
                       check=True)
        subprocess.run(['git', 'clone', '-q', str(origin), str(self.repo)], check=True,
                       capture_output=True)
        self.git('config', 'user.email', 't@t')
        self.git('config', 'user.name', 't')
        self.write(self.EFFORT, 'up: []\nrelated: []')
        self.commit('base')
        self.git('push', '-q', 'origin', 'HEAD:development')
        for name in ('1-a', '2-b'):
            self.git('checkout', '-q', '-b', f'research/{name}', 'origin/development')
            self.write(f'docs/vault/calendar/research/{name}.md',
                       'up: ["[[board]]"]\nrelated: []')
            self.commit(name)
            self.git('push', '-q', 'origin', f'research/{name}')
        self.git('checkout', '-q', '-b', 'docs/3-other', 'origin/development')
        self.git('commit', '-q', '--allow-empty', '-m', 'other')
        self.git('push', '-q', 'origin', 'docs/3-other')
        self.git('checkout', '-q', 'development')

    def write(self, rel: str, frontmatter: str) -> None:
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'---\n{frontmatter}\ncreated: 2026-11-07\n'
                        f'updated: 2026-11-07\n---\n\n{BODY}')

    def commit(self, message: str) -> None:
        self.git('add', '-A')
        self.git('commit', '-q', '-m', message)

    def squash_merge(self, branch: str) -> None:
        self.git('fetch', '-q', 'origin')
        self.git('checkout', '-q', 'development')
        self.git('reset', '-q', '--hard', 'origin/development')
        self.git('merge', '-q', '--squash', f'origin/{branch}')
        self.commit(f'merge {branch}')
        self.git('push', '-q', 'origin', 'development')

    def finish(self, branch: str) -> None:
        worktree = self.scratch / branch.replace('/', '-')
        finish.prepare(self.repo, branch, worktree, TODAY)
        finish.publish(branch, worktree, checks=())
        self.git('worktree', 'remove', '--force', str(worktree))

    def effort_on_development(self) -> str:
        self.git('fetch', '-q', 'origin')
        return self.git('show', f'origin/development:{self.EFFORT}')


class TestTheCommitScope(GitCase):
    """The finish commits under the branch's ticket, or under none for an open item's
    branch: `docs(ae8de405)` would read as a ticket that does not exist (#48064)."""

    def subject(self, branch: str) -> str:
        self.git('fetch', '-q', 'origin')
        return self.git('log', '-1', '--format=%s', f'origin/{branch}')

    def test_a_ticket_branch_is_finished_under_its_ticket(self):
        self.finish('research/1-a')
        self.assertTrue(self.subject('research/1-a').startswith('docs(1): link the research'))

    def test_an_item_branch_is_finished_with_no_scope(self):
        branch = 'research/ae8de405-code-lifetime'
        self.git('checkout', '-q', '-b', branch, 'origin/development')
        self.write('docs/vault/calendar/research/code-lifetime.md',
                   'up: ["[[board]]"]\nrelated: []')
        self.commit('note')
        self.git('push', '-q', 'origin', branch)
        self.git('checkout', '-q', 'development')
        self.finish(branch)
        self.assertTrue(self.subject(branch).startswith('docs: link the research'),
                        self.subject(branch))


class TestTheOpenBranches(GitCase):
    """Only a research branch whose note is not yet on development is the librarian's."""

    def test_a_squash_merged_branch_is_no_longer_listed(self):
        self.squash_merge('research/1-a')
        self.assertEqual(finish.open_branches(self.repo), ['research/2-b'])


class TestTwoBranchesOnOneEffort(GitCase):
    """Both finished the same night, then merged one after the other."""

    def test_the_second_still_merges_after_the_first_once_it_is_finished_again(self):
        self.finish('research/1-a')
        self.finish('research/2-b')
        self.squash_merge('research/1-a')
        self.finish('research/2-b')
        self.squash_merge('research/2-b')
        effort = self.effort_on_development()
        self.assertIn('[[1-a]]', effort)
        self.assertIn('[[2-b]]', effort)


class TestARefusedRun(GitCase):
    def test_a_refusal_leaves_no_worktree_behind(self):
        self.write('docs/vault/calendar/research/3-c.md', 'up: []\nrelated: []')
        self.git('checkout', '-q', '-b', 'research/3-c', 'origin/development')
        self.commit('3-c')
        self.git('push', '-q', 'origin', 'research/3-c')
        worktree = self.scratch / 'c'
        with self.assertRaises(finish.FinishError):
            finish.prepare(self.repo, 'research/3-c', worktree, TODAY)
        self.assertNotIn(str(worktree), self.git('worktree', 'list'))

    def test_a_worktree_left_by_an_earlier_run_is_replaced(self):
        worktree = self.scratch / 'a'
        self.git('worktree', 'add', '-q', '--detach', str(worktree), 'origin/development')
        finish.prepare(self.repo, 'research/1-a', worktree, TODAY)
        self.assertIn('[[1-a]]', (worktree / self.EFFORT).read_text())


class TestWhatTheFinishMayOverride(GitCase):
    """Development wins only where the finish wrote: the effort's lines and the wiki."""

    def test_a_branch_edit_development_also_changed_is_refused_not_dropped(self):
        self.write('docs/vault/atlas/concepts/term.md', 'up: []\nrelated: []')
        self.commit('term')
        self.git('push', '-q', 'origin', 'development')
        self.git('checkout', '-q', '-b', 'research/4-d', 'origin/development')
        self.write('docs/vault/calendar/research/4-d.md', 'up: ["[[board]]"]\nrelated: []')
        self.write('docs/vault/atlas/concepts/term.md', 'up: []\nrelated: ["[[4-d]]"]')
        self.commit('4-d')
        self.git('push', '-q', 'origin', 'research/4-d')
        self.git('checkout', '-q', 'development')
        self.write('docs/vault/atlas/concepts/term.md', 'up: []\nrelated: ["[[other]]"]')
        self.commit('dev moves')
        self.git('push', '-q', 'origin', 'development')
        with self.assertRaises(finish.FinishError) as caught:
            finish.prepare(self.repo, 'research/4-d', self.scratch / 'd', TODAY)
        self.assertIn('term.md', str(caught.exception))

    def test_a_quiet_night_pushes_nothing(self):
        self.finish('research/1-a')
        tip = self.git('rev-parse', 'origin/research/1-a')
        self.git('commit', '-q', '--allow-empty', '-m', 'development moves on')
        self.git('push', '-q', 'origin', 'development')
        self.finish('research/1-a')
        self.git('fetch', '-q', 'origin')
        self.assertEqual(self.git('rev-parse', 'origin/research/1-a'), tip)


class TestABranchMergedElsewhere(GitCase):
    def other_clone_merges(self, branch: str) -> None:
        other = self.repo.parent / 'other'
        subprocess.run(['git', 'clone', '-q', str(self.repo.parent / 'origin.git'),
                        str(other)], check=True, capture_output=True)
        for args in (('config', 'user.email', 't@t'), ('config', 'user.name', 't'),
                     ('checkout', '-q', 'development'),
                     ('merge', '-q', '--squash', f'origin/{branch}'),
                     ('commit', '-q', '-m', 'merged elsewhere'),
                     ('push', '-q', 'origin', 'development')):
            self.git(*args, cwd=other)

    def test_it_is_not_listed(self):
        self.other_clone_merges('research/1-a')
        self.assertEqual(finish.open_branches(self.repo), ['research/2-b'])

    def test_it_is_not_finished(self):
        self.other_clone_merges('research/1-a')
        with self.assertRaises(finish.FinishError) as caught:
            finish.prepare(self.repo, 'research/1-a', self.scratch / 'a', TODAY)
        self.assertIn('already on', str(caught.exception))


class TestARefusedPublish(GitCase):
    def test_it_leaves_no_worktree_behind(self):
        worktree = self.scratch / 'a'
        finish.prepare(self.repo, 'research/1-a', worktree, TODAY)
        with self.assertRaises(finish.FinishError):
            finish.publish('research/1-a', worktree, checks=('missing-check.py',))
        self.assertNotIn(str(worktree), self.git('worktree', 'list'))

    def test_a_rejected_push_leaves_no_worktree_behind(self):
        worktree = self.scratch / 'a'
        finish.prepare(self.repo, 'research/1-a', worktree, TODAY)
        self.git('checkout', '-q', 'research/1-a')
        self.git('commit', '-q', '--allow-empty', '-m', 'someone pushes meanwhile')
        self.git('push', '-q', 'origin', 'research/1-a')
        with self.assertRaises(subprocess.CalledProcessError):
            finish.publish('research/1-a', worktree, checks=())
        self.assertNotIn(str(worktree), self.git('worktree', 'list'))


if __name__ == '__main__':
    unittest.main()
