#!/usr/bin/env python3
"""Tests for an effort as a blocker — `[blocked-by:: [[effort]]]`.

An item may wait on a whole effort on another map before that effort has a ticket. It is
held until the effort's note says `status: shipped`, both maps draw the edge, a name no
effort note carries holds the item and is warned, and the ledger run redraws every map
whose drawing changed.

Run: python3 -m unittest discover -s aiOS/tools/aios/vault/tests -p test_open_items_effort_blockers.py
"""
from __future__ import annotations

import contextlib
import datetime as dt
import io
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))   # aiOS/tools

from aios.vault import wiki_sync  # noqa: E402
from aios.vault.open_items import cli  # noqa: E402
from aios.vault.open_items import graph  # noqa: E402
from aios.vault.open_items.flow import (  # noqa: E402
    flow_json, flow_model, frontier, redraw_graphs, waits_on)
from aios.vault.open_items.items import (  # noqa: E402
    efforts_done, is_ready, item_id, scan_notes, unknown_efforts)
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault  # noqa: E402

TODAY = dt.date(2026, 12, 10)
WAITING = 'Retry an unsent switch'
WAIT_LINE = (f'- [ ] {WAITING}. [title:: Retry] [needs:: task] [assignee:: agent] '
             '[blocked-by:: [[conn]]] [status:: open] [raised:: 2026-12-04]')


def note(status: str, *lines: str) -> str:
    return f'---\nstatus: {status}\n---\n\n# x\n\n## Open items\n\n' + '\n'.join(lines) + '\n'


def vault(conn_status: str = 'active', wait_line: str = WAIT_LINE):
    return scan_notes([
        ('efforts/works/lang.md', note('active', wait_line)),
        ('efforts/works/conn.md', note(
            conn_status,
            '- [ ] Which states? [title:: States] [needs:: grill] [assignee:: stefan] '
            '[status:: open] [raised:: 2026-12-04]',
            '- [ ] When does it start? [title:: Lifecycle] [needs:: grill] '
            '[assignee:: stefan] [status:: blocked] [raised:: 2026-12-04]',
            '- [x] Research it. [title:: Research] [needs:: research] [assignee:: stefan] '
            '[status:: done] [raised:: 2026-12-04]')),
    ])


def waiting(items):
    return next(i for i in items if i.desc.startswith(WAITING))


def on_frontier(items, effort='lang'):
    return frontier(items, effort, {}, TODAY, self_handle='stefan')


class Parse(unittest.TestCase):
    def test_the_effort_is_read_as_an_effort_not_a_ticket(self):
        it = waiting(vault())
        self.assertEqual(it.efforts, [('conn', 'active')])
        self.assertEqual(it.blocked_by, [])

    def test_a_ticket_beside_it_still_reads_as_a_ticket(self):
        line = WAIT_LINE.replace('[[conn]]', '#50452 [[conn]]')
        it = waiting(vault(wait_line=line))
        self.assertEqual(it.blocked_by, ['50452'])
        self.assertEqual(it.efforts, [('conn', 'active')])

    def test_the_field_leaves_the_id_alone(self):
        # The wikilink's brackets must not leak into the description the id hashes.
        bare = WAIT_LINE.replace(' [blocked-by:: [[conn]]]', '')
        self.assertEqual(item_id(waiting(vault()).desc),
                         item_id(waiting(vault(wait_line=bare)).desc))

    def test_a_quoted_status_reads_as_its_value(self):
        # YAML allows `status: "shipped"`; the quotes must not keep the item held.
        items = vault('"shipped"')
        self.assertEqual(waiting(items).efforts, [('conn', 'shipped')])
        self.assertTrue(efforts_done(waiting(items)))

    def test_a_note_outside_efforts_is_no_effort(self):
        items = scan_notes([('efforts/works/lang.md', note('active', WAIT_LINE)),
                            ('atlas/concepts/conn.md', note('shipped'))])
        self.assertEqual(waiting(items).efforts, [('conn', None)])


class Held(unittest.TestCase):
    """50663-AC1, AC2: held until the effort ships."""

    def test_an_unshipped_effort_holds_the_item(self):
        items = vault()
        self.assertFalse(efforts_done(waiting(items)))
        self.assertEqual(on_frontier(items), [])

    def test_the_queue_does_not_take_it(self):
        items = vault()
        self.assertFalse(is_ready(waiting(items), TODAY, items))

    def test_a_shipped_effort_releases_it(self):
        items = vault('shipped')
        self.assertTrue(is_ready(waiting(items), TODAY, items))
        self.assertEqual([i.desc for i in on_frontier(items)], [waiting(items).desc])


class Unknown(unittest.TestCase):
    """50663-AC4: a name no effort note carries holds the item and is warned."""

    def test_an_unknown_effort_is_reported_and_holds(self):
        line = WAIT_LINE.replace('[[conn]]', '[[conectivity]]')
        items = vault(wait_line=line)
        self.assertEqual([(i.desc, n) for i, n in unknown_efforts(items)],
                         [(waiting(items).desc, 'conectivity')])
        self.assertEqual(on_frontier(items), [])

    def test_a_done_item_is_not_reported(self):
        line = WAIT_LINE.replace('[[conn]]', '[[gone]]').replace('- [ ]', '- [x]') \
                        .replace('[status:: open]', '[status:: done]')
        self.assertEqual(unknown_efforts(vault(wait_line=line)), [])


class Drawn(unittest.TestCase):
    """Both maps draw the edge."""

    def test_the_waiting_map_shows_the_effort_and_its_open_count(self):
        items = vault()
        m = flow_model(items, 'lang', {})
        self.assertEqual(m['outside'], [{'id': 'conn', 'kind': 'outside', 'type': 'effort',
                                         'title': 'active · 2 open', 'effort': 'conn'}])
        self.assertIn(('conn', item_id(waiting(items).desc), 'blocks'), m['edges'])
        self.assertEqual(m['nodes'][0]['kind'], 'blocked')

    def test_a_shipped_effort_says_so(self):
        m = flow_model(vault('shipped'), 'lang', {})
        self.assertEqual(m['outside'][0]['title'], '✓ shipped')

    def test_an_unknown_effort_says_so(self):
        m = flow_model(vault(wait_line=WAIT_LINE.replace('[[conn]]', '[[nope]]')), 'lang', {})
        self.assertEqual(m['outside'][0]['title'], 'no effort note')

    def test_the_blocking_map_shows_who_waits_on_it(self):
        items = vault()
        m = flow_model(items, 'conn', {})
        wid = item_id(waiting(items).desc)
        self.assertEqual(m['outside'], [{'id': wid, 'kind': 'outside', 'type': 'task',
                                         'title': 'lang · Retry 🔒', 'effort': 'lang'}])
        self.assertIn((graph.MAP_ID, wid, 'holds'), m['edges'])

    def test_the_holds_edge_leaves_the_box_from_the_map(self):
        text = graph.render(flow_model(vault(), 'conn', {}))
        wid = item_id(waiting(vault()).desc)
        self.assertIn(f'    MAP {graph.ARROWS["holds"]} N{wid}', text)
        # It names no node inside the box, so the map's roots are unchanged.
        self.assertNotIn(f'ORIGIN -.-> N{wid}', text)


class WaitsOn(unittest.TestCase):
    """What the live panel lists under each item still to do: every wait, by name."""

    LINE = ('- [ ] Ship it. [title:: Ship] [needs:: task] [assignee:: agent] {} '
            '[status:: {}] [raised:: 2026-12-04]')

    def waits(self, fields='', status='open', conn='active'):
        items = scan_notes([
            ('efforts/works/lang.md', note(
                'active', self.LINE.format(fields, status),
                '- [ ] Pick a word. [title:: Word] [needs:: grill] [status:: open]',
                '- [x] Pick a font. [title:: Font] [needs:: grill] [status:: done]')),
            ('efforts/works/conn.md', note(
                conn, '- [ ] Which states? [title:: States] Tracked as [#50452](u). '
                      '[needs:: grill] [status:: open]')),
        ])
        return waits_on(next(i for i in items if i.desc.startswith('Ship it')), items)

    def test_an_item_that_waits_on_nothing_lists_nothing(self):
        self.assertEqual(self.waits(), [])

    def test_an_effort_is_named_with_its_state(self):
        self.assertEqual(self.waits('[blocked-by:: [[conn]]]'), ['conn · active · 1 open'])

    def test_a_shipped_effort_is_no_longer_waited_on(self):
        self.assertEqual(self.waits('[blocked-by:: [[conn]]]', conn='shipped'), [])

    def test_an_effort_with_no_note_is_named(self):
        self.assertEqual(self.waits('[blocked-by:: [[gone]]]'), ['gone · no effort note'])

    def test_an_open_item_is_named_and_a_done_one_is_not(self):
        word, font = item_id('Pick a word'), item_id('Pick a font')
        self.assertEqual(self.waits(f'[after:: {word}] [after:: {font}]'), ['Word'])

    def test_an_item_no_note_holds_is_named_by_its_id(self):
        self.assertEqual(self.waits('[after:: 00000000]'), ['00000000 · not in the vault'])

    def test_a_ticket_is_named_with_the_item_that_carries_it(self):
        self.assertEqual(self.waits('[blocked-by:: #50452]'), ['#50452 conn · States'])

    def test_a_ticket_no_item_carries_is_named_alone(self):
        self.assertEqual(self.waits('[blocked-by:: #99999]'), ['#99999 · not in the vault'])

    def test_an_item_waiting_on_the_ticket_it_tracks_does_not_name_itself(self):
        self.assertEqual(self.waits('Tracked as [#50100](u). [blocked-by:: #50100]'),
                         ['#50100 · its own ticket'])

    def test_a_blocked_item_waits_on_a_person_as_well(self):
        self.assertEqual(self.waits('[blocked-by:: #50452]', status='blocked'),
                         ['#50452 conn · States', 'a person'])

    def test_an_item_on_another_effort_is_named_with_that_effort(self):
        states = item_id('Which states? Tracked as [#50452](u)')
        self.assertEqual(self.waits(f'[after:: {states}]'), ['conn · States'])

    def test_one_blocker_named_by_id_and_by_ticket_is_listed_once(self):
        states = item_id('Which states? Tracked as [#50452](u)')
        self.assertEqual(self.waits(f'[after:: {states}] [blocked-by:: #50452]'), ['conn · States'])

    def shared(self, fields):
        """What an item carrying [fields] waits on when two open items track #50100."""
        items = scan_notes([('efforts/works/lang.md', note(
            'active', '- [ ] Build it. Tracked as [#50100](u). [title:: Build] [status:: open]',
            '- [ ] Follow up. Tracked as [#50100](u). [title:: Follow-up] [status:: open]',
            f'- [ ] Ship it. [title:: Ship] {fields} [status:: open]'))])
        return waits_on(next(i for i in items if i.title == 'Ship'), items)

    def test_every_open_item_of_a_ticket_is_named(self):
        self.assertEqual(self.shared('[blocked-by:: #50100]'), ['#50100 Build', '#50100 Follow-up'])

    def test_a_ticket_item_named_by_id_leaves_the_tickets_others_listed(self):
        build = item_id('Build it. Tracked as [#50100](u)')
        self.assertEqual(self.shared(f'[after:: {build}] [blocked-by:: #50100]'),
                         ['Build', '#50100 Follow-up'])

    def test_a_ticket_done_only_on_its_effort_branch_still_holds(self):
        items = vault(wait_line=WAIT_LINE.replace('[[conn]]', '#50452')) + scan_notes([
            ('efforts/works/conn2.md', note('active', '- [x] Done there. Tracked as [#50452](u). '
                                            '[title:: There] [needs:: task] [status:: done]'))])
        there = items[-1]
        self.assertEqual(waits_on(waiting(items), items), [])
        there.read_from, there.branch, there.home = 'origin/effort/c', 'effort/c', 'open'
        self.assertEqual(waits_on(waiting(items), items),
                         ['#50452 conn2 · There · done on its branch'])

    def test_a_wait_written_twice_is_listed_once(self):
        self.assertEqual(self.waits('[blocked-by:: #99999] [blocked-by:: #99999]'),
                         ['#99999 · not in the vault'])

    def test_an_unreadable_wait_is_shown_as_written(self):
        self.assertEqual(self.waits('[blocked-by:: the backend]'), ['the backend · not in the vault'])

    def test_an_item_typed_effort_on_another_map_does_not_break_the_panel(self):
        items = scan_notes([
            ('efforts/works/lang.md', note('active', f'- [ ] Ship it. [after:: {item_id("Odd one")}] '
                                           '[status:: open]')),
            ('efforts/works/conn.md', note('active', '- [ ] Odd one. [title:: Odd] [needs:: effort] '
                                           '[status:: open]'))])
        with mock.patch('aios.vault.open_items.flow.scan', return_value=items), \
                mock.patch('aios.vault.open_items.flow.read_claims', return_value={}):
            got = flow_json('lang', pathlib.Path('/nowhere'), self_handle='stefan')
        self.assertEqual([o['title'] for o in got['outside']], ['conn · Odd ▶'])

    def plan(self, *under):
        """What a build waits on after a done plan with [under] below it, and the plan itself."""
        items = scan_notes([('efforts/works/lang.md', note(
            'active', f'- [x] Plan it. [title:: Plan] [needs:: plan] [status:: done]', *under,
            f'- [ ] Build it. [title:: Build] [needs:: build] [after:: {item_id("Plan it")}] '
            '[status:: open]'))])
        plan, build = (next(i for i in items if i.title == t) for t in ('Plan', 'Build'))
        return waits_on(build, items), waits_on(plan, items)

    def test_a_done_plan_nobody_approved_is_still_waited_on(self):
        self.assertEqual(self.plan(), (['Plan · not approved'], ['a person']))

    def test_an_approved_plan_is_not(self):
        self.assertEqual(self.plan('    → 2026-12-10 approved: stefan'), ([], []))

    def test_a_blocker_done_only_on_its_effort_branch_says_so(self):
        items = vault(wait_line=WAIT_LINE.replace(
            '[blocked-by:: [[conn]]]', f'[after:: {item_id("Research it")}]'))
        work = next(i for i in items if i.title == 'Research')
        self.assertEqual(waits_on(waiting(items), items), [])
        work.read_from, work.branch, work.home = 'origin/effort/conn', 'effort/conn', 'open'
        self.assertEqual(waits_on(waiting(items), items),
                         ['conn · Research · done on its branch'])

    def test_an_effort_with_no_note_keeps_its_own_spelling_on_its_node(self):
        flow = self.panel(WAIT_LINE.replace('[[conn]]', '[[not-yet]]'))
        self.assertEqual(flow['outside'][0]['title'], 'not-yet · no effort note')
        self.assertEqual(flow['nodes'][0]['waits'], ['not-yet · no effort note'])

    def panel(self, line=WAIT_LINE, conn='active'):
        items = vault(conn, line)
        with mock.patch('aios.vault.open_items.flow.scan', return_value=items), \
                mock.patch('aios.vault.open_items.flow.read_claims', return_value={}):
            return flow_json('lang', pathlib.Path('/nowhere'), self_handle='stefan')

    def test_the_panel_names_the_effort_on_its_node_and_under_the_item(self):
        flow = self.panel()
        self.assertEqual([o['title'] for o in flow['outside']], ['conn · active · 2 open'])
        self.assertEqual(flow['nodes'][0]['waits'], ['conn · active · 2 open'])

    def test_a_done_item_waits_on_nothing(self):
        line = WAIT_LINE.replace('- [ ]', '- [x]').replace('[status:: open]', '[status:: done]')
        self.assertEqual(self.panel(line)['nodes'][0]['waits'], [])


class Redraw(unittest.TestCase):
    """50663-AC5: the ledger run redraws every map whose drawing changed."""

    def test_both_sides_are_redrawn_once(self):
        with tempfile.TemporaryDirectory() as d:
            src = pathlib.Path(d)
            (src / 'efforts' / 'works').mkdir(parents=True)
            stale = f'\n## Task flow\n\n{graph.GRAPH_OPEN}\nold\n{graph.GRAPH_CLOSE}\n'
            for name, status, line in (('lang', 'active', WAIT_LINE),
                                       ('conn', 'active', '- [ ] Q? [needs:: grill] '
                                        '[assignee:: stefan] [status:: open]')):
                (src / 'efforts' / 'works' / f'{name}.md').write_text(
                    note(status, line) + stale, encoding='utf-8')
            notes = [(p.relative_to(src).as_posix(), p.read_text(encoding='utf-8'))
                     for p in sorted(src.rglob('*.md'))]
            items = scan_notes(notes)
            self.assertEqual(sorted(redraw_graphs(items, src, TODAY)),
                             ['efforts/works/conn.md', 'efforts/works/lang.md'])
            self.assertIn('lang · ', (src / 'efforts/works/conn.md').read_text())
            self.assertEqual(redraw_graphs(items, src, TODAY), [])

    def test_a_redrawn_note_carries_todays_updated_date(self):
        # The Build fails a changed note whose `updated:` is old; the ledger's own
        # redraw must not make an unrelated PR fail it.
        with tempfile.TemporaryDirectory() as d:
            src = pathlib.Path(d)
            (src / 'efforts' / 'works').mkdir(parents=True)
            path = src / 'efforts' / 'works' / 'lang.md'
            path.write_text(note('active', WAIT_LINE).replace(
                '---\n\n', 'updated: 2026-01-01\n---\n\nupdated: prose stays\n', 1)
                + f'\n## Task flow\n\n{graph.GRAPH_OPEN}\nold\n{graph.GRAPH_CLOSE}\n',
                encoding='utf-8')
            redraw_graphs(scan_notes([('efforts/works/lang.md', path.read_text())]),
                          src, TODAY)
            text = path.read_text()
            self.assertIn('\nupdated: 2026-12-10\n---', text)
            self.assertIn('updated: prose stays', text)

    def test_a_note_without_a_graph_is_left_alone(self):
        with tempfile.TemporaryDirectory() as d:
            src = pathlib.Path(d)
            (src / 'efforts' / 'works').mkdir(parents=True)
            path = src / 'efforts' / 'works' / 'lang.md'
            path.write_text(note('active', WAIT_LINE), encoding='utf-8')
            items = scan_notes([('efforts/works/lang.md', path.read_text())])
            self.assertEqual(redraw_graphs(items, src, TODAY), [])
            self.assertNotIn(graph.GRAPH_OPEN, path.read_text())


class LedgerRun(unittest.TestCase):
    """50663-AC4, AC5 through the command itself: `open-items.py` warns and redraws."""

    def run_ledger(self, wait_line):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = pathlib.Path(tmp.name)
        v = Vault({**DEFAULT_CONFIG, 'assignees': {'self': 'stefan', 'people': {}}},
                  repo_root=repo, aios_dir=repo / 'aiOS')
        works = v.source / 'efforts' / 'works'
        works.mkdir(parents=True)
        stale = f'\n## Task flow\n\n{graph.GRAPH_OPEN}\nold\n{graph.GRAPH_CLOSE}\n'
        (works / 'lang.md').write_text(note('active', wait_line) + stale, encoding='utf-8')
        (works / 'conn.md').write_text(note('active', '- [ ] Q? [needs:: grill] '
                                            '[assignee:: stefan] [status:: open]') + stale,
                                       encoding='utf-8')
        out = io.StringIO()
        with mock.patch.object(cli, 'release_claims', return_value=[]), \
             contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(['--today', TODAY.isoformat()], vault=v), 0)
        return out.getvalue()

    def test_it_redraws_both_maps(self):
        out = self.run_ledger(WAIT_LINE)
        self.assertIn('↻ redrew the task flow in efforts/works/conn.md', out)
        self.assertIn('↻ redrew the task flow in efforts/works/lang.md', out)

    def test_it_warns_on_an_unknown_effort(self):
        out = self.run_ledger(WAIT_LINE.replace('[[conn]]', '[[conectivity]]'))
        self.assertIn('`blocked-by:: [[conectivity]]` names no effort note', out)


class WikiHash(unittest.TestCase):
    def test_a_redrawn_graph_does_not_change_the_source_hash(self):
        # The ledger redraws generated blocks; a redraw must not mark the wiki stale.
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / 'n.md'
            body = '---\nstatus: active\n---\n\nprose\n\n{g}\n{b}\n{c}\n\nmore prose\n'
            p.write_text(body.format(g=graph.GRAPH_OPEN, b='one', c=graph.GRAPH_CLOSE))
            before = wiki_sync.sha256(p)
            p.write_text(body.format(g=graph.GRAPH_OPEN, b='two', c=graph.GRAPH_CLOSE))
            self.assertEqual(wiki_sync.sha256(p), before)
            p.write_text(body.format(g=graph.GRAPH_OPEN, b='two', c=graph.GRAPH_CLOSE)
                         .replace('more prose', 'other prose'))
            self.assertNotEqual(wiki_sync.sha256(p), before)


if __name__ == '__main__':
    unittest.main()
