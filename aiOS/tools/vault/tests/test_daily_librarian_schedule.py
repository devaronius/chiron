"""The daily-librarian schedule's step 0, run — not read.

Three review rounds each found a hole in step 0 by reading it. The block is lifted from
`aiOS/schedules/daily-librarian.md` and executed against throwaway repositories, so the
schedule's own lines are what is tested, not a copy of them.
"""
from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[4]
SCHEDULE = REPO_ROOT / 'aiOS' / 'schedules' / 'daily-librarian.md'


def git(*args, cwd):
    return subprocess.run(('git',) + args, cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


def step0_block() -> str:
    step = re.search(r'^0\. \*\*Sync the checkout\.\*\*.*?(?=^1\. )', SCHEDULE.read_text(),
                     re.M | re.S)
    assert step, 'no step 0 in the schedule'
    blocks = re.findall(r'```bash\n(.*?)```', step.group(0), re.S)
    assert len(blocks) == 1, 'step 0 must carry exactly one bash block'
    return blocks[0]


class Step0(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix='librarian-step0-')).resolve()
        origin = self.tmp / 'origin.git'
        self.main = self.tmp / 'main'
        git('init', '-q', '--bare', '-b', 'development', str(origin), cwd=self.tmp)
        git('clone', '-q', str(origin), str(self.main), cwd=self.tmp)
        git('config', 'user.email', 't@example.com', cwd=self.main)
        git('config', 'user.name', 't', cwd=self.main)
        (self.main / 'a.txt').write_text('one\n')
        # Step 0 reads its base branch from the config, with git and sed alone: a
        # scheduler's `python3` may be older than the tools need.
        (self.main / 'aiOS').mkdir()
        (self.main / 'aiOS' / 'aios.config.toml').write_text('baseBranch = "development"\n')
        git('add', '.', cwd=self.main)
        git('commit', '-q', '-m', 'one', cwd=self.main)
        git('push', '-q', 'origin', 'development', cwd=self.main)
        self.wt = self.tmp / 'wt'
        git('worktree', 'add', '-q', '-b', 'thread', str(self.wt), cwd=self.main)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def advance_origin(self):
        (self.main / 'a.txt').write_text('two\n')
        git('commit', '-qam', 'two', cwd=self.main)
        git('push', '-q', 'origin', 'development', cwd=self.main)
        return git('rev-parse', 'HEAD', cwd=self.main)

    def advance_origin_from_elsewhere(self):
        other = self.tmp / 'other'
        git('clone', '-q', str(self.tmp / 'origin.git'), str(other), cwd=self.tmp)
        git('config', 'user.email', 't@example.com', cwd=other)
        git('config', 'user.name', 't', cwd=other)
        (other / 'c.txt').write_text('merged\n')
        git('add', '.', cwd=other)
        git('commit', '-q', '-m', 'merged', cwd=other)
        git('push', '-q', 'origin', 'development', cwd=other)
        return git('rev-parse', 'HEAD', cwd=other)

    def run_block(self, repo, cwd=None, set_repo=True):
        env = {'REPO': str(repo)} if set_repo else {}
        out = subprocess.run(['bash', '-c', step0_block()], cwd=cwd or repo,
                             env={**env, 'PATH': '/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin',
                                  'HOME': str(self.tmp)},
                             capture_output=True, text=True)
        return out.returncode, out.stdout.strip()

    def test_main_checkout_on_development_moves_to_latest_from_a_subdirectory(self):
        (self.main / 'sub').mkdir()
        head = self.advance_origin_from_elsewhere()
        code, out = self.run_block(self.main, cwd=self.main / 'sub')
        self.assertEqual((code, out), (0, 'synced'))
        self.assertEqual(git('rev-parse', 'HEAD', cwd=self.main), head)
        self.assertEqual(git('branch', '--show-current', cwd=self.main), 'development')

    def test_main_checkout_on_another_branch_pauses_and_stays_put(self):
        git('switch', '-q', '-c', 'someone', cwd=self.main)
        self.advance_origin_from_elsewhere()
        code, out = self.run_block(self.main)
        self.assertEqual((code, out), (0, 'paused'))
        self.assertEqual(git('branch', '--show-current', cwd=self.main), 'someone')

    def test_main_checkout_ahead_of_origin_pauses(self):
        git('config', 'user.email', 't@example.com', cwd=self.main)
        (self.main / 'a.txt').write_text('local\n')
        git('commit', '-qam', 'local', cwd=self.main)
        before = git('rev-parse', 'HEAD', cwd=self.main)
        self.advance_origin_from_elsewhere()
        code, out = self.run_block(self.main)
        self.assertEqual((code, out), (0, 'paused'))
        self.assertEqual(git('rev-parse', 'HEAD', cwd=self.main), before)

    def test_main_checkout_ahead_with_origin_unmoved_pauses(self):
        git('config', 'user.email', 't@example.com', cwd=self.main)
        (self.main / 'a.txt').write_text('local\n')
        git('commit', '-qam', 'local', cwd=self.main)
        before = git('rev-parse', 'HEAD', cwd=self.main)
        code, out = self.run_block(self.main)
        self.assertEqual((code, out), (0, 'paused'))
        self.assertEqual(git('rev-parse', 'HEAD', cwd=self.main), before)

    def test_clean_worktree_behind_origin_is_detached_onto_it(self):
        head = self.advance_origin()
        code, out = self.run_block(self.wt)
        self.assertEqual((code, out), (0, 'synced'))
        self.assertEqual(git('rev-parse', 'HEAD', cwd=self.wt), head)
        self.assertEqual(git('branch', '--show-current', cwd=self.wt), '')

    def test_dirty_worktree_pauses_and_changes_nothing(self):
        self.advance_origin()
        (self.wt / 'a.txt').write_text('mine\n')
        before = git('rev-parse', 'HEAD', cwd=self.wt)
        code, out = self.run_block(self.wt)
        self.assertEqual((code, out), (0, 'paused'))
        self.assertEqual(git('rev-parse', 'HEAD', cwd=self.wt), before)
        self.assertEqual((self.wt / 'a.txt').read_text(), 'mine\n')

    def kept_branches(self):
        return git('branch', '--list', 'librarian/*', '--format=%(refname:short)',
                   cwd=self.main).split()

    def test_an_unreviewed_sweep_is_kept_on_a_branch_and_the_next_one_runs(self):
        (self.main / 'gone.txt').write_text('x\n')
        git('add', '.', cwd=self.main)
        git('commit', '-q', '-m', 'gone', cwd=self.main)
        git('push', '-q', 'origin', 'development', cwd=self.main)
        self.assertEqual(self.run_block(self.wt), (0, 'synced'))
        (self.wt / 'a.txt').write_text('swept\n')
        (self.wt / 'new note.txt').write_text('new\n')
        (self.wt / 'gone.txt').unlink()
        head = self.advance_origin()
        code, out = self.run_block(self.wt)
        [kept] = self.kept_branches()
        self.assertEqual((code, out), (0, f'kept {kept}\nsynced'))
        self.assertEqual(git('rev-parse', 'HEAD', cwd=self.wt), head)
        self.assertEqual(git('branch', '--show-current', cwd=self.wt), '')
        self.assertEqual(git('status', '--porcelain', cwd=self.wt), '')
        self.assertEqual(git('show', f'{kept}:a.txt', cwd=self.wt), 'swept')
        self.assertEqual(git('show', f'{kept}:new note.txt', cwd=self.wt), 'new')
        self.assertNotIn('gone.txt', git('ls-tree', '--name-only', kept, cwd=self.wt))

    def test_a_dirty_main_checkout_pauses_and_changes_nothing(self):
        for detach in (False, True):
            with self.subTest(detached=detach):
                if detach:
                    git('switch', '-q', '--detach', cwd=self.main)
                (self.main / 'a.txt').write_text('mine\n')
                self.assertEqual(self.run_block(self.main), (0, 'paused'))
                self.assertEqual((self.main / 'a.txt').read_text(), 'mine\n')
                self.assertEqual(self.kept_branches(), [])

    def test_a_merge_or_rebase_in_progress_pauses_and_changes_nothing(self):
        git('switch', '-q', '-c', 'side', cwd=self.wt)
        (self.wt / 'a.txt').write_text('side\n')
        git('commit', '-qam', 'side', cwd=self.wt)
        self.advance_origin()
        for command in (('merge', 'side'), ('cherry-pick', 'side'),
                        ('rebase', 'origin/development', 'side')):
            with self.subTest(command=command[0]):
                git('switch', '-q', '--detach', 'origin/development', cwd=self.wt)
                stopped = subprocess.run(('git',) + command, cwd=self.wt, capture_output=True)
                self.assertNotEqual(stopped.returncode, 0, 'the setup must conflict')
                before = git('status', '--porcelain', cwd=self.wt)
                self.assertEqual(self.run_block(self.wt), (0, 'paused'))
                self.assertEqual(git('status', '--porcelain', cwd=self.wt), before)
                self.assertEqual(self.kept_branches(), [])
                git(command[0], '--abort', cwd=self.wt)

    def test_leftovers_that_cannot_be_kept_stop_the_run_and_stay(self):
        git('switch', '-q', '--detach', cwd=self.wt)
        (self.wt / 'a.txt').write_text('swept\n')
        git('branch', 'librarian', cwd=self.main)   # blocks every `librarian/...` branch name
        code, out = self.run_block(self.wt)
        self.assertNotEqual(code, 0)
        self.assertNotIn('synced', out)
        self.assertEqual((self.wt / 'a.txt').read_text(), 'swept\n')

    def test_detached_commit_origin_lacks_pauses(self):
        git('switch', '-q', '--detach', cwd=self.wt)
        (self.wt / 'a.txt').write_text('mine\n')
        git('config', 'user.email', 't@example.com', cwd=self.wt)
        git('config', 'user.name', 't', cwd=self.wt)
        git('commit', '-qam', 'unpushed', cwd=self.wt)
        before = git('rev-parse', 'HEAD', cwd=self.wt)
        code, out = self.run_block(self.wt)
        self.assertEqual((code, out), (0, 'paused'))
        self.assertEqual(git('rev-parse', 'HEAD', cwd=self.wt), before)

    def test_branch_a_reviewer_merged_does_not_block(self):
        git('config', 'user.email', 't@example.com', cwd=self.wt)
        git('config', 'user.name', 't', cwd=self.wt)
        (self.wt / 'b.txt').write_text('review\n')
        git('add', '.', cwd=self.wt)
        git('commit', '-q', '-m', 'review', cwd=self.wt)
        (self.main / 'b.txt').write_text('review\n')   # the squash-merge: same content, new commit
        git('add', '.', cwd=self.main)
        git('commit', '-q', '-m', 'squash', cwd=self.main)
        git('push', '-q', 'origin', 'development', cwd=self.main)
        head = git('rev-parse', 'HEAD', cwd=self.main)
        code, out = self.run_block(self.wt)
        self.assertEqual((code, out), (0, 'synced'))
        self.assertEqual(git('rev-parse', 'HEAD', cwd=self.wt), head)

    def test_unset_repo_resolves_from_the_working_directory(self):
        (self.wt / 'a.txt').write_text('mine\n')
        code, out = self.run_block(self.wt, set_repo=False)
        self.assertEqual((code, out), (0, 'paused'))

    def test_unset_repo_outside_a_repository_stops(self):
        code, out = self.run_block(self.tmp, set_repo=False)
        self.assertNotEqual(code, 0)
        self.assertNotIn(out, ('paused', 'synced'))

    def test_repo_path_with_a_space_still_syncs(self):
        spaced = self.tmp / 'my wt'
        git('worktree', 'add', '-q', '-b', 'spaced', str(spaced), cwd=self.main)
        self.advance_origin()
        code, out = self.run_block(spaced)
        self.assertEqual((code, out), (0, 'synced'))

    def test_a_vault_with_no_base_branch_set_falls_back_to_main(self):
        (self.main / 'aiOS' / 'aios.config.toml').write_text('vaultDir = "docs"\n')
        git('commit', '-qam', 'no base branch', cwd=self.main)
        git('push', '-q', 'origin', 'development', cwd=self.main)
        code, _ = self.run_block(self.main)
        self.assertNotEqual(code, 0, 'origin has no main, so the fetch must fail loudly')

    def test_failed_fetch_stops_with_a_non_zero_exit(self):
        git('remote', 'set-url', 'origin', str(self.tmp / 'gone.git'), cwd=self.main)
        code, _ = self.run_block(self.wt)
        self.assertNotEqual(code, 0)


if __name__ == '__main__':
    unittest.main()
