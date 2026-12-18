"""dispatch.plan: each frontier item gets the route the wayfinder design gives it.

A frontier item with `needs:: research` goes to a researcher agent, claimed by the
dispatcher first. Items for a person go to a thread of their own, the queue's items
stay the queue's, and a colleague's item is not taken (fog_question.md, *Dispatch*).
"""
from __future__ import annotations

import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault.open_items import dispatch  # noqa: E402
from aios.vault.open_items.items import item_id, scan_notes  # noqa: E402

EFFORT = 'entry_flows_ui'


def items(*lines: str):
    text = '## Open items\n\n' + ''.join(f'- [ ] {line} [raised:: 2026-11-01]\n' for line in lines)
    return scan_notes([(f'efforts/works/{EFFORT}.md', text)])


# The notes folder as the repo sees it: `docs/vault` for a vault under `docs/`.
NOTES = 'docs/vault'


def routed(*lines: str, source_rel: str = NOTES) -> dict:
    return {entry['id']: entry for entry in
            dispatch.plan(items(*lines), self_handle='stefan', source_rel=source_rel)}


RESEARCH = 'Find out how long an activation code lives'
GRILL = 'Decide whether a code survives a reinstall'


class TestTheRoutes(unittest.TestCase):
    def test_research_goes_to_a_researcher_with_a_note_and_slug_of_its_own(self):
        entry = routed(f'{RESEARCH}. [needs:: research] [status:: open] [assignee:: stefan]')[
            item_id(RESEARCH)]
        self.assertEqual((entry['route'], entry['slug'], entry['note']),
                         ('researcher', 'find-out-how-long-an',
                          f'{NOTES}/calendar/research/find-out-how-long-an-{item_id(RESEARCH)}.md'))

    def test_two_research_items_alike_in_their_first_words_get_their_own_notes(self):
        other = 'Find out how long an access token lives'
        plan = routed(f'{RESEARCH}. [needs:: research] [status:: open] [assignee:: stefan]',
                      f'{other}. [needs:: research] [status:: open] [assignee:: stefan]')
        self.assertEqual(len({entry['note'] for entry in plan.values()}), 2)

    def test_a_description_with_no_latin_words_still_gets_a_usable_slug(self):
        entry = routed('調査する. [needs:: research] [status:: open] [assignee:: stefan]')
        [only] = entry.values()
        self.assertEqual(only['slug'], 'findings')

    def test_a_question_for_a_person_goes_to_a_thread_that_claims_it_first(self):
        entry = routed(f'{GRILL}. [needs:: grill] [status:: open] [assignee:: stefan]')[
            item_id(GRILL)]
        self.assertEqual(entry['route'], 'thread')
        self.assertIn(f'open-items.py --claim {item_id(GRILL)}', entry['prompt'])
        self.assertIn(f'{NOTES}/efforts/works/{EFFORT}.md', entry['prompt'])

    def test_a_plan_session_hands_the_plan_to_its_approver(self):
        # Left open, a written plan is back on the frontier once its claim lapses, and a
        # second session could rewrite it before anyone approved it.
        plan = 'Plan how the code screen is built'
        entry = routed(f'{plan}. [needs:: plan] [status:: open] [assignee:: stefan]')[
            item_id(plan)]
        self.assertEqual(entry['route'], 'thread')
        self.assertIn('[status:: blocked] [assignee:: stefan] [due:: <today, YYYY-MM-DD>]',
                      entry['prompt'])
        # Still claimed, the plan would be withheld from the approver's digest that day.
        self.assertIn(f'open-items.py --release {item_id(plan)}', entry['prompt'])
        self.assertIn(f'{plan}. Write the plan', entry['prompt'])
        self.assertIn('indented bullet lines directly under the item', entry['prompt'])
        self.assertIn('Never mark it done', entry['prompt'])

    def test_only_a_plan_session_is_told_to_hand_it_over(self):
        entry = routed(f'{GRILL}. [needs:: grill] [status:: open] [assignee:: stefan]')[
            item_id(GRILL)]
        self.assertNotIn('[status:: blocked]', entry['prompt'])

    def test_the_queues_item_stays_the_queues_and_a_colleagues_is_not_taken(self):
        plan = routed(f'{RESEARCH}. [needs:: task] [status:: open] [assignee:: agent]',
                      f'{GRILL}. [needs:: grill] [status:: open] [assignee:: willem]')
        self.assertEqual({k: v['route'] for k, v in plan.items()},
                         {item_id(RESEARCH): 'queue', item_id(GRILL): 'skip'})

    def test_whoever_dispatches_takes_their_own_items_not_the_owners(self):
        # #34: a colleague dispatching their own items saw them as "a colleague's".
        plan = {entry['id']: entry['route'] for entry in dispatch.plan(
            items(f'{RESEARCH}. [needs:: research] [status:: open] [assignee:: willem]',
                  f'{GRILL}. [needs:: grill] [status:: open] [assignee:: stefan]'),
            self_handle='stefan', me='willem', source_rel=NOTES)}
        self.assertEqual(plan, {item_id(RESEARCH): 'researcher', item_id(GRILL): 'skip'})

    def test_only_a_task_goes_to_the_queue_and_any_other_type_for_agent_is_misrouted(self):
        # Research is never the queue's, and an agent never answers a grill item.
        plan = routed(f'{RESEARCH}. [needs:: research] [status:: open] [assignee:: agent]',
                      f'{GRILL}. [needs:: grill] [status:: open] [assignee:: agent]')
        self.assertEqual({k: v['route'] for k, v in plan.items()},
                         {item_id(RESEARCH): 'misrouted', item_id(GRILL): 'misrouted'})

    def test_an_untyped_agent_item_is_ordinary_queue_work(self):
        # A ticketed agent item with no needs:: is what the queue runs.
        plan = routed(f'{GRILL}. [status:: open] [assignee:: agent]')
        self.assertEqual(plan[item_id(GRILL)]['route'], 'queue')

    def test_an_unrouted_item_says_so(self):
        entry = routed(f'{GRILL}. [needs:: grill] [status:: open]')[item_id(GRILL)]
        self.assertEqual((entry['route'], entry.get('unrouted')), ('thread', True))

    def test_the_thread_is_pointed_at_the_note_the_item_lives_in(self):
        entry = routed(f'{GRILL}. [needs:: grill] [status:: open] [assignee:: stefan]')[item_id(GRILL)]
        self.assertIn(f'{NOTES}/efforts/works/{EFFORT}.md', entry['prompt'])

    def test_a_vault_at_the_repo_root_names_its_own_paths(self):
        plan = routed(f'{RESEARCH}. [needs:: research] [status:: open] [assignee:: stefan]',
                      f'{GRILL}. [needs:: grill] [status:: open] [assignee:: stefan]',
                      source_rel='vault')
        self.assertEqual(plan[item_id(RESEARCH)]['note'],
                         f'vault/calendar/research/find-out-how-long-an-{item_id(RESEARCH)}.md')
        self.assertIn(f' vault/efforts/works/{EFFORT}.md', plan[item_id(GRILL)]['prompt'])
        self.assertNotIn('docs/', plan[item_id(GRILL)]['prompt'])

    def test_an_untyped_item_is_typed_before_it_goes_anywhere(self):
        plan = routed(f'{GRILL}. [status:: open] [assignee:: stefan]')
        self.assertEqual(plan[item_id(GRILL)]['route'], 'untyped')


class TestTheListing(unittest.TestCase):
    def test_an_effort_that_owns_nothing_is_a_typo_not_an_empty_frontier(self):
        import datetime as dt  # noqa: PLC0415
        code, text = dispatch.render(items(f'{GRILL}. [status:: open]'), 'entry_flow_ui',
                                     dt.date(2026, 11, 11), False, self_handle='stefan',
                                     source_rel=NOTES)
        self.assertEqual(code, 1)
        self.assertIn("check the note's basename", text)


if __name__ == '__main__':
    unittest.main()
