"""research.plan: what a researcher's publish writes into the effort, and what it refuses.

The researcher closes its own `research` item and leaves its findings under the paired
`review` item, by script, in the commit that carries its note (#48064). These tests pin
which items qualify and what the effort note looks like afterwards.
"""
from __future__ import annotations

import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault import research  # noqa: E402
from aios.vault.open_items.items import item_id, scan_notes  # noqa: E402

RESEARCH = 'Find out how long an activation code lives'
REVIEW = 'Route the code-lifetime findings into the effort'
RID, VID = item_id(RESEARCH), item_id(REVIEW)
EFFORT = 'efforts/works/entry_flows_ui.md'
NOTE = 'calendar/research/code-lifetime.md'


def effort(research_fields: str = '[needs:: research] [status:: open]',
           review_fields: str = f'[needs:: review] [after:: {RID}] [status:: open]') -> str:
    return (f'## Open items\n\n'
            f'- [ ] {RESEARCH}. {research_fields} [raised:: 2026-11-01]\n'
            f'- [ ] {REVIEW}. {review_fields} [raised:: 2026-11-01]\n')


class TestWhatAPublishWrites(unittest.TestCase):
    """48064-AC1: the research item is done and the review names the note, by script."""

    def published(self, text: str) -> tuple[dict, dict]:
        """The plan, which rewrites exactly the effort note, and its items by id."""
        planned = research.plan([(EFFORT, text)], RID, VID, NOTE, '2026-11-11')
        self.assertEqual(list(planned), [EFFORT])
        return planned, {item_id(it.desc): it for it in scan_notes(list(planned.items()))}

    def test_the_research_is_done_and_the_review_still_open(self):
        _, items = self.published(effort())
        self.assertEqual((items[RID].status, items[VID].status), ('done', 'open'))

    def test_the_review_names_the_findings_note(self):
        planned, _ = self.published(effort())
        lines = planned[EFFORT].splitlines()
        at = next(i for i, line in enumerate(lines) if REVIEW in line)
        self.assertEqual(lines[at + 1], '  → 2026-11-11 findings: [[code-lifetime]]')

    def test_the_research_item_points_at_its_note_too(self):
        planned, _ = self.published(effort())
        lines = planned[EFFORT].splitlines()
        at = next(i for i, line in enumerate(lines) if RESEARCH in line)
        self.assertEqual(lines[at + 1], '  → 2026-11-11 done: findings in [[code-lifetime]]')


class TestWhatAPublishRefuses(unittest.TestCase):
    def refused(self, text: str, why: str) -> None:
        with self.assertRaises(research.ResearchError) as caught:
            research.plan([(EFFORT, text)], RID, VID, NOTE, '2026-11-11')
        self.assertIn(why, str(caught.exception))

    def test_an_item_that_is_not_research(self):
        self.refused(effort(research_fields='[needs:: grill] [status:: open]'),
                     'is not a `needs:: research` item')

    def test_research_already_done(self):
        self.refused(effort(research_fields='[needs:: research] [status:: done]'),
                     'is already done')

    def test_a_review_that_does_not_wait_on_the_research(self):
        self.refused(effort(review_fields='[needs:: review] [status:: open]'),
                     f'does not wait on {RID}')

    def test_a_review_that_is_not_a_review(self):
        self.refused(effort(review_fields=f'[needs:: task] [after:: {RID}] [status:: open]'),
                     'is not a `needs:: review` item')

    def test_an_id_that_names_no_item(self):
        with self.assertRaises(research.ResearchError) as caught:
            research.plan([(EFFORT, effort())], 'deadbeef', VID, NOTE, '2026-11-11')
        self.assertIn('deadbeef names no open item', str(caught.exception))


class TestShowingTheItem(unittest.TestCase):
    def test_it_gives_the_question_the_effort_and_the_review_to_publish_to(self):
        items = scan_notes([(EFFORT, effort())])
        self.assertEqual(research.show(items, RID).splitlines(), [
            f'{RID}  {RESEARCH}',
            f'  needs:: research   status:: open   effort: {EFFORT}',
            f'  review: {VID}  {REVIEW}',
        ])

    def test_an_unknown_id_says_so(self):
        with self.assertRaises(research.ResearchError):
            research.show(scan_notes([(EFFORT, effort())]), 'deadbeef')


if __name__ == '__main__':
    unittest.main()
