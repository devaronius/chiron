"""The orchestrator's non-negotiables live in two files, and must name the same rules.

`aiOS/runbooks/orchestrator.runbook.md` is the source of truth; the `/orchestrator` skill is the
copy the session is guaranteed to read. Each rule carries an `<!-- nn:slug -->` marker in both,
as the inspector's do (`inspector/tests/test_adapter_parity.py`).
"""
from __future__ import annotations

import pathlib
import re
import unittest

REPO = pathlib.Path(__file__).resolve().parents[5]
RUNBOOK = REPO / 'aiOS' / 'runbooks' / 'orchestrator.runbook.md'
SKILL = REPO / '.claude' / 'skills' / 'orchestrator' / 'SKILL.md'
if not SKILL.is_file():                         # chiron's own checkout files it by category
    SKILL = REPO / 'skills' / 'aios' / 'orchestrator' / 'SKILL.md'
RULE = re.compile(r'^\d+\. (?:<!-- nn:([a-z-]+) -->)?', re.M)


def rules(path: pathlib.Path) -> list[str]:
    """The slug of each numbered rule under `## Non-negotiables`; '' for one without."""
    section = path.read_text(encoding='utf-8').split('## Non-negotiables', 1)[1].split('\n## ', 1)[0]
    return RULE.findall(section)


class TestTheOrchestratorsRules(unittest.TestCase):
    def test_the_skill_carries_every_rule_of_the_runbook_in_its_order(self):
        if not SKILL.is_file():
            self.skipTest('no orchestrator skill: this harness reaches the runbook another way')
        found = rules(RUNBOOK)
        self.assertGreaterEqual(len(found), 7)
        self.assertNotIn('', found)
        self.assertEqual(len(set(found)), len(found))
        self.assertEqual(rules(SKILL), found)


if __name__ == '__main__':
    unittest.main()
