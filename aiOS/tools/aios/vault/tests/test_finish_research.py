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
        self.assertEqual(finish.ticket('research/123-attention-literature-pass'), '123')

    def test_an_open_item_branch_has_no_ticket_so_its_commits_carry_none(self):
        # A researcher working an open item names its branch after the item.
        self.assertEqual(finish.ticket('research/ae8de405-code-lifetime'), '')

    def test_a_branch_that_is_not_a_research_branch_is_refused(self):
        with self.assertRaises(finish.FinishError):
            finish.ticket('docs/124-command-levels')


class GitCase(unittest.TestCase):
    """A bare `origin` and a clone of it, with an effort note on the base branch that
    two research branches both serve. Merges are squashes.

    The base is configured as `trunk`, not the default `main`, so a test passes only if
    the finish reads `baseBranch` rather than assuming one."""

    BASE = 'trunk'
    AT_REPO_ROOT = False

    @property
    def notes(self) -> str:
        """The repo-relative notes folder: `docs/vault`, or `vault` at the repo root."""
        return self.vault.rel('vault')

    @property
    def EFFORT(self) -> str:
        return f'{self.notes}/efforts/works/board.md'

    def git(self, *args: str, cwd: pathlib.Path | None = None) -> str:
        return subprocess.run(['git', '-C', str(cwd or self.repo), *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        root = pathlib.Path(self._dir.name)
        origin, self.repo, self.scratch = root / 'origin.git', root / 'repo', root / 'scratch'
        subprocess.run(['git', 'init', '-q', '--bare', '-b', self.BASE, str(origin)],
                       check=True)
        subprocess.run(['git', 'clone', '-q', str(origin), str(self.repo)], check=True,
                       capture_output=True)
        config = {**DEFAULT_CONFIG, 'baseBranch': self.BASE,
                  'vaultAtRepoRoot': self.AT_REPO_ROOT}
        self.vault = Vault(config, repo_root=self.repo, aios_dir=self.repo / 'aiOS')
        self.git('config', 'user.email', 't@t')
        self.git('config', 'user.name', 't')
        self.write(self.EFFORT, 'up: []\nrelated: []')
        self.commit('base')
        self.git('push', '-q', 'origin', f'HEAD:{self.BASE}')
        for name in ('1-a', '2-b'):
            self.git('checkout', '-q', '-b', f'research/{name}', f'origin/{self.BASE}')
            self.write(f'{self.notes}/calendar/research/{name}.md',
                       'up: ["[[board]]"]\nrelated: []')
            self.commit(name)
            self.git('push', '-q', 'origin', f'research/{name}')
        self.git('checkout', '-q', '-b', 'docs/3-other', f'origin/{self.BASE}')
        self.git('commit', '-q', '--allow-empty', '-m', 'other')
        self.git('push', '-q', 'origin', 'docs/3-other')
        self.git('checkout', '-q', self.BASE)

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
        self.git('checkout', '-q', self.BASE)
        self.git('reset', '-q', '--hard', f'origin/{self.BASE}')
        self.git('merge', '-q', '--squash', f'origin/{branch}')
        self.commit(f'merge {branch}')
        self.git('push', '-q', 'origin', self.BASE)

    def prepare(self, branch: str, worktree: pathlib.Path) -> list:
        return finish.prepare(self.repo, branch, worktree, TODAY, vault=self.vault)

    def publish(self, branch: str, worktree: pathlib.Path, checks=()) -> str:
        return finish.publish(branch, worktree, checks=checks, vault=self.vault)

    def finish(self, branch: str) -> None:
        worktree = self.scratch / branch.replace('/', '-')
        self.prepare(branch, worktree)
        self.publish(branch, worktree)
        self.git('worktree', 'remove', '--force', str(worktree))

    def effort_on_base(self) -> str:
        self.git('fetch', '-q', 'origin')
        return self.git('show', f'origin/{self.BASE}:{self.EFFORT}')


class TestTheCommitScope(GitCase):
    """The finish commits under the branch's ticket, or under none for an open item's
    branch: `docs(ae8de405)` would read as a ticket that does not exist."""

    def subject(self, branch: str) -> str:
        self.git('fetch', '-q', 'origin')
        return self.git('log', '-1', '--format=%s', f'origin/{branch}')

    def test_a_ticket_branch_is_finished_under_its_ticket(self):
        self.finish('research/1-a')
        self.assertTrue(self.subject('research/1-a').startswith('docs(1): link the research'))

    def test_an_item_branch_is_finished_with_no_scope(self):
        branch = 'research/ae8de405-code-lifetime'
        self.git('checkout', '-q', '-b', branch, f'origin/{self.BASE}')
        self.write(f'{self.notes}/calendar/research/code-lifetime.md',
                   'up: ["[[board]]"]\nrelated: []')
        self.commit('note')
        self.git('push', '-q', 'origin', branch)
        self.git('checkout', '-q', self.BASE)
        self.finish(branch)
        self.assertTrue(self.subject(branch).startswith('docs: link the research'),
                        self.subject(branch))


class TestTheOpenBranches(GitCase):
    """Only a research branch whose note is not yet on the base is the librarian's."""

    def test_a_squash_merged_branch_is_no_longer_listed(self):
        self.squash_merge('research/1-a')
        self.assertEqual(finish.open_branches(self.repo, vault=self.vault), ['research/2-b'])


class TestTwoBranchesOnOneEffort(GitCase):
    """Both finished the same night, then merged one after the other."""

    def test_the_second_still_merges_after_the_first_once_it_is_finished_again(self):
        self.finish('research/1-a')
        self.finish('research/2-b')
        self.squash_merge('research/1-a')
        self.finish('research/2-b')
        self.squash_merge('research/2-b')
        effort = self.effort_on_base()
        self.assertIn('[[1-a]]', effort)
        self.assertIn('[[2-b]]', effort)


class TestAStaleWorktreeRegistration(GitCase):
    """A worktree folder deleted by hand stays registered. The finish re-adds its own path
    over that record without `worktree prune`, which drops every missing worktree's."""

    def test_the_finish_runs_again_over_its_own_deleted_folder(self):
        import shutil
        worktree = self.scratch / 'a'
        self.prepare('research/1-a', worktree)
        other = self.scratch / 'someone-elses'
        self.git('worktree', 'add', '-q', '--detach', str(other), f'origin/{self.BASE}')
        shutil.rmtree(worktree)
        shutil.rmtree(other)
        self.prepare('research/1-a', worktree)          # no "missing but already registered"
        self.assertIn(str(other), self.git('worktree', 'list', '--porcelain'),
                      'another worktree\'s record was pruned')


class TestARefusedRun(GitCase):
    def test_a_refusal_leaves_no_worktree_behind(self):
        self.write(f'{self.notes}/calendar/research/3-c.md', 'up: []\nrelated: []')
        self.git('checkout', '-q', '-b', 'research/3-c', f'origin/{self.BASE}')
        self.commit('3-c')
        self.git('push', '-q', 'origin', 'research/3-c')
        worktree = self.scratch / 'c'
        with self.assertRaises(finish.FinishError):
            self.prepare('research/3-c', worktree)
        self.assertNotIn(str(worktree), self.git('worktree', 'list'))

    def test_a_worktree_left_by_an_earlier_run_is_replaced(self):
        worktree = self.scratch / 'a'
        self.git('worktree', 'add', '-q', '--detach', str(worktree), f'origin/{self.BASE}')
        self.prepare('research/1-a', worktree)
        self.assertIn('[[1-a]]', (worktree / self.EFFORT).read_text())


class TestWhatTheFinishMayOverride(GitCase):
    """The base wins only where the finish wrote: the effort's lines and the wiki."""

    def test_a_branch_edit_the_base_also_changed_is_refused_not_dropped(self):
        term = f'{self.notes}/atlas/concepts/term.md'
        self.write(term, 'up: []\nrelated: []')
        self.commit('term')
        self.git('push', '-q', 'origin', self.BASE)
        self.git('checkout', '-q', '-b', 'research/4-d', f'origin/{self.BASE}')
        self.write(f'{self.notes}/calendar/research/4-d.md', 'up: ["[[board]]"]\nrelated: []')
        self.write(term, 'up: []\nrelated: ["[[4-d]]"]')
        self.commit('4-d')
        self.git('push', '-q', 'origin', 'research/4-d')
        self.git('checkout', '-q', self.BASE)
        self.write(term, 'up: []\nrelated: ["[[other]]"]')
        self.commit('base moves')
        self.git('push', '-q', 'origin', self.BASE)
        with self.assertRaises(finish.FinishError) as caught:
            self.prepare('research/4-d', self.scratch / 'd')
        self.assertIn('term.md', str(caught.exception))
        self.assertIn(f'the branch and {self.BASE} both changed', str(caught.exception))

    def test_a_quiet_night_pushes_nothing(self):
        self.finish('research/1-a')
        tip = self.git('rev-parse', 'origin/research/1-a')
        self.git('commit', '-q', '--allow-empty', '-m', 'the base moves on')
        self.git('push', '-q', 'origin', self.BASE)
        self.finish('research/1-a')
        self.git('fetch', '-q', 'origin')
        self.assertEqual(self.git('rev-parse', 'origin/research/1-a'), tip)


class TestABranchMergedElsewhere(GitCase):
    def other_clone_merges(self, branch: str) -> None:
        other = self.repo.parent / 'other'
        subprocess.run(['git', 'clone', '-q', str(self.repo.parent / 'origin.git'),
                        str(other)], check=True, capture_output=True)
        for args in (('config', 'user.email', 't@t'), ('config', 'user.name', 't'),
                     ('checkout', '-q', self.BASE),
                     ('merge', '-q', '--squash', f'origin/{branch}'),
                     ('commit', '-q', '-m', 'merged elsewhere'),
                     ('push', '-q', 'origin', self.BASE)):
            self.git(*args, cwd=other)

    def test_it_is_not_listed(self):
        self.other_clone_merges('research/1-a')
        self.assertEqual(finish.open_branches(self.repo, vault=self.vault), ['research/2-b'])

    def test_it_is_not_finished(self):
        self.other_clone_merges('research/1-a')
        with self.assertRaises(finish.FinishError) as caught:
            self.prepare('research/1-a', self.scratch / 'a')
        self.assertIn('already on', str(caught.exception))


class TestARefusedPublish(GitCase):
    def test_it_leaves_no_worktree_behind(self):
        worktree = self.scratch / 'a'
        self.prepare('research/1-a', worktree)
        with self.assertRaises(finish.FinishError):
            self.publish('research/1-a', worktree, checks=('missing-check.py',))
        self.assertNotIn(str(worktree), self.git('worktree', 'list'))

    def test_a_rejected_push_leaves_no_worktree_behind(self):
        worktree = self.scratch / 'a'
        self.prepare('research/1-a', worktree)
        self.git('checkout', '-q', 'research/1-a')
        self.git('commit', '-q', '--allow-empty', '-m', 'someone pushes meanwhile')
        self.git('push', '-q', 'origin', 'research/1-a')
        with self.assertRaises(subprocess.CalledProcessError):
            self.publish('research/1-a', worktree)
        self.assertNotIn(str(worktree), self.git('worktree', 'list'))


class TestAChangeOutsideTheVault(GitCase):
    """A publish pushes the vault and nothing else: a stray edit elsewhere is refused."""

    def test_it_is_refused_and_nothing_is_pushed(self):
        worktree = self.scratch / 'a'
        self.prepare('research/1-a', worktree)
        tip = self.git('rev-parse', 'origin/research/1-a')
        (worktree / 'README.md').write_text('stray\n')
        with self.assertRaises(finish.FinishError) as caught:
            self.publish('research/1-a', worktree)
        self.assertIn('changes outside', str(caught.exception))
        self.git('fetch', '-q', 'origin')
        self.assertEqual(self.git('rev-parse', 'origin/research/1-a'), tip)


class TestAVaultAtTheRepoRoot(GitCase):
    """The same finish where the vault is the repo root: notes under `vault/`, the wiki
    under `wiki/`, and nothing hard-wired to a `docs/` folder."""

    AT_REPO_ROOT = True

    def test_the_effort_is_linked_and_pushed(self):
        self.finish('research/1-a')
        self.squash_merge('research/1-a')
        self.assertEqual(self.EFFORT, 'vault/efforts/works/board.md')
        self.assertIn('[[1-a]]', self.effort_on_base())

    def test_a_squash_merged_branch_is_no_longer_listed(self):
        self.squash_merge('research/1-a')
        self.assertEqual(finish.open_branches(self.repo, vault=self.vault), ['research/2-b'])

    def test_a_change_outside_the_vault_is_refused(self):
        worktree = self.scratch / 'a'
        self.prepare('research/1-a', worktree)
        (worktree / 'README.md').write_text('stray\n')
        with self.assertRaises(finish.FinishError):
            self.publish('research/1-a', worktree)


if __name__ == '__main__':
    unittest.main()
