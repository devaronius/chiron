"""vault-lint's checks: the folder rules ([INBOX-LINK], [DOC-KIND], [CONCEPT-KIND],
[RESEARCH-AUTHOR], [DAY-CITE]), the shipped-effort window (RETIRE), the agent lane
([AGENT-LANE]) and how the report lists and counts what they find.

Notes are built as plain dicts in the shape `vault_lib.load_notes` returns, so nothing
here reads the real vault — the check is a pure function over the note list.
"""
from __future__ import annotations

import contextlib
import datetime
import io
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault import vault_lint as lint  # noqa: E402
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault  # noqa: E402


def note(path: str, body: str = '', up=(), related=(), **frontmatter) -> dict:
    return {
        'path': path,
        'basename': pathlib.PurePosixPath(path).stem,
        'frontmatter': {'up': list(up), 'related': list(related), **frontmatter},
        'body': body,
    }


def empty_vault(case: unittest.TestCase) -> Vault:
    """A Vault over an empty temp dir, for the checks `run_checks` needs one for."""
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    repo = pathlib.Path(tmp.name)
    return Vault(DEFAULT_CONFIG, repo_root=repo, aios_dir=repo / 'aiOS')


class TestAgentLane(unittest.TestCase):
    """An agent-assigned item the queue can never work fails the lint, at raise or merge
    time, instead of being skipped silently at every scheduled run of the queue."""

    def skip(self, reason, fix='person', src='atlas/x.md', desc='Do the thing'):
        return {'desc': desc, 'src': src, 'reason': reason, 'fix': fix}

    def test_a_skip_only_a_person_can_clear_fails_naming_item_note_and_reason(self):
        issues = lint._agent_lane_issues([self.skip('needs a ticket first')])
        self.assertEqual(len(issues), 1)
        self.assertTrue(issues[0].startswith('[AGENT-LANE] '))
        for part in ('Do the thing', 'atlas/x.md', 'needs a ticket first'):
            self.assertIn(part, issues[0])

    def test_a_skip_that_clears_by_itself_does_not_fail(self):
        self.assertEqual(
            lint._agent_lane_issues([self.skip('PR !9 open', fix=None),
                                     self.skip('waits on #5 (Active)', fix=None)]), [])

    def test_a_long_description_is_cut_so_the_line_stays_readable(self):
        issues = lint._agent_lane_issues([self.skip('x', desc='word ' * 100)])
        self.assertLess(len(issues[0]), 250)

    def test_without_a_queue_selector_there_is_no_lane_to_check(self):
        # chiron ships no agent queue: no selector installed is no issue and no error line.
        self.assertEqual(lint.check_agent_lane(empty_vault(self).aios_dir), [])

    def test_with_a_selector_a_lane_that_cannot_be_read_fails_instead_of_passing_silently(self):
        aios = empty_vault(self).aios_dir
        local = aios / 'tools' / 'vault' / 'local'
        local.mkdir(parents=True)
        (local / 'queue-select.py').write_text('print("{}")')  # no open-items.py beside it
        issues = lint.check_agent_lane(aios)
        self.assertEqual(len(issues), 1)
        self.assertTrue(issues[0].startswith('[AGENT-LANE] cannot check'))


class TestAgentLaneRunner(unittest.TestCase):
    """The glue: the lane's JSON goes into queue-select, and what it skips comes back."""

    def aios_with(self, lane_json, select_body):
        aios = empty_vault(self).aios_dir
        local = aios / 'tools' / 'vault' / 'local'
        local.mkdir(parents=True)
        (aios / 'tools' / 'vault' / 'open-items.py').write_text(
            f'import sys; print({lane_json!r}); assert sys.argv[1:] == ["--lane", "agent", "--all", "--json"]')
        (local / 'queue-select.py').write_text(select_body)
        return aios

    def test_the_lane_is_piped_through_queue_select_and_its_person_skips_come_back(self):
        aios = self.aios_with(
            '{"items": []}',
            'import sys, json; assert json.load(sys.stdin) == {"items": []}; '
            'print(json.dumps({"skipped": [{"desc": "d", "src": "n.md", '
            '"reason": "needs a ticket first", "fix": "person"}]}))')
        self.assertEqual(lint.check_agent_lane(aios),
                         ['[AGENT-LANE] d [n.md] — needs a ticket first'])

    def test_a_failing_selection_is_reported_not_swallowed(self):
        aios = self.aios_with('{}', 'raise SystemExit(3)')
        self.assertTrue(lint.check_agent_lane(aios)[0].startswith('[AGENT-LANE] cannot check'))


class TestAgentLaneAgainstTheRealSelection(unittest.TestCase):
    """The lint reads no board, so a `blocked-by::` ticket never reads as done and the
    queue would skip the item at "waits on" before it reaches the ticket gate. The
    project's real queue-select.py is run here, because a stub cannot have that defect —
    so these run only where a project has installed one; chiron ships none."""

    LOCAL = pathlib.Path(__file__).resolve().parents[3] / 'vault' / 'local'

    def setUp(self):
        if not (self.LOCAL / 'queue-select.py').is_file():
            self.skipTest('no queue selector installed at aiOS/tools/vault/local/queue-select.py'
                          ' (chiron ships no agent queue)')

    def aios_with_lane(self, items):
        aios = empty_vault(self).aios_dir
        local = aios / 'tools' / 'vault' / 'local'
        local.mkdir(parents=True)
        for name in ('queue-select.py', 'deny-filter.py'):
            (local / name).write_text((self.LOCAL / name).read_text(encoding='utf-8'),
                                      encoding='utf-8')
        (aios / 'aios.config.json').write_text(
            '{"agentQueue": {"deny": [".claude/**"], "denyActions": ["fastlane"],'
            ' "maxCodeItemsPerRun": 2}}', encoding='utf-8')
        lane = {'today': '2026-11-20', 'lane': 'agent', 'items': items}
        (aios / 'tools' / 'vault' / 'open-items.py').write_text(
            f'import json; print(json.dumps({lane!r}))', encoding='utf-8')
        return aios

    def item(self, **kw):
        base = {'desc': 'Edit `aiOS/tools/a.py`', 'src': 'n.md', 'ticket': '',
                'paths': ['aiOS/tools/a.py'], 'blocked_by': []}
        return dict(base, **kw)

    def test_an_item_with_no_ticket_fails(self):
        aios = self.aios_with_lane([self.item()])
        self.assertEqual(len(lint.check_agent_lane(aios)), 1)

    def test_a_blocked_by_ticket_does_not_hide_a_missing_ticket(self):
        aios = self.aios_with_lane([self.item(blocked_by=['999'])])
        issues = lint.check_agent_lane(aios)
        self.assertEqual(len(issues), 1)
        self.assertIn('needs a ticket first', issues[0])

    def test_an_item_with_a_ticket_passes(self):
        aios = self.aios_with_lane([self.item(ticket='7')])
        self.assertEqual(lint.check_agent_lane(aios), [])


class TestAgentLaneIsWiredIntoRunChecks(unittest.TestCase):
    """Deleting the call from `run_checks` once left the suite green."""

    def test_run_checks_includes_the_agent_lane_when_subprocess_checks_are_on(self):
        vault = empty_vault(self)
        with mock.patch.object(lint, 'check_wiki_sync', return_value=[]), \
                mock.patch.object(lint, 'check_agent_lane',
                                  return_value=['[AGENT-LANE] x']) as agent_lane:
            issues = lint.run_checks([], vault, with_wiki=True)
        agent_lane.assert_called_once_with(vault.aios_dir)
        self.assertIn('[AGENT-LANE] x', issues)

    def test_the_agent_lane_is_skipped_when_subprocess_checks_are_off(self):
        vault = empty_vault(self)
        with mock.patch.object(lint, 'check_agent_lane') as agent_lane:
            lint.run_checks([], vault, with_wiki=False)
        agent_lane.assert_not_called()


class TestInboxLinks(unittest.TestCase):
    def test_a_filed_note_linking_an_inbox_note_is_flagged(self):
        issues = lint.check_inbox_links([
            note('+/corax.md'),
            note('atlas/concepts/geofencing.md', body='See [[corax]].'),
        ])
        self.assertEqual(len(issues), 1)
        self.assertIn('[INBOX-LINK] [[corax]]', issues[0])
        self.assertIn('+/corax.md', issues[0])
        self.assertIn('atlas/concepts/geofencing.md', issues[0])

    def test_frontmatter_links_count(self):
        issues = lint.check_inbox_links([
            note('+/nail.md'),
            note('atlas/config/config.md', related=['[[nail]]']),
        ])
        self.assertEqual(len(issues), 1)

    def test_aliased_heading_and_path_style_links_resolve_to_the_inbox_note(self):
        issues = lint.check_inbox_links([
            note('+/nail.md'),
            note('atlas/concepts/a.md', body='[[nail|NAIL]] [[nail#Setup]] [[+/nail]]'),
        ])
        self.assertEqual(len(issues), 1)
        self.assertIn('1 filed note(s)', issues[0])

    def test_one_line_per_inbox_note_however_many_link_it(self):
        issues = lint.check_inbox_links([
            note('+/corax.md'),
            note('atlas/concepts/a.md', body='[[corax]]'),
            note('atlas/concepts/b.md', body='[[corax]]'),
        ])
        self.assertEqual(len(issues), 1)
        self.assertIn('2 filed note(s)', issues[0])

    def test_inbox_notes_linking_each_other_are_not_flagged(self):
        # Both are unfiled; the link moves with them when they are processed.
        self.assertEqual(lint.check_inbox_links([
            note('+/a.md', body='[[b]]'),
            note('+/b.md'),
        ]), [])

    def test_links_to_filed_notes_are_not_its_concern(self):
        self.assertEqual(lint.check_inbox_links([
            note('atlas/documents/failure_codes.md'),
            note('atlas/concepts/a.md', body='[[failure_codes]]'),
        ]), [])

    def test_it_is_part_of_the_default_run(self):
        issues = lint.run_checks([
            note('+/corax.md', body='x' * 100),
            note('atlas/concepts/a.md', body='[[corax]] ' + 'x' * 100),
        ], empty_vault(self), with_wiki=False)
        self.assertTrue(any(i.startswith('[INBOX-LINK]') for i in issues))



class TestDayCitationsFollowTheCadence(unittest.TestCase):
    """chiron keeps a day note per working day and its briefing cites today's: there, a
    citation is the point. Only a vault whose cadence drops `days` lints them (#25 QA)."""

    def run_with(self, cadence):
        vault = empty_vault(self)
        if cadence is not None:
            vault.config = {**DEFAULT_CONFIG, 'calendar': {'absences': [], 'cadence': cadence}}
        briefing = {'path': 'calendar/briefings/2026-12-01.md', 'basename': '2026-12-01',
                    'frontmatter': {'sources': ['calendar/days/2026-12-01.md'], 'up': ['x'],
                                    'related': [], 'created': '2026-12-01'},
                    'body': 'x' * 100}
        return [i for i in lint.run_checks([briefing], vault, with_wiki=False)
                if i.startswith('[DAY-CITE]')]

    def test_a_vault_that_keeps_day_notes_may_cite_them(self):
        self.assertEqual(self.run_with(None), [])
        self.assertEqual(self.run_with(['days']), [])

    def test_a_vault_whose_day_notes_are_scratch_is_told(self):
        self.assertEqual(len(self.run_with([])), 1)
        self.assertEqual(len(self.run_with(['briefings'])), 1)


class TestDayCitations(unittest.TestCase):
    """[DAY-CITE]: day notes are optional scratch, so nothing durable may cite one.

    Where concept notes cited day notes by bare date, every sprint merge that deleted
    those days broke the citations across the vault. See [[sprint_note]].
    """

    def test_a_bare_date_in_sources_is_flagged(self):
        issues = lint.check_day_citations([
            note('atlas/concepts/dock.md', sources=['dock_controller.py', '2026-07-24']),
        ])
        self.assertEqual(len(issues), 1)
        self.assertIn('[DAY-CITE]', issues[0])
        self.assertIn('atlas/concepts/dock.md', issues[0])
        self.assertIn('2026-07-24', issues[0])

    def test_a_wikilinked_date_in_sources_is_flagged(self):
        issues = lint.check_day_citations([
            note('atlas/concepts/dock.md', sources=['[[2026-07-24]]']),
        ])
        self.assertEqual(len(issues), 1)

    def test_a_body_wikilink_to_a_day_is_flagged_bare_or_path_style(self):
        issues = lint.check_day_citations([
            note('atlas/concepts/dock.md', body='Raised in [[2026-07-24]], see [[days/2026-07-28|the 28th]].'),
        ])
        self.assertEqual(len(issues), 1)
        self.assertIn('2026-07-24', issues[0])
        self.assertIn('2026-07-28', issues[0])

    def test_a_full_path_citation_is_flagged_wherever_it_sits(self):
        cases = {
            'body link': note('atlas/concepts/dock.md', body='See [[calendar/days/2026-07-24]].'),
            'sources path': note('atlas/concepts/dock.md', sources=['calendar/days/2026-07-24.md']),
            'bare related': note('atlas/concepts/dock.md', related=['2026-07-24']),
            'repo-relative source': note('atlas/concepts/dock.md',
                                         sources=['docs/vault/calendar/days/2026-07-24.md']),
        }
        for case, n in cases.items():
            with self.subTest(case=case):
                issues = lint.check_day_citations([n])
                self.assertEqual(len(issues), 1)
                self.assertIn('2026-07-24', issues[0])

    def test_a_dated_note_outside_days_is_not_a_day_citation(self):
        self.assertEqual(lint.check_day_citations([
            note('atlas/concepts/dock.md', sources=['docs/vault/calendar/meetings/2026-07-24.md']),
        ]), [])

    def test_another_vaults_history_is_exempt(self):
        for source in ('Legacy: calendar/days/2026-07-24.md', 'Legacy:calendar/days/2026-07-24.md'):
            with self.subTest(source=source):
                self.assertEqual(lint.check_day_citations([
                    note('atlas/concepts/dock.md', sources=[source]),
                ]), [])

    def test_a_url_is_not_another_vault(self):
        issues = lint.check_day_citations([
            note('atlas/concepts/dock.md',
                 sources=['https://git.example.test/notes/calendar/days/2026-07-24.md']),
        ])
        self.assertEqual(len(issues), 1)

    def test_a_dated_session_is_not_a_day_citation(self):
        self.assertEqual(lint.check_day_citations([
            note('atlas/concepts/dock.md', sources=['grill-with-docs session, 2026-10-22 — the dock']),
        ]), [])

    def test_a_day_note_may_link_another_day(self):
        self.assertEqual(lint.check_day_citations([
            note('calendar/days/2026-10-23.md', body='Carried from [[2026-10-22]].'),
        ]), [])


class TestDocumentKinds(unittest.TestCase):
    def test_each_allowed_kind_passes(self):
        for kind in ('external', 'process', 'stakeholder-reference', 'backend-request'):
            with self.subTest(kind=kind):
                self.assertEqual(lint.check_note_kinds(
                    [note('atlas/documents/a.md', kind=kind)]), [])

    def test_a_document_without_a_kind_is_flagged(self):
        issues = lint.check_note_kinds([note('atlas/documents/corax.md')])
        self.assertEqual(len(issues), 1)
        self.assertIn('[DOC-KIND] atlas/documents/corax.md', issues[0])
        self.assertIn('missing `kind:`', issues[0])

    def test_a_kind_outside_the_list_is_flagged(self):
        issues = lint.check_note_kinds(
            [note('atlas/documents/a.md', kind='architecture')])
        self.assertEqual(len(issues), 1)
        self.assertIn('`kind: architecture` is not allowed', issues[0])

    def test_notes_outside_kinded_folders_need_no_kind(self):
        self.assertEqual(lint.check_note_kinds([
            note('atlas/config/a.md'),
            note('+/b.md'),
            note('atlas/documents_old/c.md'),
        ]), [])

    def test_it_is_part_of_the_default_run(self):
        issues = lint.run_checks(
            [note('atlas/documents/a.md', body='x' * 100)], empty_vault(self), with_wiki=False)
        self.assertTrue(any(i.startswith('[DOC-KIND]') for i in issues))



class TestResearchAuthors(unittest.TestCase):
    """A research note names who did the research: `author:` is required and non-empty
    under calendar/research/. The PDF builder cites a note by its author, and git
    history cannot say who it was written with once a squash merge drops the trailer."""

    def test_a_research_note_without_an_author_is_flagged(self):
        issues = lint.check_research_authors([note('calendar/research/a.md')])
        self.assertEqual(len(issues), 1)
        self.assertIn('[RESEARCH-AUTHOR] calendar/research/a.md', issues[0])

    def test_an_empty_author_is_flagged_too(self):
        issues = lint.check_research_authors([note('calendar/research/a.md', author='')])
        self.assertEqual(len(issues), 1)

    def test_a_named_author_passes(self):
        self.assertEqual(lint.check_research_authors(
            [note('calendar/research/a.md', author='Ann Bee (a@x.com)')]), [])

    def test_other_folders_need_no_author(self):
        self.assertEqual(lint.check_research_authors([
            note('atlas/concepts/a.md'), note('calendar/sprints/b.md'),
            note('calendar/research_old/c.md')]), [])

    def test_it_is_part_of_the_default_run(self):
        issues = lint.run_checks(
            [note('calendar/research/a.md', body='x' * 100)], empty_vault(self), with_wiki=False)
        self.assertTrue(any(i.startswith('[RESEARCH-AUTHOR]') for i in issues))


class TestConceptKinds(unittest.TestCase):
    def test_domain_and_behaviour_pass(self):
        for kind in ('domain', 'behaviour'):
            with self.subTest(kind=kind):
                self.assertEqual(lint.check_note_kinds(
                    [note('atlas/concepts/stop.md', kind=kind)]), [])

    def test_a_concept_without_a_kind_is_flagged_with_its_own_tag(self):
        issues = lint.check_note_kinds([note('atlas/concepts/stop.md')])
        self.assertEqual(len(issues), 1)
        self.assertTrue(issues[0].startswith('[CONCEPT-KIND] atlas/concepts/stop.md'))

    def test_a_document_kind_is_not_a_concept_kind(self):
        issues = lint.check_note_kinds([note('atlas/concepts/a.md', kind='process')])
        self.assertIn('`kind: process` is not allowed in atlas/concepts/', issues[0])

    def test_nested_concept_folders_are_covered(self):
        issues = lint.check_note_kinds([note('atlas/concepts/guest_drivers/a.md')])
        self.assertEqual(len(issues), 1)

    def test_open_item_is_exempt_as_a_framework_root_note(self):
        self.assertEqual(lint.check_note_kinds([note('atlas/concepts/open_item.md')]), [])



class TestEveryBlockingTagIsListedAndCounted(unittest.TestCase):
    """A [RESEARCH-AUTHOR] issue once failed the run (exit 1) while the report listed
    nothing and the summary said `clean`: the tag was missing from both lists."""

    def run_main(self, issues):
        out = io.StringIO()
        vault = empty_vault(self)
        with mock.patch.object(Vault, 'load_notes', return_value=[note('a.md')]), \
                mock.patch.object(lint, 'run_checks', return_value=issues), \
                contextlib.redirect_stdout(out):
            code = lint.main([], vault=vault)
        return code, out.getvalue()

    def test_each_blocking_tag_is_printed_and_summarised(self):
        for tag in lint.BLOCKING:
            with self.subTest(tag=tag):
                code, out = self.run_main([f'[{tag}] x.md: something'])
                self.assertEqual(code, 1)
                self.assertIn(f'[{tag}] x.md: something', out)
                self.assertIn('ISSUES FOUND', out)

    def test_every_check_in_the_default_run_has_a_blocking_tag(self):
        import re
        tags = set(re.findall(r"\[([A-Z-]+)\]", pathlib.Path(lint.__file__).read_text()))
        self.assertLessEqual(tags - {'INFO'} - set(lint.BLOCKING), set())


class TestRetireDue(unittest.TestCase):
    """Shipped efforts are reported for a stub once they pass the workday window."""

    MONDAY = datetime.date(2026, 9, 28)

    def due(self, config=DEFAULT_CONFIG, **frontmatter) -> list:
        return lint.check_retire_due(
            [note('efforts/works/x.md', **frontmatter)], config, today=self.MONDAY)

    def test_workdays_skip_weekends(self):
        friday = datetime.date(2026, 9, 25)
        self.assertEqual(lint.workdays_between(friday, self.MONDAY), 1)
        self.assertEqual(lint.workdays_between(self.MONDAY, self.MONDAY), 0)

    def test_due_at_exactly_the_threshold(self):
        # 14 workdays before Monday 2026-09-28 is Wednesday 2026-09-08.
        issues = self.due(status='shipped', shipped='2026-09-08')
        self.assertEqual(len(issues), 1)
        self.assertIn('14 workdays ago', issues[0])
        self.assertTrue(issues[0].startswith('[INFO] RETIRE efforts/works/x.md'))

    def test_not_due_one_workday_earlier(self):
        self.assertEqual(self.due(status='shipped', shipped='2026-09-09'), [])

    def test_a_stubbed_note_is_never_reported(self):
        self.assertEqual(self.due(status='shipped', shipped='2026-01-01', stub='abc1234'), [])

    def test_active_efforts_are_not_its_concern(self):
        self.assertEqual(self.due(status='active', shipped='2026-01-01'), [])

    def test_a_shipped_note_without_a_date_asks_for_one(self):
        issues = self.due(status='shipped')
        self.assertIn('`shipped:` is missing', issues[0])

    def test_notes_outside_efforts_works_are_ignored(self):
        self.assertEqual(lint.check_retire_due(
            [note('atlas/concepts/x.md', status='shipped', shipped='2026-01-01')],
            DEFAULT_CONFIG, today=self.MONDAY), [])

    def test_the_window_comes_from_config(self):
        config = {**DEFAULT_CONFIG, 'efforts': {'stubAfterWorkdays': 1}}
        self.assertEqual(len(self.due(config, status='shipped', shipped='2026-09-25')), 1)

    def test_it_is_informational_not_blocking(self):
        issues = self.due(status='shipped', shipped='2026-01-01')
        self.assertTrue(all(i.startswith('[INFO]') for i in issues))


if __name__ == '__main__':
    unittest.main()
