"""`flow::` and `release::` on an item, and `--build`: an effort's tickets in build order.

The list is what the owner says `go` to, and what the orchestrator and a project's merge
script read: what each ticket waits on, the flow it belongs to and whether it completes it,
and whether a release point is reached (chiron#234).
"""
from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault.open_items import build, cli  # noqa: E402
from aios.vault.open_items.items import item_id, scan_notes  # noqa: E402
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault  # noqa: E402

EFFORT = 'sign_in'
TODAY = dt.date(2026, 12, 30)
REL = f'efforts/works/{EFFORT}.md'


def line(desc: str, *fields: str, done: bool = False, ticket: str = '') -> str:
    tracked = f' Tracked as [#{ticket}](u).' if ticket else ''
    status = '[status:: done]' if done else '[status:: open]'
    return (f"- [{'x' if done else ' '}] {desc}.{tracked} {' '.join(fields)} {status} "
            '[raised:: 2026-12-01]\n')


def task(desc: str, *fields: str, assignee: str = 'agent', **kw) -> str:
    return line(desc, '[needs:: task]', f'[assignee:: {assignee}]', *fields, **kw)


def ref(desc: str, ticket: str = '') -> str:
    return item_id(desc + (f'. Tracked as [#{ticket}](u)' if ticket else ''))


def scanned(*lines: str):
    return scan_notes([(REL, '## Open items\n\n' + ''.join(lines))])


def plan(*lines: str, claims=None) -> dict:
    return build.plan(scanned(*lines), EFFORT, claims or {}, TODAY, self_handle='alex')


def titles(entries) -> list[str]:
    return [e['title'] for e in entries]


class TheFields(unittest.TestCase):
    def test_a_flow_and_a_release_point_are_read_off_the_item(self):
        [it] = scanned(task('Build the page', '[flow:: Sign in with a code]', '[release:: sign-in]'))
        self.assertEqual((it.flows, it.release), (['Sign in with a code'], 'sign-in'))

    def test_a_ticket_in_two_flows_keeps_both(self):
        [it] = scanned(task('Build the page', '[flow:: Sign in]', '[flow:: Sign up]'))
        self.assertEqual(it.flows, ['Sign in', 'Sign up'])

    def test_an_item_without_them_or_with_empty_ones_has_none(self):
        for fields in ((), ('[flow:: ]', '[release:: ]')):
            [it] = scanned(task('Build the page', *fields))
            self.assertEqual((it.flows, it.release), ([], ''))

    def test_adding_them_leaves_the_items_id_alone(self):
        [bare] = scanned(task('Build the page'))
        [marked] = scanned(task('Build the page', '[flow:: Sign in]', '[release:: sign-in]'))
        self.assertEqual(item_id(marked.desc), item_id(bare.desc))


class TheOrder(unittest.TestCase):
    def test_a_ticket_comes_after_everything_it_waits_on_else_as_the_note_has_it(self):
        out = plan(task('C', f"[after:: {ref('B')}]"), task('A'), task('B'))
        self.assertEqual(titles(out['tickets']), ['A', 'B', 'C'])

    def test_a_ticket_blocker_orders_like_an_item_blocker(self):
        out = plan(task('B', '[blocked-by:: #5001]', '[title:: B]'),
                   task('A', '[title:: A]', ticket='5001'))
        self.assertEqual(titles(out['tickets']), ['A', 'B'])

    def test_a_question_between_two_tickets_still_orders_them(self):
        ask = line('Which one', '[needs:: grill]', f"[after:: {ref('A')}]")
        out = plan(task('B', f"[after:: {ref('Which one')}]"), ask, task('A'))
        self.assertEqual(titles(out['tickets']), ['A', 'B'])

    def test_only_work_is_listed_never_a_question(self):
        out = plan(task('A'), line('Which one', '[needs:: grill]'),
                   line('Write the plan', '[needs:: plan]'), line('A reminder'),
                   line('Untyped story', '[title:: Untyped]', ticket='5001'))
        self.assertEqual(titles(out['tickets']), ['A', 'Untyped'])

    def test_an_item_with_a_flow_or_a_release_point_is_listed_whatever_its_type(self):
        # Left out, it would let the flow read as complete and the point as reached.
        for fields in (['[needs:: Task]'], [], ['[needs:: chore]']):
            out = plan(task('A', '[flow:: Sign in]'), line('B', *fields, '[flow:: Sign in]'),
                       line('C', *fields, '[release:: x]'))
            self.assertEqual(titles(out['tickets']), ['A', 'B', 'C'], fields)
            self.assertEqual(out['tickets'][0]['completes'], [])

    def test_a_type_is_read_whatever_its_capitals(self):
        self.assertEqual(titles(plan(line('A', '[needs:: Task]'))['tickets']), ['A'])

    def test_an_agents_item_without_a_type_or_a_ticket_is_listed(self):
        out = plan(line('A', '[assignee:: Agent]'), line('Remind Kim', '[assignee:: alex]'),
                   task('B', '[release:: x]'))
        self.assertEqual(titles(out['tickets']), ['A', 'B'])

    def test_a_mistyped_type_is_listed_and_named(self):
        # Left out, it is missing from the list the owner says `go` to, and a release passes it.
        for ticket in ('', '5001'):
            items = scanned(line('A', '[needs:: taks]', '[title:: A]', ticket=ticket),
                            task('B', '[release:: x]', done=True))
            items[1].home = 'open'      # done on the effort branch, not released yet
            out = build.plan(items, EFFORT, {}, TODAY, self_handle='alex')
            self.assertEqual(titles(out['tickets']), ['A', 'B'])
            self.assertEqual(out['releases'][0]['state'], 'waits')
            self.assertEqual(out['warnings'], ['`A` has an unknown type, `needs:: taks`, and is '
                                               'read as work to build: correct it'])

    def test_no_known_type_and_nothing_finished_is_named(self):
        known = ('Task', 'grill', 'Research', 'review', 'prototype', 'plan')
        lines = [line(f'Item {n}', f'[needs:: {kind}]') for n, kind in enumerate(known)]
        out = plan(*lines, line('Old', '[needs:: taks]', done=True), task('Z', '[release:: x]'))
        self.assertEqual(titles(out['tickets']), ['Item 0', 'Old', 'Z'])
        self.assertEqual(out['warnings'], [])
        listed = line('Q', '[needs:: grill]', '[flow:: Sign in]', '[release:: x]', ticket='5001')
        self.assertEqual(plan(listed)['warnings'], [])

    def test_a_scoped_out_ticket_is_left_out(self):
        out = plan(task('A', '[flow:: Sign in]', done=True)
                   + '  → 2026-12-29 scoped out: the backend does it\n',
                   task('B', '[flow:: Sign in]'))
        self.assertEqual(titles(out['tickets']), ['B'])
        self.assertEqual(out['flows'][0]['items'], [ref('B')])

    def test_tickets_waiting_on_each_other_are_named(self):
        # Their ids are hashes of the descriptions, so both edges can be written.
        out = plan(task('A', f"[after:: {ref('B')}]"), task('B', f"[after:: {ref('A')}]"), task('C'))
        self.assertEqual(titles(out['tickets']), ['C', 'A', 'B'])
        self.assertEqual(out['warnings'][0], 'these wait on each other: A, B')
        self.assertEqual(out['next'], ref('C'))

    def test_a_ticket_that_only_waits_on_a_circle_is_not_named_in_it(self):
        out = plan(task('D', f"[after:: {ref('A')}]"), task('A', f"[after:: {ref('B')}]"),
                   task('B', f"[after:: {ref('A')}]"))
        self.assertEqual(out['warnings'][0], 'these wait on each other: A, B')

    def test_a_ticket_in_another_note_is_named_when_the_effort_has_a_branch(self):
        # Only the effort's own note is read from its branch: closed there, this one stays open.
        items = scan_notes([(REL, task('A')), ('efforts/works/other.md',
                                               task('B', f'[owner:: {EFFORT}]', '[release:: x]'))])
        items[1].home = items[1].status
        said = build.plan(items, EFFORT, {}, TODAY, self_handle='alex')['warnings']
        self.assertEqual(said, [])
        items[0].branch = f'effort/{EFFORT}'
        said = build.plan(items, EFFORT, {}, TODAY, self_handle='alex')['warnings']
        self.assertEqual(said, ['`B` is in efforts/works/other.md, which is not read from the '
                                f"effort's branch: move it to {EFFORT}"])


class TheNextTicket(unittest.TestCase):
    def test_it_is_the_first_the_agent_can_take(self):
        out = plan(task('Done one', done=True), task('Waits', f"[after:: {ref('Person')}]"),
                   task('Person', assignee='alex'), task('Mine'), task('Later'))
        self.assertEqual(out['next'], ref('Mine'))
        states = {t['title']: t['state'] for t in out['tickets']}
        self.assertEqual(states, {'Done one': 'done', 'Waits': 'waits', 'Person': 'ready',
                                  'Mine': 'ready', 'Later': 'ready'})

    def test_what_holds_a_ticket_is_named(self):
        out = plan(task('A', assignee='alex'), task('B', f"[after:: {ref('A')}]"),
                   task('Parked', '[due:: 2027-01-09]'), task('Typo', '[due:: 2027-01-39]'),
                   task('Taken'), claims={ref('Taken'): 'feat/taken'})
        waits = {t['title']: t['waits_on'] for t in out['tickets']}
        self.assertEqual(waits, {'A': [], 'B': ['A'], 'Parked': ['its date, 2027-01-09'],
                                 'Typo': ['a readable due date (`2027-01-39`)'],
                                 'Taken': ['the claim of feat/taken']})
        self.assertIsNone(out['next'])

    def test_a_blocked_ticket_waits_for_a_person(self):
        blocked = task('A').replace('[status:: open]', '[status:: blocked]')
        [entry] = plan(blocked)['tickets']
        self.assertEqual((entry['state'], entry['waits_on']), ('waits', ['a person']))

    def test_a_question_set_aside_holds_only_what_waits_on_it(self):
        ask = line('Which one', '[needs:: grill]', '[assignee:: alex]')
        out = plan(ask, task('Held', f"[after:: {ref('Which one')}]"), task('Free'))
        self.assertEqual(out['next'], ref('Free'))


class ThePlan(unittest.TestCase):
    def test_a_ticket_names_the_plan_its_builder_must_follow(self):
        # The plan is written under an item of its own, and a done blocker is no longer listed.
        out = plan(line('Plan the store', '[needs:: Plan]', done=True),
                   line('Which store', '[needs:: grill]', done=True),
                   task('A', f"[after:: {ref('Plan the store')}]", f"[after:: {ref('Which store')}]"),
                   task('B'))
        self.assertEqual([e['plans'] for e in out['tickets']],
                         [[{'desc': 'Plan the store', 'src': REL}], []])


class TheFlow(unittest.TestCase):
    A, B = ('A', '[flow:: Sign in]'), ('B', '[flow:: Sign in]')

    def completes(self, *lines) -> dict:
        return {t['title']: t['completes'] for t in plan(*lines)['tickets']}

    def test_the_last_open_ticket_of_a_flow_completes_it(self):
        self.assertEqual(self.completes(task(*self.A), task(*self.B)), {'A': [], 'B': []})
        self.assertEqual(self.completes(task(*self.A, done=True), task(*self.B)),
                         {'A': [], 'B': ['Sign in']})

    def test_an_open_ticket_later_in_the_order_still_counts(self):
        # A held ticket built last completes the flow, not the one listed last.
        self.assertEqual(self.completes(task(*self.A), task(*self.B, done=True)),
                         {'A': ['Sign in'], 'B': []})

    def test_a_flow_that_is_done_is_completed_by_nobody(self):
        self.assertEqual(self.completes(task(*self.A, done=True), task(*self.B, done=True)),
                         {'A': [], 'B': []})

    def test_one_flow_written_in_two_ways_is_one_flow(self):
        out = plan(task('A', '[flow:: Sign  in]'), task('B', '[flow:: sign in]'))
        self.assertEqual([(f['flow'], len(f['items'])) for f in out['flows']], [('Sign in', 2)])
        self.assertEqual([t['completes'] for t in out['tickets']], [[], []])
        # Under one name everywhere, so `completes` can be compared with `flows`.
        self.assertEqual([t['flows'] for t in out['tickets']], [['Sign in'], ['Sign in']])

    def test_a_flow_that_another_map_names_too_is_a_warning(self):
        items = scan_notes([(REL, task('A', '[flow:: Sign in]', '[release:: x]', ticket='5001')),
                            ('efforts/works/other.md', task('B', '[flow:: sign in]')
                             + task('C', '[flow:: Sign in]', done=True))])
        said = build.plan(items, EFFORT, {}, TODAY, self_handle='alex')['warnings']
        self.assertEqual(said, ['flow Sign in is also on `other` (`B`): one map must hold all of it'])

    def test_a_flow_item_without_a_ticket_is_named(self):
        # Its criteria are on no ticket, so a recording could leave them out unseen.
        [said] = plan(task('A', '[flow:: Sign in]', ticket='5001'),
                      task('B', '[flow:: Sign in]', '[release:: x]'))['warnings']
        self.assertEqual(said, '`B` is in a flow but names no ticket, so its criteria cannot be recorded')

    def test_a_flow_lists_its_tickets_for_the_recording(self):
        out = plan(task('A', '[flow:: Sign in]', ticket='5001'),
                   task('B', '[flow:: Sign in]', ticket='5002'), task('C', ticket='5003'))
        self.assertEqual(out['flows'][0]['tickets'], ['5001', '5002'])


class TheReleasePoint(unittest.TestCase):
    def built(self, *lines, released=()) -> dict:
        items = scanned(*lines)
        for it in items:             # done on the effort branch, not in the base's copy yet
            it.home = 'done' if it.desc in released else 'open'
        return build.plan(items, EFFORT, {}, TODAY, self_handle='alex')

    def releases(self, *lines, **kw) -> list[dict]:
        return self.built(*lines, **kw)['releases']

    def point(self, *lines) -> dict:
        [found] = self.releases(*lines)
        return found

    def test_it_waits_for_its_ticket_and_every_one_before_it(self):
        out = self.point(task('A'), task('B', '[release:: sign-in]', done=True), task('C'))
        self.assertEqual((out['name'], out['state'], out['waits_on']), ('sign-in', 'waits', [ref('A')]))

    def test_it_waits_while_a_later_flow_is_half_built(self):
        half = [task('A', '[release:: sign-in]', done=True), task('B', '[flow:: Trips]', done=True),
                task('C', '[flow:: Trips]')]
        self.assertEqual(self.point(*half)['waits_on'], [ref('C')])

    def test_a_flow_nobody_started_does_not_hold_it(self):
        out = self.point(task('A', '[release:: sign-in]', done=True), task('B', '[flow:: Trips]'))
        self.assertEqual((out['state'], out['waits_on']), ('ready', []))

    def test_new_work_on_a_released_flow_holds_no_other_point(self):
        lines = [task('A', '[flow:: Sign in]', '[release:: one]', done=True),
                 task('B', '[release:: two]', done=True), task('C', '[flow:: Sign in]')]
        self.assertEqual([r['state'] for r in self.releases(*lines, released=['A'])],
                         ['released', 'ready'])
        self.assertEqual([r['state'] for r in self.releases(*lines)], ['waits', 'waits'])

    def test_one_name_written_in_two_ways_is_one_point(self):
        out = self.point(task('A', '[release:: Sign-in]', done=True), task('B', '[release:: sign-in]'))
        self.assertEqual((out['name'], out['after']), ('Sign-in', ref('B')))

    def test_work_no_open_point_takes_to_the_base_is_named(self):
        point, new = task('A', '[release:: one]', done=True), 'nothing takes it to the base branch'
        for late in (task('B'), task('B', done=True)):
            [said] = self.built(point, late, released=['A'])['warnings']
            self.assertIn('`B`', said)
            self.assertIn(new, said)
        self.assertEqual(self.built(point, task('B', '[release:: two]'), released=['A'])['warnings'], [])
        self.assertEqual(self.built(point, released=['A'])['warnings'], [])

    def test_a_flow_whose_last_ticket_was_scoped_out_is_named(self):
        # No ticket is left to complete it, so nothing asks for its recording.
        a = task('A', '[flow:: Sign in]', '[release:: x]', done=True, ticket='5001')
        gone = task('B', '[flow:: sign in]', done=True) + '  → 2026-12-29 scoped out: later\n'
        self.assertEqual(self.built(a, gone)['warnings'],
                         ['`B` of flow Sign in was scoped out and no ticket is left to complete it: '
                          'check that it was recorded'])
        self.assertEqual(self.built(a.replace('done', 'open').replace('[x]', '[ ]'), gone)['warnings'], [])
        self.assertEqual(self.built(a, gone, released=['A. Tracked as [#5001](u)'])['warnings'], [])

    def test_a_persons_own_act_needs_no_release_point(self):
        # A console setting is no code: moving the point onto it would hold the release for it.
        point, act = task('A', '[release:: x]'), task('Flip the setting', assignee='alex')
        self.assertEqual(self.built(point, act)['warnings'], [])
        for late in (task('B'), task('B', assignee='')):
            self.assertIn('`B`', self.built(point, act, late)['warnings'][0])
        for story in (task('B', '[title:: B]', assignee='alex', ticket='5001'),
                      task('B', '[flow:: Sign in]', assignee='alex')):
            self.assertTrue(any('no release point from `B`' in said
                                for said in self.built(point, act, story)['warnings']))

    def test_new_work_in_front_of_a_released_point_is_not_taken_by_it(self):
        [said] = self.built(task('New'), task('A', '[release:: one]', done=True),
                            released=['A'])['warnings']
        self.assertIn('`New`', said)

    def test_a_released_ticket_that_was_reopened_is_not_taken_by_its_old_point(self):
        [said] = self.built(task('A', '[release:: one]'), released=['A'])['warnings']
        self.assertIn('`A`', said)

    def test_a_point_on_a_scoped_out_ticket_is_named(self):
        gone = task('A', '[release:: one]', done=True) + '  → 2026-12-29 scoped out: not needed\n'
        said = self.built(gone, task('B', '[release:: two]'))['warnings']
        self.assertEqual(said, ['release point one is on `A`, which was scoped out: move it'])
        self.assertEqual(self.built(gone, task('B', '[release:: One]'))['warnings'], [])

    def test_two_tickets_with_one_name_are_one_point_at_the_last(self):
        out = self.point(task('A', '[release:: sign-in]', done=True), task('B', '[release:: sign-in]'))
        self.assertEqual((out['after'], out['waits_on']), (ref('B'), [ref('B')]))


class TheText(unittest.TestCase):
    def shown(self, *lines) -> str:
        code, text = build.render(scanned(*lines), EFFORT, {}, TODAY, False, self_handle='alex')
        self.assertEqual(code, 0)
        return text

    def test_the_owner_reads_order_waits_flow_and_release_point(self):
        text = self.shown(
            task('Build the page', '[title:: Code page]', '[flow:: Sign in]', ticket='5001'),
            task('Wire the page', '[title:: Wire it]', '[flow:: Sign in]', '[release:: sign-in]',
                 '[blocked-by:: #5001]', ticket='5002'))
        page, wire = ref('Build the page', '5001'), ref('Wire the page', '5002')
        self.assertIn(f'  1. [{page}] #5001 Code page — agent · ready · flow: Sign in', text)
        self.assertIn(f'  2. [{wire}] #5002 Wire it — agent · waits on #5001 Code page · flow: Sign in',
                      text)
        self.assertIn('release point sign-in: waits on 1, 2', text)
        self.assertNotIn('⚠️', text)

    def test_it_says_which_ref_it_was_read_from(self):
        code, text = build.render(scanned(task('A')), EFFORT, {}, TODAY, False,
                                  self_handle='alex', base='origin/main')
        self.assertEqual((code, text.splitlines()[0]),
                         (0, f'🏗️ {EFFORT}: 1 to build, 0 done, read from origin/main'))

    def test_the_branch_is_the_efforts_own_notes_not_that_of_a_note_that_lends_it_an_item(self):
        items = scan_notes([('efforts/works/a_first.md', task('B', f'[owner:: {EFFORT}]')),
                            (REL, f'[branch:: effort/{EFFORT}]\n\n' + task('A'))])
        for it in items:
            it.branch = f'effort/{EFFORT}' if it.src == REL else ''
        code, text = build.render(items, EFFORT, {}, TODAY, True, self_handle='alex',
                                  base='origin/main')
        self.assertEqual(code, 1)
        self.assertIn(f'effort/{EFFORT}, which origin does not have here', text)

    def test_a_ticket_without_a_flow_says_so(self):
        self.assertIn('· no flow', self.shown(task('A', '[release:: x]')))

    def test_work_past_the_last_release_point_is_named(self):
        self.assertIn('⚠️  no release point from `B` on: nothing takes it to the base branch',
                      self.shown(task('A', '[release:: x]'), task('B')))
        self.assertNotIn('no release point', self.shown(task('A'), task('B', '[release:: x]')))
        self.assertNotIn('no release point', self.shown(task('A', done=True)))

    def test_what_is_done_is_counted_not_listed(self):
        text = self.shown(task('A', done=True), task('B', '[release:: x]'))
        self.assertIn('1 to build, 1 done', text)
        self.assertNotIn(ref('A'), text)
        self.assertIn(f"  1. [{ref('B')}]", text)

    def test_a_point_that_is_reached_is_shown_until_it_is_released(self):
        items = scanned(task('A', '[release:: x]', done=True), task('B', '[release:: y]'))
        self.assertNotIn('release point x', build.render(
            items, EFFORT, {}, TODAY, False, self_handle='alex')[1])
        items[0].home = 'open'
        self.assertIn('⬆ release point x: ready', build.render(
            items, EFFORT, {}, TODAY, False, self_handle='alex')[1])

    def test_a_circle_is_named(self):
        text = self.shown(task('A', f"[after:: {ref('B')}]"),
                          task('B', f"[after:: {ref('A')}]", '[release:: x]'))
        self.assertIn('⚠️  these wait on each other: A, B', text)

    def test_an_unknown_effort_is_refused(self):
        code, text = build.render(scanned(task('A')), 'sing_in', {}, TODAY, False, self_handle='alex')
        self.assertEqual(code, 1)
        self.assertIn('no item is owned by `sing_in`', text)


class TheMapOnTheRemote(unittest.TestCase):
    """`--build` in a real repository: a clone whose checkout is behind its remote."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.remote, self.repo = self.root / 'remote', self.root / 'repo'
        self.remote.mkdir()
        self.git(self.remote, 'init', '-q', '-b', 'main')
        self.commit([task('A', '[release:: first]'), task('B', '[release:: second]')], 'chart')
        self.git(self.root, 'clone', '-q', str(self.remote), str(self.repo))
        self.git(self.remote, 'checkout', '-q', '-b', f'effort/{EFFORT}')

    def git(self, at, *args):
        subprocess.run(['git', '-C', str(at), '-c', 'user.name=t', '-c', 'user.email=t@example.com',
                        '-c', 'commit.gpgsign=false', *args], check=True, capture_output=True)

    def commit(self, lines, message, marked=True):
        note = self.remote / 'docs/vault' / REL
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text('# Sign in\n\n' + f'[branch:: effort/{EFFORT}]\n\n' * marked + ''.join(lines))
        self.git(self.remote, 'add', '-A')
        self.git(self.remote, 'commit', '--allow-empty', '-qm', message)

    def refused(self) -> str:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(['--build', EFFORT, '--json'], vault=self.vault())
        self.assertEqual((code, out.getvalue()), (1, ''))
        return err.getvalue()

    def vault(self) -> Vault:
        return Vault({**DEFAULT_CONFIG, 'baseBranch': 'main'}, repo_root=self.repo,
                     aios_dir=self.repo / 'aiOS')

    def build(self) -> dict:
        self.git(self.repo, 'fetch', '-q', 'origin')
        vault, out = self.vault(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(['--build', EFFORT, '--json', '--today', '2026-12-30'], vault=vault)
        self.assertEqual(code, 0, out.getvalue())
        return json.loads(out.getvalue())

    def test_a_ticket_finished_on_the_effort_branch_is_done_though_the_checkout_is_behind(self):
        self.commit([task('A', '[release:: first]', done=True), task('B', '[release:: second]')], 'A')
        out = self.build()
        self.assertEqual(out['next'], ref('B'))
        self.assertEqual([r['state'] for r in out['releases']], ['ready', 'waits'])
        self.assertEqual((out['branch'], out['read_from']),
                         (f'effort/{EFFORT}', f'origin/effort/{EFFORT}'))

    def test_a_branch_this_clone_has_not_fetched_is_an_error_not_the_bases_copy(self):
        # The base's copy shows the flow's other tickets as open, so nothing would complete it.
        self.assertIn(f'effort/{EFFORT}, which origin does not have here', self.refused())

    def test_an_effort_with_no_branch_of_its_own_says_so(self):
        self.git(self.remote, 'checkout', '-q', 'main')
        self.commit([task('A')], 'no marker', marked=False)
        out = self.build()
        self.assertEqual((out['branch'], out['read_from']), ('', 'origin/main'))

    def test_an_unpushed_commit_on_a_local_effort_branch_is_not_read(self):
        self.commit([task('A', '[release:: first]'), task('B', '[release:: second]')], 'start')
        self.git(self.repo, 'fetch', '-q', 'origin')
        self.git(self.repo, 'branch', f'effort/{EFFORT}', f'origin/effort/{EFFORT}')
        self.git(self.repo, 'worktree', 'add', '-q', str(self.root / 'wt'), f'effort/{EFFORT}')
        note = self.root / 'wt/docs/vault' / REL
        note.write_text(note.read_text().replace('- [ ] A', '- [x] A', 1))
        self.git(self.root / 'wt', 'commit', '-qam', 'not pushed')
        self.assertEqual(self.build()['next'], ref('A'))

    def test_a_point_is_released_once_the_base_branch_has_its_ticket_done(self):
        done = [task('A', '[release:: first]', done=True), task('B', '[release:: second]')]
        self.commit(done, 'A')
        self.git(self.remote, 'checkout', '-q', 'main')
        self.git(self.remote, 'merge', '-q', '--no-ff', '-m', 'release', f'effort/{EFFORT}')
        self.git(self.remote, 'checkout', '-q', f'effort/{EFFORT}')
        self.commit([*done, task('C')], 'C')
        self.assertEqual([r['state'] for r in self.build()['releases']], ['released', 'waits'])

    def test_it_takes_no_other_ref(self):
        # A release point is judged by the base branch's copy; another ref has none.
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            cli.main(['--build', EFFORT, '--ref', 'HEAD'])


if __name__ == '__main__':
    unittest.main()
