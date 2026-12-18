#!/usr/bin/env python3
"""Tests for open_items.graph — the mermaid rendering and the note surgery.

This module was written as pure functions over a plain dict precisely so it could
be tested without a live map, and this is that test. Two things carry real risk:

  * **`write` must touch only the block between the markers.** The prose around it
    is the observations a human read off the shape — the one part of the note no
    projection can regenerate, and the one thing a bad splice destroys silently.
  * **The legend must only claim what is on the board.** A glyph or a classDef for
    a state that appears nowhere reads as an assertion about the map.

Run: python3 -m unittest discover -s aiOS/tools/aios/vault/tests -p test_open_items_graph.py
"""
from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))   # aiOS/tools

from aios.vault.open_items import graph as wg  # noqa: E402


def node(id_, kind='frontier', type_='grilling', title='a question'):
    return {'id': id_, 'title': title, 'type': type_, 'kind': kind}


def model(nodes=None, edges=None, outside=None, title='a map'):
    return {'map_id': 45685, 'title': title, 'nodes': nodes or [],
            'outside': outside or [], 'edges': edges or []}


class Wrap(unittest.TestCase):
    def test_short_titles_are_left_alone(self):
        self.assertEqual(wg._wrap('short enough'), 'short enough')

    def test_long_titles_break_because_mermaid_does_not_soft_wrap(self):
        out = wg._wrap('one two three four five six seven eight nine ten', width=20)
        self.assertIn('<br/>', out)
        self.assertTrue(all(len(line) <= 20 for line in out.split('<br/>')))

    def test_a_single_overlong_word_is_not_lost(self):
        self.assertEqual(wg._wrap('x' * 50, width=10), 'x' * 50)

    def test_empty_text_stays_empty(self):
        self.assertEqual(wg._wrap(''), '')

    def test_quotes_and_brackets_are_neutralised(self):
        # Both break a quoted mermaid label.
        self.assertEqual(wg._label('say "hi" [now]'), "say 'hi' (now)")

    def test_other_punctuation_survives(self):
        # Only the two characters that break a label are touched; ticket titles are
        # full of arrows, commas and parentheses.
        self.assertEqual(wg._label('cache → bundle, then refresh (3d)'),
                         'cache → bundle, then refresh (3d)')


class Roots(unittest.TestCase):
    def test_a_lone_ticket_is_a_root(self):
        self.assertEqual(wg._roots(model([node(1)])), [1])

    def test_a_blocked_ticket_is_not_a_root(self):
        out = wg._roots(model([node(1), node(2)], [(1, 2, 'blocks')]))
        self.assertEqual(out, [1])

    def test_a_satisfied_edge_still_removes_a_root(self):
        # It still descends from its blocker, not from the loose idea.
        self.assertEqual(wg._roots(model([node(1), node(2)], [(1, 2, 'blocks')])), [1])

    def test_a_spun_out_edge_does_not_claim_a_root(self):
        # Its target is outside the box, so nothing inside points at it.
        out = wg._roots(model([node(1)], [(1, 999, 'spun')]))
        self.assertEqual(out, [1])

    def test_an_empty_map_has_no_roots(self):
        self.assertEqual(wg._roots(model()), [])


class Render(unittest.TestCase):
    def test_a_node_carries_glyph_id_type_and_title(self):
        out = wg.render(model([node(1, 'frontier', 'grilling', 'why?')]))
        self.assertIn('N1["▶ 1 · grilling<br/>why?"]', out)

    def test_each_state_uses_its_own_glyph(self):
        for kind, (glyph, _) in wg.GRAPH_STATES.items():
            if kind == 'outside':
                continue
            out = wg.render(model([node(1, kind)]))
            self.assertIn(f'N1["{glyph} 1', out)

    def test_sibling_roots_are_stacked_rather_than_laid_side_by_side(self):
        # Top-down still puts siblings in one row; a side panel is tall, not wide.
        out = wg.render(model([node(1), node(2), node(3)]))
        self.assertIn('N1 ~~~ N2', out)
        self.assertIn('N2 ~~~ N3', out)

    def test_a_heading_replaces_the_map_label(self):
        # An effort has no map number; `map onboarding · onboarding` says it twice.
        m = model([node(1)])
        m['heading'] = 'onboarding'
        self.assertIn('subgraph MAP["onboarding"]', wg.render(m))

    def test_without_a_heading_the_map_label_is_unchanged(self):
        self.assertIn('subgraph MAP["map 45685 · a map"]', wg.render(model([node(1)])))

    def test_the_map_box_lays_out_top_down_too(self):
        # Measured in mermaid 11: without it the box ranks the stacked roots sideways,
        # 2891 x 589 px for eight roots; with it, 973 x 1666.
        lines = wg.render(model([node(1), node(2)])).splitlines()
        self.assertEqual(lines[lines.index(next(l for l in lines if 'subgraph MAP' in l)) + 1].strip(),
                         'direction TB')

    def test_a_single_root_needs_no_stacking(self):
        self.assertNotIn('~~~', wg.render(model([node(1)])))

    def test_the_origin_is_drawn_and_dotted_to_the_roots(self):
        out = wg.render(model([node(1)]))
        self.assertIn(f'{wg.ORIGIN_ID}(["{wg.ORIGIN_LABEL}"])', out)
        self.assertIn(f'{wg.ORIGIN_ID} -.-> N1', out)

    def test_an_empty_map_draws_no_origin(self):
        self.assertNotIn(wg.ORIGIN_ID, wg.render(model()))

    def test_the_three_edge_kinds_render_differently(self):
        out = wg.render(model([node(1), node(2)],
                              [(1, 2, 'blocks'), (1, 2, 'carved')]))
        self.assertIn('N1 --> N2', out)
        self.assertIn('N1 -. carved out .-> N2', out)

    def test_a_spun_out_edge_leaves_the_subgraph(self):
        out = wg.render(model([node(1)], [(1, 999, 'spun')],
                              outside=[node(999, 'outside', 'bug', 'a bug')]))
        body, after = out.split('    end', 1)
        self.assertNotIn('N999', body)
        self.assertIn('N1 == spun out ==> N999', after)

    def test_only_states_present_appear_in_the_legend(self):
        out = wg.render(model([node(1, 'done')]))
        self.assertIn('resolved', out)
        self.assertNotIn('scoped out', out)

    def test_only_pairs_present_get_a_classdef(self):
        out = wg.render(model([node(1, 'frontier', 'grilling')]))
        self.assertIn('classDef frontier_grilling', out)
        self.assertNotIn('classDef frontier_research', out)

    def test_untyped_tickets_do_not_produce_an_invalid_class_name(self):
        out = wg.render(model([node(1, 'frontier', '?')]))
        self.assertIn('frontier_untyped', out)
        self.assertNotIn('frontier_?', out)

    def test_flat_states_ignore_type(self):
        out = wg.render(model([node(1, 'removed', 'grilling')]))
        self.assertIn('classDef removed ', out)
        self.assertNotIn('removed_grilling', out)

    def test_blocked_and_done_dim_the_fill(self):
        live = wg.TYPE_STYLES['grilling'][0]
        dim = wg.TYPE_STYLES['grilling'][1]
        self.assertIn(f'fill:{dim}', wg._classdef('blocked', 'grilling'))
        self.assertIn(f'fill:{live}', wg._classdef('frontier', 'grilling'))

    def test_the_fill_legend_appears_only_when_something_is_typed(self):
        self.assertIn('Fill is the ticket type', wg.render(model([node(1, 'frontier')])))
        self.assertNotIn('Fill is the ticket type', wg.render(model([node(1, 'removed')])))

    def test_a_quote_in_the_map_title_cannot_break_the_subgraph(self):
        out = wg.render(model(title='the "big" one'))
        self.assertIn("the 'big' one", out)

    def test_the_output_is_a_closed_mermaid_fence(self):
        out = wg.render(model([node(1)]))
        self.assertTrue(out.startswith('```mermaid'))
        self.assertEqual(out.count('```'), 2)


class EdgeKindsAndTypes(unittest.TestCase):
    def test_every_edge_kind_has_an_arrow(self):
        # A kind with no ARROWS entry raises KeyError at render time rather than
        # drawing something wrong.
        out = wg.render(model([node(1), node(2), node(3)],
                              [(1, 2, 'blocks'), (2, 3, 'carved'), (3, 999, 'spun'),
                               (wg.MAP_ID, 998, 'holds')],
                              outside=[node(999, 'outside', 'bug', 'a bug'),
                                       node(998, 'outside', 'task', 'a waiting item')]))
        for arrow in wg.ARROWS.values():
            self.assertIn(arrow, out)

    def test_every_needs_type_has_a_fill(self):
        # A type with no TYPE_STYLES entry silently renders grey and loses its legend
        # word — which is how a new `needs::` value goes unnoticed on the shape. The
        # values are the wayfinder skill's table; flow maps them to a fill the same way.
        from aios.vault.open_items.flow import NEEDS_TO_TYPE  # noqa: PLC0415
        for needs in ('research', 'review', 'grill', 'prototype', 'plan', 'task'):
            self.assertIn(NEEDS_TO_TYPE.get(needs, needs), wg.TYPE_STYLES, f'{needs} has no fill')


class Write(unittest.TestCase):
    def note(self, text: str) -> pathlib.Path:
        path = pathlib.Path(tempfile.mkdtemp()) / 'note.md'
        path.write_text(text)
        return path

    def test_an_existing_block_is_replaced(self):
        path = self.note(f'# T\n\n{wg.GRAPH_OPEN}\nOLD\n{wg.GRAPH_CLOSE}\n\ntail\n')
        wg.write(path, 'NEW')
        out = path.read_text()
        self.assertIn('NEW', out)
        self.assertNotIn('OLD', out)

    def test_the_prose_around_it_survives(self):
        # The observations a human read off the shape — the reason this is a splice
        # and not a rewrite.
        path = self.note(f'# T\n\nbefore\n\n{wg.GRAPH_OPEN}\nOLD\n{wg.GRAPH_CLOSE}\n\n'
                         f'What the shape shows: something only a human can say.\n')
        wg.write(path, 'NEW')
        out = path.read_text()
        self.assertIn('before', out)
        self.assertIn('only a human can say', out)

    def test_a_close_marker_quoted_before_the_block_is_not_the_block(self):
        # Prose quoting the markers ahead of the block was spliced as the block (#25 QA).
        prose = f'The block runs from `{wg.GRAPH_OPEN}` to `{wg.GRAPH_CLOSE}`.'
        path = self.note(f'# T\n\n{prose}\n\n'
                         f'{wg.GRAPH_OPEN}\nOLD\n{wg.GRAPH_CLOSE}\n\ntail\n')
        wg.write(path, 'NEW')
        out = path.read_text()
        self.assertIn(prose, out)
        self.assertNotIn('OLD', out)
        self.assertIn('tail', out)

    def test_a_close_marker_alone_before_the_block_changes_nothing_twice(self):
        # Ordering and the end offset: a close on its own line ahead of the block is not
        # the block's close, and the text right after the block stays byte for byte. A
        # second run with the same graph must leave the file unchanged (#25 QA).
        text = (f'# T\n\n{wg.GRAPH_CLOSE}\n\nprose\n\n'
                f'{wg.GRAPH_OPEN}\nOLD\n{wg.GRAPH_CLOSE}\ntail right after\n')
        path = self.note(text)
        wg.write(path, 'NEW')
        once = path.read_text()
        self.assertEqual(once, text.replace('OLD', 'NEW'))
        wg.write(path, 'NEW')
        self.assertEqual(path.read_text(), once)

    def test_an_open_marker_that_never_closes_is_refused_and_nothing_written(self):
        text = f'{wg.GRAPH_OPEN}\nprose A\n\n## Task flow\n\nprose B\n\n## Next\n'
        path = self.note(text)
        with self.assertRaisesRegex(wg.GraphError, 'line 1 opens a graph block'):
            wg.write(path, 'NEW')
        self.assertEqual(path.read_text(), text)

    def test_markers_indented_or_with_trailing_space_are_still_the_block(self):
        for open_, close in ((f'  {wg.GRAPH_OPEN}', f'  {wg.GRAPH_CLOSE}'),
                             (f'{wg.GRAPH_OPEN} ', f'{wg.GRAPH_CLOSE}\t')):
            with self.subTest(open=open_):
                path = self.note(f'## Task flow\n\n{open_}\nOLD\n{close}\n\ntail\n')
                self.assertEqual(wg.write(path, 'NEW'), 'replaced the graph block')
                out = path.read_text()
                self.assertNotIn('OLD', out)
                self.assertEqual(out.count(wg.GRAPH_OPEN), 1)

    def test_markers_inside_a_code_sample_are_not_the_block(self):
        sample = f'```markdown\n{wg.GRAPH_OPEN}\nEXAMPLE\n{wg.GRAPH_CLOSE}\n```\n'
        path = self.note(f'# T\n\n{sample}\n{wg.GRAPH_OPEN}\nOLD\n{wg.GRAPH_CLOSE}\n')
        wg.write(path, 'NEW')
        out = path.read_text()
        self.assertIn(sample, out)
        self.assertNotIn('OLD', out)

    def test_repeated_writes_do_not_accumulate_blocks(self):
        path = self.note(f'{wg.GRAPH_OPEN}\nOLD\n{wg.GRAPH_CLOSE}\n')
        wg.write(path, 'A')
        wg.write(path, 'B')
        self.assertEqual(path.read_text().count(wg.GRAPH_OPEN), 1)
        self.assertIn('B', path.read_text())

    def test_markers_are_added_under_an_existing_heading(self):
        path = self.note(f'# T\n\n{wg.GRAPH_HEADING}\n\nsome prose\n\n## Next\n\nother\n')
        result = wg.write(path, 'BLOCK')
        out = path.read_text()
        self.assertIn('added markers', result)
        self.assertIn('some prose', out)
        self.assertIn('BLOCK', out)
        self.assertLess(out.index('BLOCK'), out.index('## Next'))

    def test_a_section_is_created_above_the_anchor(self):
        path = self.note(f'# T\n\n{wg.ANCHOR}\n\n- a decision\n')
        wg.write(path, 'BLOCK')
        out = path.read_text()
        self.assertLess(out.index(wg.GRAPH_HEADING), out.index(wg.ANCHOR))
        self.assertIn('- a decision', out)

    def test_otherwise_it_is_appended(self):
        path = self.note('# T\n\nnothing else\n')
        result = wg.write(path, 'BLOCK')
        self.assertIn('appended', result)
        self.assertIn('BLOCK', path.read_text())

    def test_an_appended_section_is_reused_on_the_next_run(self):
        path = self.note('# T\n\nnothing else\n')
        wg.write(path, 'A')
        wg.write(path, 'B')
        out = path.read_text()
        self.assertEqual(out.count(wg.GRAPH_HEADING), 1)
        self.assertNotIn('A', out.split(wg.GRAPH_OPEN)[1].split(wg.GRAPH_CLOSE)[0])


if __name__ == '__main__':
    unittest.main(verbosity=2)
