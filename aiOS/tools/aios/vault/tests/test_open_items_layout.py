#!/usr/bin/env python3
"""Tests for open_items.layout — where the side panel's skill tree puts each node.

Pure functions over the task-flow model, so tested without a vault, like graph.py. What
carries the risk:

  * **A node stays put across polls unless its branch changed.** The panel redraws every
    time the flow changes; a layout that read a node's state, or the note's line order,
    would shuffle the wheel each time someone ticks an item done (51591-AC5).
  * **The wheel reads as chains.** Each chain owns its own wedge, its starters on the
    inner ring with room for their names (51591-AC1).

The second half covers what the panel reads beside the layout: the dated `→` lines and
the scoped-out state, which the committed mermaid must not pick up (51591-AC7).

Run: python3 -m unittest discover -s aiOS/tools/aios/vault/tests -p test_open_items_layout.py
"""
from __future__ import annotations

import math
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))   # aiOS/tools

from aios.vault.open_items import graph, layout, skill_tree  # noqa: E402
from aios.vault.open_items.flow import flow_model  # noqa: E402
from aios.vault.open_items.items import item_id, scan_notes, scoped_out  # noqa: E402


def node(id_, kind='frontier', type_='grilling', title=None):
    return {'id': id_, 'title': title or f'item {id_}', 'type': type_, 'kind': kind}


def model(nodes, edges=(), outside=()):
    return {'map_id': 'm', 'title': 'm', 'nodes': list(nodes), 'outside': list(outside),
            'edges': [(a, b, k) for a, b, k in edges]}


def blocks(*pairs):
    return [(a, b, 'blocks') for a, b in pairs]


def radius(p):
    return math.hypot(p['x'], p['y'])


def angle(p):
    return math.atan2(p['y'], p['x'])


# Two chains and two loose items: a1 → a2 → a3, a1 → a4; b1, b2 → b3; c1; d1.
CHAINS = model([node(i) for i in ('a1', 'a2', 'a3', 'a4', 'b1', 'b2', 'b3', 'c1', 'd1')],
               blocks(('a1', 'a2'), ('a2', 'a3'), ('a1', 'a4'), ('b1', 'b3'), ('b2', 'b3')))


class Label(unittest.TestCase):
    def test_a_short_title_is_shown_whole(self):
        self.assertEqual(layout.label('Pick the PIN'), 'Pick the PIN')

    def test_a_long_title_is_cut_at_24_characters_with_an_ellipsis(self):
        cut = layout.label('Backend story for the cca trips package rewrite')
        self.assertEqual(len(cut), 24)
        self.assertTrue(cut.endswith('…'))

    def test_runs_of_whitespace_collapse(self):
        self.assertEqual(layout.label('a  b\n c'), 'a b c')


class Chains(unittest.TestCase):
    def test_items_joined_by_edges_form_one_chain(self):
        self.assertEqual(layout.chains(CHAINS)[:2],
                         [['a1', 'a2', 'a3', 'a4'], ['b1', 'b2', 'b3']])

    def test_an_edge_less_item_is_a_chain_of_one_after_the_rest(self):
        self.assertEqual(layout.chains(CHAINS)[2:], [['c1'], ['d1']])

    def test_an_edge_to_an_outside_node_joins_nothing(self):
        m = model([node('x'), node('y')], blocks(('o', 'x'), ('o', 'y')), [node('o', 'outside')])
        self.assertEqual(layout.chains(m), [['x'], ['y']])


class StartersAndDepth(unittest.TestCase):
    def test_starters_are_the_items_nothing_points_at(self):
        self.assertEqual(layout.starters(CHAINS), ['a1', 'b1', 'b2', 'c1', 'd1'])

    def test_depth_is_the_longest_run_of_blockers(self):
        m = model([node(i) for i in 'abcd'], blocks(('a', 'b'), ('b', 'c'), ('a', 'c'), ('c', 'd')))
        self.assertEqual(layout.depths(m), {'a': 0, 'b': 1, 'c': 2, 'd': 3})

    def test_a_chain_that_is_all_cycle_still_gets_a_way_in(self):
        m = model([node('p'), node('q')], blocks(('p', 'q'), ('q', 'p')))
        self.assertEqual(layout.starters(m), ['p'])
        self.assertEqual(layout.depths(m), {'p': 0, 'q': 1})


class Place(unittest.TestCase):
    def setUp(self):
        self.wheel = layout.place(CHAINS)
        self.at = self.wheel['nodes']

    def test_starters_sit_on_the_inner_ring(self):
        for s in layout.starters(CHAINS):
            self.assertAlmostEqual(radius(self.at[s]), self.wheel['inner'], delta=0.2)

    def test_every_other_item_sits_further_out_the_deeper_it_is(self):
        self.assertLess(radius(self.at['a1']), radius(self.at['a2']))
        self.assertLess(radius(self.at['a2']), radius(self.at['a3']))
        self.assertGreater(radius(self.at['b3']), radius(self.at['b1']))

    def test_only_a_starter_of_a_chain_of_several_is_named(self):
        named = {i for i, p in self.at.items() if p['label']}
        self.assertEqual(named, {'a1', 'b1', 'b2'})
        self.assertTrue(all(self.at[i]['starter'] for i in ('c1', 'd1')))

    def test_each_chain_owns_its_own_wedge(self):
        spans = {}
        for i, p in self.at.items():
            spans.setdefault(p['chain'], []).append((p['angle'] - layout.START) % (2 * math.pi))
        ranges = sorted((min(v), max(v)) for v in spans.values())
        for (_, hi), (lo, _) in zip(ranges, ranges[1:]):
            self.assertLess(hi, lo)

    def test_a_wedge_is_sized_by_its_chains_item_count(self):
        m = model([node(i) for i in ('a1', 'a2', 'a3', 'a4', 'a5', 'a6', 'z1', 'z2')],
                  blocks(*[(f'a{k}', f'a{k + 1}') for k in range(1, 6)], ('z1', 'z2')))
        big, small = layout.place(m)['wedges']
        self.assertEqual((big['size'], small['size']), (6, 2))
        self.assertAlmostEqual(big['span'] / small['span'], 3, places=4)

    def test_every_node_sits_inside_its_chains_wedge(self):
        for p in self.at.values():
            w = self.wheel['wedges'][p['chain']]
            self.assertGreaterEqual(p['angle'], w['start'] - 1e-6)
            self.assertLessEqual(p['angle'], w['start'] + w['span'] + 1e-6)

    def test_forty_loose_items_leave_no_gaps_between_them(self):
        m = model([node('a'), node('b')] + [node(f'l{k:02}') for k in range(40)],
                  blocks(('a', 'b')))
        wedges = layout.place(m)['wedges']
        covered = sum(w['span'] for w in wedges)
        self.assertGreater(covered, 2 * math.pi - 3 * layout.WEDGE_GAP)

    def test_the_inner_ring_has_room_for_every_starter_name(self):
        long = 'A starter with a long title, cut at twenty-four'
        m = model([node(f's{k}', title=f'{long} {k}') for k in range(7)] + [node('t')],
                  blocks(*[(f's{k}', 't') for k in range(7)]))
        wheel = layout.place(m)
        ring = sorted(angle(wheel['nodes'][f's{k}']) for k in range(7))
        arcs = [(b - a) * wheel['inner'] for a, b in zip(ring, ring[1:])]
        width = len(layout.label(long)) * layout.CHAR_PX
        self.assertGreaterEqual(min(arcs), width)

    def test_the_same_model_always_lands_the_same(self):
        self.assertEqual(layout.place(CHAINS), layout.place(CHAINS))

    def test_an_empty_map_places_nothing(self):
        wheel = layout.place(model([]))
        self.assertEqual((wheel['nodes'], wheel['outside']), ({}, {}))


class Stable(unittest.TestCase):
    """51591-AC5: what a poll changes must not move what it did not touch."""

    def test_a_change_of_state_moves_nothing(self):
        before = layout.place(CHAINS)
        ticked = model([dict(n, kind='done') if n['id'] == 'a2' else n for n in CHAINS['nodes']],
                       CHAINS['edges'])
        self.assertEqual(layout.place(ticked), before)

    def test_moving_an_items_line_in_the_note_moves_nothing(self):
        # A done item moved to another section reorders the scan, and so the model's
        # edges item by item; each item's own blockers keep the order its line names them.
        targets = list(dict.fromkeys(b for _, b, _ in reversed(CHAINS['edges'])))
        edges = [e for t in targets for e in CHAINS['edges'] if e[1] == t]
        shuffled = model(list(reversed(CHAINS['nodes'])), edges)
        self.assertNotEqual(edges, CHAINS['edges'])
        self.assertEqual(layout.place(shuffled)['nodes'], layout.place(CHAINS)['nodes'])

    def test_a_retitled_item_that_is_not_a_starter_moves_nothing(self):
        renamed = model([dict(n, title='renamed') if n['id'] == 'a3' else n
                         for n in CHAINS['nodes']], CHAINS['edges'])
        self.assertEqual(layout.place(renamed)['nodes'], layout.place(CHAINS)['nodes'])


class Branches(unittest.TestCase):
    """A radial tree: each item hangs under one blocker and its subtree gets a slice."""

    def test_an_item_hangs_under_the_first_blocker_its_after_line_names(self):
        # b3 waits on b1 and b2, both starters: it sits in b1's slice, then in b2's.
        one = layout.place(CHAINS)['nodes']
        swapped = model(CHAINS['nodes'], [e for e in CHAINS['edges'] if e != ('b1', 'b3', 'blocks')]
                        + blocks(('b1', 'b3')))
        two = layout.place(swapped)['nodes']
        near = lambda at, s: abs(at['b3']['angle'] - at[s]['angle'])
        self.assertLess(near(one, 'b1'), near(one, 'b2'))
        self.assertLess(near(two, 'b2'), near(two, 'b1'))

    def test_a_lone_starter_fans_its_chain_out_over_its_wedge(self):
        # One starter, three branches: the branches spread, they do not stack in a column.
        m = model([node(i) for i in ('s', 'x', 'y', 'z', 'x2', 'y2', 'z2')],
                  blocks(('s', 'x'), ('s', 'y'), ('s', 'z'), ('x', 'x2'), ('y', 'y2'), ('z', 'z2')))
        at = layout.place(m)['nodes']
        spread = sorted(at[i]['angle'] for i in ('x2', 'y2', 'z2'))
        self.assertGreater(spread[-1] - spread[0], math.pi)

    def test_a_bigger_subtree_gets_a_wider_slice(self):
        m = model([node(i) for i in ('s', 'a', 'b', 'a1', 'a2', 'a3')],
                  blocks(('s', 'a'), ('s', 'b'), ('a', 'a1'), ('a', 'a2'), ('a', 'a3')))
        at = layout.place(m)['nodes']
        kids = sorted(at[i]['angle'] for i in ('a1', 'a2', 'a3'))
        self.assertGreater(kids[-1] - kids[0], math.pi / 2)


class Crossings(unittest.TestCase):
    def test_two_crossing_edges_count_once(self):
        at = {k: {'x': x, 'y': y} for k, x, y in (('a', 0, 0), ('b', 2, 2), ('c', 0, 2), ('d', 2, 0))}
        self.assertEqual(layout.crossings([('a', 'b'), ('c', 'd')], at), 1)

    def test_edges_sharing_an_end_do_not_cross(self):
        at = {k: {'x': x, 'y': y} for k, x, y in (('a', 0, 0), ('b', 2, 2), ('c', 0, 2))}
        self.assertEqual(layout.crossings([('a', 'b'), ('a', 'c')], at), 0)

    def test_starters_that_share_children_are_laid_side_by_side(self):
        # s1 and s3 share both children; laid in id order s2 would sit between them and
        # their edges would cross it. The barycentre pass puts s1 and s3 together.
        m = model([node(i) for i in ('s1', 's2', 's3', 'k1', 'k2', 'k3')],
                  blocks(('s1', 'k1'), ('s3', 'k1'), ('s1', 'k2'), ('s3', 'k2'), ('s2', 'k3')))
        at = layout.place(m)['nodes']
        edges = [(a, b) for a, b, _ in m['edges']]
        self.assertEqual(layout.crossings(edges, at), 0)


class Outside(unittest.TestCase):
    def test_an_outside_node_sits_beyond_every_item_facing_what_it_blocks(self):
        m = model(CHAINS['nodes'], CHAINS['edges'] + blocks(('77', 'b3')),
                  [node('77', 'outside', 'story')])
        wheel = layout.place(m)
        o = wheel['outside']['77']
        self.assertGreater(radius(o), max(radius(p) for p in wheel['nodes'].values()))
        self.assertAlmostEqual(math.cos(angle(o) - wheel['nodes']['b3']['angle']), 1, places=3)

    def test_waiters_on_the_whole_effort_are_spread_around(self):
        out = [node(f'w{k}', 'outside') for k in range(3)]
        m = model([node('x')], [(graph.MAP_ID, f'w{k}', 'holds') for k in range(3)], out)
        at = layout.place(m)['outside']
        angles = sorted(angle(at[f'w{k}']) for k in range(3))
        self.assertTrue(all(b - a > 1 for a, b in zip(angles, angles[1:])))

    def test_a_waiter_that_goes_keeps_the_others_where_they_were(self):
        # 51591-AC5: a waiter on another map leaves the map once it is done.
        out = [node(f'w{k}', 'outside') for k in range(3)]
        holds = [(graph.MAP_ID, f'w{k}', 'holds') for k in range(3)]
        before = layout.place(model([node('x')], holds, out))['outside']
        after = layout.place(model([node('x')], holds[1:], out[1:]))['outside']
        for k in (1, 2):
            self.assertEqual(after[f'w{k}'], before[f'w{k}'])

    def test_a_crowded_ring_does_not_wrap_onto_its_first_node(self):
        items = [node(f'n{k:02}') for k in range(40)]
        out = [node(f'o{k:02}', 'outside') for k in range(30)]
        edges = blocks(*[(f'o{k:02}', 'n39') for k in range(29)], ('o29', 'n10'))
        at = layout.place(model(items, edges, out))['outside']
        pts = [(p['x'], p['y']) for p in at.values()]
        nearest = min(math.dist(a, b) for i, a in enumerate(pts) for b in pts[i + 1:])
        self.assertGreater(nearest, layout.NODE_PX)

    def test_a_ring_too_crowded_for_its_radius_grows(self):
        out = [node(f'w{k:02}', 'outside') for k in range(60)]
        m = model([node('x')], [(graph.MAP_ID, o['id'], 'holds') for o in out], out)
        at = layout.place(m)['outside']
        pts = [(p['x'], p['y']) for p in at.values()]
        nearest = min(math.dist(a, b) for i, a in enumerate(pts) for b in pts[i + 1:])
        self.assertGreater(nearest, layout.NODE_PX)

    def test_two_outside_nodes_on_one_target_do_not_overlap(self):
        m = model([node('x')], blocks(('o1', 'x'), ('o2', 'x')),
                  [node('o1', 'outside'), node('o2', 'outside')])
        at = layout.place(m)['outside']
        self.assertGreater(math.dist((at['o1']['x'], at['o1']['y']),
                                     (at['o2']['x'], at['o2']['y'])), layout.NODE_PX)


class Arrange(unittest.TestCase):
    def test_one_wheel_stays_where_it_was_placed(self):
        wheel = dict(layout.place(CHAINS), name='m')
        laid = layout.arrange([wheel])
        self.assertEqual(laid['wheels'][0]['cx'], 0)
        self.assertEqual(laid['nodes']['a2'], {k: wheel['nodes']['a2'][k] for k in ('x', 'y')})

    def test_two_wheels_do_not_overlap_and_a_bridge_joins_their_nodes(self):
        one = dict(layout.place(model([node('p')])), name='one')
        two = dict(layout.place(model([node('q')])), name='two')
        laid = layout.arrange([one, two], [('p', 'q')])
        a, b = laid['wheels']
        self.assertGreaterEqual(b['cx'] - a['cx'], a['radius'] + b['radius'])
        self.assertEqual(laid['bridges'][0][:2], ('p', 'q'))

    def wheel(self, name, *targets, **where):
        # One item, and an outside node per name in [targets].
        out = [node(t, 'outside') for t in targets]
        m = model([node(f'{name}-i')], [(graph.MAP_ID, t, 'holds') for t in targets], out)
        return {**layout.place(m), 'name': name, **where}

    def assertApart(self, laid):
        for i, a in enumerate(laid['wheels']):
            for b in laid['wheels'][i + 1:]:
                self.assertGreater(math.dist((a['cx'], a['cy']), (b['cx'], b['cy'])),
                                   a['radius'] + b['radius'], (a['name'], b['name']))

    def test_a_new_wheel_opens_in_the_direction_of_the_clicked_node(self):
        # 51597-AC2.
        for target in ('w0', 'w1', 'w2', 'w3'):
            one = self.wheel('one', target)
            laid = layout.arrange([one, self.wheel('two', towards=('one', target))])
            two = laid['wheels'][1]
            self.assertAlmostEqual(
                math.cos(math.atan2(two['cy'], two['cx']) - one['outside'][target]['angle']),
                1, places=5)
            self.assertGreater(math.hypot(two['cx'], two['cy']), one['outer'] + two['radius'])
            self.assertApart(laid)

    def test_it_opens_off_the_wheel_it_was_clicked_on(self):
        two = self.wheel('two', 'x', at=(5000.0, 300.0))
        three = self.wheel('three', towards=('two', 'x'))
        at = layout.arrange([self.wheel('one'), two, three])['wheels'][2]
        self.assertAlmostEqual(math.dist((at['cx'], at['cy']), (5000, 300)),
                               two['radius'] + three['radius'] + layout.WHEEL_GAP, delta=0.2)

    def test_a_taken_direction_slides_to_the_nearest_free_angle(self):
        one = self.wheel('one', 'x')
        aim = one['outside']['x']['angle']
        first = layout.arrange([one, self.wheel('two', towards=('one', 'x'))])['wheels'][1]
        laid = layout.arrange([one, self.wheel('two', at=(first['cx'], first['cy'])),
                               self.wheel('three', towards=('one', 'x'))])
        three = laid['wheels'][2]
        self.assertApart(laid)
        slid = abs(math.remainder(math.atan2(three['cy'], three['cx']) - aim, 2 * math.pi))
        # Three equal wheels touching: the third sits just past the angle they make.
        self.assertGreater(slid, 0)
        self.assertLess(slid, math.radians(62))

    def test_wheels_opened_without_end_never_overlap_and_never_move(self):
        # 51597-AC2, AC3, AC5: twenty wheels, every one towards the same node, then a
        # chain hanging off the last. Ringed in, a wheel lands further out.
        wheels = [self.wheel('w0', 'x')]
        for k in range(1, 26):
            source = 'w0' if k < 20 else f'w{k - 1}'
            before = layout.arrange(wheels)['wheels'] if len(wheels) > 1 else []
            laid = layout.arrange([*wheels, self.wheel(f'w{k}', 'x', towards=(source, 'x'))])
            self.assertEqual(laid['wheels'][:-1][:len(before)], before)
            self.assertApart(laid)
            new = laid['wheels'][-1]
            wheels.append(self.wheel(f'w{k}', 'x', at=(new['cx'], new['cy'])))

    def test_closing_a_wheel_leaves_the_others_where_they_are(self):
        # 51597-AC3, AC6: a wheel opened from the closed one keeps its centre.
        spots = {'two': (900.0, 0.0), 'three': (1800.0, 50.0)}
        laid = layout.arrange([self.wheel('one'), self.wheel('three', at=spots['three'])])
        self.assertEqual((laid['wheels'][1]['cx'], laid['wheels'][1]['cy']), spots['three'])

    def test_a_wheel_whose_source_is_gone_still_opens_clear_of_the_rest(self):
        self.assertApart(layout.arrange([self.wheel('one'), self.wheel('two', at=(400.0, 0.0)),
                                         self.wheel('three', towards=('closed', 'x'))]))

    def test_a_bridge_to_a_whole_effort_ends_at_its_centre(self):
        laid = layout.arrange([self.wheel('one'), self.wheel('two', at=(700.0, 20.0))],
                              [(layout.centre('two'), 'one-i')])
        self.assertEqual(laid['bridges'][0][2:4], (700.0, 20.0))

    def test_a_bridge_ends_at_the_item_not_at_its_copy_on_an_outer_ring(self):
        one = self.wheel('one', 'two-i')
        two = self.wheel('two', at=(700.0, 0.0))
        laid = layout.arrange([one, two], [('two-i', 'one-i')])
        self.assertEqual(laid['nodes']['two-i']['x'], round(two['nodes']['two-i']['x'] + 700, 1))


class Page(unittest.TestCase):
    """The panel's page: plain SVG and vanilla JS, nothing fetched but the flow."""

    def test_it_loads_nothing_from_the_network(self):
        # 51591-AC6: no CDN, no font, no library — it draws with the network off.
        page = skill_tree.PAGE.replace('http://www.w3.org/2000/svg', '')
        self.assertNotIn('://', page)
        self.assertNotRegex(page, r'<script[^>]+src=|<link[^>]+href=|@import')

    def test_it_only_reads_the_flow(self):
        # Read-only: the one request it makes is a GET of /flow.json, naming its open wheels.
        self.assertEqual(re.findall(r'fetch\(([^,)]+)', skill_tree.PAGE),
                         ['"/flow.json" + asked'])
        self.assertNotRegex(skill_tree.PAGE, r'method:\s*"(POST|PUT|DELETE|PATCH)"')

    def test_which_wheels_are_open_is_held_by_the_page_alone(self):
        # 51597-AC7: a reload starts over, so nothing is stored or put in the address.
        self.assertNotRegex(skill_tree.PAGE, r'localStorage|sessionStorage|cookie|history\.|location')

    def test_the_drawer_copies_the_claim_command(self):
        self.assertIn('python3 aiOS/tools/vault/open-items.py --claim ', skill_tree.PAGE)

    def test_what_is_left_is_listed_before_the_tree(self):
        # The list shows the names and waits the server resolved, not ones it works out.
        page = skill_tree.PAGE
        self.assertLess(page.index('id="left"'), page.index('id="stage"'))
        self.assertIn('n.waits.join', page)

    def test_the_effort_name_is_its_one_placeholder(self):
        self.assertEqual(set(re.findall(r'\{\{(\w+)\}\}', skill_tree.PAGE)), {'effort'})

    def test_only_a_web_address_becomes_a_ticket_link(self):
        # A `javascript:` URL in a note stays text: the link needs http(s).
        self.assertIn(r'if (/^https?:\/\//.test(n.ticket_url))', skill_tree.PAGE)

    def test_the_server_escapes_the_effort_name_into_the_page(self):
        import threading
        import urllib.request
        from aios.vault.open_items.flow import make_server
        with tempfile.TemporaryDirectory() as tmp:
            server = make_server('<b>x</b>', 0, pathlib.Path(tmp), self_handle='me')
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                url = f'http://127.0.0.1:{server.server_address[1]}/'
                with urllib.request.urlopen(url, timeout=5) as r:
                    page = r.read().decode('utf-8')
            finally:
                server.shutdown()
                server.server_close()
        self.assertIn('&lt;b&gt;x&lt;/b&gt;', page)
        self.assertNotIn('<b>x</b>', page)

    @unittest.skipUnless(shutil.which('node'), 'node is not installed')
    def test_its_script_parses(self):
        script = skill_tree.PAGE.split('<script>', 1)[1].split('</script>', 1)[0]
        with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as f:
            f.write(script)
        self.addCleanup(pathlib.Path(f.name).unlink)
        done = subprocess.run(['node', '--check', f.name], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)


def note(*lines):
    return [('efforts/works/eff.md', '\n'.join(('## Open items',) + lines) + '\n')]


class TrailAndScopedOut(unittest.TestCase):
    """The drawer's history lines, and the scoped-out state only the panel draws."""

    DONE = '- [x] Ask the carriers [needs:: grill] [status:: done]'
    NEXT = '- [ ] Build the screen [needs:: build] [after:: {}] [status:: open]'

    def items(self, *under):
        first = item_id('Ask the carriers')
        return scan_notes(note(self.DONE, *under, self.NEXT.format(first)))

    def test_the_dated_lines_under_an_item_are_its_trail(self):
        items = self.items('    → 2026-12-20 raised: from the grilling',
                           '    → 2026-12-22 answered: yes')
        self.assertEqual(items[0].trail, ['→ 2026-12-20 raised: from the grilling',
                                          '→ 2026-12-22 answered: yes'])
        self.assertEqual(items[1].trail, [])

    def test_a_line_after_the_item_ends_is_not_its_trail(self):
        items = scan_notes(note(self.DONE, '', '→ 2026-12-22 loose prose'))
        self.assertEqual(items[0].trail, [])

    def test_an_approval_line_is_in_the_trail_too(self):
        items = self.items('    → 2026-12-22 approved: stefan')
        self.assertEqual(items[0].trail, ['→ 2026-12-22 approved: stefan'])

    def test_scoped_out_needs_the_line_and_the_item_done(self):
        self.assertTrue(scoped_out(self.items('    → 2026-12-22 scoped out: moved to v2')[0]))
        self.assertTrue(scoped_out(self.items('    → 2026-12-22 scoped out (Stéfan): no')[0]))
        self.assertFalse(scoped_out(self.items('    → 2026-12-22 answered: yes')[0]))
        open_one = scan_notes(note('- [ ] Ask [status:: open]', '    → 2026-12-22 scoped out: x'))
        self.assertFalse(scoped_out(open_one[0]))

    def test_the_panel_draws_a_scoped_out_item_removed(self):
        items = self.items('    → 2026-12-22 scoped out: moved to v2')
        kinds = {n['title']: n['kind'] for n in flow_model(items, 'eff', {}, cut=True)['nodes']}
        self.assertEqual(kinds['Ask the carriers'], 'removed')

    def test_the_committed_task_flow_still_draws_it_done(self):
        # 51591-AC7: the note's graph block must not change under the ledger.
        items = self.items('    → 2026-12-22 scoped out: moved to v2')
        plain = scan_notes(note(self.DONE, self.NEXT.format(item_id('Ask the carriers'))))
        self.assertEqual(graph.render(flow_model(items, 'eff', {})),
                         graph.render(flow_model(plain, 'eff', {})))
        self.assertNotIn('removed', graph.render(flow_model(items, 'eff', {})))


if __name__ == '__main__':
    unittest.main()
