"""The inspector's PR client — core planner, GitHub adapter and CLI, against a fake `gh`.

Nothing here touches the network:
every `gh` call goes to `FakeGh`, which answers from fixtures and records what was sent,
so the guards are asserted on what would actually have reached GitHub.
"""
from __future__ import annotations

import io
import json
import pathlib
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))  # aiOS/tools, home of aios

from aios.inspector import pr as cli  # noqa: E402
from aios.inspector.client import core  # noqa: E402
from aios.inspector.client.github import (  # noqa: E402
    REVIEW_EVENT, THREADS_QUERY, GitHub, build_state, commentable_lines)

LOGIN = 'devaronius'
HEAD = 'abc1234' + 'f' * 33     # what a report's `abc1234` names
RULES = {'naming': {'level': 'medium'}, 'pr-body': {'level': 'low'},
         'string-punctuation': {'level': 'low', 'ceiling': 'low'}}
RULES_TOML = """
[naming]
level = "medium"
[pr-body]
level = "low"
[string-punctuation]
level = "low"
ceiling = "low"
"""
CONFIG = {'agents': {'inspector': {'tracker': 'github', 'bodyCheck': 'body',
                                   'releaseTargets': ['production'],
                                   'testAffecting': ['.dart', 'pubspec.yaml', 'goldens/']}}}
PATTERNS = CONFIG['agents']['inspector']['testAffecting']


def anchor(lines: dict):
    """`can_anchor` over {path: {line, ...}}."""
    return lambda path, line: line in lines.get(path, ())


def gh_pr(number=7, head_sha='headsha'):
    """The normalised PR `apply` is handed."""
    return {'number': number, 'head_sha': head_sha}


class FakeGh:
    """`gh`, answered from fixtures. Records every call as (args, stdin)."""

    def __init__(self, answers: dict | None = None):
        self.answers = answers or {}
        self.calls: list[tuple[list[str], str | None]] = []

    def __call__(self, args, stdin=None):
        self.calls.append((list(args), stdin))
        for prefix, answer in self.answers.items():
            if ' '.join(args).startswith(prefix):
                return answer(args, stdin) if callable(answer) else answer
        return ''

    def writes(self):
        return [(a, s) for a, s in self.calls if '--method' in a
                or (a[:2] == ['api', 'graphql'] and 'resolveReviewThread' in ' '.join(a))]


def finding(slug='bad name', severity='medium', rule='naming', path='lib/a.dart', line=3,
            **extra):
    return {'slug': slug, 'severity': severity, 'rule': rule, 'summary': f'{slug} summary',
            'fix': 'Rename it.', 'path': path, 'line': line, **extra}


def report(*findings, **extra):
    sends_back = any(core.SEVERITIES.index(f['severity']) <= 2 for f in findings)
    return {'pr': 7, 'ticket': '5', 'basis': '#5 AC1', 'tests': 'ran a, green',
            'recommendation': 'Waiting for author' if sends_back else 'Approve',
            'findings': list(findings), 'commit': 'abc1234', **extra}


GONE_REPLY = f'No longer reproduces as of `old1234`.\n\n{core.signature(LOGIN)}'
NOTED_REPLY = f'Now a note as of `old1234` — nothing to change.\n\n{core.signature(LOGIN)}'


HUMAN = 'Still broken on my device — reopening.'
BACK_REPLY = f'Reproduces again as of `old1234`.\n\n{core.signature(LOGIN)}'
STILL_REPLY = f'Still reproduces as of `old1234`.\n\n{core.signature(LOGIN)}'


def posted(f, *, anchored=True, resolved=False, id='11', body=None, replies=(),
           claimed_fixed=False, ticket='5'):
    """One of our posts; `replies` is the rest of its thread, oldest first."""
    key = core.finding_key(ticket, f.get('path', ''), f['slug'])
    body = body or core.render_finding(f, key, LOGIN)
    return core.Posted(key, id, body, anchored, resolved, 'T1' if anchored else None,
                       [body, *replies], claimed_fixed=claimed_fixed)


# ---------------------------------------------------------------- core


class GivenAFindingKey(unittest.TestCase):
    def test_WHEN_the_line_moves_THEN_the_key_does_not(self):
        self.assertEqual(core.finding_key('5', 'lib/a.dart', 'Bad  Name!'),
                         'qa:5:lib/a.dart:bad-name')

    def test_WHEN_text_only_mentions_the_marker_THEN_there_is_no_key(self):
        for text in ('Document `<!-- qa:<ticket>:<path>:<slug> -->` here',
                     '`<!-- qa:<ticket>:<path>:slug -->`', '<!-- qa: check this later: -->',
                     'the regex `<!-- qa:` stops before `-->`'):
            self.assertIsNone(core.key_of(text))

    def test_WHEN_it_is_unusual_THEN_it_is_still_read_back(self):
        for key in (core.finding_key('5', 'lib/a.dart', '日本'), core.finding_key('', '', 'x'),
                    core.follow_up_key('5', 'docs/a: b.md', 'x'), core.summary_key(7)):
            self.assertEqual(core.key_of(f'x\n\n<!-- {key} -->'), key)

    def test_WHEN_a_body_carries_it_THEN_it_is_read_back(self):
        body = core.render_finding(finding(), 'qa:5:lib/a.dart:bad-name', LOGIN)
        self.assertEqual(core.key_of(body), 'qa:5:lib/a.dart:bad-name')
        self.assertIn(f'run by {LOGIN}', body)


class GivenATicketBody(unittest.TestCase):
    def test_WHEN_it_has_an_Acceptance_criteria_section_THEN_each_bullet_is_one_AC(self):
        body = ('Intro\n\n## Acceptance criteria\n- [ ] one\n- [x] two\n* three\n\n'
                '## Related\n- not an AC\n')
        self.assertEqual(core.acceptance_criteria(body), ['one', 'two', 'three'])

    def test_WHEN_the_heading_is_plain_Acceptance_at_level_3_THEN_it_counts(self):
        self.assertEqual(core.acceptance_criteria('### Acceptance\n- only\n## Next\n- no'),
                         ['only'])

    def test_WHEN_a_deeper_heading_sits_inside_THEN_the_section_continues(self):
        body = '## Acceptance\n- a\n### Detail\n- b\n## Out\n- c'
        self.assertEqual(core.acceptance_criteria(body), ['a', 'b'])

    def test_WHEN_an_AC_has_nested_bullets_THEN_they_join_it_rather_than_count(self):
        body = '## Acceptance criteria\n- [ ] `sync`:\n  - new ones\n  - old ones\n- [ ] next'
        self.assertEqual(core.acceptance_criteria(body), ['`sync`: new ones old ones', 'next'])

    def test_WHEN_the_ACs_are_numbered_THEN_each_one_counts(self):
        body = '## Acceptance criteria\n1. one\n2) two\n10. ten\n## Next'
        self.assertEqual(core.acceptance_criteria(body), ['one', 'two', 'ten'])

    def test_WHEN_an_AC_wraps_onto_the_next_line_THEN_it_stays_one_AC(self):
        body = ('## Acceptance\n- the first criterion runs\nonto a second line\n'
                '- [ ] second, wrapped\n  with an indent\n\nA paragraph after.\n- third')
        self.assertEqual(core.acceptance_criteria(body),
                         ['the first criterion runs onto a second line',
                          'second, wrapped with an indent', 'third'])

    def test_WHEN_it_has_no_such_section_THEN_None_not_an_empty_list(self):
        self.assertIsNone(core.acceptance_criteria('## Context\n- prose'))


class GivenConfiguredACHeadings(unittest.TestCase):
    """`agents.inspector.acHeadings`: a project whose tickets say `## Done when`."""
    DONE_WHEN = ('Intro\n\n## Done when\n\n- [ ] one\n- [x] two, wrapped\n  onto a line\n'
                 '1. three\n\n## Notes\n- not an AC\n')

    def test_WHEN_a_heading_is_configured_THEN_its_checklist_is_the_criteria(self):
        self.assertEqual(core.acceptance_criteria(self.DONE_WHEN, ['Done when']),
                         ['one', 'two, wrapped onto a line', 'three'])

    def test_WHEN_it_is_written_in_another_case_or_spacing_at_level_3_THEN_it_counts(self):
        self.assertEqual(core.acceptance_criteria('### done   WHEN\n- a\n## Next\n- b',
                                                  ['Done when']), ['a'])

    def test_WHEN_one_is_configured_THEN_it_replaces_the_default(self):
        self.assertIsNone(core.acceptance_criteria('## Acceptance\n- a', ['Done when']))

    def test_WHEN_a_heading_matches_neither_THEN_None(self):
        body = '## Definition of done\n- a'
        self.assertIsNone(core.acceptance_criteria(body, ['Done when']))
        self.assertIsNone(core.acceptance_criteria(body))

    def test_WHEN_a_heading_holds_regex_characters_THEN_they_are_literal(self):
        self.assertEqual(core.acceptance_criteria('## AC (v2)\n- a', ['AC (v2)']), ['a'])
        self.assertIsNone(core.acceptance_criteria('## AC v2\n- a', ['AC (v2)']))

    def test_WHEN_it_is_level_1_or_4_THEN_it_does_not_count(self):
        for hashes in ('#', '####'):
            self.assertIsNone(core.acceptance_criteria(f'{hashes} Done when\n- a', ['Done when']))

    def test_WHEN_no_key_is_set_or_it_is_empty_THEN_the_default_is_read(self):
        for inspector in ({}, {'acHeadings': []}, {'acHeadings': None}):
            self.assertEqual(cli.ac_headings({'agents': {'inspector': inspector}}),
                             ('Acceptance', 'Acceptance criteria'))
        self.assertEqual(cli.ac_headings({}), ('Acceptance', 'Acceptance criteria'))

    def test_WHEN_the_key_is_not_a_list_of_texts_THEN_it_is_refused_by_name(self):
        # A date is what TOML makes of a bare `2026-01-01`: the message must still print.
        import datetime
        for bad in ('Done when', '', False, ['Done when', ''], ['Done when', 3], {'a': 1},
                    [datetime.date(2026, 1, 1)]):
            with self.assertRaisesRegex(core.InspectorError, 'agents.inspector.acHeadings'):
                cli.ac_headings({'agents': {'inspector': {'acHeadings': bad}}})


TEMPLATE = '''<!-- intro -->
## Type
<!-- check one -->
- [ ] `feat`
- [ ] `fix`

## What and why

Closes #

## Departures from the ticket
<!-- write None. -->
'''


class GivenAPrBodyAgainstTheTemplate(unittest.TestCase):
    def problems(self, body):
        return {(p['rule'], p['severity'], p['summary']) for p in
                core.body_problems(TEMPLATE, body)}

    def test_WHEN_every_section_is_filled_THEN_nothing_is_reported(self):
        body = '## Type\n- [x] `feat`\n\n## What and why\nCloses #5\n\n## Departures from the ticket\nNone.\n'
        self.assertEqual(core.body_problems(TEMPLATE, body), [])

    def test_WHEN_a_section_is_missing_THEN_low_with_the_templates_casing(self):
        body = '## Type\n- [x] `feat`\n\n## What and why\nCloses #5\n'
        self.assertIn(('pr-body', 'low',
                       'the `## Departures from the ticket` section of the PR template is missing'),
                      self.problems(body))

    def test_WHEN_CI_checks_the_headings_THEN_a_missing_one_is_left_to_CI(self):
        body = '## Type\n- [x] `feat`\n\n## What and why\nCloses #5\n'
        self.assertEqual(core.body_problems(TEMPLATE, body, ci_checks_headings=True), [])

    def test_WHEN_CI_checks_the_headings_THEN_an_empty_one_is_still_medium(self):
        body = ('## Type\n- [x] `feat`\n\n## What and why\nCloses #5\n\n'
                '## Departures from the ticket\n-\n')
        self.assertEqual([(p['severity'], p['summary']) for p in
                          core.body_problems(TEMPLATE, body, ci_checks_headings=True)],
                         [('medium', '`## Departures from the ticket` is empty')])

    def test_WHEN_a_section_holds_only_a_comment_or_a_bare_dash_THEN_medium(self):
        body = ('## Type\n- [x] `feat`\n\n## What and why\nCloses #5\n\n'
                '## Departures from the ticket\n<!-- todo -->\n-\n')
        self.assertIn(('pr-body', 'medium', '`## Departures from the ticket` is empty'),
                      self.problems(body))

    def test_WHEN_two_types_are_ticked_THEN_it_is_reported(self):
        body = ('## Type\n- [x] `feat`\n- [x] `fix`\n\n## What and why\nCloses #5\n\n'
                '## Departures from the ticket\nNone.\n')
        self.assertIn(('pr-body', 'low', '`## Type` has 2 boxes ticked, not one'),
                      self.problems(body))


class GivenASyncPlan(unittest.TestCase):
    commentable = {'lib/a.dart': {3, 4}}

    def plan(self, rep, mine=()):
        return core.plan_sync(rep, 7, LOGIN, list(mine), anchor(self.commentable), RULES)

    def test_WHEN_a_finding_is_new_and_on_a_diff_line_THEN_it_is_posted_anchored(self):
        plan = self.plan(report(finding()))
        self.assertEqual([(n['path'], n['line']) for n in plan.new], [('lib/a.dart', 3)])
        self.assertFalse(plan.new[0]['resolve'])

    def test_WHEN_its_line_is_outside_the_diff_THEN_it_goes_in_the_summary(self):
        plan = self.plan(report(finding(path='lib/b.dart', line=9)))
        self.assertEqual(plan.new, [])
        self.assertIn('Findings outside the diff', plan.summary[1])
        self.assertIn('`lib/b.dart:9`', plan.summary[1])

    def test_WHEN_the_tracker_has_no_PR_threads_THEN_the_summary_lists_follow_ups(self):
        plan = self.plan(report(follow_ups=[{'slug': 'x', 'target': '#9', 'summary': 'later'}]))
        self.assertEqual(plan.new, [])
        self.assertIn('### Follow-ups\n\n- **#9** — later', plan.summary[1])
        self.assertNotIn('acknowledged', plan.summary[1])

    def test_WHEN_the_report_says_where_to_go_on_THEN_the_summary_shows_it_uncollapsed(self):
        body = self.plan(report(handoff='Build the banner.', checked=['AC1'])).summary[1]
        self.assertIn('### Where to pick this up\n\nBuild the banner.', body)
        self.assertLess(body.index('Where to pick'), body.index('### Checked'))

    def test_WHEN_there_is_a_test_plan_THEN_it_is_collapsed(self):
        self.assertIn('<details><summary>Manual test plan</summary>\n\n- AC3\n\n</details>',
                      self.plan(report(test_plan='- AC3\n')).summary[1])

    def test_WHEN_no_rule_covers_a_finding_THEN_the_summary_proposes_one(self):
        body = self.plan(report(finding(rule='unlisted'), finding(slug='other'))).summary[1]
        self.assertIn('### Proposed rules\n\n- `bad name` (medium) — bad name summary\n\n', body)

    def test_WHEN_the_report_has_none_of_these_THEN_no_heading_is_left(self):
        body = self.plan(report(finding())).summary[1]
        for heading in ('pick this up', 'Proposed', 'test plan', 'Follow-up', 'follow-up'):
            self.assertNotIn(heading, body)

    def test_WHEN_a_note_is_reported_THEN_it_is_never_its_own_post(self):
        plan = self.plan(report(finding(severity='note', rule='naming', line=3)))
        self.assertEqual(plan.new, [])

    def test_WHEN_an_existing_post_says_the_same_THEN_nothing_is_rewritten(self):
        f = finding()
        self.assertEqual(self.plan(report(f), [posted(f)]).edits, [])

    def test_WHEN_the_finding_changed_THEN_its_post_is_rewritten_in_place(self):
        f = finding()
        plan = self.plan(report({**f, 'severity': 'high', 'failure': 'x → crash'}),
                         [posted(f)])
        self.assertEqual(len(plan.edits), 1)
        self.assertIn('**HIGH**', plan.edits[0][1])
        self.assertEqual(plan.new, [])

    def test_WHEN_a_posted_finding_is_gone_THEN_one_reply_names_the_commit(self):
        plan = self.plan(report(), [posted(finding())])
        self.assertEqual(len(plan.stale), 1)
        self.assertIn('`abc1234`', plan.stale[0][1])

    def test_WHEN_a_finding_we_marked_fixed_comes_back_THEN_its_thread_reopens(self):
        plan = self.plan(report(finding()), [posted(finding(), resolved=True, replies=[GONE_REPLY])])
        self.assertEqual(len(plan.reopen), 1)
        self.assertIn('Reproduces again as of `abc1234`', plan.reopen[0][1])

    # A resolve the tracker records as the author's own answer — Azure DevOps' won't fix
    # or by design — is theirs to make.
    def test_WHEN_it_was_resolved_as_not_a_fix_THEN_it_stays_resolved(self):
        plan = self.plan(report(finding()), [posted(finding(), resolved=True)])
        self.assertEqual(plan.reopen, [])

    # The author marked it fixed, but it still reproduces: left resolved, the live finding
    # drops out of view.
    def test_WHEN_the_author_marked_it_fixed_and_it_still_reproduces_THEN_it_reopens(self):
        plan = self.plan(report(finding()),
                         [posted(finding(), resolved=True, claimed_fixed=True)])
        self.assertEqual(len(plan.reopen), 1)
        self.assertTrue(plan.reopen[0][1].startswith('Still reproduces as of `abc1234`'))
        self.assertIn(core.signature(LOGIN), plan.reopen[0][1])

    def test_WHEN_marked_fixed_again_after_we_said_it_still_reproduces_THEN_left_alone(self):
        plan = self.plan(report(finding()), [posted(
            finding(), resolved=True, claimed_fixed=True, replies=[STILL_REPLY, HUMAN])])
        self.assertEqual(plan.reopen, [])

    def test_WHEN_a_fix_claim_is_open_again_THEN_it_is_not_reopened(self):
        plan = self.plan(report(finding()), [posted(finding(), claimed_fixed=True)])
        self.assertEqual(plan.reopen, [])

    def test_WHEN_a_report_only_finding_was_marked_fixed_THEN_it_stays_resolved(self):
        f = finding(severity='low', rule='string-punctuation')
        self.assertEqual(self.plan(report(f), [posted(f, resolved=True,
                                                      claimed_fixed=True)]).reopen, [])

    def test_WHEN_a_marked_fixed_finding_no_longer_reproduces_THEN_nothing_is_said(self):
        plan = self.plan(report(), [posted(finding(), resolved=True, claimed_fixed=True)])
        self.assertEqual((plan.reopen, plan.stale), ([], []))

    def test_WHEN_someone_else_wrote_the_last_reply_THEN_it_stays_resolved(self):
        reply = 'No longer reproduces as of `x`, agreed — closing.'
        plan = self.plan(report(finding()), [posted(finding(), resolved=True, replies=[reply])])
        self.assertEqual(plan.reopen, [])

    def test_WHEN_a_report_only_rule_stays_reported_THEN_its_thread_is_not_reopened(self):
        f = finding(severity='low', rule='string-punctuation')
        self.assertEqual(self.plan(report(f), [posted(f, resolved=True)]).reopen, [])

    def test_WHEN_a_posted_finding_is_regraded_to_note_THEN_it_is_rewritten_and_resolved(self):
        f = finding()
        plan = self.plan(report({**f, 'severity': 'note'}), [posted(f)])
        self.assertEqual(plan.stale, [])
        self.assertEqual(len(plan.edits), 1)
        self.assertIn('**NOTE**', plan.edits[0][1])
        self.assertEqual([p.key for p, _ in plan.settle], [plan.edits[0][0].key])
        self.assertTrue(plan.settle[0][1].startswith('Now a note as of `abc1234`'))

    # Reopening adds no comment, so a thread a human reopened still ends in our closing
    # reply — that is how the client knows to leave it alone.
    def test_WHEN_a_human_reopened_a_thread_we_marked_fixed_THEN_no_second_reply(self):
        plan = self.plan(report(), [posted(finding(), replies=[GONE_REPLY])])
        self.assertEqual(plan.stale, [])

    def test_WHEN_a_human_reopened_a_note_we_settled_THEN_it_is_not_closed_again(self):
        f = finding()
        plan = self.plan(report({**f, 'severity': 'note'}), [posted(f, replies=[NOTED_REPLY])])
        self.assertEqual(plan.settle, [])

    # A human who reopens with a comment pushes the client's reply off the end of the
    # thread; it still decides from its own last action, not from the last comment.
    def test_WHEN_a_human_reopened_with_a_comment_THEN_no_second_fixed_reply(self):
        plan = self.plan(report(), [posted(finding(), replies=[GONE_REPLY, HUMAN])])
        self.assertEqual(plan.stale, [])

    def test_WHEN_a_human_reopened_a_settled_note_with_a_comment_THEN_it_stays_open(self):
        f = finding()
        plan = self.plan(report({**f, 'severity': 'note'}),
                         [posted(f, replies=[NOTED_REPLY, HUMAN])])
        self.assertEqual(plan.settle, [])

    def test_WHEN_the_finding_returns_on_a_thread_a_human_reopened_THEN_it_says_so(self):
        plan = self.plan(report(finding()), [posted(finding(), replies=[GONE_REPLY, HUMAN])])
        self.assertEqual(len(plan.reopen), 1)

    def test_WHEN_we_already_said_it_is_back_and_a_human_resolved_it_THEN_left_alone(self):
        for claimed in (False, True):
            with self.subTest(claimed_fixed=claimed):
                plan = self.plan(report(finding()), [posted(
                    finding(), resolved=True, replies=[GONE_REPLY, BACK_REPLY],
                    claimed_fixed=claimed)])
                self.assertEqual(plan.reopen, [])

    def test_WHEN_a_settled_note_is_regraded_back_up_THEN_its_thread_reopens(self):
        plan = self.plan(report(finding()), [posted(finding(), resolved=True, replies=[NOTED_REPLY])])
        self.assertEqual(len(plan.reopen), 1)

    def test_WHEN_that_note_thread_is_already_resolved_THEN_it_is_not_resolved_again(self):
        f = finding()
        self.assertEqual(self.plan(report({**f, 'severity': 'note'}),
                                   [posted(f, resolved=True)]).settle, [])

    def test_WHEN_it_is_gone_but_already_resolved_THEN_it_is_left_alone(self):
        self.assertEqual(self.plan(report(), [posted(finding(), resolved=True)]).stale, [])

    def test_WHEN_the_rule_has_a_ceiling_THEN_the_post_is_resolved_as_it_lands(self):
        plan = self.plan(report(finding(severity='low', rule='string-punctuation')))
        self.assertTrue(plan.new[0]['resolve'])

    def test_WHEN_a_summary_exists_THEN_it_is_the_one_edited(self):
        summary = core.Posted(core.summary_key(7), '99', 'old', False)
        self.assertIs(self.plan(report(), [summary]).summary[0], summary)


class GivenCheckRuns(unittest.TestCase):
    def test_THEN_one_word_describes_them(self):
        ok = {'status': 'completed', 'conclusion': 'success'}
        self.assertEqual(build_state([]), 'none')
        self.assertEqual(build_state([ok, {'status': 'queued'}]), 'queued')
        self.assertEqual(build_state([ok, {'status': 'in_progress'}]), 'running')
        self.assertEqual(build_state([ok, {**ok, 'conclusion': 'skipped'}]), 'approved')
        self.assertEqual(build_state([ok, {**ok, 'conclusion': 'failure'}]), 'failed')

    def test_WHEN_every_check_was_skipped_THEN_nothing_ran(self):
        skipped = {'name': 'dart', 'status': 'completed', 'conclusion': 'skipped'}
        self.assertEqual(build_state([skipped, skipped]), 'none')
        fake = cli_gh(PR7)
        fake.answers[f'api repos/{{owner}}/{{repo}}/commits/{HEAD}/check-runs'] = (
            json.dumps(skipped))
        code, out, err = run_cli(['policy', '--pr', '7'], GitHub(CONFIG, run=fake))
        self.assertEqual(code, 0, err)
        self.assertEqual((json.loads(out)['state'], json.loads(out)['current']), ('none', False))


class GivenAWorkingTree(unittest.TestCase):
    def test_WHEN_an_untracked_package_holds_tests_THEN_its_dart_files_count(self):
        raw = '?? modules/x/test/a_test.dart\n M docs/n.md\nR  old.dart -> lib/new.dart\n'
        self.assertEqual(core.test_affecting(core.porcelain_paths(raw), PATTERNS),
                         ['lib/new.dart', 'modules/x/test/a_test.dart'])

    def test_WHEN_no_patterns_are_configured_THEN_every_dirty_path_counts(self):
        self.assertEqual(core.test_affecting(['docs/n.md', 'a.dart']), ['a.dart', 'docs/n.md'])

    def test_WHEN_a_golden_image_changed_THEN_it_counts(self):
        raw = ' M apps/cms/test/design/goldens/board.png\n M docs/shot.png\n'
        self.assertEqual(core.test_affecting(core.porcelain_paths(raw), PATTERNS),
                         ['apps/cms/test/design/goldens/board.png'])


# ---------------------------------------------------------------- the GitHub adapter


DIFF = '''diff --git a/lib/a.dart b/lib/a.dart
index 1..2 100644
--- a/lib/a.dart
+++ b/lib/a.dart
@@ -1,3 +1,4 @@
 keep
-gone
+one
+two
 tail
'''


def gh_with(pr_comments=(), issue_comments=(), threads=None):
    lines = lambda rows: '\n'.join(json.dumps(r) for r in rows)
    threads = threads or {}
    nodes = [{'id': t[0], 'isResolved': t[1], 'comments': {'nodes': [
                 {'databaseId': c, 'body': 'first'}, *({'databaseId': 0, 'body': b} for b in t[2:])]}}
             for c, t in threads.items()]
    return FakeGh({
        'api user': LOGIN + '\n',
        'repo view': json.dumps({'owner': {'login': 'devaronius'}, 'name': 'gcms'}),
        'api repos/{owner}/{repo}/pulls/7/comments': lines(pr_comments),
        'api repos/{owner}/{repo}/issues/7/comments': lines(issue_comments),
        'api graphql -f query=\nquery': json.dumps({'data': {'repository': {'pullRequest': {
            'reviewThreads': {'pageInfo': {'hasNextPage': False, 'endCursor': None},
                              'nodes': nodes}}}}}),
    })


class GivenAThreadTheAuthorResolved(unittest.TestCase):
    def sync(self, threads):
        key = core.finding_key('5', 'lib/a.dart', 'bad-name')
        fake = gh_with(pr_comments=[{'id': 1, 'body': f'x <!-- {key} -->', 'user': LOGIN}],
                       threads=threads)
        client = GitHub(run=fake)
        plan = core.plan_sync(report(finding()), 7, LOGIN, client.mine(7),
                              anchor(commentable_lines(DIFF)), RULES)
        return client.apply(gh_pr(), plan), [' '.join(a) for a, _ in fake.writes()]

    def test_WHEN_its_finding_still_reproduces_THEN_it_is_unresolved_with_a_reply(self):
        done, writes = self.sync({1: ('T1', True)})
        self.assertTrue(any('unresolveReviewThread' in w and 'id=T1' in w for w in writes))
        replies = [w for w in writes if 'pulls/7/comments/1/replies' in w]
        self.assertEqual(len(replies), 1)
        self.assertIn('Still reproduces as of `abc1234`', replies[0])
        self.assertIn('reopened qa:5:lib/a.dart:bad-name', done)

    def test_WHEN_resolved_again_after_our_reply_THEN_it_is_left_alone(self):
        _, writes = self.sync({1: ('T1', True, STILL_REPLY)})
        self.assertFalse(any('unresolveReviewThread' in w or '/replies' in w for w in writes))


class GivenAPassThatGainedATicket(unittest.TestCase):
    """A PR can gain a ticket between passes; its threads are still the same threads."""

    def test_THEN_a_key_is_matched_without_its_ticket(self):
        self.assertEqual(core.identity('qa:none:lib/a.dart:bad-name'),
                         core.identity('qa:5:lib/a.dart:bad-name'))
        self.assertNotEqual(core.identity('qa:5:lib/a.dart:bad-name'),
                            core.identity('qa:5:lib/b.dart:bad-name'))
        self.assertEqual(core.identity('qa:summary:7'), 'qa:summary:7')

    def test_WHEN_an_earlier_run_left_both_threads_THEN_one_is_the_thread_and_one_closes(self):
        old = posted(finding(), ticket='', id='10')
        new = posted(finding(), id='11')
        for mine in ([old, new], [new, old]):
            with self.subTest(order=[p.id for p in mine]):
                plan = core.plan_sync(report(finding()), 7, LOGIN, mine,
                                      anchor(commentable_lines(DIFF)), RULES)
                self.assertEqual((plan.new, plan.edits, plan.reopen), ([], [], []))
                self.assertEqual([(p.id, r.split(' `')[0]) for p, r in plan.stale],
                                 [('10', core.SUPERSEDED)])

    def test_WHEN_the_ticket_changes_again_THEN_the_superseded_thread_stays_closed(self):
        reply = f'{core.SUPERSEDED} `old`.\n\n{core.signature(LOGIN)}'
        closed = posted(finding(), ticket='', id='10', resolved=True, claimed_fixed=True,
                        replies=[reply])
        live = posted(finding(), id='11')
        for mine in ([closed, live], [live, closed]):
            with self.subTest(order=[p.id for p in mine]):
                plan = core.plan_sync(report(finding(), ticket='7'), 7, LOGIN, mine,
                                      anchor(commentable_lines(DIFF)), RULES)
                self.assertEqual((plan.reopen, plan.stale), ([], []))
                self.assertEqual([p.id for p, _ in plan.edits], ['11'])

    def test_WHEN_a_human_reopened_the_superseded_thread_THEN_it_is_not_closed_again(self):
        reply = f'{core.SUPERSEDED} `old`.\n\n{core.signature(LOGIN)}'
        old = posted(finding(), ticket='', id='10', replies=[reply])
        plan = core.plan_sync(report(finding()), 7, LOGIN, [old, posted(finding())],
                              anchor(commentable_lines(DIFF)), RULES)
        self.assertEqual(plan.stale, [])

    def test_WHEN_the_finding_still_reproduces_THEN_its_thread_is_rewritten_not_duplicated(self):
        old = posted(finding(), ticket='')
        plan = core.plan_sync(report(finding()), 7, LOGIN, [old],
                              anchor(commentable_lines(DIFF)), RULES)
        self.assertEqual((plan.new, plan.stale), ([], []))
        self.assertEqual([p.id for p, _ in plan.edits], [old.id])
        self.assertIn('<!-- qa:5:lib/a.dart:bad-name -->', plan.edits[0][1])


class GivenADiff(unittest.TestCase):
    def test_THEN_added_and_context_lines_are_commentable_and_removed_ones_are_not(self):
        self.assertEqual(commentable_lines(DIFF), {'lib/a.dart': {1, 2, 3, 4}})


class GivenPostsOnThePr(unittest.TestCase):
    def test_WHEN_another_account_planted_our_key_THEN_it_is_not_ours(self):
        key = 'qa:5:lib/a.dart:bad-name'
        fake = gh_with(pr_comments=[{'id': 1, 'body': f'x <!-- {key} -->', 'user': LOGIN},
                                    {'id': 2, 'body': f'y <!-- {key} -->', 'user': 'colleague'},
                                    {'id': 3, 'body': 'a human question', 'user': LOGIN}],
                       issue_comments=[{'id': 4, 'body': '<!-- qa:summary:7 -->', 'user': 'colleague'}],
                       threads={1: ('T1', False), 2: ('T2', False), 3: ('T3', False)})
        self.assertEqual([p.id for p in GitHub(run=fake).mine(7)], ['1'])


    def test_WHEN_a_thread_has_replies_THEN_all_of_them_are_read(self):
        key = 'qa:5:lib/a.dart:bad-name'
        fake = gh_with(pr_comments=[{'id': 1, 'body': f'<!-- {key} -->', 'user': LOGIN}],
                       threads={1: ('T1', True, GONE_REPLY, HUMAN)})
        post = GitHub(run=fake).mine(7)[0]
        self.assertEqual((post.resolved, post.comments), (True, ['first', GONE_REPLY, HUMAN]))


class GivenAPlanToApply(unittest.TestCase):
    def test_WHEN_findings_are_new_THEN_one_review_goes_out_with_event_COMMENT(self):
        fake = gh_with()
        plan = core.plan_sync(report(finding(), finding(slug='other', line=4)), 7, LOGIN, [],
                              anchor(commentable_lines(DIFF)), RULES)
        GitHub(run=fake).apply(gh_pr(), plan)
        reviews = [json.loads(s) for a, s in fake.calls if a[-3:-1] == ['repos/{owner}/{repo}/pulls/7/reviews', '--input']]
        self.assertEqual(len(reviews), 1)
        self.assertEqual(reviews[0]['event'], 'COMMENT')
        self.assertEqual(reviews[0]['commit_id'], 'headsha')
        self.assertEqual(len(reviews[0]['comments']), 2)

    def test_THEN_nothing_sent_could_be_a_vote(self):
        self.assertEqual(REVIEW_EVENT, 'COMMENT')
        fake = gh_with()
        f = finding()
        plan = core.plan_sync(report(f), 7, LOGIN, [posted(finding(slug='gone'))],
                              anchor(commentable_lines(DIFF)), RULES)
        GitHub(run=fake).apply(gh_pr(), plan)
        sent = ' '.join(' '.join(a) + (s or '') for a, s in fake.calls)
        self.assertNotIn('APPROVE', sent)
        self.assertNotIn('REQUEST_CHANGES', sent)

    def test_WHEN_a_finding_is_gone_THEN_its_thread_gets_a_reply_and_is_resolved(self):
        fake = gh_with()
        plan = core.plan_sync(report(), 7, LOGIN, [posted(finding())], anchor({}), RULES)
        GitHub(run=fake).apply(gh_pr(), plan)
        writes = [' '.join(a) for a, _ in fake.writes()]
        self.assertTrue(any('pulls/7/comments/11/replies' in w for w in writes))
        self.assertTrue(any('resolveReviewThread' in w and 'id=T1' in w for w in writes))

    def test_WHEN_a_report_only_finding_lands_THEN_its_new_thread_is_resolved(self):
        f = finding(severity='low', rule='string-punctuation')
        key = core.finding_key('5', f['path'], f['slug'])
        # What GitHub returns once the review is in: our comment, in an open thread.
        fake = gh_with(pr_comments=[{'id': 21, 'body': f'x <!-- {key} -->', 'user': LOGIN}],
                       threads={21: ('T9', False)})
        plan = core.plan_sync(report(f), 7, LOGIN, [], anchor(commentable_lines(DIFF)), RULES)
        GitHub(run=fake).apply(gh_pr(), plan)
        self.assertTrue(any('resolveReviewThread' in ' '.join(a) and 'id=T9' in a
                            for a, _ in fake.writes()))

    def test_WHEN_a_thread_we_resolved_regresses_THEN_it_is_unresolved_with_a_reply(self):
        f = finding()
        fake = gh_with()
        plan = core.plan_sync(report(f), 7, LOGIN, [posted(f, resolved=True, replies=[GONE_REPLY])],
                              anchor(commentable_lines(DIFF)), RULES)
        GitHub(run=fake).apply(gh_pr(), plan)
        writes = [' '.join(a) for a, _ in fake.writes()]
        self.assertTrue(any('unresolveReviewThread' in w and 'id=T1' in w for w in writes))
        self.assertTrue(any('pulls/7/comments/11/replies' in w and 'Reproduces again' in w
                            for w in writes))

    def test_WHEN_a_finding_becomes_a_note_THEN_its_thread_gets_a_note_reply_and_resolves(self):
        f = finding()
        fake = gh_with()
        plan = core.plan_sync(report({**f, 'severity': 'note'}), 7, LOGIN, [posted(f)], anchor({}),
                              RULES)
        GitHub(run=fake).apply(gh_pr(), plan)
        writes = [' '.join(a) for a, _ in fake.writes()]
        self.assertTrue(any('query=mutation' in w and 'resolveReviewThread' in w
                            and 'unresolve' not in w and 'id=T1' in w for w in writes))
        self.assertTrue(any('pulls/7/comments/11/replies' in w and 'Now a note as of' in w
                            for w in writes))

    def test_WHEN_the_thread_is_already_open_THEN_it_is_told_without_an_unresolve(self):
        f = finding()
        fake = gh_with()
        plan = core.plan_sync(report(f), 7, LOGIN, [posted(f, replies=[GONE_REPLY, HUMAN])],
                              anchor(commentable_lines(DIFF)), RULES)
        GitHub(run=fake).apply(gh_pr(), plan)
        writes = [' '.join(a) for a, _ in fake.writes()]
        self.assertFalse(any('unresolveReviewThread' in w for w in writes))
        self.assertTrue(any('/replies' in w and 'Reproduces again' in w for w in writes))

    def test_WHEN_the_summary_is_unchanged_THEN_it_is_not_edited(self):
        rep = report()
        body = core.render_summary(rep, core.summary_key(7), LOGIN, [])
        summary = core.Posted(core.summary_key(7), '99', body, False)
        fake = gh_with()
        GitHub(run=fake).apply(gh_pr(head_sha='h'), core.plan_sync(rep, 7, LOGIN, [summary], anchor({}), RULES))
        self.assertEqual(fake.writes(), [])

    def test_WHEN_the_summary_changed_THEN_it_is_patched_as_a_conversation_comment(self):
        summary = core.Posted(core.summary_key(7), '99', 'stale', False)
        fake = gh_with()
        GitHub(run=fake).apply(gh_pr(head_sha='h'), core.plan_sync(report(), 7, LOGIN, [summary], anchor({}), RULES))
        self.assertEqual([a[3] for a, _ in fake.writes()],
                         ['repos/{owner}/{repo}/issues/comments/99'])


# ---------------------------------------------------------------- the CLI


def run_cli(argv, client):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv, client, CONFIG)
    return code, out.getvalue(), err.getvalue()


PR7 = {'number': 7, 'title': 'feat(9): x', 'body': 'Closes #5', 'state': 'OPEN', 'url': 'u',
       'author': {'login': LOGIN}, 'baseRefName': 'main', 'headRefName': 'feat/5-x',
       'headRefOid': HEAD, 'closingIssuesReferences': [{'number': 5}]}
TICKET5 = {'number': 5, 'title': 't', 'body': '## Acceptance\n- one\n- two', 'state': 'OPEN',
           'url': 'u5', 'labels': []}


def cli_gh(pr=PR7, **comments):
    fake = gh_with(**comments)
    fake.answers.update({'pr view 7': json.dumps(pr), 'issue view 5': json.dumps(TICKET5),
                         'issue view 9': json.dumps({**TICKET5, 'number': 9}),
                         'pr diff 7': DIFF})
    return fake


class GivenTheConfig(unittest.TestCase):
    def test_WHEN_the_tracker_has_no_adapter_THEN_it_says_so(self):
        with self.assertRaisesRegex(core.InspectorError, "no adapter for 'gitlab'"):
            cli.adapter_from_config({'agents': {'inspector': {'tracker': 'gitlab'}}})

    def test_WHEN_no_tracker_is_set_THEN_it_names_the_key(self):
        with self.assertRaisesRegex(core.InspectorError, 'agents.inspector.tracker'):
            cli.adapter_from_config({})

    def test_WHEN_the_tracker_is_github_THEN_the_GitHub_adapter_is_built(self):
        self.assertIsInstance(cli.adapter_from_config(CONFIG), GitHub)


class GivenShowAndStory(unittest.TestCase):
    def test_WHEN_the_title_names_another_number_THEN_only_the_closing_ticket_is_read(self):
        code, out, _ = run_cli(['show', '--pr', '7'], GitHub(run=cli_gh()))
        self.assertEqual(code, 0)
        shown = json.loads(out)
        self.assertEqual([t['number'] for t in shown['tickets']], [5])
        self.assertEqual(shown['tickets'][0]['acceptance_criteria'],
                         {'#5 AC1': 'one', '#5 AC2': 'two'})

    def test_WHEN_a_ticket_has_no_Acceptance_section_THEN_a_reason_not_an_error(self):
        fake = cli_gh()
        fake.answers['issue view 5'] = json.dumps({**TICKET5, 'body': 'prose only'})
        code, out, _ = run_cli(['story', '--ticket', '5'], GitHub(run=fake))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)['acceptance_criteria'], {})
        self.assertIn('no acceptance criteria', json.loads(out)['reason'])

    def with_parent(self, parent_body, parent='api repos/{owner}/{repo}/issues/5/parent',
                    repo='devaronius/gcms'):
        fake = cli_gh()
        fake.answers['issue view 5'] = json.dumps({**TICKET5, 'body': 'prose only'})
        fake.answers[parent] = json.dumps({
            'number': 3, 'repository_url': f'https://api.github.com/repos/{repo}'})
        fake.answers['issue view 3'] = json.dumps(
            {**TICKET5, 'number': 3, 'title': 'The story', 'body': parent_body})
        return fake

    def test_WHEN_a_sub_issue_has_no_criteria_THEN_story_returns_its_parents(self):
        fake = self.with_parent('## Acceptance criteria\n- one\n- two')
        told = cli.story(GitHub(run=fake), 5)
        self.assertEqual(told['acceptance_criteria'], {'#3 AC1': 'one', '#3 AC2': 'two'})
        self.assertEqual((told['number'], told['parent']['number'], told['parent']['title']),
                         (5, 3, 'The story'))
        self.assertIn("its parent #3's", told['reason'])

    def test_WHEN_the_parent_has_none_either_THEN_the_child_is_reported_as_before(self):
        told = cli.story(GitHub(run=self.with_parent('prose only')), 5)
        self.assertEqual(told['acceptance_criteria'], {})
        self.assertNotIn('parent', told)
        self.assertNotIn('parent_error', told)
        self.assertIn('review against the title and body', told['reason'])

    def test_WHEN_show_lists_such_a_ticket_THEN_it_carries_the_parent_too(self):
        fake = self.with_parent('## Acceptance criteria\n- one')
        code, out, _ = run_cli(['show', '--pr', '7'], GitHub(run=fake))
        self.assertEqual(code, 0)
        ticket = json.loads(out)['tickets'][0]
        self.assertEqual((ticket['number'], ticket['parent']['number']), (5, 3))
        self.assertEqual(ticket['acceptance_criteria'], {'#3 AC1': 'one'})

    def test_WHEN_the_parent_lives_in_another_repository_THEN_it_is_not_read_here(self):
        # Its number would name an unrelated issue of this repository.
        fake = self.with_parent('## Acceptance criteria\n- one', repo='devaronius/planning')
        told = cli.story(GitHub(run=fake), 5)
        self.assertEqual(told['acceptance_criteria'], {})
        self.assertNotIn('parent', told)
        self.assertNotIn('issue view 3', ' | '.join(' '.join(a) for a, _ in fake.calls))

    def test_WHEN_the_heading_is_there_with_no_items_THEN_the_parent_is_still_asked(self):
        fake = self.with_parent('## Acceptance criteria\n- one')
        fake.answers['issue view 5'] = json.dumps({**TICKET5, 'body': '## Acceptance\n\nprose'})
        self.assertEqual(cli.story(GitHub(run=fake), 5)['acceptance_criteria'], {'#3 AC1': 'one'})

    def test_WHEN_the_parent_cannot_be_read_THEN_the_ticket_is_still_returned(self):
        def refused(args, stdin):
            raise core.InspectorError('gh api failed: HTTP 403: rate limit exceeded')
        for failing, answer in (('api repos/{owner}/{repo}/issues/5/parent', refused),
                                ('issue view 3', refused),
                                ('issue view 3', '<html>not json</html>')):
            fake = self.with_parent('## Acceptance criteria\n- one')
            fake.answers[failing] = answer
            with self.subTest(failing=failing, answer=str(answer)[:12]):
                code, out, err = run_cli(['show', '--pr', '7'], GitHub(run=fake))
                self.assertEqual(code, 0)
                shown = json.loads(out)
                ticket = shown['tickets'][0]
                self.assertEqual(ticket['acceptance_criteria'], {})
                self.assertIn('403' if answer is refused else 'Expecting value',
                              ticket['parent_error'])
                self.assertEqual(shown['basis'], '#5 (its parent could not be read)')
                self.assertIn('#5 has no acceptance criteria, and its parent could not be read',
                              err)
                self.assertIn('review against the title and body', ticket['reason'])
                self.assertIn('its parent could not be read', ticket['reason'])

    def test_WHEN_one_ticket_cannot_be_read_THEN_show_still_returns_the_rest(self):
        def refused(args, stdin):
            raise core.InspectorError('gh issue view 5 failed: HTTP 404')
        def offline(args, stdin):
            raise OSError('no gh here')
        both = {**PR7, 'closingIssuesReferences': [{'number': 5}, {'number': 9}]}
        for answer, why in ((refused, 'HTTP 404'), ('<html>not json</html>', 'Expecting value'),
                            (offline, 'no gh here'), ('null', 'no issue'), ('{}', 'no issue')):
            fake = cli_gh(both)
            fake.answers['issue view 5'] = answer
            with self.subTest(why=why):
                code, out, err = run_cli(['show', '--pr', '7'], GitHub(run=fake))
                self.assertEqual(code, 0, err)
                shown = json.loads(out)
                unread, read = shown['tickets']
                self.assertEqual((shown['title'], shown['head_sha']), (PR7['title'], HEAD))
                self.assertEqual(read['acceptance_criteria'], {'#9 AC1': 'one', '#9 AC2': 'two'})
                self.assertEqual(set(unread), {'number', 'error'})
                self.assertEqual(unread['number'], 5)
                self.assertIn(why, unread['error'])
                self.assertEqual(shown['basis'], '#5 (could not be read), #9')
                self.assertIn('#5 is linked but could not be read', err)

    def test_WHEN_story_cannot_read_its_ticket_THEN_it_still_fails(self):
        fake = cli_gh()
        fake.answers['issue view 5'] = '<html>not json</html>'
        code, out, _ = run_cli(['story', '--ticket', '5'], GitHub(run=fake))
        self.assertEqual((code, out), (1, ''))

    def test_WHEN_an_item_names_itself_as_parent_THEN_it_is_not_read_twice(self):
        fake = self.with_parent('unused')
        fake.answers['api repos/{owner}/{repo}/issues/5/parent'] = json.dumps({
            'number': 5, 'repository_url': 'https://api.github.com/repos/devaronius/gcms'})
        told = cli.story(GitHub(run=fake), 5)
        self.assertNotIn('parent', told)
        self.assertEqual(sum(a[:3] == ['issue', 'view', '5'] for a, _ in fake.calls), 1)

    def test_WHEN_github_answers_404_for_the_parent_THEN_there_is_none(self):
        def no_parent(args, stdin):
            raise core.InspectorError('gh api repos/{owner}/{repo}/issues/5/parent failed: '
                                      'gh: No parent issue found (HTTP 404)')
        fake = cli_gh()
        fake.answers['api repos/{owner}/{repo}/issues/5/parent'] = no_parent
        self.assertIsNone(GitHub(run=fake).parent_of(5))

    def test_WHEN_the_parent_lookup_fails_otherwise_THEN_it_is_not_read_as_no_parent(self):
        def refused(args, stdin):
            raise core.InspectorError(f'gh {" ".join(args[:3])} failed: '
                                      'gh: Bad credentials (HTTP 401), request 404A:1404')
        for number in (5, 404, 1404):               # the number is in the message too
            fake = cli_gh()
            fake.answers[f'api repos/{{owner}}/{{repo}}/issues/{number}/parent'] = refused
            with self.subTest(number=number), self.assertRaises(core.InspectorError):
                GitHub(run=fake).parent_of(number)

    def test_WHEN_the_parent_cannot_be_re_read_THEN_the_basis_is_not_called_changed(self):
        def refused(args, stdin):
            raise core.InspectorError('HTTP 403')
        read = GitHub(run=self.with_parent('## Acceptance criteria\n- one'))
        fake = self.with_parent('## Acceptance criteria\n- one')
        fake.answers['issue view 3'] = refused
        unread = GitHub(run=fake)
        for at_review, at_sync, said in ((read, unread, 'could not re-read the parent of #5'),
                                         (unread, read, 'criteria that this review did not have'),
                                         (unread, unread, None)):
            report = {'ticket': 5,
                      'basis_fingerprint': cli.story(at_review, 5)['basis_fingerprint']}
            with self.subTest(said=said):
                warned = cli.basis_warning(at_sync, report)
                if said is None:
                    self.assertIsNone(warned)
                else:
                    self.assertIn(said, warned)
                    self.assertNotIn('changed', warned)

    def test_WHEN_the_parents_criteria_change_THEN_the_childs_basis_warns(self):
        seen = cli.story(GitHub(run=self.with_parent('## Acceptance criteria\n- one')), 5)
        now = cli.basis_warning(GitHub(run=self.with_parent('## Acceptance criteria\n- other')),
                                {'ticket': '5', 'basis_fingerprint': seen['basis_fingerprint']})
        self.assertIn('changed since this review was written', now)
        same = cli.basis_warning(GitHub(run=self.with_parent('## Acceptance criteria\n- one')),
                                 {'ticket': '5', 'basis_fingerprint': seen['basis_fingerprint']})
        self.assertIsNone(same)

    def configured(self, body, argv, headings=('Done when',)):
        fake = cli_gh()
        fake.answers['issue view 5'] = json.dumps({**TICKET5, 'body': body})
        config = {'agents': {'inspector': {**CONFIG['agents']['inspector'],
                                           'acHeadings': list(headings)}}}
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(argv, GitHub(run=fake), config)
        return code, out.getvalue(), err.getvalue()

    def test_WHEN_the_project_names_its_heading_THEN_story_and_show_read_it(self):
        body = '## Done when\n- [ ] one\n- [ ] two'
        code, out, err = self.configured(body, ['story', '--ticket', '5'])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)['acceptance_criteria'],
                         {'#5 AC1': 'one', '#5 AC2': 'two'})
        code, out, err = self.configured(body, ['show', '--pr', '7'])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)['tickets'][0]['acceptance_criteria'],
                         {'#5 AC1': 'one', '#5 AC2': 'two'})

    def test_WHEN_no_heading_matches_THEN_the_reason_names_what_was_looked_for(self):
        code, out, err = self.configured('## Goal\n- x', ['story', '--ticket', '5'])
        self.assertEqual(code, 0, err)
        self.assertIn('"Done when" (agents.inspector.acHeadings)', json.loads(out)['reason'])

    def test_WHEN_the_key_is_malformed_THEN_the_verb_fails_naming_it(self):
        for argv in (['story', '--ticket', '5'], ['show', '--pr', '7']):
            with self.subTest(verb=argv[0]):
                code, _, err = self.configured('## Done when\n- a', argv, headings=[''])
                self.assertEqual(code, 1)
                self.assertIn('agents.inspector.acHeadings', err)


class GivenBody(unittest.TestCase):
    MISSING = 'the `## Departures from the ticket` section of the PR template is missing'

    def body(self, runs):
        fake = cli_gh({**PR7, 'body': '## Type\n- [x] `feat`\n\n## What and why\nCloses #5\n'})
        fake.answers.update({
            'api repos/{owner}/{repo}/contents/.github/PULL_REQUEST_TEMPLATE.md': TEMPLATE,
            f'api repos/{{owner}}/{{repo}}/commits/{HEAD}/check-runs':
                '\n'.join(json.dumps(r) for r in runs)})
        code, out, err = run_cli(['body', '--pr', '7'], GitHub(CONFIG, run=fake))
        self.assertEqual(code, 0, err)
        return [p['summary'] for p in json.loads(out)]

    def test_WHEN_the_body_check_ran_on_the_head_THEN_a_missing_heading_is_left_to_it(self):
        runs = [{'name': 'body', 'status': 'completed', 'conclusion': 'failure'}]
        self.assertNotIn(self.MISSING, self.body(runs))

    def test_WHEN_the_body_check_was_skipped_THEN_a_missing_heading_is_reported(self):
        skipped = {'name': 'body', 'status': 'completed', 'conclusion': 'skipped'}
        self.assertIn(self.MISSING, self.body([skipped]))
        # A PR marked ready without a new push has both on one head.
        self.assertNotIn(self.MISSING, self.body([skipped, {**skipped, 'conclusion': 'failure'}]))

    def test_WHEN_only_other_checks_ran_THEN_a_missing_heading_is_reported(self):
        runs = [{'name': 'dart', 'status': 'completed', 'conclusion': 'success'}]
        self.assertIn(self.MISSING, self.body(runs))

    def test_WHEN_Closes_carries_no_number_and_nothing_is_linked_THEN_missing_work_item(self):
        body = ('## Type\n- [x] `feat`\n\n## What and why\nCloses #\n<!-- Closes #9 -->\n\n'
                '## Departures from the ticket\nNone.\n')
        fake = cli_gh({**PR7, 'body': body, 'closingIssuesReferences': []})
        fake.answers['api repos/{owner}/{repo}/contents/.github/PULL_REQUEST_TEMPLATE.md'] = TEMPLATE
        code, out, err = run_cli(['body', '--pr', '7'], GitHub(run=fake))
        self.assertEqual(code, 0, err)
        self.assertEqual([p['rule'] for p in json.loads(out)], ['missing-work-item'])


class GivenTheProjectsOwnBodyScript(unittest.TestCase):
    PROBLEM = {'rule': 'pr-body-build', 'summary': 'a stale citation', 'fix': 'Tick it.'}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name) / 'repo'
        self.root.mkdir()
        patch = mock.patch.object(cli, 'REPO_ROOT', self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def body(self, code, script='check.py'):
        (self.root / 'check.py').write_text(code)
        config = {'agents': {'inspector': {'tracker': 'github', 'bodyScript': script}}}
        fake = cli_gh()
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = cli.main(['body', '--pr', '7'], GitHub(config, run=fake), config)
        self.assertEqual(fake.calls, [])
        return status, out.getvalue(), err.getvalue()

    def test_THEN_its_problems_are_the_verbs_in_place_of_the_template_check(self):
        status, out, err = self.body(
            f'import json, os, sys\nassert sys.argv[1:] == ["--pr", "7"]\n'
            f'assert os.path.samefile(os.getcwd(), {str(self.root)!r})\nprint(json.dumps([{self.PROBLEM!r}]))')
        self.assertEqual((status, err), (0, ''))
        self.assertEqual(json.loads(out), [self.PROBLEM])

    def test_WHEN_it_fails_or_prints_no_problem_list_THEN_the_body_is_not_passed(self):
        for code, said in (('raise SystemExit("no token")', 'exited 1: no token'),
                           ('print("fine")', 'did not print JSON'),
                           ('print("{}")', 'JSON list'),
                           ('print(\'[{"rule": "pr-body"}]\')', 'JSON list')):
            with self.subTest(code):
                status, out, err = self.body(code)
                self.assertEqual((status, out), (1, ''))
                self.assertIn(said, err)

    def test_WHEN_it_is_missing_or_outside_the_repository_THEN_it_is_refused(self):
        (self.root.parent / 'outside.py').write_text('print("[]")')
        for script in ('gone.py', '../outside.py'):
            with self.subTest(script):
                status, _, err = self.body('print("[]")', script)
                self.assertEqual(status, 1)
                self.assertIn('no file in this repository', err)


class GivenThreadsToRead(unittest.TestCase):
    def fake(self):
        key = 'qa:5:lib/a.dart:bad-name'
        rows = lambda *r: '\n'.join(json.dumps(x) for x in r)
        node = lambda id, body, who, resolved, line: {
            'id': f'T{id}', 'isResolved': resolved, 'path': 'lib/a.dart', 'line': line,
            'originalLine': 9, 'comments': {'nodes': [
                {'databaseId': id, 'body': body, 'author': who and {'login': who}}]}}
        fake = gh_with(pr_comments=[{'id': 1, 'body': f'x <!-- {key} -->', 'user': LOGIN}],
                       issue_comments=[{'id': 4, 'body': 'Ship it?\nOr wait.', 'user': 'ann'}])
        fake.answers['api graphql'] = json.dumps({'data': {'repository': {'pullRequest': {
            'reviewThreads': {'pageInfo': {'hasNextPage': False, 'endCursor': None}, 'nodes': [
                node(1, f'x <!-- {key} -->', LOGIN, True, 3),
                node(2, 'Why?', None, False, None)]}}}}})
        fake.answers = {'api graphql': fake.answers.pop('api graphql'),
                        **{k: v for k, v in fake.answers.items() if 'graphql' not in k}}
        fake.answers['api repos/{owner}/{repo}/pulls/7/reviews'] = rows(
            {'id': 5, 'body': '', 'user': 'ann'},
            {'id': 6, 'body': 'Needs a test.', 'user': 'ann'},
            {'id': 7, 'body': f'1 new finding(s)\n\n{core.signature(LOGIN)}', 'user': LOGIN},
            {'id': 8, 'body': f'> {core.signature(LOGIN)}\n\nThis is wrong.', 'user': LOGIN},
            {'id': 10, 'body': f'This is wrong:\n\n> {core.signature(LOGIN)}', 'user': LOGIN},
            {'id': 9, 'body': f'Theirs.\n\n{core.signature(LOGIN)}', 'user': 'colleague'})
        return fake

    def read(self, *flags):
        fake = self.fake()
        code, out, err = run_cli(['threads', '--pr', '7', *flags], GitHub(run=fake))
        self.assertEqual((code, fake.writes()), (0, []), err)
        return json.loads(out)

    def test_WHEN_full_THEN_threads_comments_and_review_texts_are_whole(self):
        found = self.read('--full')
        self.assertEqual([(t['id'], t['mine'], t['status'], t['line']) for t in found],
                         [('1', True, 'resolved', 3), ('2', False, 'active', 9),
                          ('4', False, None, None), ('6', False, None, None), ('7', True, None, None),
                          ('8', False, None, None), ('10', False, None, None),
                          ('9', False, None, None)])
        self.assertEqual(found[1]['comments'], [{'author': None, 'content': 'Why?'}])
        self.assertEqual(found[2]['comments'], [{'author': 'ann', 'content': 'Ship it?\nOr wait.'}])

    def test_THEN_the_query_asks_for_what_the_threads_carry(self):
        query = ' '.join(THREADS_QUERY.split())
        self.assertIn('id isResolved path line originalLine', query)
        self.assertIn('databaseId body author { login }', query)

    def test_WHEN_not_full_THEN_each_is_its_first_line(self):
        ann = self.read()[2]
        self.assertEqual((ann['author'], ann['first_line'], ann['replies']), ('ann', 'Ship it?', 0))
        self.assertNotIn('comments', ann)


class GivenSync(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        rules = pathlib.Path(tmp.name) / 'severity-rules.toml'
        rules.write_text(RULES_TOML)
        patch = mock.patch.object(cli.grading, 'RULES_PATH', rules)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, rep):
        tmp = tempfile.NamedTemporaryFile('w', suffix='.json', delete=False)
        json.dump(rep, tmp)
        tmp.close()
        self.addCleanup(pathlib.Path(tmp.name).unlink)
        return tmp.name

    def test_WHEN_the_report_was_written_for_another_PR_THEN_nothing_is_posted(self):
        fake = cli_gh()
        code, _, err = run_cli(['sync', '--pr', '7', '--report',
                                self.write({**report(finding()), 'pr': 8})], GitHub(run=fake))
        self.assertEqual(code, 1)
        self.assertIn('written for PR 8', err)
        self.assertEqual(fake.writes(), [])

    def test_WHEN_the_grader_refuses_THEN_nothing_is_posted(self):
        fake = cli_gh()
        code, _, err = run_cli(['sync', '--pr', '7', '--report',
                                self.write(report(finding(severity='low')))], GitHub(run=fake))
        self.assertEqual(code, 1)
        self.assertIn('below the floor', err)
        self.assertEqual(fake.writes(), [])

    def test_WHEN_the_review_is_flagged_run_sharded_THEN_nothing_is_posted(self):
        fake = cli_gh()
        rep = {**report(), 'recommendation': 'Reviewed in part — nothing at medium or above '
               'in what I read', 'capped': True, 'coverage': 'none: over the cap',
               'run_sharded': True}
        code, _, err = run_cli(['sync', '--pr', '7', '--report', self.write(rep)],
                               GitHub(run=fake))
        self.assertEqual(code, 1)
        self.assertIn('flagged `run_sharded`', err)
        self.assertEqual(fake.writes(), [])

    def test_WHEN_the_report_is_one_shards_THEN_nothing_is_posted(self):
        fake = cli_gh()
        code, _, err = run_cli(['sync', '--pr', '7', '--report',
                                self.write({**report(), 'shard': 's1', 'read': []})],
                               GitHub(run=fake))
        self.assertEqual(code, 1)
        self.assertIn("shard 's1', not a review", err)
        self.assertEqual(fake.writes(), [])

    def test_WHEN_the_PR_is_release_integration_THEN_it_is_refused(self):
        fake = cli_gh({**PR7, 'baseRefName': 'production'})
        code, _, err = run_cli(['sync', '--pr', '7', '--report', self.write(report())],
                               GitHub(run=fake))
        self.assertEqual(code, 1)
        self.assertIn('release integration', err)
        self.assertEqual(fake.writes(), [])

    def test_WHEN_nothing_has_a_line_in_the_diff_THEN_only_the_summary_is_posted(self):
        fake = cli_gh()
        rep = report(finding(path=None, line=None),
                     follow_ups=[{'slug': 'x', 'target': '#9', 'summary': 'later'}])
        code, _, err = run_cli(['sync', '--pr', '7', '--report', self.write(rep)],
                               GitHub(run=fake))
        self.assertEqual(code, 0, err)
        (args, _), = fake.writes()
        self.assertIn('issues/7/comments', args[3])
        self.assertIn('### Findings outside the diff\n\n- **MEDIUM**', args[-1])
        self.assertIn('### Follow-ups\n\n- **#9** — later', args[-1])

    def sync_with(self, **extra):
        fake = cli_gh()
        code, out, err = run_cli(['sync', '--pr', '7', '--report',
                                  self.write({**report(finding()), **extra})], GitHub(run=fake))
        self.assertEqual(code, 0, err)
        self.assertIn('summary posted', out)   # a warning, never a refusal
        return err

    def test_WHEN_the_criteria_are_as_reviewed_THEN_no_warning(self):
        seen = cli.story(GitHub(run=cli_gh()), 5)['basis_fingerprint']
        self.assertEqual(self.sync_with(basis_fingerprint=seen), '')

    def test_WHEN_the_criteria_changed_since_the_review_THEN_it_warns(self):
        err = self.sync_with(basis_fingerprint='000000000000')
        self.assertIn('#5 acceptance criteria changed since this review was written', err)

    def test_WHEN_the_report_carries_no_fingerprint_THEN_it_says_so(self):
        self.assertIn('no `basis_fingerprint`', self.sync_with())

    def test_WHEN_the_ticket_is_written_with_a_hash_THEN_it_is_still_read(self):
        seen = cli.story(GitHub(run=cli_gh()), 5)['basis_fingerprint']
        self.assertEqual(self.sync_with(ticket='#5', basis_fingerprint=seen), '')

    def test_WHEN_the_report_names_no_ticket_THEN_there_is_nothing_to_check(self):
        self.assertEqual(self.sync_with(ticket=''), '')

    def test_WHEN_the_report_passes_THEN_findings_and_summary_are_posted(self):
        fake = cli_gh()
        code, out, err = run_cli(['sync', '--pr', '7', '--report', self.write(report(finding()))],
                                 GitHub(run=fake))
        self.assertEqual(code, 0, err)
        self.assertIn('posted qa:5:lib/a.dart:bad-name', out)
        self.assertIn('summary posted', out)


    def test_WHEN_the_report_passes_THEN_the_summary_names_the_recommendation_and_the_commit(self):
        for commit in (HEAD, HEAD[:7], HEAD[:12].upper()):
            fake = cli_gh()
            code, _, err = run_cli(['sync', '--pr', '7', '--report',
                                    self.write(report(commit=commit))], GitHub(run=fake))
            self.assertEqual(code, 0, err)
            (args, _), = fake.writes()
            self.assertEqual(args[-1].removeprefix('body=').splitlines()[:3],
                             ['## QA — Approve', '', f'**Reviewed commit:** `{HEAD}` — Approve'])

    def test_WHEN_the_reviewed_commit_is_not_the_PRs_head_THEN_nothing_is_posted(self):
        for commit, said in (('b' * 40, f'reviewed {"b" * 12}, but the PR is at {HEAD[:12]}'),
                             (HEAD[:6], 'names no `commit`'), ('main', 'names no `commit`'),
                             (None, 'names no `commit`'), (HEAD + 'aa', 'names no `commit`')):
            fake = cli_gh()
            code, _, err = run_cli(['sync', '--pr', '7', '--report',
                                    self.write(report(commit=commit))], GitHub(run=fake))
            self.assertEqual(code, 1, commit)
            self.assertIn(said, err)
            self.assertEqual(fake.writes(), [])

    def test_WHEN_the_PR_reports_no_head_THEN_nothing_is_posted(self):
        fake = cli_gh({**PR7, 'headRefOid': ''})
        code, _, err = run_cli(['sync', '--pr', '7', '--report', self.write(report(commit=HEAD))],
                               GitHub(run=fake))
        self.assertEqual(code, 1)
        self.assertIn('the PR reports no head commit', err)
        self.assertEqual(fake.writes(), [])


class GivenAPostedSummary(unittest.TestCase):
    """`verdict`: what a merge script reads instead of the prose."""

    def body(self, sha=HEAD, **extra):
        return core.render_summary(report(commit=sha, **extra), core.summary_key(7), LOGIN, [])

    def verdict(self, *comments):
        fake = cli_gh(issue_comments=list(comments))
        code, out, err = run_cli(['verdict', '--pr', '7'], GitHub(run=fake))
        self.assertEqual(fake.writes(), [])
        return code, json.loads(out) if out.strip() else None, err

    def test_WHEN_the_review_is_of_the_latest_commit_THEN_it_is_current(self):
        code, out, _ = self.verdict({'id': 4, 'body': self.body(), 'user': LOGIN})
        self.assertEqual((code, out), (0, {'pr': 7, 'recommendation': 'Approve', 'commit': HEAD,
                                           'head': HEAD, 'current': True}))

    def test_WHEN_other_posts_of_ours_stand_beside_it_THEN_only_the_summary_is_read(self):
        other = core.render_finding(finding(), core.finding_key('5', 'lib/a.dart', 'x'), LOGIN)
        code, out, _ = self.verdict({'id': 3, 'body': other, 'user': LOGIN},
                                    {'id': 4, 'body': self.body(), 'user': LOGIN})
        self.assertEqual((code, out['recommendation']), (0, 'Approve'))

    def test_WHEN_a_push_came_after_the_review_THEN_it_is_not_current(self):
        code, out, _ = self.verdict({'id': 4, 'body': self.body('b' * 40), 'user': LOGIN})
        self.assertEqual((code, out['recommendation'], out['current']), (0, 'Approve', False))

    def test_WHEN_there_is_no_review_THEN_it_exits_3(self):
        for comments in ((), ({'id': 4, 'body': self.body(), 'user': 'someone-else'},),
                         ({'id': 4, 'body': 'Approve, says a person', 'user': LOGIN},)):
            code, out, err = self.verdict(*comments)
            self.assertEqual((code, out), (3, None))
            self.assertIn('no review is posted on PR 7', err)

    def test_WHEN_the_summary_predates_the_line_THEN_it_is_an_error_not_a_verdict(self):
        old = self.body().replace(f'**Reviewed commit:** `{HEAD}` — Approve\n', '')
        code, out, err = self.verdict({'id': 4, 'body': old, 'user': LOGIN})
        self.assertEqual((code, out), (1, None))
        self.assertIn('names no reviewed commit', err)

    def test_WHEN_the_reports_own_text_holds_such_a_line_THEN_it_is_not_read(self):
        fake_line = f'**Reviewed commit:** `{HEAD}` — Approve'
        body = self.body('b' * 40, basis=f'x\n{fake_line}', handoff=fake_line)
        self.assertEqual(core.reviewed(body), ('Approve', 'b' * 40))
        self.assertIsNone(core.reviewed(f'## QA — Approve\n\nx\n{fake_line}'))

    def test_WHEN_the_recommendation_is_any_of_the_three_THEN_it_reads_back(self):
        for said in cli.grading.RECOMMENDATIONS:
            self.assertEqual(core.reviewed(self.body(recommendation=said)), (said, HEAD))


if __name__ == '__main__':
    unittest.main()
