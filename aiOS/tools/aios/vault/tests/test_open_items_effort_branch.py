#!/usr/bin/env python3
"""Tests for an effort note marked with its effort branch — `[branch:: effort/<slug>]`.

While an effort runs on its own branch, that branch's copy of the note is authoritative
(#126). A checkout that does not build on the branch reads the note's items from it; a
blocker the note carries releases a waiter elsewhere only once the note reads done on
the waiter's own branch; and the ledger's redraw leaves the base branch's copy alone.

Run: python3 -m unittest discover -s aiOS/tools/aios/vault/tests -p test_open_items_effort_branch.py
"""
from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))   # aiOS/tools

from aios.vault.open_items import flow as flow_module, graph  # noqa: E402
from aios.vault.open_items.flow import flow_json, frontier, redraw_graphs, render_flow  # noqa: E402
from aios.vault.open_items.items import is_ready, scan  # noqa: E402
from aios.vault.open_items.ledger import lane_json, render_lane  # noqa: E402

TODAY = dt.date(2026, 12, 15)
SELF = 'stefan'
NOTE = 'efforts/works/conn.md'
PLAN = 'efforts/works/plan.md'
BRANCH = 'effort/conn'
BUILD = ('- [{box}] Build the retry. Tracked as [#50001](https://x/50001). '
         '[status:: {status}] [assignee:: stefan] [raised:: 2026-12-01] [due:: 2026-12-10]')
NEXT = ('- [ ] Ship the retry banner [after:: {after}] [status:: open] '
        '[assignee:: stefan] [raised:: 2026-12-01]')
WAIT = ('- [ ] Wire the banner copy [blocked-by:: #50001] [status:: open] '
        '[assignee:: stefan] [raised:: 2026-12-01]')
BUILD_ID = '457f4400'   # item_id of the build item's description


def conn(done: bool, *extra: str, marker: str = f'[branch:: {BRANCH}]') -> str:
    build = BUILD.format(box='x' if done else ' ', status='done' if done else 'open')
    return ('---\nstatus: active\n---\n\n# Connectivity\n\n' + marker + '\n\n'
            '## Open items\n\n' + '\n'.join((build, *extra)) + '\n')


def plan() -> str:
    return '---\nstatus: active\n---\n\n# Plan\n\n## Open items\n\n' + WAIT + '\n'


class Repo:
    """A vault in a subdirectory of a git repo whose base branch is `main`."""

    def __init__(self, root: pathlib.Path):
        self.root = root
        self.source = root / 'docs' / 'vault'
        (self.source / 'efforts' / 'works').mkdir(parents=True)
        self.git('init', '-q', '-b', 'main')

    def git(self, *args: str) -> str:
        env = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
               'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
        return subprocess.run(['git', '-c', 'commit.gpgsign=false', *args], cwd=self.root,
                              env=env, check=True, capture_output=True, text=True).stdout

    def commit(self, **notes: str) -> None:
        for rel, text in notes.items():
            (self.source / rel).write_text(text, encoding='utf-8')
        self.git('add', '.')
        self.git('commit', '-q', '-m', 'x')

    def items(self, ref: str | None = None):
        return scan(TODAY, self.source, ref=ref, base='main')


class EffortRepo(unittest.TestCase):
    """main carries the marked note with the build open; the effort branch has it done."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Repo(pathlib.Path(tmp.name))
        self.repo.commit(**{NOTE: conn(False), PLAN: plan()})
        self.repo.git('checkout', '-q', '-b', BRANCH)
        self.repo.commit(**{NOTE: conn(True)})
        self.repo.git('checkout', '-q', 'main')

    def build(self, items):
        return next(i for i in items if i.desc.startswith('Build the retry'))


class ReadFromTheEffortBranch(EffortRepo):
    """E1: off the branch, a marked note reads as it stands on the branch."""

    def test_on_the_base_the_note_reads_from_the_effort_branch(self):
        build = self.build(self.repo.items())
        self.assertEqual((build.status, build.read_from), ('done', BRANCH))

    def test_an_item_done_on_the_branch_is_not_ripe(self):
        # 50718-AC1: overdue and open on main, done on the branch.
        digest = render_lane(self.repo.items(), 'mine', TODAY, False,
                             self_handle=SELF, me=SELF)
        self.assertNotIn('Build the retry', digest)

    def test_a_committed_read_follows_the_branch_too(self):
        build = self.build(self.repo.items(ref='main'))
        self.assertEqual((build.status, build.read_from), ('done', BRANCH))

    def test_on_the_effort_branch_the_checkout_is_read(self):
        self.repo.git('checkout', '-q', BRANCH)
        (self.repo.source / NOTE).write_text(conn(False), encoding='utf-8')   # uncommitted
        build = self.build(self.repo.items())
        self.assertEqual((build.status, build.read_from), ('open', ''))

    def test_a_ticket_branch_behind_the_effort_tip_reads_its_checkout(self):
        # A ticket PR redraws the note's flow in its own diff (E6), so it must read its own
        # copy even after the effort branch moved on without it.
        self.repo.git('checkout', '-q', '-b', 'feat/banner', BRANCH)
        self.repo.git('checkout', '-q', BRANCH)
        self.repo.commit(**{'other.md': 'moved on\n'})
        self.repo.git('checkout', '-q', 'feat/banner')
        (self.repo.source / NOTE).write_text(conn(False), encoding='utf-8')
        self.assertEqual(self.build(self.repo.items()).read_from, '')

    def test_a_ticket_branch_of_an_effort_started_with_an_empty_commit_reads_its_own_copy(self):
        # An effort starts with a commit of its own (#140), so a ticket branch cut from it
        # shares a commit the base lacks even before any work reaches the effort.
        self.repo.git('branch', '-q', '-f', BRANCH, 'main')
        self.repo.git('checkout', '-q', BRANCH)
        self.repo.git('commit', '-q', '--allow-empty', '-m', f'start {BRANCH}')
        self.repo.git('checkout', '-q', '-b', 'feat/banner')
        self.repo.commit(**{NOTE: conn(True)})
        self.repo.git('checkout', '-q', 'main')
        build = self.build(self.repo.items(ref='feat/banner'))
        self.assertEqual((build.status, build.read_from, build.away), ('done', '', False))

    def test_an_effort_without_a_commit_of_its_own_is_named_on_stderr(self):
        # Git cannot tell its ticket branches from any branch of the base (#140).
        self.repo.git('branch', '-q', '-f', BRANCH, 'main')
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.repo.items()
        self.assertIn(f'{BRANCH} has no commit of its own', err.getvalue())
        self.assertIn('--allow-empty', err.getvalue())
        # A branch that takes only pull requests refuses that push later (#146).
        self.assertIn('before its first push', err.getvalue())
        self.assertIn('first ticket pull request merged into it', err.getvalue())
        self.assertIn('once rebased onto it', err.getvalue())

    def test_an_effort_merged_into_the_base_is_told_to_drop_its_marker(self):
        # Merged into the base, the effort's tip is a base commit again, as a fresh one's is,
        # and the note still carries the marker. Git cannot tell the two apart, so the
        # warning names both cases (#148).
        for how in ('--no-ff', '--ff-only'):
            with self.subTest(merge=how):
                start = self.repo.git('rev-parse', 'HEAD').strip()
                self.repo.git('merge', '-q', how, '-m', f'ship {BRANCH}', BRANCH)
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    self.repo.items()
                self.repo.git('reset', '-q', '--hard', start)
                self.assertIn('has merged into the base', err.getvalue())
                self.assertIn('remove its [branch::] marker', err.getvalue())

    def test_the_side_panel_on_a_ticket_branch_behind_the_effort_shows_its_own_copy(self):
        # `--serve` re-scans per poll; without the base it read the effort tip (#142).
        self.repo.git('checkout', '-q', '-b', 'feat/banner', BRANCH)
        self.repo.commit(**{NOTE: conn(False)})
        self.repo.git('checkout', '-q', BRANCH)
        self.repo.commit(**{'other.md': 'moved on\n'})
        self.repo.git('checkout', '-q', 'feat/banner')
        with mock.patch.object(flow_module, 'read_claims', return_value={}):   # not this machine's
            flow = flow_json('conn', self.repo.source, self_handle=SELF, base='main')
        self.assertEqual([i['id'] for i in flow['frontier']], [BUILD_ID])

    def test_the_remote_branch_wins_over_a_stale_local_one(self):
        self.repo.git('update-ref', f'refs/remotes/origin/{BRANCH}', BRANCH)
        self.repo.git('branch', '-q', '-f', BRANCH, 'main')   # local behind: build open
        build = self.build(self.repo.items())
        self.assertEqual((build.status, build.read_from), ('done', f'origin/{BRANCH}'))

    def test_a_local_branch_ahead_of_the_remote_wins(self):
        # Commits not pushed yet are the newest copy there is.
        self.repo.git('update-ref', f'refs/remotes/origin/{BRANCH}', 'main')
        build = self.build(self.repo.items())
        self.assertEqual((build.status, build.read_from), ('done', BRANCH))

    def test_a_branch_git_does_not_know_keeps_the_checkout_and_says_so(self):
        self.repo.git('branch', '-q', '-D', BRANCH)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            build = self.build(self.repo.items())
        self.assertEqual((build.status, build.read_from), ('open', ''))
        self.assertIn(BRANCH, err.getvalue())

    def test_a_backticked_marker_marks_nothing(self):
        # A note that writes *about* the marker is no effort on a branch.
        self.repo.commit(**{NOTE: conn(False, marker=f'Carries `[branch:: {BRANCH}]`.')})
        self.assertEqual(self.build(self.repo.items()).read_from, '')

    def test_a_marker_outside_efforts_marks_nothing(self):
        self.repo.commit(**{'idea.md': conn(False).replace('Build the retry', 'Idea')})
        idea = next(i for i in self.repo.items() if i.desc.startswith('Idea'))
        self.assertEqual(idea.read_from, '')


class TheLaneJsonCarriesTheBranch(EffortRepo):
    """#165: a consumer that leaves effort work alone reads only `--lane --json`, so a
    scanned marked note's items carry its branch there, wherever the note was read from."""

    def branches(self, ref: str | None = None) -> dict[str, str]:
        payload = json.loads(lane_json(self.repo.items(ref=ref), 'mine', TODAY, True,
                                       self_handle=SELF, me=SELF))
        return {i['desc'][:10]: i['branch'] for i in payload['items']}

    def test_off_the_branch_a_note_read_from_it_carries_it(self):
        # The branch's copy has an item main's lacks, so it was read from the branch.
        self.repo.git('checkout', '-q', BRANCH)
        self.repo.commit(**{NOTE: conn(True, NEXT.format(after=BUILD_ID))})
        self.repo.git('checkout', '-q', 'main')
        self.assertEqual(self.branches()['Ship the r'], BRANCH)

    def test_on_the_effort_branch_the_checkouts_copy_carries_it(self):
        self.repo.git('checkout', '-q', BRANCH)
        (self.repo.source / NOTE).write_text(conn(False), encoding='utf-8')   # uncommitted
        self.assertEqual(self.branches()['Build the '], BRANCH)

    def test_a_branch_git_does_not_know_still_comes_from_the_marker(self):
        self.repo.git('branch', '-q', '-D', BRANCH)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.branches()['Build the '], BRANCH)

    def test_an_unmarked_note_carries_none(self):
        self.assertEqual(self.branches()['Wire the b'], '')


class BlockersReleaseWhereReachable(EffortRepo):
    """E3: a waiter is released only where the blocker's work is reachable."""

    def test_a_base_waiter_waits_on_a_ticket_done_only_on_the_branch(self):
        # 50718-AC2, first half.
        on = frontier(self.repo.items(), 'plan', {}, TODAY, self_handle=SELF)
        self.assertEqual(on, [])

    def test_the_waiter_is_released_once_the_effort_reaches_the_base(self):
        # 50718-AC2, second half: the final PR brings the done copy onto main.
        self.repo.git('merge', '-q', '--no-ff', '-m', 'effort', BRANCH)
        on = frontier(self.repo.items(), 'plan', {}, TODAY, self_handle=SELF)
        self.assertEqual([i.desc for i in on], ['Wire the banner copy'])

    def test_a_same_effort_waiter_is_released_at_the_branch_merge(self):
        self.repo.git('checkout', '-q', BRANCH)
        self.repo.commit(**{NOTE: conn(True, NEXT.format(after=BUILD_ID))})
        self.repo.git('checkout', '-q', 'main')
        on = frontier(self.repo.items(), 'conn', {}, TODAY, self_handle=SELF)
        self.assertEqual([i.desc for i in on], ['Ship the retry banner'])

    def test_an_after_waiter_on_the_base_waits_too(self):
        self.repo.commit(**{PLAN: plan().replace(WAIT, NEXT.format(after=BUILD_ID))})
        items = self.repo.items()
        waiter = next(i for i in items if i.desc.startswith('Ship'))
        self.assertFalse(is_ready(waiter, TODAY, items))

    def test_a_same_effort_waiter_is_released_when_the_branch_copy_lost_the_marker(self):
        # The marker is the checkout's: the branch copy may not carry it (yet, or any more).
        self.repo.git('checkout', '-q', BRANCH)
        self.repo.commit(**{NOTE: conn(True, NEXT.format(after=BUILD_ID), marker='')})
        self.repo.git('checkout', '-q', 'main')
        on = frontier(self.repo.items(), 'conn', {}, TODAY, self_handle=SELF)
        self.assertEqual([i.desc for i in on], ['Ship the retry banner'])

    def test_an_item_only_on_the_branch_never_releases_a_base_waiter(self):
        self.repo.git('checkout', '-q', BRANCH)
        self.repo.commit(**{NOTE: conn(True, '- [x] Spike it [status:: done]')})
        self.repo.git('checkout', '-q', 'main')
        self.repo.commit(**{PLAN: plan().replace('[blocked-by:: #50001]', '[after:: 68086dbb]')})
        items = self.repo.items()
        waiter = next(i for i in items if i.desc.startswith('Wire'))
        self.assertFalse(is_ready(waiter, TODAY, items))


class WritersLeaveAMarkedNoteAlone(EffortRepo):
    """E6: on the base, the ledger's redraw and `--flow --write` leave a marked note be."""

    def setUp(self):
        super().setUp()
        flow = f'\n## Task flow\n\n{graph.GRAPH_OPEN}\nold\n{graph.GRAPH_CLOSE}\n'
        self.repo.commit(**{NOTE: conn(False) + flow})
        self.before = (self.repo.source / NOTE).read_text()

    def test_the_ledger_redraw_leaves_the_note_unchanged(self):
        # 50718-AC3.
        self.assertEqual(redraw_graphs(self.repo.items(), self.repo.source, TODAY), [])
        self.assertEqual((self.repo.source / NOTE).read_text(), self.before)

    def redraw_quietly(self):
        with contextlib.redirect_stderr(io.StringIO()):
            return redraw_graphs(self.repo.items(), self.repo.source, TODAY)

    def test_a_branch_git_does_not_know_still_leaves_the_note_unchanged(self):
        # A schedule that fetches only the base never sees the effort branch.
        self.repo.git('branch', '-q', '-D', BRANCH)
        self.assertEqual(self.redraw_quietly(), [])
        self.assertEqual((self.repo.source / NOTE).read_text(), self.before)

    def test_a_note_missing_on_the_branch_is_still_left_unchanged(self):
        self.repo.git('checkout', '-q', BRANCH)
        self.repo.git('mv', f'docs/vault/{NOTE}', 'docs/vault/efforts/works/connectivity.md')
        self.repo.git('commit', '-q', '-m', 'rename')
        self.repo.git('checkout', '-q', 'main')
        self.assertEqual(self.redraw_quietly(), [])
        self.assertEqual((self.repo.source / NOTE).read_text(), self.before)

    def test_a_fresh_effort_still_leaves_the_note_unchanged(self):
        # 50718-AC3 while the effort has no commit of its own: the base shares every
        # commit of the effort then, and still does not build on it (#140).
        self.repo.git('branch', '-q', '-f', BRANCH, 'main')
        self.assertEqual(self.redraw_quietly(), [])
        self.assertEqual((self.repo.source / NOTE).read_text(), self.before)
        with contextlib.redirect_stderr(io.StringIO()):
            code, _ = render_flow(self.repo.items(), 'conn', True, self.repo.source)
        self.assertEqual(code, 1)

    def test_a_flow_write_is_refused(self):
        code, text = render_flow(self.repo.items(), 'conn', True, self.repo.source)
        self.assertEqual(code, 1)
        self.assertIn(BRANCH, text)
        self.assertEqual((self.repo.source / NOTE).read_text(), self.before)

    def test_on_the_branch_the_redraw_runs(self):
        self.repo.git('checkout', '-q', BRANCH)
        flow = f'\n## Task flow\n\n{graph.GRAPH_OPEN}\nold\n{graph.GRAPH_CLOSE}\n'
        self.repo.commit(**{NOTE: conn(True) + flow})
        self.assertEqual(redraw_graphs(self.repo.items(), self.repo.source, TODAY), [NOTE])


if __name__ == '__main__':
    unittest.main()
