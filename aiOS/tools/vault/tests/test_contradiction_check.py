"""contradiction-check's status and deadline detectors, pinned on the behaviour they have.

The deadline detector pairs an open item with any line sharing three keywords, then flags
a different date on that line. The status detector flags one item carrying two statuses.
"""
from __future__ import annotations

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))  # aiOS/tools, home of aios
from aios.vault import contradiction_check as cc  # noqa: E402

ITEM = ('- [ ] Delete the navigation guard once the router lands '
        '[status:: open] [due:: 2026-10-28] [raised:: 2026-10-01]')


def note(path: str, *lines: str) -> dict:
    return {'path': path, 'basename': pathlib.Path(path).stem, 'body': '\n'.join(lines)}


def conflicts(*lines: str) -> list[dict]:
    notes = [note('efforts/owner.md', ITEM), note('atlas/other.md', *lines)]
    return cc.find_deadline_conflicts(notes)


class GivenAnOpenItemWithADueDate(unittest.TestCase):
    def test_when_a_prose_line_gives_a_different_due_date_then_it_is_flagged(self):
        found = conflicts('The navigation guard goes once the router lands, due 2026-10-06.')
        self.assertEqual(len(found), 1)

    def test_when_a_prose_line_gives_a_different_by_date_then_it_is_flagged(self):
        found = conflicts('The navigation guard goes by 2026-10-06, once the router lands.')
        self.assertEqual(len(found), 1)

    def test_when_no_other_line_mentions_it_then_nothing_is_flagged(self):
        self.assertEqual(conflicts('Unrelated prose about receipts.'), [])


class GivenOneItemInTwoNotes(unittest.TestCase):
    def test_when_the_statuses_disagree_then_it_is_a_critical_status_conflict(self):
        notes = [note('efforts/a.md', ITEM),
                 note('efforts/b.md', ITEM.replace('[status:: open]', '[status:: blocked]'))]
        found = cc.find_status_conflicts(notes)
        self.assertEqual([(f['kind'], f['severity']) for f in found], [('status', 'critical')])


if __name__ == '__main__':
    unittest.main()
