#!/usr/bin/env python3
"""Tests for the live panel's connected efforts (51597): several wheels joined by links.

The page holds which wheels are open and where each one's centre is, and sends that with
every poll; `flow_json` answers with every wheel in one frame. What carries the risk:

  * **A link is drawn once, in the right form**: an outside node while the other effort is
    closed, a bridge between the two real items while it is open.
  * **An open wheel never moves**, whatever opens or closes beside it.
  * **The query is input.** A name reaches nothing but a comparison with the scan.

Run: python3 -m unittest discover -s aiOS/tools/aios/vault/tests -p test_open_items_connected.py
"""
from __future__ import annotations

import json
import math
import pathlib
import sys
import threading
import unittest
import urllib.parse
import urllib.request
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))   # aiOS/tools

from aios.vault.open_items import flow, layout  # noqa: E402
from aios.vault.open_items.items import item_id, scan_notes  # noqa: E402


def line(title, *fields, done=False, ticket=''):
    tracked = f' Tracked as [#{ticket}](https://x/{ticket})' if ticket else ''
    return (f'- [{"x" if done else " "}] {title}.{tracked} [title:: {title}] [needs:: task] '
            + ' '.join(fields) + f' [status:: {"done" if done else "open"}]')


def ident(title, ticket=''):
    return next(iter(item_id(i.desc) for i in scan_notes(
        [('efforts/works/x.md', line(title, ticket=ticket))])))


def note(*lines, status='active'):
    return f'---\nstatus: {status}\n---\n\n## Open items\n\n' + '\n'.join(lines) + '\n'


A1, A2, A3, A4 = (ident(t) for t in ('A one', 'A two', 'A three', 'A four'))
B1, B2 = ident('B one'), ident('B two', '50700')
C1 = ident('C one')


def vault(a_done=False, scoped=False):
    """trips ⇄ agents, both ways; agents → shell, a whole effort; trips → a lost ticket."""
    b1 = line('B one', done=True)
    return scan_notes([
        ('efforts/works/trips.md', note(
            line('A one', f'[after:: {B1}]', done=a_done),
            line('A two', '[blocked-by:: #50700]'),
            line('A three', '[blocked-by:: #50999]'),
            line('A four', done=True))),
        ('efforts/works/agents.md', note(
            b1 + ('\n    → 2026-12-23 scoped out: later' if scoped else ''),
            line('B two', f'[after:: {A4}]', '[blocked-by:: [[shell]]]', ticket='50700'))),
        ('efforts/works/shell.md', note(line('C one'))),
        ('calendar/days/2026-12-23.md', note(line('Buy milk'))),
    ])


class Case(unittest.TestCase):
    def setUp(self):
        self.items = vault()
        for name, value in (('scan', lambda *a, **k: self.items), ('read_claims', lambda d: {})):
            patcher = mock.patch.object(flow, name, side_effect=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def flow(self, *opened, start='trips'):
        query = 'open=' + urllib.parse.quote(json.dumps(list(opened)))
        return flow.flow_json(start, pathlib.Path('/nowhere'), self_handle='me',
                              opened=flow.parse_open(query))

    def open(self, *steps, start='trips'):
        """Open each (effort, from, node) in turn, as the page does; the last flow."""
        held, f = [], None
        for effort, source, node in steps:
            f = self.flow(*held, {'effort': effort, 'from': source, 'node': node}, start=start)
            held = [{'effort': w['effort'], 'x': w['cx'], 'y': w['cy']} for w in f['wheels']]
        self.held = held
        return f

    @staticmethod
    def outside(wheel):
        return {o['id']: o['effort'] for o in wheel['outside']}

    @staticmethod
    def places(wheel):
        return {n['id']: (n['x'], n['y']) for n in wheel['nodes'] + wheel['outside']}

    @staticmethod
    def bridges(f):
        return {(b['a'], b['b']): b['state'] for b in f['bridges']}


AGENTS = ('agents', 'trips', B1)
SHELL = ('shell', 'agents', 'shell')


class Closed(Case):
    """Each outside node says which effort a double-click opens."""

    def test_an_after_and_a_ticket_name_the_effort_that_holds_them(self):
        self.assertEqual(self.outside(self.flow()), {B1: 'agents', '50700': 'agents', '50999': ''})

    def test_an_effort_blocker_and_its_waiter_name_each_other(self):
        self.assertEqual(self.outside(self.flow(start='agents')), {A4: 'trips', 'shell': 'shell'})
        self.assertEqual(self.outside(self.flow(start='shell')), {B2: 'agents'})

    def test_a_blocker_with_no_effort_note_opens_nothing(self):
        self.items = scan_notes([('efforts/works/a.md',
                                  note(line('A one', '[blocked-by:: [[gone]]]')))])
        self.assertEqual(self.outside(self.flow(start='a')), {'gone': ''})

    def test_an_effort_that_owns_no_item_still_opens(self):
        self.items = scan_notes([
            ('efforts/works/a.md', note(line('A one', '[blocked-by:: [[bare]]]', done=True))),
            ('efforts/works/bare.md', note(status='shipped'))])
        f = self.open(('bare', 'a', 'bare'), start='a')
        self.assertEqual((f['wheels'][0]['nodes'], f['wheels'][0]['total']), ([], 0))
        self.assertEqual(self.bridges(f), {(layout.centre('bare'), A1): 'lit'})


class Opened(Case):
    def test_the_other_efforts_wheel_is_drawn_beside_this_one(self):
        # 51597-AC1, AC2.
        f = self.open(AGENTS)
        wheel, = f['wheels']
        self.assertEqual({n['id'] for n in wheel['nodes']}, {B1, B2})
        self.assertGreater(math.hypot(wheel['cx'], wheel['cy']), f['radius'] + wheel['radius'])
        clicked = self.places(self.flow())[B1]
        self.assertAlmostEqual(math.atan2(wheel['cy'], wheel['cx']),
                               math.atan2(clicked[1], clicked[0]), places=2)

    def test_every_link_either_way_joins_the_two_items(self):
        # 51597-AC4: the ticket's carrier, not the ticket; and B two waits on A four.
        f = self.open(AGENTS)
        self.assertEqual(set(self.bridges(f)), {(B1, A1), (B2, A2), (A4, B2)})
        at = {**self.places(f), **self.places(f['wheels'][0])}
        for b in f['bridges']:
            self.assertEqual(((b['x1'], b['y1']), (b['x2'], b['y2'])), (at[b['a']], at[b['b']]))

    def test_an_open_effort_is_never_an_outside_node_too(self):
        f = self.open(AGENTS, SHELL)
        self.assertEqual([self.outside(w) for w in (f, *f['wheels'])], [{'50999': ''}, {}, {}])

    def test_a_link_to_a_whole_effort_ends_at_its_centre(self):
        f = self.open(AGENTS, SHELL)
        shell = f['wheels'][1]
        b = next(b for b in f['bridges'] if b['a'] == shell['centre'])
        self.assertEqual((b['x1'], b['y1'], b['b']), (shell['cx'], shell['cy'], B2))

    def test_a_bridge_is_gold_once_both_items_are_done(self):
        self.assertEqual(self.bridges(self.open(AGENTS))[B1, A1], '')
        self.items = vault(a_done=True)
        self.assertEqual(self.bridges(self.open(AGENTS))[B1, A1], 'lit')

    def test_a_scoped_out_end_cuts_the_bridge(self):
        self.items = vault(a_done=True, scoped=True)
        self.assertEqual(self.bridges(self.open(AGENTS))[B1, A1], 'cut')

    def test_a_ticket_also_carried_in_a_closed_effort_keeps_its_node(self):
        self.items += scan_notes([('efforts/works/late.md',
                                   note(line('Late half', ticket='50700')))])
        f = self.open(AGENTS)
        self.assertEqual(self.outside(f), {'50700': 'late', '50999': ''})
        self.assertIn((B2, A2), self.bridges(f))


class NothingMoves(Case):
    """51597-AC3, AC6, AC7."""

    def test_opening_and_closing_leave_every_other_wheel_in_place(self):
        alone = self.places(self.flow())
        two = self.open(AGENTS)
        three = self.open(AGENTS, SHELL)
        shut = self.flow(*[w for w in self.held if w['effort'] != 'agents'])
        for f in (two, three, shut):
            for key, at in self.places(f).items():
                self.assertEqual(at, alone[key])
        for before, after in ((two['wheels'][0], three['wheels'][0]),
                              (three['wheels'][1], shut['wheels'][0])):
            old, new = self.places(before), self.places(after)
            self.assertEqual({k: new[k] for k in old.keys() & new.keys()},
                             {k: old[k] for k in old.keys() & new.keys()})
            self.assertEqual([before[k] for k in ('cx', 'cy', 'radius')],
                             [after[k] for k in ('cx', 'cy', 'radius')])

    def test_closing_turns_its_links_back_into_outside_nodes(self):
        self.open(AGENTS, SHELL)
        f = self.flow(*[w for w in self.held if w['effort'] != 'agents'])
        self.assertEqual([w['effort'] for w in f['wheels']], ['shell'])
        self.assertEqual(self.outside(f), self.outside(self.flow()))
        self.assertEqual(self.outside(f['wheels'][0]), {B2: 'agents'})
        self.assertEqual(f['bridges'], [])

    def test_a_poll_after_an_item_changed_keeps_the_wheels(self):
        before = self.open(AGENTS, SHELL)
        self.items = vault(a_done=True)
        after = self.flow(*self.held)
        for a, b in zip(before['wheels'], after['wheels'], strict=True):
            self.assertEqual((a['effort'], self.places(a)), (b['effort'], self.places(b)))


class TheQueryIsInput(Case):
    def test_a_name_the_scan_does_not_know_opens_nothing(self):
        for name in ('nope', '../../etc/passwd', '', 'day:2026-12-23', 'trips'):
            self.assertEqual(self.flow({'effort': name, 'x': 1, 'y': 1})['wheels'], [], name)

    def test_the_only_path_used_is_the_vaults(self):
        self.flow({'effort': '../../etc/passwd', 'from': '/etc', 'node': '/x'})
        self.assertEqual([c.args[1] for c in flow.scan.call_args_list], [pathlib.Path('/nowhere')])

    def test_malformed_entries_are_dropped(self):
        ok = {'effort': 'agents', 'x': 900, 'y': 0.5}
        for bad in ('', 'open=', 'open=%7B', 'open=3', 'open=' + '[' * 50_000, 'other=1',
                    'open=' + json.dumps([1, None, [], {'effort': 3, 'x': 1, 'y': 1},
                                          {'effort': 'agents'}, {'effort': 'agents', 'x': 1},
                                          {'effort': 'agents', 'x': float('nan'), 'y': 1},
                                          {'effort': 'agents', 'x': True, 'y': 1},
                                          {'effort': 'agents', 'x': 1e300, 'y': 1}])):
            self.assertEqual(flow.parse_open(bad), [], bad[:40])
        self.assertEqual(flow.parse_open('open=' + json.dumps([ok, ok])),
                         [{'effort': 'agents', 'at': (900, 0.5)}])

    def test_the_server_reads_the_wheels_from_the_query(self):
        server = flow.make_server('trips', 0, pathlib.Path('/nowhere'), self_handle='me')
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        ask = urllib.parse.quote(json.dumps([{'effort': 'agents', 'x': 900, 'y': 0}]))
        url = f'http://127.0.0.1:{server.server_address[1]}/flow.json?open={ask}'
        with urllib.request.urlopen(url, timeout=5) as r:
            f = json.loads(r.read())
        self.assertEqual([(w['effort'], w['cx']) for w in f['wheels']], [('agents', 900)])


if __name__ == '__main__':
    unittest.main()
