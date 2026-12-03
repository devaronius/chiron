"""edit: a tool ticks an item or adds to its trail, and never changes its id.

The researcher closes its own `research` item and leaves its findings under the paired
`review` item (fog_question.md, *The code*). Both edits are made by script so that a
reword, which would orphan every `after::` pointing at the item, cannot happen.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault.open_items import edit  # noqa: E402
from aios.vault.open_items.items import item_id, scan  # noqa: E402

RESEARCH = 'Find out how long an activation code lives'
REVIEW = 'Route the code-lifetime findings into the effort'
RESEARCH_ID = item_id(RESEARCH)
REVIEW_ID = item_id(REVIEW)

NOTE = f"""---
up: []
---

## Open items

- [ ] {RESEARCH}. [needs:: research] [status:: open] [assignee:: stefan] [raised:: 2026-11-01]
  → 2026-11-02 dispatched: researcher, note calendar/research/code-lifetime.md
- [ ] {REVIEW}. [needs:: review] [after:: {RESEARCH_ID}] [status:: open] [assignee:: stefan] [raised:: 2026-11-01]
- [ ] Something unrelated. [status:: open] [raised:: 2026-11-01]

```markdown
- [ ] {RESEARCH}. [status:: open]
```
"""


def items_in(text: str) -> dict:
    """The items `scan` reads from `text`, keyed by id — the ledger's own view."""
    with tempfile.TemporaryDirectory() as tmp:
        (pathlib.Path(tmp) / 'effort.md').write_text(text, encoding='utf-8')
        return {item_id(it.desc): it for it in scan(dt.date(2026, 11, 11), pathlib.Path(tmp))}


class TestClosingAnItem(unittest.TestCase):
    def test_the_item_is_done_on_the_day_and_keeps_its_id(self):
        after = edit.close(NOTE, RESEARCH_ID, '2026-11-11', 'findings: [[code-lifetime]]')
        closed = items_in(after)[RESEARCH_ID]
        self.assertEqual(closed.status, 'done')
        self.assertIn(f'- [x] {RESEARCH}.', after)
        self.assertIn('[completed:: 2026-11-11]', after)

    def test_the_trail_line_goes_under_the_item_after_its_existing_trail(self):
        after = edit.close(NOTE, RESEARCH_ID, '2026-11-11', 'findings: [[code-lifetime]]')
        lines = after.splitlines()
        at = next(i for i, line in enumerate(lines) if RESEARCH in line)
        self.assertEqual(lines[at + 1:at + 3], [
            '  → 2026-11-02 dispatched: researcher, note calendar/research/code-lifetime.md',
            '  → 2026-11-11 findings: [[code-lifetime]]'])

    def test_only_that_item_changes(self):
        after = edit.close(NOTE, RESEARCH_ID, '2026-11-11', 'findings: [[code-lifetime]]')
        others = {k: v.status for k, v in items_in(after).items() if k != RESEARCH_ID}
        self.assertEqual(others, {REVIEW_ID: 'open',
                                  item_id('Something unrelated'): 'open'})


class TestEdgeCases(unittest.TestCase):
    def test_an_item_inside_a_callout_keeps_its_trail_inside_it(self):
        callout = ('> [!note] Waiting\n'
                   f'> - [ ] {RESEARCH}. [needs:: research] [status:: open]\n'
                   '>   → 2026-11-02 dispatched\n'
                   '\n')
        after = edit.close(callout, RESEARCH_ID, '2026-11-11', 'findings: [[x]]')
        self.assertEqual(after.splitlines()[2:4],
                         ['>   → 2026-11-02 dispatched', '>   → 2026-11-11 findings: [[x]]'])
        self.assertEqual(items_in(after)[RESEARCH_ID].status, 'done')

    def test_a_reclosed_item_takes_the_new_completion_date(self):
        reopened = NOTE.replace('[status:: open] [assignee:: stefan] [raised:: 2026-11-01]\n  →',
                                '[status:: open] [completed:: 2026-10-01] [assignee:: stefan] '
                                '[raised:: 2026-11-01]\n  →', 1)
        after = edit.close(reopened, RESEARCH_ID, '2026-11-11', 'findings: x')
        self.assertIn('[completed:: 2026-11-11]', after)
        self.assertNotIn('2026-10-01', after)


class TestAppendingToAnItem(unittest.TestCase):
    def test_the_review_gains_the_line_and_stays_open_under_its_id(self):
        after = edit.append(NOTE, REVIEW_ID, '2026-11-11', 'findings: [[code-lifetime]]')
        lines = after.splitlines()
        at = next(i for i, line in enumerate(lines) if REVIEW in line)
        self.assertEqual(lines[at + 1], '  → 2026-11-11 findings: [[code-lifetime]]')
        self.assertEqual(items_in(after)[REVIEW_ID].status, 'open')


class TestAnItemThatIsNotThere(unittest.TestCase):
    def test_an_unknown_id_is_refused(self):
        with self.assertRaises(edit.EditError):
            edit.close(NOTE, 'deadbeef', '2026-11-11', 'findings: x')

    def test_an_item_in_the_note_twice_is_refused_not_guessed(self):
        twice = NOTE.replace('- [ ] Something unrelated', f'- [ ] {RESEARCH}. [status:: open]\n'
                                                           '- [ ] Something unrelated')
        with self.assertRaisesRegex(edit.EditError, 'in it twice'):
            edit.close(twice, RESEARCH_ID, '2026-11-11', 'findings: x')

    def test_an_item_shown_inside_a_code_fence_is_not_the_item(self):
        fenced_only = NOTE.split('## Open items')[0] + NOTE.split('Something unrelated')[1]
        with self.assertRaises(edit.EditError):
            edit.close(fenced_only, RESEARCH_ID, '2026-11-11', 'findings: x')


if __name__ == '__main__':
    unittest.main()
