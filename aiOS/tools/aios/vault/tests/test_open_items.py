"""open-items' lane routing and note ownership.

**Lane routing** — which lane an item falls into, when it is ripe, and the one
ordering rule every view sorts by. The routing table is the whole point of
`assignee::`: it decides what an unattended queue may pick up and what the
session-start hook puts in front of a human. Two rules carry the risk and are pinned
directly — absence must never resolve to `agent`, and a blocked item must reach a person:
its assignee, or the vault's owner when the agent or nobody holds it.

**Ownership** — which note is treated as an item's owner. A time-boxed calendar note
(a day, briefing, meeting or sprint) mentions items that belong somewhere else, so the
ledger shows it unlinked and lets any other note win the same description. A research
note is not that: it is the durable origin of the items raised in it, and nothing else
carries them until they are distilled. That split was wrong once, which left the two
items raised by the deep-linking research note with no clickable owner.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault import open_items as oi  # noqa: E402
# Patch where a name is looked up: main() in cli, the claim store in claims, the live
# flow in flow. items and ledger are imported so every submodule has a test.
from aios.vault.open_items import claims as oi_claims  # noqa: E402
from aios.vault.open_items import cli as oi_cli  # noqa: E402
from aios.vault.open_items import flow as oi_flow  # noqa: E402
from aios.vault.open_items import graph as oi_graph  # noqa: E402
from aios.vault.open_items import items as oi_items  # noqa: E402,F401
from aios.vault.open_items import ledger as oi_ledger  # noqa: E402,F401
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault  # noqa: E402

TODAY = dt.date(2026, 9, 30)
# The vault's owner, passed to every routed call as `self_handle`.
SELF = 'stefan'


def temp_vault(case, people=None):
    """A Vault over a throwaway repo owned by SELF, so main() never writes the real one."""
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    repo = pathlib.Path(tmp.name)
    config = {**DEFAULT_CONFIG, 'assignees': {'self': SELF, 'people': people or {}}}
    vault = Vault(config, repo_root=repo, aios_dir=repo / 'aiOS')
    vault.source.mkdir(parents=True)
    return vault


def item(desc='an item', status='open', assignee='', due='', raised=''):
    return oi.Item(desc=desc, status=status, due=due, raised=raised,
                   owner='mobile_ops', src='efforts/projects/mobile_ops.md',
                   assignee=assignee)


class TestLaneOf(unittest.TestCase):
    def test_agent_literal_routes_to_the_queue(self):
        self.assertEqual(oi.lane_of(item(assignee='agent'), self_handle=SELF), 'agent')

    def test_configured_self_routes_to_the_human(self):
        self.assertEqual(oi.lane_of(item(assignee='stefan'), self_handle=SELF), 'mine')

    def test_assignee_is_matched_case_insensitively(self):
        self.assertEqual(oi.lane_of(item(assignee='Agent'), self_handle=SELF), 'agent')
        self.assertEqual(oi.lane_of(item(assignee=' Stefan '), self_handle=SELF), 'mine')

    def test_any_other_name_is_silent(self):
        self.assertEqual(oi.lane_of(item(assignee='willem'), self_handle=SELF), 'other')

    def test_absent_assignee_is_unrouted_never_agent(self):
        # The load-bearing one: if absence resolved to `agent`, the queue would start
        # work nobody delegated.
        self.assertEqual(oi.lane_of(item(assignee=''), self_handle=SELF), 'unrouted')

    def test_blocked_with_no_human_assignee_is_the_owners(self):
        # Unblocking is a human act: a blocked item held by the agent, or by nobody,
        # goes to the vault's owner.
        for who in ('agent', ''):
            with self.subTest(assignee=who):
                self.assertEqual(oi.lane_of(item(status='blocked', assignee=who),
                                            self_handle=SELF), 'mine')

    def test_blocked_with_a_person_assigned_is_that_persons(self):
        self.assertEqual(oi.lane_of(item(status='blocked', assignee='stefan'),
                                    self_handle=SELF), 'mine')
        self.assertEqual(oi.lane_of(item(status='blocked', assignee='willem'),
                                    self_handle=SELF), 'other')

    def test_done_leaves_the_lanes_entirely(self):
        self.assertEqual(oi.lane_of(item(status='done', assignee='agent'),
                                    self_handle=SELF), 'done')

    def test_unconfigured_self_claims_nothing(self):
        # An unconfigured vault must show items as someone else's, not silently as mine.
        self.assertEqual(oi.lane_of(item(assignee='stefan'), self_handle=''), 'other')

    def test_unconfigured_self_still_surfaces_a_blocked_item_nobody_holds(self):
        # The seeded config leaves `self` empty. A blocked item with no person on it must
        # still reach a human digest, as it did in chiron 3.1 — not fall into `other` (#25 QA).
        for who in ('', 'agent'):
            with self.subTest(assignee=who):
                blocked = item(assignee=who, status='blocked')
                self.assertEqual(oi.lane_of(blocked, self_handle=''), 'unrouted')
                self.assertTrue(oi.is_ripe(blocked, TODAY, self_handle=''))

    def test_an_unowned_blocked_item_says_why_and_keeps_its_date(self):
        late = item(assignee='agent', status='blocked', due='2026-09-28')
        self.assertEqual(oi.why_ripe(late, TODAY, self_handle=''),
                         'blocked, no owner configured — overdue 2d (due 2026-09-28)')
        self.assertEqual(oi.why_ripe(item(status='blocked'), TODAY, self_handle=''),
                         'blocked, no owner configured')


class TestTheResearchTemplateRoutesItsOpenItems(unittest.TestCase):
    def lanes(self, who):
        """The lanes of the template's open items, its `<who>` replaced by `who`."""
        template = HERE.parents[3] / 'templates' / 'research.template.md'
        with tempfile.TemporaryDirectory() as tmp:
            source = pathlib.Path(tmp)
            (source / 'findings.md').write_text(
                template.read_text(encoding='utf-8').replace('<who>', who), encoding='utf-8')
            return [oi.lane_of(it, self_handle=SELF) for it in oi.scan(TODAY, source)]

    def test_a_copied_open_line_names_who_acts_next(self):
        # A researcher copies this line, so a field it lacks is missing from every note.
        self.assertEqual(self.lanes(SELF), ['mine'])

    def test_a_placeholder_left_in_is_unrouted_not_someone_elses(self):
        # `other` is silent in every digest, so a forgotten placeholder would hide the item.
        # `<who>?` is the day-note runbook's spelling, `?` for optional.
        for left_in in ('<who>', '<who>?'):
            with self.subTest(assignee=left_in):
                self.assertEqual(self.lanes(left_in), ['unrouted'])


class TestLaneOfFollowsThePerson(unittest.TestCase):
    """The digest is the lane of whoever is at the keyboard, not of the vault's owner."""

    def test_their_own_items_are_mine(self):
        self.assertEqual(oi.lane_of(item(assignee='brian'), self_handle=SELF, me='brian'), 'mine')

    def test_the_owners_items_are_someone_elses(self):
        self.assertEqual(oi.lane_of(item(assignee='stefan'), self_handle=SELF, me='brian'), 'other')

    def test_unrouted_stays_unrouted(self):
        self.assertEqual(oi.lane_of(item(assignee=''), self_handle=SELF, me='brian'), 'unrouted')

    def test_blocked_with_no_human_assignee_stays_the_owners(self):
        for who in ('agent', ''):
            with self.subTest(assignee=who):
                self.assertEqual(oi.lane_of(item(status='blocked', assignee=who),
                                            self_handle=SELF, me='brian'), 'other')

    def test_an_unmapped_person_owns_nothing(self):
        self.assertEqual(oi.lane_of(item(assignee='stefan'), self_handle=SELF, me=''), 'other')
        self.assertEqual(oi.lane_of(item(status='blocked', assignee='agent'),
                                    self_handle=SELF, me=''), 'other')
        self.assertEqual(oi.lane_of(item(assignee=''), self_handle=SELF, me=''), 'unrouted')


class TestWhoIsAtTheKeyboard(unittest.TestCase):
    PEOPLE = {'stefan@example.test': 'stefan', 'stefan@home.example.test': 'stefan'}

    def test_a_mapped_email_resolves_to_its_handle(self):
        self.assertEqual(oi.assignee_for('stefan@home.example.test', self.PEOPLE), 'stefan')

    def test_the_email_is_matched_case_insensitively(self):
        self.assertEqual(oi.assignee_for(' Stefan@Example.TEST ', self.PEOPLE), 'stefan')

    def test_an_unmapped_email_resolves_to_nobody(self):
        self.assertEqual(oi.assignee_for('brian@example.test', self.PEOPLE), '')

    def test_no_email_resolves_to_nobody(self):
        self.assertEqual(oi.assignee_for('', self.PEOPLE), '')


class TestDigestFollowsTheGitEmail(unittest.TestCase):
    """main(): `--lane` resolves whose lane it prints from the git email."""

    def setUp(self):
        self.vault = temp_vault(self, people={'stefan@example.test': 'stefan'})
        patches = [
            mock.patch.object(oi_cli, 'scan', return_value=[
                item(desc='stefans item', assignee='stefan', due='2026-09-01'),
                item(desc='nobodys item'),
            ]),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def digest(self, email):
        out = io.StringIO()
        with mock.patch.object(oi_cli, '_git_email', return_value=email), \
                contextlib.redirect_stdout(out):
            oi.main(['--lane', '--today', '2026-09-30'], vault=self.vault)
        return out.getvalue()

    def test_the_owner_sees_their_own_items(self):
        self.assertIn('stefans item', self.digest('stefan@example.test'))

    def test_an_unmapped_person_sees_only_unrouted_items(self):
        out = self.digest('brian@example.test')
        self.assertIn('nobodys item', out)
        self.assertNotIn('stefans item', out)


class TestIsRipe(unittest.TestCase):
    def test_unrouted_is_always_ripe(self):
        self.assertTrue(oi.is_ripe(item(assignee=''), TODAY, self_handle=SELF))

    def test_overdue_is_ripe(self):
        self.assertTrue(oi.is_ripe(item(assignee='stefan', due='2026-09-27'), TODAY,
                                   self_handle=SELF))

    def test_due_today_is_ripe(self):
        self.assertTrue(oi.is_ripe(item(assignee='stefan', due='2026-09-30'), TODAY,
                                   self_handle=SELF))

    def test_future_due_is_parked(self):
        self.assertFalse(oi.is_ripe(item(assignee='stefan', due='2026-10-06'), TODAY,
                                    self_handle=SELF))

    def test_undated_is_never_ripe(self):
        # This is what keeps the session-start prompt short enough to answer.
        self.assertFalse(oi.is_ripe(item(assignee='stefan'), TODAY, self_handle=SELF))

    def test_malformed_due_does_not_crash(self):
        oi.is_ripe(item(assignee='stefan', due='not-a-date'), TODAY, self_handle=SELF)

    def test_malformed_due_is_ripe_so_the_typo_gets_fixed(self):
        # Changed deliberately: this used to assert False, i.e. an unreadable date was
        # treated as no date and parked silently. Nobody was ever told to fix it.
        self.assertTrue(oi.is_ripe(item(assignee='stefan', due='2026-10-32'), TODAY,
                                   self_handle=SELF))
        self.assertIn('unreadable due date',
                      oi.why_ripe(item(assignee='stefan', due='2026-10-32'), TODAY,
                                  self_handle=SELF))


class TestIsReady(unittest.TestCase):
    """The agent lane's predicate. Deliberately not is_ripe(): for a human an undated
    item is not ripe (don't nag), for the queue it is ready now."""

    def test_undated_agent_item_is_ready_now(self):
        self.assertTrue(oi.is_ready(item(assignee='agent'), TODAY, []))

    def test_future_due_parks_an_agent_item(self):
        # The regression that prompted this: a re-check deliberately deferred to next
        # week was otherwise executed the day it was written.
        deferred = item('re-check next week', assignee='agent', due='2026-10-06')
        self.assertFalse(oi.is_ready(deferred, TODAY, []))
        self.assertTrue(oi.is_ready(deferred, dt.date(2026, 10, 6), []))

    def test_overdue_agent_item_is_ready(self):
        self.assertTrue(oi.is_ready(item(assignee='agent', due='2026-09-01'), TODAY, []))

    def test_queue_lane_excludes_parked_items(self):
        items = [item('ready now', assignee='agent'),
                 item('parked', assignee='agent', due='2026-10-06')]
        picked = oi.lane_items(items, 'agent', TODAY, show_all=False, self_handle=SELF)
        self.assertEqual([i.desc for i in picked], ['ready now'])

    def test_unreadable_due_never_authorises_the_queue(self):
        # `[due:: 2026-10-32]` is a plausible typo, and due_date() collapses it to None
        # — which the queue read as "ready now". A deliberately deferred re-check ran
        # the day it was written, straight around test_future_due_parks_an_agent_item.
        typo = item('re-check next week', assignee='agent', due='2026-10-32')
        self.assertFalse(oi.is_ready(typo, TODAY, []))
        self.assertEqual(oi.lane_items([typo], 'agent', TODAY, show_all=False,
                                       self_handle=SELF), [])

    def test_ripe_and_ready_disagree_on_an_unreadable_due(self):
        # Opposite directions on purpose: show the human so it gets fixed, refuse the
        # queue so a slip of the keyboard cannot authorise unattended work.
        typo = item(assignee='agent', due='2026-13-01')
        self.assertTrue(oi.is_ripe(typo, TODAY, self_handle=SELF))
        self.assertFalse(oi.is_ready(typo, TODAY, []))


class TestWhyRipe(unittest.TestCase):
    def test_reasons_read_correctly_either_side_of_the_due_date(self):
        self.assertEqual(oi.why_ripe(item(assignee='agent', due='2026-09-27'), TODAY,
                                     self_handle=SELF),
                         'overdue 3d (due 2026-09-27)')
        self.assertEqual(oi.why_ripe(item(assignee='agent', due='2026-09-30'), TODAY,
                                     self_handle=SELF),
                         'due today (2026-09-30)')
        self.assertEqual(oi.why_ripe(item(assignee='agent', due='2026-10-06'), TODAY,
                                     self_handle=SELF),
                         'due in 6d (2026-10-06)')

    def test_unrouted_says_so(self):
        self.assertEqual(oi.why_ripe(item(assignee=''), TODAY, self_handle=SELF),
                         'unrouted — needs an assignee')


class TestDerivedOrder(unittest.TestCase):
    def test_ripe_blocked_then_overdue_then_soonest_then_oldest(self):
        # Only 1 day overdue, against an open item 10 days overdue: ripe-blocked still
        # wins, which is the whole point of the first tier.
        ripe_blocked = item('blocked and ripe', status='blocked',
                            assignee='stefan', due='2026-09-29')
        overdue = item('overdue', assignee='stefan', due='2026-09-20')
        soon = item('due soon', assignee='stefan', due='2026-10-02')
        old_undated = item('undated, old', assignee='stefan', raised='2026-01-01')
        new_undated = item('undated, new', assignee='stefan', raised='2026-09-29')

        got = sorted([new_undated, soon, old_undated, overdue, ripe_blocked],
                     key=lambda i: oi.sort_key(i, TODAY, self_handle=SELF))
        self.assertEqual([i.desc for i in got],
                         ['blocked and ripe', 'overdue', 'due soon',
                          'undated, old', 'undated, new'])

    def test_done_sorts_last(self):
        done = item('finished', status='done', assignee='stefan', due='2026-01-01')
        openish = item('still open', assignee='stefan', due='2026-12-01')
        got = sorted([done, openish], key=lambda i: oi.sort_key(i, TODAY, self_handle=SELF))
        self.assertEqual([i.desc for i in got], ['still open', 'finished'])


class TestLaneRendering(unittest.TestCase):
    def setUp(self):
        self.items = [
            item('overdue thing', assignee='stefan', due='2026-09-27'),
            item('parked thing', assignee='stefan', due='2026-10-30'),
            item('unrouted thing', assignee=''),
            item('willems thing', assignee='willem'),
            item('queued thing', assignee='agent'),
        ]

    def test_digest_shows_ripe_and_counts_parked(self):
        out = oi.render_lane(self.items, 'mine', TODAY, show_all=False, self_handle=SELF)
        self.assertIn('overdue thing', out)
        self.assertIn('unrouted thing', out)
        self.assertNotIn('parked thing', out)
        self.assertIn('1 parked', out)

    def test_another_persons_item_never_appears(self):
        out = oi.render_lane(self.items, 'mine', TODAY, show_all=True, self_handle=SELF)
        self.assertNotIn('willems thing', out)

    def test_all_shows_the_parked_items_too(self):
        out = oi.render_lane(self.items, 'mine', TODAY, show_all=True, self_handle=SELF)
        self.assertIn('parked thing', out)

    def test_agent_lane_holds_only_open_agent_items(self):
        out = oi.render_lane(self.items, 'agent', TODAY, show_all=True, self_handle=SELF)
        self.assertIn('queued thing', out)
        self.assertNotIn('overdue thing', out)

    def test_each_listed_item_carries_its_id(self):
        # The id is what `--claim <id>` takes, so an item nobody can name cannot be
        # claimed. 06eaf769 is sha256('overdue thing')[:8], from `shasum -a 256`.
        out = oi.render_lane(self.items, 'mine', TODAY, show_all=False, self_handle=SELF)
        self.assertIn('[06eaf769]', out)


class TestItemId(unittest.TestCase):
    """Open items had no addressable identity; a claim needs one.

    The hash is over the *cleaned* description, which `clean_desc` has already stripped
    of every inline field — so re-dating, re-routing or appending a deferral reason all
    leave the id identical, and only a reword orphans a claim. Both expected values come
    from `shasum -a 256`, not from recomputing the hash the way the code does.
    """

    def test_id_is_the_first_eight_hex_of_the_description_hash(self):
        self.assertEqual(oi.item_id('an item'), '5d14d08d')

    def test_case_does_not_change_the_id(self):
        # `dedupe` already keys on desc.lower(); the id must agree with it.
        self.assertEqual(oi.item_id('An Item'), oi.item_id('an item'))


class TestClaimedItemsAreDemotedToTheCount(unittest.TestCase):
    """A claim withholds a *question*, and must never make an item disappear.

    The design threads two failure modes the lanes already name. **Wallpaper** — a
    digest that fires on everything stops being answered, so a claimed item must leave
    the list of questions owed. **Silent suppression** — an invisible item is one that
    rots, so it must stay in the world. The count is the falsifiable part: `1 claimed`
    with no second session running is visibly wrong at a glance.

    Ids are sha256(desc)[:8] from `shasum -a 256`: 06eaf769 = 'overdue thing',
    223be6a7 = 'queued thing'.
    """

    def setUp(self):
        self.items = [
            item('overdue thing', assignee='stefan', due='2026-09-27'),
            item('unrouted thing', assignee=''),
            item('parked thing', assignee='stefan', due='2026-10-30'),
            item('queued thing', assignee='agent'),
        ]
        self.held = {'06eaf769': 't3code/sibling'}

    def digest(self, show_all=False, claims=None, lane='mine'):
        return oi.render_lane(self.items, lane, TODAY, show_all,
                              claims=self.held if claims is None else claims, self_handle=SELF)

    def test_a_claimed_item_leaves_the_list_of_questions(self):
        self.assertNotIn('overdue thing', self.digest())

    def test_it_is_counted_rather_than_suppressed(self):
        self.assertIn('1 claimed', self.digest())

    def test_the_unclaimed_ripe_item_is_still_asked(self):
        self.assertIn('unrouted thing', self.digest())

    def test_a_claim_does_not_inflate_the_parked_count(self):
        # Parked is "not ripe"; claimed is "ripe, but another session has it". An
        # item counted in both would make neither number mean anything.
        self.assertIn('1 parked', self.digest())

    def test_no_claims_means_no_claimed_segment(self):
        # The count only earns its place in the header when it is non-zero.
        self.assertNotIn('claimed', self.digest(claims={}))

    def test_the_whole_lane_lists_it_with_the_branch_holding_it(self):
        # --lane --all is the planning opener, which must show the whole world.
        out = self.digest(show_all=True)
        self.assertIn('overdue thing', out)
        self.assertIn('t3code/sibling', out)

    def test_the_agent_lane_ignores_claims(self):
        # Human lanes only. The queue's race is a colliding-writes problem needing a
        # real mutex; letting an advisory marker cover it would look like a guarantee.
        out = self.digest(lane='agent', claims={'223be6a7': 't3code/sibling'})
        self.assertIn('queued thing', out)


class TestClaimsLiveBesideTheHandoffs(unittest.TestCase):
    """The drop point is derived, never hard-coded — it differs per machine and per user.

    Every agent session may run in its own worktree, and a folder named after the *worktree* is
    one no sibling thread ever looks in. `--git-common-dir` points at the main
    checkout's `.git` from inside any worktree, which is the whole reason it is asked
    for. Same derivation as the session-handoff skill.
    """

    def test_the_directory_is_named_after_the_main_checkout(self):
        with mock.patch.object(oi_claims, '_git', return_value='/Users/x/dev/shop/.git'), \
             mock.patch.dict(os.environ, {'HOME': '/Users/x'}):
            self.assertEqual(
                oi.claims_dir(),
                pathlib.Path('/Users/x/.claude/projects/'
                             '-Users-x-dev-shop/claims'))

    def test_it_asks_git_for_the_common_dir_not_the_worktrees(self):
        # The call is the only observable here: both directories exist and both are
        # absolute, so the resulting path alone cannot say which one was asked for.
        with mock.patch.object(oi_claims, '_git', return_value='/r/.git') as git, \
             mock.patch.dict(os.environ, {'HOME': '/h'}):
            oi.claims_dir()
        self.assertIn('--git-common-dir', git.call_args[0][0])


class TestClaimsExpireAtEndOfDay(unittest.TestCase):
    """A claim outliving its work is the dangerous direction; re-asking is the safe one.

    There is no explicit release step — it would be a ritual with no forcing function,
    at the one moment of a session nothing re-asks. The TTL is the backstop for the
    case the ledger run misses: a session that claims, starts, and dies.
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name) / 'claims'
        patcher = mock.patch.object(oi_claims, 'claims_dir', return_value=self.dir)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_todays_claim_is_read_back_with_its_branch(self):
        oi.write_claim('06eaf769', 'overdue thing', 't3code/sibling', TODAY)
        self.assertEqual(oi.read_claims(TODAY), {'06eaf769': 't3code/sibling'})

    def test_yesterdays_claim_holds_nothing(self):
        oi.write_claim('06eaf769', 'overdue thing', 't3code/sibling',
                       TODAY - dt.timedelta(days=1))
        self.assertEqual(oi.read_claims(TODAY), {})

    def test_a_machine_with_no_claims_yet_is_not_an_error(self):
        # First run anywhere. The digest runs from a SessionStart hook whose one
        # defining property is that it never stops a session from starting.
        self.assertEqual(oi.read_claims(TODAY), {})

    def test_an_unreadable_claim_is_ignored_rather_than_raised(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / 'deadbeef.json').write_text('{ not json', encoding='utf-8')
        oi.write_claim('06eaf769', 'overdue thing', 't3code/sibling', TODAY)
        self.assertEqual(oi.read_claims(TODAY), {'06eaf769': 't3code/sibling'})


class TestClaimingIsTheStartItDisposition(unittest.TestCase):
    """`--claim <id>` is how "start it" is answered, not a step beside it.

    The project's instruction file already requires one disposition per ripe item and the SessionStart hook
    re-asks until it gets one, so the advisory write is put at a moment that already
    has a forcing function rather than inventing a second one.

    A refusal exits 1 on purpose: a claim that names nothing suppresses nothing and
    would be discovered only by the question being asked again tomorrow.
    """

    def setUp(self):
        self.items = [
            item('overdue thing', assignee='stefan', due='2026-09-27'),
            item('unrouted thing', assignee=''),
            item('queued thing', assignee='agent'),
            item('willems thing', assignee='willem'),
        ]
        self.said = []

    def claim(self, key):
        with mock.patch.object(oi_claims, '_git', return_value='t3code/mine') as git, \
             mock.patch.object(oi_claims, 'write_claim') as written:
            code = oi.claim(self.items, key, TODAY, out=self.said.append, self_handle=SELF)
        self.git, self.written = git, written

        return code

    def test_a_human_lane_item_is_claimed_on_the_current_branch(self):
        self.assertEqual(self.claim('06eaf769'), 0)
        self.written.assert_called_once_with(
            '06eaf769', 'overdue thing', 't3code/mine', TODAY)

    def test_an_unrouted_item_can_be_claimed_too(self):
        # Unrouted is a human lane: it is the one the digest nags about forever.
        self.assertEqual(self.claim('2484d0d0'), 0)

    def test_an_unknown_id_is_refused(self):
        self.assertEqual(self.claim('deadbeef'), 1)
        self.written.assert_not_called()

    def test_an_agent_item_is_refused(self):
        # Human lanes only; the queue's race needs a mutex, not an advisory marker.
        self.assertEqual(self.claim('223be6a7'), 1)
        self.written.assert_not_called()

    def test_another_persons_item_is_refused(self):
        self.assertEqual(self.claim('d35dde2c'), 1)
        self.written.assert_not_called()

    def test_a_refusal_says_which_id_it_could_not_take(self):
        self.claim('deadbeef')
        self.assertIn('deadbeef', ' '.join(self.said))

    def test_the_flag_is_wired_to_the_scanner(self):
        # Without this the subcommand parses and does nothing, which looks like success.
        #
        # The vault is a temp one because the *unwired* state this test exists to catch is
        # exactly the state in which main() falls through to the ledger write — and at
        # the red commit it did, overwriting the real ledger with these
        # four fixtures. A test must not be able to write the vault when it fails.
        vault = temp_vault(self)
        argv = ['--claim', '06eaf769']
        with mock.patch.object(oi_cli, 'scan', return_value=self.items), \
             mock.patch.object(oi_cli, '_git_email', return_value=''), \
             mock.patch.object(oi_cli, 'claim', return_value=0) as claimed, \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(oi.main(argv, vault=vault), 0)
        self.assertEqual(claimed.call_args[0][1], '06eaf769')
        self.assertFalse(oi.ledger_path(vault).exists(),
                         'the claim path must not write the ledger')


class TestAClaimIsAFileNamedByItsIdOnly(unittest.TestCase):
    """The id names a file in the claims folder: a path in its place is refused before it
    reaches one, and a live claim is not silently taken from another branch (#25 QA)."""

    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(self.dir, ignore_errors=True))
        patch = mock.patch.object(oi_claims, 'claims_dir', return_value=self.dir / 'claims')
        patch.start()
        self.addCleanup(patch.stop)
        self.items = [item('overdue thing', assignee='stefan', due='2026-09-27')]
        self.said = []

    def test_release_refuses_a_path_and_deletes_nothing(self):
        # The folder must exist, or `claims/../victim.json` does not resolve and release
        # refuses as "no claim held" whether or not it checks the id.
        (self.dir / 'claims').mkdir()
        victim = self.dir / 'victim.json'
        victim.write_text('{}')
        self.assertEqual(oi.release('../victim', TODAY, out=self.said.append), 1)
        self.assertTrue(victim.exists(), '--release deleted a file outside the claims')
        with self.assertRaises(ValueError):
            oi.write_claim('../victim', 'x', 'main', TODAY)

    def test_claim_refuses_a_path(self):
        self.assertEqual(oi.claim(self.items, '../x', TODAY, out=self.said.append,
                                  self_handle=SELF), 1)

    def test_a_live_claim_on_another_branch_is_not_taken_over(self):
        with mock.patch.object(oi_claims, '_git', return_value='main'):
            self.assertEqual(oi.claim(self.items, '06eaf769', TODAY, out=self.said.append,
                                      self_handle=SELF), 0)
        with mock.patch.object(oi_claims, '_git', return_value='other'):
            self.assertEqual(oi.claim(self.items, '06eaf769', TODAY, out=self.said.append,
                                      self_handle=SELF), 1)
        self.assertEqual(oi.read_claims(TODAY), {'06eaf769': 'main'})
        self.assertIn('already claimed today on main', self.said[-1])
        with mock.patch.object(oi_claims, '_git', return_value='main'):     # the holder may renew
            self.assertEqual(oi.claim(self.items, '06eaf769', TODAY, out=self.said.append,
                                      self_handle=SELF), 0)

    def test_a_claim_is_written_whole(self):
        # It reaches its name only by a rename from a temp file in the same folder: never
        # written in place, where a sweep could read half of it.
        renames = []
        real = os.replace
        with mock.patch.object(oi_claims.os, 'replace',
                               side_effect=lambda a, b: (renames.append((a, b)), real(a, b))):
            path = oi.write_claim('06eaf769', 'x', 'main', TODAY)
        self.assertEqual(len(renames), 1)
        src, dst = map(pathlib.Path, renames[0])
        self.assertEqual((dst, src.parent), (path, path.parent))
        self.assertNotEqual(src, dst)
        self.assertEqual([p.name for p in (self.dir / 'claims').iterdir()], ['06eaf769.json'])

    def test_two_detached_worktrees_are_two_holders(self):
        def git(where):
            return lambda args: {'--abbrev-ref': 'HEAD', '--show-toplevel': where}[args[1]]
        with mock.patch.object(oi_claims, '_git', side_effect=git('/wt/a')):
            self.assertEqual(oi.claim(self.items, '06eaf769', TODAY, out=self.said.append,
                                      self_handle=SELF), 0)
        with mock.patch.object(oi_claims, '_git', side_effect=git('/wt/b')):
            self.assertEqual(oi.claim(self.items, '06eaf769', TODAY, out=self.said.append,
                                      self_handle=SELF), 1)

    def test_git_runs_in_this_repository_not_the_current_directory(self):
        from aios.core.config import REPO_ROOT
        for module, call in ((oi_claims, lambda: oi_claims._git(['status'])),
                             (oi_cli, oi_cli._git_email)):
            with self.subTest(module=module.__name__), \
                    mock.patch.object(module, 'Git') as git:
                git.return_value.try_run.return_value = ''
                call()
                git.assert_called_once_with(REPO_ROOT)


class TestTheLedgerRunReleasesClaims(unittest.TestCase):
    """Release is not a ritual the author has to remember.

    A step fired by hand at the end of a session fires at the one moment no hook
    re-asks. The instruction file already mandates a ledger run after any `status::`/`assignee::`
    change, so release rides it — for free, and on the happy path: work finishes, item
    closes, claim evaporates. `--release` covers the other path only, where the session
    walks away without closing anything (`TestReleasingAClaimEarly`).
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name) / 'claims'
        d = mock.patch.object(oi_claims, 'claims_dir', return_value=self.dir)
        d.start()
        self.addCleanup(d.stop)
        self.open_item = item('overdue thing', assignee='stefan', due='2026-09-27')

    def held(self):
        return sorted(f.stem for f in self.dir.glob('*.json'))

    def test_a_claim_on_a_closed_item_is_dropped(self):
        oi.write_claim('06eaf769', 'overdue thing', 't3code/mine', TODAY)
        done = item('overdue thing', status='done', assignee='stefan')
        oi.release_claims([done], TODAY, self_handle=SELF)
        self.assertEqual(self.held(), [])

    def test_a_claim_on_a_still_open_item_survives(self):
        oi.write_claim('06eaf769', 'overdue thing', 't3code/mine', TODAY)
        oi.release_claims([self.open_item], TODAY, self_handle=SELF)
        self.assertEqual(self.held(), ['06eaf769'])

    def test_a_deferred_item_keeps_its_claim(self):
        # Deferring writes a new due:: and leaves the item open. The claim expires on
        # its own tonight; dropping it here would re-ask a question just answered.
        oi.write_claim('06eaf769', 'overdue thing', 't3code/mine', TODAY)
        deferred = item('overdue thing', assignee='stefan', due='2026-11-30')
        oi.release_claims([deferred], TODAY, self_handle=SELF)
        self.assertEqual(self.held(), ['06eaf769'])

    def test_yesterdays_claim_is_swept_not_merely_ignored(self):
        # read_claims already ignores it. Left on disk it accumulates forever.
        oi.write_claim('06eaf769', 'overdue thing', 't3code/mine',
                       TODAY - dt.timedelta(days=1))
        oi.release_claims([self.open_item], TODAY, self_handle=SELF)
        self.assertEqual(self.held(), [])

    def test_an_unreadable_claim_is_swept(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / 'deadbeef.json').write_text('{ not json', encoding='utf-8')
        oi.release_claims([self.open_item], TODAY, self_handle=SELF)
        self.assertEqual(self.held(), [])

    def test_a_colleagues_claim_on_their_own_item_survives(self):
        # #34: the sweep read lanes as the owner, so a colleague's claim looked like one
        # whose item had left the lane, and the next ledger run dropped it.
        theirs = item('size the PIN screen', assignee='alex')
        oi.write_claim(oi.item_id(theirs.desc), theirs.desc, 't3code/alex', TODAY)
        oi.release_claims([theirs], TODAY, self_handle=SELF, me='alex')
        self.assertEqual(self.held(), [oi.item_id(theirs.desc)])

    def test_a_plain_ledger_run_keeps_the_keyboard_persons_claim(self):
        theirs = item('size the PIN screen', assignee='alex')
        oi.write_claim(oi.item_id(theirs.desc), theirs.desc, 't3code/alex', TODAY)
        vault = temp_vault(self, people={'stefan@example.test': 'stefan',
                                         'alex@example.test': 'alex'})
        with mock.patch.object(oi_cli, '_git_email', return_value='alex@example.test'), \
             mock.patch.object(oi_cli, 'scan', return_value=[theirs]), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(oi.main(['--today', TODAY.isoformat()], vault=vault), 0)
        self.assertEqual(self.held(), [oi.item_id(theirs.desc)])

    def test_the_ledger_run_releases(self):
        vault = temp_vault(self)
        with mock.patch.object(oi_cli, 'scan', return_value=[self.open_item]), \
             mock.patch.object(oi_cli, 'release_claims', return_value=[]) as released, \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(oi.main([], vault=vault), 0)
        released.assert_called_once()



#: chiron's own source tree, marked by its installer, which is never itself installed. It
#: carries the vault's .gitignore only as a seed, so the check that reads it runs in an
#: installed vault instead.
SOURCE_TREE = (HERE.parents[4] / 'tools' / 'chiron-install.py').is_file()


class TestTheTableStaysOutOfGit(unittest.TestCase):
    """The generated table conflicted between PRs on nearly every merge.

    Its `As of` date and `Age (d)` column change every day on every row, so two
    branches regenerated on different days rewrote the whole file. The table now goes
    to a gitignored file; the committed `open-items.md` is a hand-written note the
    scanner never touches. Decision: `atlas/concepts/open_item.md`, 2026-10-23.
    """

    def setUp(self):
        self.vault = Vault.default()

    def test_the_scanner_writes_the_local_file(self):
        self.assertEqual(oi.ledger_path(self.vault), self.vault.root / 'open-items.local.md')

    @unittest.skipIf(SOURCE_TREE, "chiron's source tree carries the vault's .gitignore only "
                                  'as a seed; an installed vault runs this check')
    def test_the_local_file_is_gitignored(self):
        rel = oi.ledger_path(self.vault).relative_to(self.vault.repo_root).as_posix()
        r = subprocess.run(['git', 'check-ignore', '--no-index', '-q', rel],
                           cwd=self.vault.repo_root, check=False)
        self.assertEqual(r.returncode, 0, f'{rel} must be gitignored')

    def test_the_table_carries_no_dataview_block(self):
        # The committed note owns the live query; a second copy here would drift.
        self.assertNotIn('```dataview', oi.render([item()], TODAY, include_done=False,
                                                  self_handle=SELF,
                                          dataview_source=self.vault.rel('vault')))

    def test_check_is_gone(self):
        # It compared against a file git no longer holds, so its exit code meant nothing.
        with contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaises(SystemExit) as raised:
            oi.main(['--check'], vault=self.vault)
        self.assertEqual(raised.exception.code, 2)


class TestReleasingAClaimEarly(unittest.TestCase):
    """The walk-away path the ledger run cannot reach.

    The automatic release fires when the item leaves the human lane. A session that
    claims something, does not finish it and does not defer it leaves the item held
    until midnight — withheld from a digest nobody is acting on, which is the silent
    suppression the count exists to prevent.
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name) / 'claims'
        d = mock.patch.object(oi_claims, 'claims_dir', return_value=self.dir)
        d.start()
        self.addCleanup(d.stop)
        oi.write_claim('06eaf769', 'overdue thing', 't3code/sibling', TODAY)
        self.said = []

    def test_the_claim_is_dropped(self):
        oi.release('06eaf769', TODAY, out=self.said.append)
        self.assertEqual(oi.read_claims(TODAY), {})

    def test_it_names_the_branch_that_held_it(self):
        # Releasing another session's claim is the case this exists for, so it cannot
        # refuse one — naming the holder is what keeps it visible instead of silent.
        oi.release('06eaf769', TODAY, out=self.said.append)
        self.assertIn('t3code/sibling', ' '.join(self.said))

    def test_releasing_what_is_not_held_refuses(self):
        # Exit 1 rather than a silent success: a typo'd id must not read as a release.
        self.assertEqual(oi.release('deadbeef', TODAY, out=self.said.append), 1)
        self.assertIn('deadbeef', ' '.join(self.said))

    def test_a_surviving_claim_is_untouched(self):
        # Red, not a guard: the placeholder releases nothing, so both ids survive.
        oi.write_claim('223be6a7', 'queued thing', 't3code/mine', TODAY)
        oi.release('06eaf769', TODAY, out=self.said.append)
        self.assertEqual(sorted(oi.read_claims(TODAY)), ['223be6a7'])


class TestTheDigestReadsThisMachinesClaims(unittest.TestCase):
    """End to end through `main`, because the wiring is the whole behaviour here.

    `render_lane` can demote a claimed item and `read_claims` can find one, and the
    digest still asks the question twice unless `--lane` puts the two together. That
    gap is invisible to either unit test.
    """

    def setUp(self):
        # `main()` derives `me` from this machine's git email, so without both halves
        # of this the test asks the developer's `git config` what it should assert —
        # green on a mapped laptop, and on a CI agent with no email `me` becomes `''`,
        # which owns nothing, so the whole `mine` lane empties.
        self.vault = temp_vault(self, people={'stefan@example.test': 'stefan'})
        patcher = mock.patch.object(oi_cli, '_git_email', return_value='stefan@example.test')
        patcher.start()
        self.addCleanup(patcher.stop)
        self.items = [
            item('overdue thing', assignee='stefan', due='2026-09-27'),
            item('unrouted thing', assignee=''),
        ]

    def digest(self, claims):
        buf = io.StringIO()
        with mock.patch.object(oi_cli, 'scan', return_value=self.items), \
             mock.patch.object(oi_cli, 'read_claims', return_value=claims), \
             contextlib.redirect_stdout(buf):
            self.assertEqual(oi.main(['--lane', '--today', '2026-09-30'], vault=self.vault), 0)

        return buf.getvalue()

    def test_a_sibling_sessions_claim_withholds_the_question(self):
        out = self.digest({'06eaf769': 't3code/sibling'})
        self.assertNotIn('overdue thing', out)
        self.assertIn('1 claimed', out)

    def test_an_unclaimed_lane_is_unchanged(self):
        out = self.digest({})
        self.assertIn('overdue thing', out)
        self.assertNotIn('claimed', out)


class TestMalformedDueIsSurfaced(unittest.TestCase):
    """The lint line, which had no test at all — the half of this whose own docstring
    calls its absence "the quietest possible failure"."""

    def test_an_agent_item_with_a_bad_date_reaches_the_human(self):
        # It falls out of both lanes otherwise: the agent lane filters on is_ready,
        # which refuses it, and the human digest renders only mine and unrouted.
        typo = item('re-check', assignee='agent', due='2026-10-32')
        self.assertEqual(oi.malformed_due_items([typo]), [typo])
        out = oi.render_lane([typo], 'mine', TODAY, show_all=False, self_handle=SELF)
        self.assertIn('unreadable due date', out)
        self.assertIn('2026-10-32', out)

    def test_a_done_item_is_not_nagged_about(self):
        self.assertEqual(
            oi.malformed_due_items([item(status='done', due='nonsense')]), [])

    def test_the_other_lane_stays_silent(self):
        # Another dev's item is never raised unless asked for by name.
        theirs = item('their thing', assignee='jamie', due='2026-10-32')
        self.assertEqual(oi.render_lane([theirs], 'other', TODAY, show_all=False,
                                        self_handle=SELF), '')

    def test_a_listed_item_is_not_also_warned_about(self):
        mine = item('mine', assignee='stefan', due='2026-10-32')
        out = oi.render_lane([mine], 'mine', TODAY, show_all=False, self_handle=SELF)
        self.assertEqual(out.count('mine'), 1, f'listed twice:\n{out}')

    def test_a_claimed_item_is_not_warned_about_either(self):
        # The demotion removes it from `shown`, and `broken` filters on `shown` — so
        # withholding the question is exactly what hands the item back to the lint
        # line, in full. A claim covers the whole item, typo included: the session
        # holding it is the one that will fix the date. Id is sha256('mine')[:8] from
        # `shasum -a 256` — recomputing it with item_id would pass by construction.
        mine = item('mine', assignee='stefan', due='2026-10-32')
        out = oi.render_lane([mine], 'mine', TODAY, show_all=False,
                             claims={'3fd30542': 't3code/sibling'}, self_handle=SELF)
        self.assertNotIn('unreadable due date', out)

    def test_an_unclaimed_bad_date_is_still_warned_about(self):
        # Guard, not a red: pins that the fix suppresses the claimed case only.
        mine = item('mine', assignee='stefan', due='2026-10-32')
        out = oi.render_lane([mine], 'mine', TODAY, show_all=False, claims={}, self_handle=SELF)
        self.assertIn('unreadable due date', out)
    def test_another_developer_is_not_warned_about_the_owners_items(self):
        # The warning follows the person like the lane does: the owner's item, and the
        # agent's whose repair falls to the owner, stay out of brian's digest.
        owners = item('owners thing', assignee='stefan', due='2026-10-32')
        agents = item('agents thing', assignee='agent', due='2026-10-32')
        self.assertEqual(
            oi.render_lane([owners, agents], 'mine', TODAY, show_all=False,
                           self_handle=SELF, me='brian'), '')

    def test_an_unrouted_bad_date_still_reaches_another_developer(self):
        loose = item('loose thing', assignee='', due='2026-10-32')
        out = oi.render_lane([loose], 'mine', TODAY, show_all=False, self_handle=SELF, me='brian')
        self.assertIn('loose thing', out)


class TestTicketAndPathsAreDerivedNotDeclared(unittest.TestCase):
    """The queue's machine surface, added after the first supervised run (2026-10-02).

    open_item.md rules out a `ticket::` inline field on purpose: the mapping is one line
    of prose and a field buys nothing the description does not already carry. Both of
    these parse conventions that already exist in the prose, so the item syntax is
    unchanged and `--json` gains the two things the queue's gates needed and never had.
    """

    # The folders a bare path is read under in a `docs/` vault (`path_roots`).
    ROOTS = ('docs', 'aiOS', '.claude')

    def test_a_tracked_as_reference_yields_the_number(self):
        self.assertEqual(
            oi.ticket_of('Fix the thing. Tracked as [#44239](https://tracker.example.test/x)'),
            '44239')

    def test_no_reference_yields_empty_not_none(self):
        # The gate is `not item["ticket"]`; None and '' must not behave differently.
        self.assertEqual(oi.ticket_of('Fix the thing'), '')

    def test_a_bare_hash_number_is_not_a_ticket(self):
        # "#44239" appears in commit messages and PR titles all over the vault.
        self.assertEqual(oi.ticket_of('squash-merged as #44239'), '')

    def test_backticked_paths_are_found_in_order(self):
        self.assertEqual(
            oi.paths_in('Move `packages/a/src/x.py` into `packages/b/src/`'),
            ['packages/a/src/x.py', 'packages/b/src/'])

    def test_identifiers_are_not_paths(self):
        # The live item names `_intlSystemNotBuilt` and `'…'.t(` in backticks.
        self.assertEqual(
            oi.paths_in("Delete `_intlSystemNotBuilt` once the first `'…'.t(` call lands"),
            [])

    def test_a_root_filename_counts(self):
        # AGENTS.md is on the denylist and is named without a directory.
        self.assertEqual(oi.paths_in('Re-check the flavour naming in `AGENTS.md`'),
                         ['AGENTS.md'])

    def test_a_bare_path_under_a_repo_folder_counts_without_backticks(self):
        # Items are typed straight into Obsidian; a gate that needs backticks is one a
        # plain-text item slips past.
        self.assertEqual(oi.paths_in('Fix the broken link in docs/wiki/index.md.', self.ROOTS),
                         ['docs/wiki/index.md'])

    def test_a_bare_denied_path_is_found_so_the_denylist_sees_it(self):
        self.assertEqual(oi.paths_in('Tidy .claude/settings.json and aiOS/maps/vault-map.md',
                                     self.ROOTS),
                         ['.claude/settings.json', 'aiOS/maps/vault-map.md'])

    def test_bare_words_outside_a_repo_folder_are_not_paths(self):
        self.assertEqual(oi.paths_in('Update the index.md, e.g. the and/or wording', self.ROOTS),
                         [])

    def test_a_bare_path_under_a_folder_nobody_named_is_not_read(self):
        # The framework cannot know where a project keeps its code; `pathRoots` says.
        self.assertEqual(oi.paths_in('Fix apps/shop/lib/a.py', self.ROOTS), [])
        self.assertEqual(oi.paths_in('Fix apps/shop/lib/a.py', (*self.ROOTS, 'apps')),
                         ['apps/shop/lib/a.py'])

    def test_with_no_roots_only_backticked_paths_are_read(self):
        self.assertEqual(oi.paths_in('Fix docs/a.md and `docs/b.md`'), ['docs/b.md'])

    def test_a_path_named_both_ways_is_listed_once(self):
        self.assertEqual(oi.paths_in('Edit `docs/a.md`, then docs/a.md again', self.ROOTS),
                         ['docs/a.md'])

    def test_duplicates_collapse(self):
        self.assertEqual(oi.paths_in('`docs/a.md` then `docs/a.md` again'), ['docs/a.md'])

    def test_trailing_punctuation_is_stripped(self):
        self.assertEqual(oi.paths_in('see `docs/a.md`.'), ['docs/a.md'])

    # A real item, as the scanner read it. It names `.claude/hooks/tests` twice, each time
    # as behaviour the tool must have ("accept test paths under …", "a test under … is
    # refused"), never as a file the work edits. The queue read it as a denied deliverable
    # and skipped it.
    MENTIONS_ONLY = (
        "Make `tdd:red-check` grade a failing test from its printed `Expected`/`Actual`, "
        "and accept test paths under `.claude/hooks/tests`. (1) A red that fails on its "
        "assertion is graded `reachability`: the grader reads only the JSON reporter's `error` "
        "field, and this failure prints its Expected/Actual to output instead — rows 247 "
        "and 250 of [[tdd_slice_log]], where `--expect` did not lift it. (2) Row 242: a test under "
        "`.claude/hooks/tests` is refused. Done when both shapes grade `assertion` against a "
        "fixture red, and the tool is run once against row 250's real red (`e7e843c`) per "
        "`tdd` step 4. Raised by the slice-250 review.")

    def test_a_path_the_item_only_mentions_is_not_a_deliverable(self):
        self.assertEqual(oi.paths_in(self.MENTIONS_ONLY, self.ROOTS), [])

    def test_a_path_after_under_is_a_mention(self):
        self.assertEqual(oi.paths_in('Accept test paths under `.claude/hooks/tests`'), [])

    def test_a_path_after_once_is_a_condition_not_a_deliverable(self):
        self.assertEqual(
            oi.paths_in('Delete the guard from `aiOS/tools/tests/a_test.py` '
                        'once `launcher.py` is rebuilt'),
            ['aiOS/tools/tests/a_test.py'])

    def test_a_path_the_item_says_to_leave_alone_is_not_a_deliverable(self):
        # An item that said "Leave `.github/**` alone" was read as editing it, which the
        # vault lint then reported as a denied deliverable.
        self.assertEqual(
            oi.paths_in('Set `.tool-versions` to it. Leave `.github/**` alone: the next item '
                        'adds those lines'),
            ['.tool-versions'])

    def test_a_path_after_under_is_a_deliverable_when_the_item_adds_something_there(self):
        # `under` alone dropped "Add a test under `.claude/hooks/tests`", a real
        # deliverable, so the queue would pick it up and the guard would refuse it, every run.
        self.assertEqual(oi.paths_in('Add a test under `.claude/hooks/tests`'),
                         ['.claude/hooks/tests'])
        self.assertEqual(oi.paths_in('Add a test under .claude/hooks/tests', self.ROOTS),
                         ['.claude/hooks/tests'])

    def test_accept_does_not_reach_across_a_second_clause(self):
        # "accept … under" once spanned up to 60 characters, so a second verb inside the
        # span still read the folder as a mention.
        self.assertEqual(
            oi.paths_in('Make the hook accept YAML and add a test under `.claude/hooks/tests`'),
            ['.claude/hooks/tests'])
        self.assertEqual(
            oi.paths_in('Accept YAML, and write the fixture under `.claude/hooks/tests`'),
            ['.claude/hooks/tests'])
        self.assertEqual(
            oi.paths_in('Accept YAML; then add a test under `.claude/hooks/tests`'),
            ['.claude/hooks/tests'])

    def test_accept_reaches_at_most_two_words_not_a_list_of_break_words(self):
        # A list of clause-break words is open-ended ("so", "to", "or", "plus", "which",
        # ...), so the reach is capped by word count instead.
        for text in ('Make it accept YAML so we can add a fixture under `.claude/hooks/tests`',
                     'Accept YAML to cover it, or add a fixture under `.claude/hooks/tests`',
                     'Accept YAML plus a test under `.claude/hooks/tests`',
                     'Accept YAML which needs a test under `.claude/hooks/tests`'):
            with self.subTest(text=text):
                self.assertEqual(oi.paths_in(text), ['.claude/hooks/tests'])
        self.assertEqual(oi.paths_in('Accept test paths under `.claude/hooks/tests`'), [])
        self.assertEqual(oi.paths_in('Accept new test paths under `.claude/hooks/tests`'),
                         ['.claude/hooks/tests'])

    def test_a_path_the_item_says_is_refused_is_a_mention(self):
        self.assertEqual(oi.paths_in('Row 242: a test under `.claude/hooks/tests` is refused'), [])

    def test_a_path_after_from_is_a_deliverable(self):
        self.assertEqual(
            oi.paths_in('Delete a guard from `aiOS/tools/tests/example_test.py`'),
            ['aiOS/tools/tests/example_test.py'])

    def test_a_path_in_the_done_when_clause_is_a_deliverable(self):
        self.assertEqual(
            oi.paths_in('Done when `aiOS/tools/tdd/red_check.py` grades a failing test'),
            ['aiOS/tools/tdd/red_check.py'])

    def test_a_path_mentioned_then_named_as_a_deliverable_is_still_listed(self):
        # The first mention is skipped, the second counts: one occurrence is enough.
        self.assertEqual(
            oi.paths_in('Accept paths under `docs/a.md`, then edit `docs/a.md`'),
            ['docs/a.md'])

    def test_both_reach_the_json_surface(self):
        it = oi.Item(desc='Fix `apps/shop/lib/a.py`, then apps/shop/lib/b.py. '
                          'Tracked as [#9](u)',
                     status='open', due='', raised='2026-09-01',
                     owner='x', src='x.md', assignee='agent')
        payload = oi.lane_json([it], 'agent', dt.date(2026, 10, 2), True, self_handle=SELF,
                               roots=('apps',))
        entry = json.loads(payload)['items'][0]
        self.assertEqual(entry['ticket'], '9')
        self.assertEqual(entry['paths'], ['apps/shop/lib/a.py', 'apps/shop/lib/b.py'])

    def test_the_effort_branch_of_a_marked_note_reaches_the_json_surface(self):
        # A queue that skips effort work reads only this JSON (#165).
        marked = oi.Item(desc='Marked', status='open', due='', raised='2026-09-01',
                         owner='x', src='x.md', assignee='agent', branch='effort/x')
        plain = oi.Item(desc='Plain', status='open', due='', raised='2026-09-01',
                        owner='y', src='y.md', assignee='agent')
        payload = oi.lane_json([marked, plain], 'agent', dt.date(2026, 10, 2), True,
                               self_handle=SELF)
        by_desc = {i['desc']: i for i in json.loads(payload)['items']}
        self.assertEqual(by_desc['Marked']['branch'], 'effort/x')
        self.assertEqual(by_desc['Plain']['branch'], '')


class TestPathRoots(unittest.TestCase):
    """Which top-level folders a bare path may start with: derived from the vault, plus
    the project's own code folders from `pathRoots`. Nothing project-shaped is assumed."""

    def roots(self, **config):
        repo = pathlib.Path('/r')
        return oi.path_roots(Vault({**DEFAULT_CONFIG, **config}, repo_root=repo,
                                   aios_dir=repo / 'aiOS'))

    def test_a_docs_vault_reads_its_folder_aios_and_claude(self):
        self.assertEqual(self.roots(), ('docs', 'aiOS', '.claude'))

    def test_the_vault_folder_follows_vault_dir(self):
        self.assertEqual(self.roots(vaultDir='knowledge')[0], 'knowledge')

    def test_a_vault_at_the_repo_root_reads_its_notes_and_its_wiki(self):
        self.assertEqual(self.roots(vaultAtRepoRoot=True), ('vault', 'wiki', 'aiOS', '.claude'))

    def test_path_roots_adds_the_projects_code_folders(self):
        self.assertEqual(self.roots(pathRoots=['apps', 'packages/']),
                         ('docs', 'aiOS', '.claude', 'apps', 'packages'))

    def test_the_command_line_hands_them_to_the_json(self):
        vault = temp_vault(self)
        vault.config['pathRoots'] = ['apps']
        it = item('Fix apps/shop/a.py and lib/b.py', assignee='agent')
        out = io.StringIO()
        with mock.patch.object(oi_cli, 'scan', return_value=[it]), \
             mock.patch.object(oi_cli, '_git_email', return_value=''), \
             contextlib.redirect_stdout(out):
            oi.main(['--lane', 'agent', '--json'], vault=vault)
        self.assertEqual(json.loads(out.getvalue())['items'][0]['paths'], ['apps/shop/a.py'])


class TestScanReadsTheFogFields(unittest.TestCase):
    """A fog question carries its type, its blockers and its backbone step inline.

    `after::` repeats — an item can wait on two others — and the generic field parse
    folds fields into a dict, where a second `after::` would silently replace the first.
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        note = self.root / 'efforts' / 'works' / 'onboarding.md'
        note.parent.mkdir(parents=True)
        note.write_text(
            '- [ ] Decide the PIN rules [status:: open] [assignee:: stefan] '
            '[needs:: grill] [after:: 1a2b3c4d] [after:: 5e6f7a8b] [step:: pin]\n'
            '- [ ] Plain item [status:: open] [assignee:: stefan]\n',
            encoding='utf-8')
        items = oi.scan(TODAY, self.root)
        self.fog = next(i for i in items if i.desc.startswith('Decide the PIN rules'))
        self.plain = next(i for i in items if i.desc.startswith('Plain item'))

    def test_needs_is_read(self):
        self.assertEqual(self.fog.needs, 'grill')

    def test_every_after_is_kept_in_order(self):
        self.assertEqual(self.fog.after, ['1a2b3c4d', '5e6f7a8b'])

    def test_step_is_read(self):
        self.assertEqual(self.fog.step, 'pin')

    def test_the_fields_do_not_leak_into_the_description(self):
        # The id is the hash of the description, so a stray field would also shift it.
        self.assertEqual(self.fog.desc, 'Decide the PIN rules')

    def test_an_item_without_them_is_unchanged(self):
        plain = self.plain
        self.assertEqual((plain.needs, plain.after, plain.step), ('', [], ''))


class TestBlockedBy(unittest.TestCase):
    """`blocked-by:: #NNNNN` names a *ticket* an item waits on, where `after::` names an item.

    Seen 2026-11-11: the blocker was two tickets, #47811 and #47812, with no
    item in the vault, so `after::` had nothing to point at and the item was re-checked
    every run. The ledger only carries the edge; whether the ticket is done is a board
    read, which the queue makes (`queue-select.py`).
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        note = self.root / 'efforts' / 'works' / 'logging.md'
        note.parent.mkdir(parents=True)
        note.write_text(
            '- [ ] Widen the pipeline [status:: open] [assignee:: agent] '
            '[blocked-by:: #47811] [blocked-by:: #47812]\n'
            '- [ ] Plain item [status:: open] [assignee:: agent]\n', encoding='utf-8')
        self.items = oi.scan(TODAY, self.root)
        self.blocked = next(i for i in self.items if i.desc.startswith('Widen'))
        self.plain = next(i for i in self.items if i.desc.startswith('Plain'))

    def test_every_blocking_ticket_is_kept_in_order(self):
        self.assertEqual(self.blocked.blocked_by, ['47811', '47812'])

    def test_the_field_does_not_leak_into_the_description(self):
        self.assertEqual(self.blocked.desc, 'Widen the pipeline')

    def test_an_item_without_it_has_none(self):
        self.assertEqual(self.plain.blocked_by, [])

    def test_a_comma_run_is_read_as_every_ticket_in_it(self):
        self.assertEqual(self.parse('[blocked-by:: #47811, #47812]'), ['47811', '47812'])

    def test_a_clean_list_reads_whatever_separates_the_tickets(self):
        for value in ('#47811; #47812', '#47811,#47812', '47811 47812', '#47811 #47812'):
            with self.subTest(value=value):
                self.assertEqual(self.parse(f'[blocked-by:: {value}]'), ['47811', '47812'])

    def test_anything_but_a_clean_list_keeps_the_item_held(self):
        # Reading a value leniently lost a ticket in a new way on every review (a range with
        # spaces, a link, a thousands separator, a typo), and each loss released the item. So
        # a value is read only when every token is a clean `#NNNNN`; otherwise the raw value
        # stays a blocker (state unknown) beside whatever tickets did read.
        for value in ('#47811x, #47812', '#47811/#47812, #47813', '#47812, #47811@',
                      '`#47811`, #47812', '"#47811", #47812', '*#47811*, #47812',
                      '#47811 (slice 8)', '(#47811)', '#47811.', '#47811 .. #47813',
                      '#47811 \u2013 #47813', '#47811 to #47813', '#47812, #47.811',
                      '#47812, #47 811', '#47812, #478',
                      '#47811-#47813', '#47811 wait', 'PR !44157'):
            with self.subTest(value=value):
                self.assertIn(value, self.parse(f'[blocked-by:: {value}]'))

    def test_a_markdown_link_cuts_the_value_at_its_bracket_and_the_item_is_held(self):
        # The field ends at the first `]`, so only `[#47811` is read, which is not a ticket.
        self.assertEqual(self.parse('[blocked-by:: [#47811](http://x), #47812]'), ['[#47811'])

    def test_a_clean_ticket_beside_an_unreadable_one_is_still_named(self):
        self.assertEqual(self.parse('[blocked-by:: #47812, #47811x]'),
                         ['47812', '#47812, #47811x'])

    def test_a_value_naming_no_ticket_is_kept_so_it_still_blocks(self):
        # Dropping it would read as "no blocker" and release the item.
        self.assertEqual(self.parse('[blocked-by:: soon]'), ['soon'])

    def parse(self, field):
        note = self.root / 'efforts' / 'works' / 'odd.md'
        note.write_text(f'- [ ] Odd item [status:: open] [assignee:: agent] {field}\n', encoding='utf-8')
        return next(i for i in oi.scan(TODAY, self.root) if i.desc.startswith('Odd item')).blocked_by

    def test_the_ledger_does_not_decide_readiness_from_it(self):
        # A ticket's state is a board read; a ledger that guessed would park or release
        # an item on stale data. The queue decides, so the item stays ready here.
        self.assertTrue(oi.is_ready(self.blocked, TODAY, self.items))

    def test_it_reaches_the_json_surface(self):
        payload = json.loads(oi.lane_json(self.items, 'agent', TODAY, True, self_handle=SELF))
        by_desc = {i['desc'][:4]: i for i in payload['items']}
        self.assertEqual(by_desc['Wide']['blocked_by'], ['47811', '47812'])
        self.assertEqual(by_desc['Plai']['blocked_by'], [])


class TestDanglingAfter(unittest.TestCase):
    """An `after::` naming an id nothing carries — usually a reworded blocker."""

    def setUp(self):
        self.blocker = item('pick the PIN length')
        self.done_blocker = item('pick the code alphabet', status='done')
        self.waiting = item('design the PIN screen')
        self.waiting.after = [oi.item_id('pick the PIN length'),
                              oi.item_id('pick the code alphabet')]
        self.orphaned = item('write the PIN copy')
        self.orphaned.after = [oi.item_id('pick the PIN length'), 'deadbeef']

    def found(self):
        return [(i.desc, missing) for i, missing in oi.dangling_after(
            [self.blocker, self.done_blocker, self.waiting, self.orphaned])]

    def test_a_missing_id_is_named_with_its_item(self):
        self.assertEqual(self.found(), [('write the PIN copy', 'deadbeef')])

    def test_a_done_blocker_still_exists(self):
        # Done is resolved, not missing — the edge is satisfied, not broken.
        self.assertNotIn('design the PIN screen', [d for d, _ in self.found()])

    def _ledger_run(self, items):
        out = io.StringIO()
        vault = temp_vault(self)
        with mock.patch.object(oi_cli, 'scan', return_value=items), \
             mock.patch.object(oi_cli, 'release_claims', return_value=[]), \
             contextlib.redirect_stdout(out):
            self.assertEqual(oi.main([], vault=vault), 0)
        return out.getvalue()

    def test_the_ledger_run_names_every_dangling_edge(self):
        # Whoever holds it: wayfinder's charting done-test reads this run.
        self.orphaned.assignee = 'alex'
        out = self._ledger_run([self.blocker, self.done_blocker, self.waiting, self.orphaned])
        self.assertIn('⚠️', out)
        self.assertIn('deadbeef', out)
        self.assertIn('write the PIN copy', out)
        self.assertNotIn('design the PIN screen', out)

    def test_a_done_item_with_a_dangling_edge_is_not_named(self):
        self.orphaned.status = 'done'
        self.assertNotIn('⚠️', self._ledger_run([self.blocker, self.orphaned]))

class TestAfterHoldsTheQueue(unittest.TestCase):
    """An agent item waits on its `after::` blockers, and a broken edge refuses."""

    def setUp(self):
        self.blocker = item('pick the PIN length', assignee='stefan')
        self.waiting = item('scaffold the PIN screen', assignee='agent')
        self.waiting.after = [oi.item_id('pick the PIN length')]

    def test_an_open_blocker_holds_it(self):
        self.assertFalse(oi.is_ready(self.waiting, TODAY, [self.blocker, self.waiting]))

    def test_a_done_blocker_releases_it(self):
        self.blocker.status = 'done'
        self.assertTrue(oi.is_ready(self.waiting, TODAY, [self.blocker, self.waiting]))

    def test_a_dangling_blocker_holds_it(self):
        # The blocker was reworded: its old id names nothing. Not proof it is done.
        self.assertFalse(oi.is_ready(self.waiting, TODAY, [self.waiting]))

    def test_the_queue_lane_leaves_it_out(self):
        picked = oi.lane_items([self.blocker, self.waiting], 'agent', TODAY, False,
                               self_handle=SELF)
        self.assertEqual(picked, [])


class TestClaimIsJudgedByThePersonAtTheKeyboard(unittest.TestCase):
    """`--claim` takes items from the claimer's own lane, not the vault owner's."""

    def test_a_colleague_claims_their_own_item(self):
        mine = item('size the PIN screen', assignee='alex')
        vault = temp_vault(self, people={'alex@example.test': 'alex'})
        with mock.patch.object(oi_cli, '_git_email', return_value='alex@example.test'), \
             mock.patch.object(oi_cli, 'scan', return_value=[mine]), \
             mock.patch.object(oi_claims, 'write_claim') as wrote, \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(oi.main(['--claim', oi.item_id(mine.desc)], vault=vault), 0)
        wrote.assert_called_once()


class TestFrontier(unittest.TestCase):
    """The takeable fog questions of one effort."""

    def fog(self, desc, owner='onboarding', status='open', after=()):
        it = oi.Item(desc=desc, status=status, due='', raised='2026-10-01',
                     owner=owner, src=f'efforts/works/{owner}.md', assignee='stefan')
        it.after = list(after)
        return it

    def setUp(self):
        self.length = self.fog('pick the PIN length')
        self.screen = self.fog('design the PIN screen', after=[oi.item_id('pick the PIN length')])
        self.alphabet = self.fog('pick the code alphabet', status='done')
        self.copy = self.fog('write the code copy', after=[oi.item_id('pick the code alphabet')])
        self.waiting = self.fog('ask Samuel about priming', status='blocked')
        self.elsewhere = self.fog('pick a CI runner', owner='ci_pipelines')
        self.items = [self.length, self.screen, self.alphabet, self.copy,
                      self.waiting, self.elsewhere]

    def descs(self, claims=None):
        return [i.desc for i in oi.frontier(self.items, 'onboarding', claims or {}, TODAY,
                                            self_handle=SELF)]

    def test_open_and_unblocked_items_of_the_effort_are_offered(self):
        self.assertEqual(sorted(self.descs()), ['pick the PIN length', 'write the code copy'])

    def test_a_claimed_item_is_not_offered_twice(self):
        claims = {oi.item_id('pick the PIN length'): 't3/other-thread'}
        self.assertEqual(self.descs(claims), ['write the code copy'])


class TestAPlanHoldsItsBuildUntilAPersonApproves(unittest.TestCase):
    """`needs:: plan` (#150): an agent writes a plan, a person approves it, and the build
    naming it in `after::` reaches the frontier only then. Approval is the line
    `→ <date> approved: <person>` under the plan; done without it, the plan holds."""

    PLAN = 'Plan the PIN screen build'

    def scan(self, plan_status='open', approval=''):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        note = root / 'efforts' / 'works' / 'onboarding.md'
        note.parent.mkdir(parents=True)
        box = 'x' if plan_status == 'done' else ' '
        note.write_text(
            f'- [{box}] {self.PLAN} [needs:: plan] [status:: {plan_status}] [assignee:: stefan]\n'
            + approval
            + f'- [ ] Build the PIN screen [needs:: task] [after:: {oi.item_id(self.PLAN)}] '
              '[status:: open] [assignee:: stefan]\n',
            encoding='utf-8')
        return oi.scan(TODAY, root)

    def frontier(self, items):
        return [i.desc for i in oi.frontier(items, 'onboarding', {}, TODAY, self_handle=SELF)]

    def test_a_build_waiting_on_an_open_plan_is_not_on_the_frontier(self):
        self.assertEqual(self.frontier(self.scan()), [self.PLAN])

    def test_a_written_plan_waiting_on_its_approver_is_off_the_frontier(self):
        # The plan session ends by blocking the plan on its approver (dispatch tells it
        # to), so it is not dispatched again and its build still waits.
        items = self.scan('blocked')
        self.assertEqual(self.frontier(items), [])

    def test_an_approved_plan_puts_the_build_on_the_frontier(self):
        items = self.scan('done', '  → 2026-09-30 approved: stefan\n')
        self.assertEqual(self.frontier(items), ['Build the PIN screen'])
        self.assertEqual(next(i for i in items if i.desc == self.PLAN).approved, 'stefan')

    def test_a_plan_done_without_approval_holds_the_build(self):
        items = self.scan('done', '  → 2026-09-30 done: plan written\n')
        self.assertEqual(self.frontier(items), [])
        build = next(i for i in items if i.desc == 'Build the PIN screen')
        self.assertFalse(oi.is_ready(build, TODAY, items))

    def test_the_agent_cannot_approve(self):
        items = self.scan('done', '  → 2026-09-30 approved: agent\n')
        self.assertEqual(self.frontier(items), [])

    def test_an_approval_under_another_item_does_not_count(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        note = root / 'efforts' / 'works' / 'onboarding.md'
        note.parent.mkdir(parents=True)
        note.write_text(
            f'- [x] {self.PLAN} [needs:: plan] [status:: done] [assignee:: stefan]\n'
            '- [x] Pick the PIN length [needs:: grill] [status:: done] [assignee:: stefan]\n'
            '  → 2026-09-30 approved: stefan\n'
            '\n'
            '  → 2026-09-30 approved: stefan\n',
            encoding='utf-8')
        plan = next(i for i in oi.scan(TODAY, root) if i.desc == self.PLAN)
        self.assertEqual(plan.approved, '')

    def test_an_approval_after_the_item_has_ended_does_not_count(self):
        # A blank line or a line of prose ends the item: an indented line after it is
        # not the plan's, however it reads.
        for gap in ('\n', '   \n', 'Some prose about the build.\n'):
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            root = pathlib.Path(tmp.name)
            note = root / 'efforts' / 'works' / 'onboarding.md'
            note.parent.mkdir(parents=True)
            note.write_text(
                f'- [x] {self.PLAN} [needs:: plan] [status:: done] [assignee:: stefan]\n'
                + gap + '  → 2026-09-30 approved: stefan\n', encoding='utf-8')
            plan = next(i for i in oi.scan(TODAY, root) if i.desc == self.PLAN)
            self.assertEqual(plan.approved, '', repr(gap))

    def test_the_type_is_read_whatever_its_case(self):
        # `[needs:: Plan]` is a plan: a capital must not open the gate for the queue.
        for needs in ('Plan', 'PLAN', ' plan'):
            plan = item(self.PLAN, status='done')
            plan.needs = needs
            build = item('build the PIN screen')
            build.after = [oi.item_id(self.PLAN)]
            self.assertFalse(oi.blockers_done(build, [plan, build]), needs)

    def test_an_approval_after_the_plan_text_is_read(self):
        # The layout dispatch asks the plan session for: indented bullets under the item.
        # The approver signs below them, with a checkbox-free plan in between.
        items = self.scan('done', '  - Build the screen from the cca_ui_kit pad.\n'
                                  '    - Reuse the PIN cubit.\n'
                                  '  - Test it with a pumped widget tree.\n'
                                  '  → 2026-09-30 approved: stefan\n')
        self.assertEqual(next(i for i in items if i.desc == self.PLAN).approved, 'stefan')
        self.assertEqual(self.frontier(items), ['Build the PIN screen'])

    def test_a_nested_checkbox_ends_the_item(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        note = root / 'efforts' / 'works' / 'onboarding.md'
        note.parent.mkdir(parents=True)
        note.write_text(
            f'- [x] {self.PLAN} [needs:: plan] [status:: done] [assignee:: stefan]\n'
            '  - [ ] a step written as a checkbox\n'
            '  → 2026-09-30 approved: stefan\n', encoding='utf-8')
        plan = next(i for i in oi.scan(TODAY, root) if i.desc == self.PLAN)
        self.assertEqual(plan.approved, '')

    def test_a_written_plan_dated_today_reaches_the_approvers_digest(self):
        plan = item(self.PLAN, status='blocked', assignee='stefan', due=TODAY.isoformat())
        plan.needs = 'plan'
        self.assertIn(self.PLAN, oi.render_lane([plan], 'mine', TODAY, show_all=False,
                                                self_handle=SELF))
        # A claim the plan session kept would withhold it, which is why dispatch tells
        # the session to release it.
        held = {oi.item_id(self.PLAN): 't3/plan-session'}
        self.assertNotIn(self.PLAN, oi.render_lane([plan], 'mine', TODAY, show_all=False,
                                                   claims=held, self_handle=SELF))

    def test_a_code_fence_ends_the_item(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        note = root / 'efforts' / 'works' / 'onboarding.md'
        note.parent.mkdir(parents=True)
        note.write_text(
            f'- [x] {self.PLAN} [needs:: plan] [status:: done] [assignee:: stefan]\n'
            '  ```\n  example\n  ```\n'
            '  → 2026-09-30 approved: stefan\n', encoding='utf-8')
        plan = next(i for i in oi.scan(TODAY, root) if i.desc == self.PLAN)
        self.assertEqual(plan.approved, '')

    def test_the_task_flow_draws_an_unapproved_plan_as_blocked(self):
        def states(items):
            model = oi.flow_model(items, 'onboarding', {})
            return {n['desc']: n['kind'] for n in model['nodes'] if 'desc' in n}
        held = states(self.scan('done', '  → 2026-09-30 done: plan written\n'))
        self.assertEqual(held[self.PLAN], 'blocked')
        released = states(self.scan('done', '  → 2026-09-30 approved: stefan\n'))
        self.assertEqual(released[self.PLAN], 'done')

    def test_an_approval_line_leaves_the_id_alone(self):
        items = self.scan('done', '  → 2026-09-30 approved: stefan\n')
        self.assertIn(self.PLAN, [i.desc for i in items])

    def test_only_a_plan_needs_approval(self):
        done = item('pick the PIN length', status='done')
        done.needs = 'grill'
        build = item('build the PIN screen')
        build.after = [oi.item_id('pick the PIN length')]
        self.assertTrue(oi.blockers_done(build, [done, build]))

    def _ledger_run(self, items):
        out = io.StringIO()
        with mock.patch.object(oi_cli, 'scan', return_value=items), \
             mock.patch.object(oi_cli, 'release_claims', return_value=[]), \
             contextlib.redirect_stdout(out):
            self.assertEqual(oi.main([], vault=temp_vault(self)), 0)
        return out.getvalue()

    def test_the_ledger_names_a_plan_done_without_approval(self):
        out = self._ledger_run(self.scan('done', '  → 2026-09-30 done: plan written\n'))
        self.assertIn('⚠️', out)
        self.assertIn('approved:', out)
        self.assertIn(self.PLAN, out)

    def test_the_ledger_is_quiet_about_an_approved_or_open_plan(self):
        for items in (self.scan('done', '  → 2026-09-30 approved: stefan\n'), self.scan()):
            self.assertNotIn(self.PLAN, self._ledger_run(items))


class TestDanglingAfterIsSurfaced(unittest.TestCase):
    """A broken edge holds its item silently unless the digest says why."""

    def setUp(self):
        self.orphan = item('design the PIN screen', assignee='stefan')
        self.orphan.after = ['deadbeef']

    def test_the_human_digest_names_the_missing_id(self):
        out = oi.render_lane([self.orphan], 'mine', TODAY, show_all=False, self_handle=SELF)
        self.assertIn('`after:: deadbeef` names no item', out)
        self.assertIn('design the PIN screen', out)

    def test_an_agent_item_reaches_the_owner(self):
        self.orphan.assignee = 'agent'
        out = oi.render_lane([self.orphan], 'mine', TODAY, show_all=False, self_handle=SELF)
        self.assertIn('`after:: deadbeef` names no item', out)

    def test_the_other_lane_stays_silent(self):
        self.orphan.assignee = 'willem'
        self.assertEqual(oi.render_lane([self.orphan], 'other', TODAY, show_all=False,
                                        self_handle=SELF), '')


class TestScanCanReadACommittedVault(unittest.TestCase):
    """`scan(..., ref=)` reads the notes as committed at a ref, not the working tree.

    The morning summary runs in a main checkout that can be days behind the base branch;
    read from disk, it ranked items that were already done there as overdue.
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = pathlib.Path(tmp.name)
        # A subdirectory, as docs/vault is: paths must come back vault-relative.
        self.source = self.repo / 'docs' / 'vault'
        self.note = self.source / 'efforts' / 'works' / 'onboarding.md'
        self.note.parent.mkdir(parents=True)
        self.git('init', '-q')
        self.note.write_text('- [ ] Decide the PIN rules [status:: open] [assignee:: stefan]\n',
                             encoding='utf-8')
        self.git('add', '.')
        self.git('commit', '-q', '-m', 'one')
        # The working tree moves on: the item is done, and a note nobody committed appears.
        self.note.write_text('- [x] Decide the PIN rules [status:: done] [assignee:: stefan]\n',
                             encoding='utf-8')
        (self.source / 'scratch.md').write_text(
            '- [ ] Uncommitted item [status:: open]\n', encoding='utf-8')

    def git(self, *args: str):
        env = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
               'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
        subprocess.run(['git', '-c', 'commit.gpgsign=false', *args], cwd=self.repo, env=env,
                       check=True, capture_output=True)

    def test_given_a_ref_it_reads_the_committed_notes(self):
        items = oi.scan(TODAY, self.source, ref='HEAD')
        self.assertEqual([(i.desc, i.status, i.src) for i in items],
                         [('Decide the PIN rules', 'open', 'efforts/works/onboarding.md')])

    def test_without_a_ref_it_reads_the_working_tree(self):
        items = oi.scan(TODAY, self.source)
        self.assertEqual(sorted((i.desc, i.status) for i in items),
                         [('Decide the PIN rules', 'done'), ('Uncommitted item', 'open')])

    def test_a_ref_git_does_not_know_fails_loudly(self):
        # An empty vault would print an empty focus list as if nothing were due.
        with self.assertRaises(RuntimeError):
            oi.scan(TODAY, self.source, ref='origin/nowhere')


class TestRefFlag(unittest.TestCase):
    """`--ref` from the command line: read-only, so only with `--lane` or `--dispatch`."""

    def setUp(self):
        self.vault = temp_vault(self)

    def test_with_lane_it_reaches_the_scanner(self):
        with mock.patch.object(oi_cli, 'scan', return_value=[]) as scan, \
             mock.patch.object(oi_cli, '_git_email', return_value=''), \
             contextlib.redirect_stdout(io.StringIO()):
            code = oi.main(['--lane', '--json', '--ref', 'origin/main'], vault=self.vault)
        self.assertEqual(code, 0)
        self.assertEqual(scan.call_args.kwargs['ref'], 'origin/main')

    def test_without_lane_it_refuses_rather_than_write_the_ledger(self):
        with mock.patch.object(oi_cli, 'scan', return_value=[]), \
             contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaises(SystemExit):
            oi.main(['--ref', 'origin/main'], vault=self.vault)
        self.assertFalse(oi.ledger_path(self.vault).exists())

    def test_a_ref_git_does_not_know_exits_1_with_a_message(self):
        # Loud, as the scanner is — but a message, not a traceback, on the command line.
        subprocess.run(['git', 'init', '-q', str(self.vault.repo_root)], check=True)
        err = io.StringIO()
        with mock.patch.object(oi_cli, '_git_email', return_value=''), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = oi.main(['--lane', '--ref', 'origin/nowhere'], vault=self.vault)
        self.assertEqual(code, 1)
        self.assertIn('origin/nowhere', err.getvalue())


class TestDispatchReadsTheBaseBranch(unittest.TestCase):
    """`--dispatch` lists what a researcher or a new thread can find: the base branch as
    committed (`baseBranch`), not this worktree. `--ref` still overrides it."""

    def setUp(self):
        self.vault = temp_vault(self)
        self.vault.config['baseBranch'] = 'trunk'

    def refs_scanned(self, *argv: str) -> list:
        with mock.patch.object(oi_cli, 'scan', return_value=[]) as scan, \
             contextlib.redirect_stdout(io.StringIO()):
            oi.main(['--dispatch', 'onboarding', *argv], vault=self.vault)
        return [c.kwargs.get('ref') for c in scan.call_args_list]

    def test_by_default_it_reads_the_configured_base(self):
        self.assertEqual(self.refs_scanned()[-1], 'origin/trunk')

    def test_the_help_names_the_base_it_reads(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            oi.main(['--help'], vault=self.vault)
        self.assertIn('origin/trunk', out.getvalue())
        self.assertNotIn('development', out.getvalue())

    def test_a_ref_given_is_the_one_read(self):
        self.assertEqual(self.refs_scanned('--ref', 'HEAD')[-1], 'HEAD')


class TestDispatchIsTheKeyboardPersons(unittest.TestCase):
    """#34: with two people mapped, `--dispatch` routes the keyboard person's own typed
    items to a thread or a researcher, and only someone else's to `skip`."""

    def test_a_colleague_dispatches_their_own_items(self):
        def fog(desc, assignee, needs):
            return oi.Item(desc=desc, status='open', due='', raised='', owner='onboarding',
                           src='efforts/works/onboarding.md', assignee=assignee, needs=needs)
        mine = [fog('pick the PIN length', 'alex', 'grill'),
                fog('find how long a code lives', 'alex', 'research')]
        owners = fog('size the PIN screen', SELF, 'grill')
        vault = temp_vault(self, people={'stefan@example.test': 'stefan',
                                         'alex@example.test': 'alex'})
        out = io.StringIO()
        with mock.patch.object(oi_cli, '_git_email', return_value='alex@example.test'), \
             mock.patch.object(oi_cli, 'scan', return_value=[*mine, owners]), \
             mock.patch.object(oi_claims, 'read_claims', return_value={}), \
             contextlib.redirect_stdout(out):
            code = oi.main(['--dispatch', 'onboarding', '--json'], vault=vault)
        self.assertEqual(code, 0)
        routes = {e['id']: e['route'] for e in json.loads(out.getvalue())['items']}
        self.assertEqual(routes, {oi.item_id('pick the PIN length'): 'thread',
                                  oi.item_id('find how long a code lives'): 'researcher',
                                  oi.item_id('size the PIN screen'): 'skip'})


class TestFrontierFlag(unittest.TestCase):
    """`--frontier <effort>` from the command line, ledger untouched."""

    def setUp(self):
        self.vault = temp_vault(self)
        fog = oi.Item(desc='pick the PIN length', status='open', due='', raised='',
                      owner='onboarding', src='efforts/works/onboarding.md',
                      assignee='stefan', needs='grill')
        self.items = [fog]

    def run_main(self, *flags):
        out = io.StringIO()
        with mock.patch.object(oi_cli, 'scan', return_value=self.items), \
             mock.patch.object(oi_flow, 'read_claims', return_value={}), \
             contextlib.redirect_stdout(out):
            code = oi.main(list(flags), vault=self.vault)
        self.assertFalse(oi.ledger_path(self.vault).exists(),
                         '--frontier must not write the ledger')
        return code, out.getvalue()

    def test_it_lists_each_item_with_its_id_and_type(self):
        code, out = self.run_main('--frontier', 'onboarding')
        self.assertEqual(code, 0)
        self.assertIn(f'[{oi.item_id("pick the PIN length")}] pick the PIN length', out)
        self.assertIn('needs:: grill', out)

    def test_json_carries_what_dispatch_needs(self):
        _, out = self.run_main('--frontier', 'onboarding', '--json')
        entry = json.loads(out)['items'][0]
        self.assertEqual(entry['id'], oi.item_id('pick the PIN length'))
        self.assertEqual((entry['needs'], entry['assignee']), ('grill', 'stefan'))

    def test_an_effort_with_no_items_refuses(self):
        code, out = self.run_main('--frontier', 'onbaording')
        self.assertEqual(code, 1)
        self.assertIn('onbaording', out)


class TestBackboneSteps(unittest.TestCase):
    """The backbone is read from the effort note, never from the board."""

    NOTE = (
        '# Onboarding\n\n'
        '## Backbone\n\n'
        '1. Driver enters an activation code [step:: enter-code] — '
        '[#47969](https://tracker.example.test/47969), [#48027](https://tracker.example.test/48027)\n'
        '2. Driver confirms their details [step:: confirm] — waived: covered by enter-code\n'
        '3. Driver sets a PIN [step:: pin]\n\n'
        '## Decisions\n\n'
        '1. Not a step [step:: decoy] — [#1](u)\n'
    )

    def setUp(self):
        self.steps = oi.backbone_steps(self.NOTE)

    def test_steps_are_read_in_order_and_stop_at_the_next_section(self):
        self.assertEqual([s.slug for s in self.steps], ['enter-code', 'confirm', 'pin'])

    def test_story_links_are_collected(self):
        self.assertEqual(self.steps[0].stories, ['47969', '48027'])

    def test_a_waiver_keeps_its_reason(self):
        self.assertEqual(self.steps[1].waived, 'covered by enter-code')

    def test_a_bare_step_has_neither(self):
        self.assertEqual((self.steps[2].stories, self.steps[2].waived), ([], ''))

    def test_the_title_is_what_the_user_does(self):
        self.assertEqual(self.steps[2].title, 'Driver sets a PIN')


class TestCoverageFlag(unittest.TestCase):
    """`--coverage <effort>`: the done-test for a surveyed effort."""

    def setUp(self):
        self.vault = temp_vault(self)
        self.root = self.vault.source
        self.note = self.root / 'efforts' / 'works' / 'onboarding.md'
        self.note.parent.mkdir(parents=True)
        self.fog = oi.Item(desc='pick the PIN length', status='open', due='', raised='',
                           owner='onboarding', src='efforts/works/onboarding.md',
                           assignee='stefan', step='pin')

    def run_main(self, note_text):
        if note_text is not None:
            self.note.write_text(note_text, encoding='utf-8')
        out = io.StringIO()
        with mock.patch.object(oi_cli, 'scan', return_value=[self.fog]), \
             contextlib.redirect_stdout(out):
            code = oi.main(['--coverage', 'onboarding'], vault=self.vault)
        self.assertFalse(oi.ledger_path(self.vault).exists())
        return code, out.getvalue()

    def test_a_covered_backbone_passes(self):
        code, _ = self.run_main('## Backbone\n\n1. Enter a code [step:: code] — [#1](u)\n'
                                '2. Confirm [step:: confirm] — waived: same screen\n')
        self.assertEqual(code, 0)

    def test_an_uncovered_step_fails_and_shows_what_holds_it(self):
        code, out = self.run_main('## Backbone\n\n1. Enter a code [step:: code] — [#1](u)\n'
                                  '2. Set a PIN [step:: pin]\n')
        self.assertEqual(code, 1)
        self.assertIn('uncovered', out)
        self.assertIn('pick the PIN length', out)

    def test_a_repeated_slug_fails(self):
        code, out = self.run_main('## Backbone\n\n1. A [step:: code] — [#1](u)\n'
                                  '2. B [step:: code] — [#2](u)\n')
        self.assertEqual(code, 1)
        self.assertIn('repeated', out)

    def test_a_step_with_no_slug_fails_as_itself(self):
        code, out = self.run_main('## Backbone\n\n1. A — [#1](u)\n2. B — [#2](u)\n')
        self.assertEqual(code, 1)
        self.assertEqual(out.count('no [step::] slug'), 2)
        self.assertNotIn('repeated', out)

    def test_a_note_without_a_backbone_refuses(self):
        code, out = self.run_main('## Decisions\n\nnothing here\n')
        self.assertEqual(code, 1)
        self.assertIn('no ## Backbone', out)

    def test_a_missing_note_refuses(self):
        code, _ = self.run_main(None)
        self.assertEqual(code, 1)


class TestFlowModel(unittest.TestCase):
    """The effort's fog questions in the shape the task-flow renderer draws."""

    def fog(self, desc, status='open', needs='', after=()):
        return oi.Item(desc=desc, status=status, due='', raised='', owner='onboarding',
                       src='efforts/works/onboarding.md', assignee='stefan',
                       needs=needs, after=after)

    def setUp(self):
        length, screen = 'pick the PIN length', 'design the PIN screen'
        self.items = [
            self.fog(length, needs='grill'),
            self.fog(screen, needs='prototype', after=[oi.item_id(length)]),
            self.fog('pick the code alphabet', status='done', needs='research'),
            self.fog('ask Samuel about priming', status='blocked'),
            self.fog('write the code copy', needs='task'),
            oi.Item(desc='pick a CI runner', status='open', due='', raised='',
                    owner='ci_pipelines', src='x.md'),
        ]
        claims = {oi.item_id('write the code copy'): 't3/other'}
        self.model = oi.flow_model(self.items, 'onboarding', claims)
        self.nodes = {n['title']: n for n in self.model['nodes']}

    def test_only_the_efforts_items_are_drawn(self):
        self.assertEqual(len(self.nodes), 5)

    def test_each_state_is_derived(self):
        self.assertEqual({t: n['kind'] for t, n in self.nodes.items()}, {
            'pick the PIN length': 'frontier',
            'design the PIN screen': 'blocked',
            'pick the code alphabet': 'done',
            'ask Samuel about priming': 'blocked',
            'write the code copy': 'claimed',
        })

    def test_needs_becomes_the_renderers_type(self):
        self.assertEqual(self.nodes['pick the PIN length']['type'], 'grilling')
        self.assertEqual(self.nodes['ask Samuel about priming']['type'], '?')

    def test_a_node_is_labelled_short_and_keeps_its_description(self):
        long = ('Decide whether the PIN is six digits or four, given that drivers in the '
                'cold store wear gloves')
        node = oi.flow_model([self.fog(long)], 'onboarding', {})['nodes'][0]
        self.assertEqual(node['title'], 'Decide whether the PIN is six digits or…')
        self.assertEqual(node['desc'], long)

    def test_after_becomes_a_blocks_edge_from_the_blocker(self):
        self.assertEqual(self.model['edges'], [(oi.item_id('pick the PIN length'),
                                                oi.item_id('design the PIN screen'),
                                                'blocks')])

    def test_an_after_that_names_no_item_draws_no_edge(self):
        # A typo or a sentence in `after::` would be a mermaid node id with spaces and
        # break the diagram the note embeds (#25 QA); the ledger reports the dangling ref.
        odd = self.fog('wire the screen', after=['not a real id'])
        model = oi.flow_model([*self.items, odd], 'onboarding', {})
        self.assertNotIn('not a real id', str(model['edges']))
        self.assertEqual(model['outside'], [])

    def test_an_after_in_the_same_effort_adds_no_outside_node(self):
        # 50433-AC2.
        self.assertEqual(self.model['outside'], [])

    def test_an_after_in_another_effort_is_a_labelled_outside_node(self):
        # 50433-AC1: it drew an edge from a node nothing declared, a bare `N<id>` box.
        runner = oi.item_id('pick a CI runner')
        held = self.fog('wire the pipeline', after=[runner])
        model = oi.flow_model([*self.items, held], 'onboarding', {})
        self.assertEqual([(n['id'], n['title'], n['type']) for n in model['outside']],
                         [(runner, 'ci_pipelines · pick a CI runner ▶', '?')])
        self.assertIn((runner, oi.item_id(held.desc), 'blocks'), model['edges'])
        self.assertIn(f'N{runner}["◇ {runner} · ?<br/>ci_pipelines · pick a CI<br/>runner ▶"]',
                      oi_graph.render(model))


class TestFlowDrawsTickets(unittest.TestCase):
    """`blocked-by::` names a ticket; the flow finds the vault item carrying it."""

    def story(self, desc, ticket, status='open', owner='profile', after=(), blocked_by=()):
        return oi.Item(desc=f'{desc}. Tracked as [#{ticket}](u)', status=status, due='',
                       raised='', owner=owner, src=f'efforts/works/{owner}.md',
                       assignee='agent', needs='task', title=desc, after=after,
                       blocked_by=blocked_by)

    def setUp(self):
        self.grill = oi.Item(desc='pick the header fields', status='done', due='', raised='',
                             owner='profile', src='efforts/works/profile.md', needs='grill')
        self.store = self.story('Store the header', '50090',
                                after=[oi.item_id(self.grill.desc)])
        self.shell = self.story('Route the shell', '50044', status='done', owner='home_shell')
        self.page = self.story('Build the page', '50093', blocked_by=['50090', '50044'])

    def model(self, *extra):
        return oi.flow_model([self.grill, self.store, self.shell, self.page, *extra],
                             'profile', {})

    def kinds(self, model):
        return {n['title']: n['kind'] for n in model['nodes']}

    def test_a_sibling_ticket_becomes_an_edge_from_its_item(self):
        self.assertIn((oi.item_id(self.store.desc), oi.item_id(self.page.desc), 'blocks'),
                      self.model()['edges'])

    def test_a_story_waiting_on_an_open_sibling_is_blocked(self):
        # Seen once: #50093 rendered takeable while #50090 was still open.
        self.assertEqual(self.kinds(self.model())['Build the page'], 'blocked')

    def test_it_frees_once_every_ticket_is_done(self):
        self.store.status = 'done'
        self.assertEqual(self.kinds(self.model())['Build the page'], 'frontier')

    def test_a_ticket_in_another_effort_is_an_outside_node(self):
        model = self.model()
        self.assertEqual([(n['id'], n['title'], n['kind']) for n in model['outside']],
                         [('50044', 'Route the shell', 'outside')])
        self.assertIn(('50044', oi.item_id(self.page.desc), 'blocks'), model['edges'])

    def test_a_ticket_no_item_carries_holds_the_story(self):
        # Offline there is no board to ask; read as merged, it would release the story.
        self.store.status = 'done'
        self.page.blocked_by = ['50090', '49999']
        model = self.model()
        self.assertEqual(self.kinds(model)['Build the page'], 'blocked')
        self.assertIn('49999', [n['id'] for n in model['outside']])

    def test_after_and_blocked_by_on_the_same_sibling_draw_one_arrow(self):
        self.page.after = [oi.item_id(self.store.desc)]
        edges = self.model()['edges']
        self.assertEqual(len(edges), len(set(edges)))

    def test_a_ticket_two_items_carry_waits_for_both_in_either_order(self):
        # A real effort had this shape: a done item and an open follow-up on one ticket.
        follow_up = self.story('Report the rest', '50090')
        self.store.status = 'done'
        for order in ([self.store, follow_up], [follow_up, self.store]):
            model = oi.flow_model([self.grill, *order, self.shell, self.page], 'profile', {})
            self.assertEqual(self.kinds(model)['Build the page'], 'blocked', order)
            sources = {s for s, t, _ in model['edges'] if t == oi.item_id(self.page.desc)}
            self.assertLessEqual({oi.item_id(self.store.desc), oi.item_id(follow_up.desc)},
                                 sources)

    def test_an_open_carrier_in_another_effort_is_drawn_beside_a_local_one(self):
        # The story is held by the open one elsewhere, so the drawing must show it.
        self.store.status = 'done'
        elsewhere = self.story('Take it live', '50090', owner='entry_flows')
        model = oi.flow_model([self.grill, self.store, elsewhere, self.shell, self.page],
                              'profile', {})
        self.assertEqual(self.kinds(model)['Build the page'], 'blocked')
        self.assertIn(('50090', 'Take it live'),
                      [(n['id'], n['title']) for n in model['outside']])
        self.assertIn(('50090', oi.item_id(self.page.desc), 'blocks'), model['edges'])

    def test_the_frontier_holds_it_too(self):
        offered = oi.frontier([self.grill, self.store, self.shell, self.page], 'profile', {},
                              TODAY, self_handle=SELF)
        self.assertNotIn(self.page, offered)


class TestHandoffReplay(unittest.TestCase):
    """Episode A of the profile_page handoff, through the real `flow_model` and `render`.

    Every graph test fed `render` a hand-built model, which is how a dead edge kind and
    a story drawn as a root went unnoticed. This runs the model the scan produces.
    """

    def setUp(self):
        self.grills = [oi.Item(desc=f'decide {x}', status='done', due='', raised='',
                               owner='profile', src='efforts/works/profile.md', needs='grill',
                               title=f'decide {x}') for x in ('fields', 'terms')]
        fields, terms = (oi.item_id(g.desc) for g in self.grills)
        self.handed_off = [  # as SKILL.md now writes them
            oi.Item(desc='Store the header. Tracked as [#50090](u)', status='open', due='',
                    raised='', owner='profile', src='efforts/works/profile.md',
                    assignee='agent', needs='task', title='Store the header', after=[fields]),
            oi.Item(desc='Build the page. Tracked as [#50093](u)', status='open', due='',
                    raised='', owner='profile', src='efforts/works/profile.md',
                    assignee='agent', needs='task', title='Build the page', after=[terms],
                    blocked_by=['50090']),
        ]
        self.text = oi_graph.render(oi.flow_model(self.grills + self.handed_off, 'profile', {}))
        self.store, self.page = (f'N{oi.item_id(i.desc)}' for i in self.handed_off)

    def test_no_story_hangs_off_the_origin(self):
        self.assertNotIn(f'ORIGIN -.-> {self.store}', self.text)
        self.assertNotIn(f'ORIGIN -.-> {self.page}', self.text)

    def test_each_story_hangs_off_the_grill_that_decided_it(self):
        fields = f'N{oi.item_id(self.grills[0].desc)}'
        self.assertIn(f'{fields} --> {self.store}', self.text)
        self.assertIn(f'{self.store} --> {self.page}', self.text)

    def test_the_waiting_story_renders_blocked_and_typed(self):
        self.assertIn(f'class {self.page} blocked_task', self.text)
        self.assertNotIn('· ?', self.text)

    def test_episode_a_is_what_the_ledger_now_warns_on(self):
        # The items as first written: deliverable, ticket, assignee, blocked-by — nothing else.
        for it in self.handed_off:
            it.needs, it.title, it.after = '', '', []
        warned = [it for it, _ in oi.untethered_stories(self.grills + self.handed_off)]
        self.assertEqual(warned, [self.handed_off[0], self.handed_off[1]])
        out = oi.render_lane(self.grills + self.handed_off, 'mine', TODAY, show_all=False,
                             self_handle=SELF)
        self.assertIn('ticketed item lacks needs::, title::, after:: or blocked-by::', out)

    def test_the_plain_ledger_run_warns_too(self):
        # The wayfinder skill's hand-off step names this run as the ledger.
        for it in self.handed_off:
            it.needs, it.title, it.after = '', '', []
        out = io.StringIO()
        with mock.patch.object(oi_cli, 'scan', return_value=self.grills + self.handed_off), \
             mock.patch.object(oi_cli, 'release_claims', return_value=[]), \
             contextlib.redirect_stdout(out):
            self.assertEqual(oi.main([], vault=temp_vault(self)), 0)
        self.assertIn('⚠️  ticketed item lacks needs::, title::', out.getvalue())
        self.assertIn('Store the header', out.getvalue())


class TestUntetheredStories(unittest.TestCase):
    """Which ticketed items the ledger asks to be placed in the task flow."""

    def it(self, owner='profile', status='open', needs='', desc='a story. Tracked as [#1234](u)'):
        return oi.Item(desc=desc, status=status, due='', raised='', owner=owner,
                       src=f'efforts/works/{owner}.md', assignee='agent', needs=needs)

    def test_an_effort_without_a_task_flow_is_left_alone(self):
        self.assertEqual(oi.untethered_stories([self.it(owner='plain')]), [])

    def test_a_done_story_is_left_alone(self):
        fog = self.it(needs='grill', desc='a question')
        self.assertEqual(oi.untethered_stories([fog, self.it(status='done')]), [])

    def test_an_unticketed_fog_question_is_left_alone(self):
        self.assertEqual(oi.untethered_stories([self.it(needs='grill', desc='a question')]), [])

    def test_a_blocked_by_alone_places_it(self):
        fog = self.it(needs='grill', desc='a question')
        story = self.it(needs='task')
        story.title, story.blocked_by = 'a story', ['4321']
        self.assertEqual(oi.untethered_stories([fog, story]), [])


class TestServeTheTaskFlow(unittest.TestCase):
    """`--serve`: the live task flow for an editor's side panel."""

    def setUp(self):
        self.items = [oi.Item(desc='pick the PIN length', status='open', due='', raised='',
                              owner='onboarding', src='efforts/works/onboarding.md',
                              assignee='stefan', needs='grill')]
        self.claims, self.bases = {}, []

        def scan(today, source, base=None):
            self.bases.append(base)
            return self.items

        for name, value in (('scan', scan), ('read_claims', lambda today: self.claims)):
            patcher = mock.patch.object(oi_flow, name, side_effect=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.server = oi.make_server('onboarding', 0, temp_vault(self).source,
                                     self_handle=SELF, base='origin/main')
        self.addCleanup(self.server.server_close)
        import threading
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.shutdown)
        self.base = f'http://127.0.0.1:{self.server.server_address[1]}'

    def get(self, path):
        import urllib.request
        with urllib.request.urlopen(self.base + path, timeout=5) as r:
            return r.read().decode('utf-8')

    def flow(self):
        return json.loads(self.get('/flow.json'))

    def test_it_listens_on_loopback_only(self):
        self.assertEqual(self.server.server_address[0], '127.0.0.1')

    def test_each_scan_gets_the_base_the_server_was_made_with(self):
        # A marked note is read as the ledger reads it (#142).
        self.flow()
        self.assertEqual(self.bases, ['origin/main'])

    def test_the_flow_carries_the_nodes_and_the_frontier(self):
        flow = self.flow()
        self.assertEqual([n['id'] for n in flow['nodes']], ['3e103343'])
        self.assertEqual([i['id'] for i in flow.get('frontier', [])], ['3e103343'])

    def test_the_flow_no_longer_carries_mermaid(self):
        # The panel draws its own skill tree; mermaid is the committed note's only.
        self.assertNotIn('mermaid', self.flow())

    def test_each_node_carries_its_place_and_what_the_drawer_shows(self):
        node = self.flow()['nodes'][0]
        self.assertEqual({k: node[k] for k in ('id', 'title', 'desc', 'kind', 'type',
                                               'assignee', 'src', 'trail', 'starter')},
                         {'id': '3e103343', 'title': 'pick the PIN length',
                          'desc': 'pick the PIN length', 'kind': 'frontier',
                          'type': 'grilling', 'assignee': 'stefan',
                          'src': 'efforts/works/onboarding.md', 'trail': [],
                          'starter': True})
        self.assertIsInstance(node['x'], float)
        self.assertIsInstance(node['y'], float)

    def test_the_centre_counts_done_and_total(self):
        self.items.append(oi.Item(desc='name the screen', status='done', due='', raised='',
                                  owner='onboarding', src='efforts/works/onboarding.md'))
        flow = self.flow()
        self.assertEqual((flow['done'], flow['total']), (1, 2))

    def test_each_request_rescans_so_a_claim_shows_up(self):
        self.flow()
        self.claims[oi.item_id('pick the PIN length')] = 't3/other'
        flow = self.flow()
        self.assertEqual(flow.get('frontier'), [])
        self.assertEqual(flow['nodes'][0]['kind'], 'claimed')
        self.assertEqual(flow['nodes'][0]['claimed_by'], 't3/other')

    def test_the_page_draws_offline(self):
        # Nothing fetched from a CDN: the panel must draw with no network (AC6).
        page = self.get('/')
        self.assertNotIn('://', page.replace('http://www.w3.org/2000/svg', ''))
        self.assertNotIn('<script src', page)
        self.assertNotIn('mermaid', page)
        self.assertIn('<svg', page)

    def test_the_page_offers_the_claim_command_and_writes_nothing(self):
        page = self.get('/')
        self.assertIn('open-items.py --claim', page)
        self.assertNotIn('method: "POST"', page)

    def test_the_page_polls_the_flow(self):
        page = self.get('/')
        self.assertIn('/flow.json', page)
        self.assertIn('setInterval', page)

    def test_an_unknown_path_is_not_found(self):
        import urllib.error
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.get('/etc/passwd')
        self.assertEqual(caught.exception.code, 404)


class TestServeExitsWhenIdle(unittest.TestCase):
    """`--serve` stops on its own once nobody polls, so a hook-started server never lingers."""

    def setUp(self):
        self.items = [oi.Item(desc='pick the PIN length', status='open', due='', raised='',
                              owner='onboarding', src='efforts/works/onboarding.md',
                              assignee='stefan', needs='grill')]
        for name, value in (('scan', lambda today, source, base=None: self.items),
                            ('read_claims', lambda today: {})):
            patcher = mock.patch.object(oi_flow, name, side_effect=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.server = oi.make_server('onboarding', 0, temp_vault(self).source,
                                     self_handle=SELF)
        self.addCleanup(self.server.server_close)
        import threading
        self.thread = threading.Thread(target=oi.serve_until_idle, args=(self.server, 0.4),
                                       daemon=True)
        self.thread.start()
        # Stops a server the test failed to see exit, so a red run does not hang.
        self.addCleanup(lambda: self.thread.is_alive() and self.server.shutdown())
        self.base = f'http://127.0.0.1:{self.server.server_address[1]}'

    def test_it_stops_once_the_idle_time_passes_with_no_poll(self):
        self.thread.join(timeout=3)
        self.assertFalse(self.thread.is_alive(), 'still serving after 3 s with no poll')

    def test_a_liveness_check_does_not_keep_it_serving(self):
        # `--panel` asks whether a server is alive on every claim. If that counted as a
        # poll, claims under 10 minutes apart would keep a server with no tab alive
        # forever, and the panel would never be named again.
        import time
        record = pathlib.Path(tempfile.mkdtemp()) / 'panel.json'
        self.addCleanup(lambda: record.unlink(missing_ok=True))
        record.write_text(json.dumps({'port': self.server.server_address[1]}))
        for _ in range(8):
            oi.live_port(record, 'onboarding')
            time.sleep(0.15)
        # 1.2 s of checks against a 0.4 s idle: it must already have stopped, so the
        # join allows only the watcher's own tick, not a fresh idle period.
        self.thread.join(timeout=0.2)
        self.assertFalse(self.thread.is_alive(), 'liveness checks kept it serving')

    def test_a_proxy_in_the_environment_does_not_hide_a_live_server(self):
        record = pathlib.Path(tempfile.mkdtemp()) / 'panel.json'
        self.addCleanup(lambda: record.unlink(missing_ok=True))
        record.write_text(json.dumps({'port': self.server.server_address[1]}))
        # A child process: urllib caches its proxies with its first opener, so patching the
        # environment here would test nothing.
        env = {**os.environ, 'HTTP_PROXY': 'http://127.0.0.1:9', 'http_proxy': 'http://127.0.0.1:9',
               'NO_PROXY': '', 'no_proxy': ''}
        code = ('import sys, pathlib; sys.path.insert(0, sys.argv[1]); '
                'from aios.vault import open_items as oi; '
                'print(oi.live_port(pathlib.Path(sys.argv[2]), "onboarding"))')
        done = subprocess.run([sys.executable, '-c', code, str(pathlib.Path(__file__).resolve().parents[3]),
                               str(record)], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.stdout.strip(), str(self.server.server_address[1]), done.stderr)

    def test_another_host_name_is_refused(self):
        import http.client
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_address[1], timeout=5)
        conn.request('GET', '/flow.json', headers={'Host': 'evil.example'})
        self.assertEqual(conn.getresponse().status, 403)

    def test_a_server_for_another_effort_is_not_this_ones(self):
        # The panel reuses a live server only if it serves the effort asked for.
        record = pathlib.Path(tempfile.mkdtemp()) / 'panel.json'
        self.addCleanup(lambda: record.unlink(missing_ok=True))
        record.write_text(json.dumps({'port': self.server.server_address[1]}))
        self.assertIsNone(oi.live_port(record, 'some-other-effort'))
        self.assertEqual(oi.live_port(record, 'onboarding'), self.server.server_address[1])

    def test_a_polling_page_keeps_it_serving(self):
        import time
        import urllib.request
        for _ in range(8):
            try:
                with urllib.request.urlopen(self.base + '/flow.json', timeout=5):
                    pass
            except OSError:
                break       # refused: it already stopped, which the assertion reports
            time.sleep(0.15)
        self.assertTrue(self.thread.is_alive(), 'stopped while the page was polling')


class TestPanel(unittest.TestCase):
    """`--panel`: the hook's call after a claim — serve the flow once per worktree and effort."""

    def setUp(self):
        self.fog = oi.Item(desc='pick the PIN length', status='open', due='', raised='',
                           owner='onboarding', src='efforts/works/onboarding.md',
                           assignee='stefan', needs='grill')
        self.plain = oi.Item(desc='renew the signing cert', status='open', due='', raised='',
                             owner='onboarding', src='efforts/works/onboarding.md',
                             assignee='stefan')
        self.items = [self.fog, self.plain]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, value in (('scan', lambda today, source, base=None: self.items),
                            ('read_claims', lambda today: {}),
                            ('claims_dir', lambda: pathlib.Path(tmp.name))):
            patcher = mock.patch.object(oi_flow, name, side_effect=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.source = temp_vault(self).source
        self.here = pathlib.Path('/work/t3-here')
        self.spawned = []
        self.printed = []

    def serve(self, worktree, effort='onboarding'):
        """A live server recorded the way `--serve` records itself; returns its port."""
        import threading
        server = oi.make_server(effort, 0, self.source, self_handle=SELF)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        path = oi.panel_file(worktree, effort)
        path.parent.mkdir(parents=True, exist_ok=True)
        port = server.server_address[1]
        path.write_text(json.dumps({'port': port, 'pid': os.getpid()}))
        return port

    def spawn(self, effort):
        self.spawned.append(effort)
        self.port = self.serve(self.here, effort)

    def run_panel(self, desc):
        return oi.panel(self.items, oi.item_id(desc), self.here, self.printed.append,
                        spawn=self.spawn, wait=2.0)

    def test_an_item_without_needs_gets_no_panel(self):
        self.assertEqual(self.run_panel('renew the signing cert'), 0)
        self.assertEqual((self.spawned, self.printed), ([], []))

    def test_a_live_server_from_this_worktree_is_reused_silently(self):
        self.serve(self.here)
        self.assertEqual(self.run_panel('pick the PIN length'), 0)
        self.assertEqual((self.spawned, self.printed), ([], []))

    def test_a_stale_record_starts_a_new_server_and_names_its_port(self):
        stale = oi.panel_file(self.here, 'onboarding')
        stale.parent.mkdir(parents=True, exist_ok=True)
        stale.write_text(json.dumps({'port': 9, 'pid': 0}))   # nothing listens on 9
        self.assertEqual(self.run_panel('pick the PIN length'), 0)
        self.assertEqual(self.spawned, ['onboarding'])
        self.assertEqual(self.printed, [f'http://127.0.0.1:{self.port}/'])

    def test_a_sibling_worktrees_server_does_not_count(self):
        self.serve(pathlib.Path('/work/t3-sibling'))
        self.run_panel('pick the PIN length')
        self.assertEqual(self.spawned, ['onboarding'])


class TestShow(TestPanel):
    """`--show`: a developer asked to see an effort's map — name its page, serving it if needed."""

    def run_show(self, effort):
        return oi.show(self.items, effort, self.here, self.printed.append,
                       spawn=self.spawn, wait=2.0)

    def test_a_live_server_from_this_worktree_is_named_again(self):
        port = self.serve(self.here)
        self.assertEqual(self.run_show('onboarding'), 0)
        self.assertEqual(self.spawned, [])
        self.assertEqual(self.printed, [f'http://127.0.0.1:{port}/'])

    def test_no_server_starts_one_and_names_its_port(self):
        self.assertEqual(self.run_show('onboarding'), 0)
        self.assertEqual(self.spawned, ['onboarding'])
        self.assertEqual(self.printed, [f'http://127.0.0.1:{self.port}/'])

    def test_an_effort_with_no_items_is_refused(self):
        self.assertEqual(self.run_show('onbaording'), 1)
        self.assertEqual(self.spawned, [])
        self.assertIn('onbaording', self.printed[0])


class TestServeRecordsItself(unittest.TestCase):
    """`--serve` writes the port record `--panel` finds it by, and removes it on exit."""

    def setUp(self):
        self.items = [oi.Item(desc='pick the PIN length', status='open', due='', raised='',
                              owner='onboarding', src='efforts/works/onboarding.md',
                              assignee='stefan', needs='grill')]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = temp_vault(self)
        for module, name, value in (
                (oi_cli, 'scan', lambda today, source, ref=None, base=None, pushed=False: self.items),
                (oi_flow, 'claims_dir', lambda: pathlib.Path(tmp.name))):
            patcher = mock.patch.object(module, name, side_effect=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_the_record_names_the_port_while_serving_and_is_gone_after(self):
        seen = []

        def serve(server, idle):
            # Read the record while "serving"; returning stands in for the idle exit.
            record = oi.panel_file(self.vault.repo_root, 'onboarding')
            written = json.loads(record.read_text())['port'] if record.exists() else None
            seen.append((written, server.server_address[1], idle))

        with mock.patch.object(oi_cli, 'serve_until_idle', side_effect=serve), \
             contextlib.redirect_stdout(io.StringIO()):
            code = oi.main(['--serve', 'onboarding', '--port', '0'], vault=self.vault)
        self.assertEqual(code, 0)
        port = seen[0][1] if seen else None
        self.assertEqual(seen, [(port, port, oi.IDLE_SECONDS)])
        self.assertFalse(oi.panel_file(self.vault.repo_root, 'onboarding').exists())

    def test_the_server_scans_with_the_vault_base(self):
        # `--serve` hands the panel the base the ledger reads with (#142).
        made = []

        def make(*args, **kwargs):
            made.append(kwargs.get('base'))
            return real(*args, **kwargs)

        real = oi_cli.make_server
        with mock.patch.object(oi_cli, 'make_server', side_effect=make), \
             mock.patch.object(oi_cli, 'serve_until_idle'), \
             contextlib.redirect_stdout(io.StringIO()):
            oi.main(['--serve', 'onboarding', '--port', '0'], vault=self.vault)
        self.assertEqual(made, [self.vault.base_ref])


class TestShortTitle(unittest.TestCase):
    """A node's label: the written `title::`, or a short cut of the description."""

    def test_a_written_title_wins(self):
        it = item('Decide whether the PIN is six digits or four, given the cold store gloves')
        it.title = 'PIN length'
        self.assertEqual(oi.short_title(it), 'PIN length')

    def test_the_fallback_stops_at_the_first_clause(self):
        self.assertEqual(oi.short_title(item('Pick the PIN length. Six or four digits.')),
                         'Pick the PIN length')

    def test_the_fallback_is_cut_at_eight_words(self):
        self.assertEqual(
            oi.short_title(item('Re-check the dropped `IntlStrings` cache once the intl system renders screens')),
            'Re-check the dropped IntlStrings cache once the intl…')

    def test_a_bold_lead_in_is_the_title(self):
        self.assertEqual(
            oi.short_title(item('**T3 refuses the simulator.** Hit 2026-10-21 asking for a live view')),
            'T3 refuses the simulator')

    def test_scan_reads_the_field_without_moving_the_id(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        (root / 'n.md').write_text(
            '- [ ] Decide the PIN rules [status:: open] [title:: PIN rules]\n', encoding='utf-8')
        it = oi.scan(TODAY, root)[0]
        self.assertEqual((it.title, it.desc), ('PIN rules', 'Decide the PIN rules'))


class TestFlowFlag(unittest.TestCase):
    """`--flow <effort> [--write]`: the task flow, printed or spliced into the note."""

    NOTE = ('# Onboarding\n\nWhat this is.\n\n## Task flow\n\nObservation a human wrote.\n\n'
            '## Decisions\n\n- [ ] pick the PIN length [status:: open]\n')

    def setUp(self):
        self.vault = temp_vault(self)
        self.root = self.vault.source
        self.note = self.root / 'efforts' / 'works' / 'onboarding.md'
        self.note.parent.mkdir(parents=True)
        self.note.write_text(self.NOTE, encoding='utf-8')
        self.items = [oi.Item(desc='pick the PIN length', status='open', due='', raised='',
                              owner='onboarding', src='efforts/works/onboarding.md',
                              needs='grill')]

    def run_main(self, *flags):
        out = io.StringIO()
        with mock.patch.object(oi_cli, 'scan', return_value=self.items), \
             mock.patch.object(oi_flow, 'read_claims', return_value={}), \
             contextlib.redirect_stdout(out):
            code = oi.main(list(flags), vault=self.vault)
        self.assertFalse(oi.ledger_path(self.vault).exists())
        return code, out.getvalue()

    def test_it_prints_the_flow_without_touching_the_note(self):
        code, out = self.run_main('--flow', 'onboarding')
        self.assertEqual(code, 0)
        self.assertIn('N3e103343', out)
        self.assertIn('subgraph MAP["onboarding"]', out)
        self.assertEqual(self.note.read_text(encoding='utf-8'), self.NOTE)

    def test_write_splices_it_under_the_task_flow_heading(self):
        code, _ = self.run_main('--flow', 'onboarding', '--write')
        text = self.note.read_text(encoding='utf-8')
        self.assertEqual(code, 0)
        self.assertIn('<!-- wayfinder:graph -->\n```mermaid', text)
        self.assertIn('Observation a human wrote.', text)
        self.assertLess(text.index('## Task flow'), text.index('N3e103343'))
        self.assertLess(text.index('N3e103343'), text.index('## Decisions'))

    def test_an_unknown_effort_refuses(self):
        code, _ = self.run_main('--flow', 'onbaording', '--write')
        self.assertEqual(code, 1)

    def test_a_block_that_never_closes_is_refused_not_spliced(self):
        broken = self.NOTE.replace('## Task flow', '<!-- wayfinder:graph -->\n## Task flow')
        self.note.write_text(broken, encoding='utf-8')
        code, out = self.run_main('--flow', 'onboarding', '--write')
        self.assertEqual(code, 1)
        self.assertIn('nothing written', out)
        self.assertEqual(self.note.read_text(encoding='utf-8'), broken)

    def test_a_claim_never_reaches_the_committed_note(self):
        # Claims are machine-local and expire tonight: the panel shows them, the note
        # must not. The mock above returns no claims, so this one returns one.
        held = {oi.item_id('pick the PIN length'): 'main'}
        with mock.patch.object(oi_cli, 'scan', return_value=self.items), \
             mock.patch.object(oi_flow, 'read_claims', return_value=held), \
             contextlib.redirect_stdout(io.StringIO()):
            oi.main(['--flow', 'onboarding', '--write'], vault=self.vault)
        self.assertNotIn('claimed', self.note.read_text(encoding='utf-8').lower())


class TestOwnerOf(unittest.TestCase):
    def test_research_note_is_a_real_owner(self):
        owner, is_view = oi.owner_of('calendar/research/deep_linking.md')
        self.assertEqual(owner, 'deep_linking')
        self.assertFalse(is_view)

    def test_research_owner_renders_as_a_wikilink(self):
        """`day:`-prefixed owners are printed bare; a real owner must link."""
        owner, _ = oi.owner_of('calendar/research/deep_linking.md')
        self.assertFalse(owner.startswith('day:'))

    def test_time_boxed_calendar_notes_stay_views(self):
        for rel in ('calendar/days/2026-10-01.md',
                    'calendar/briefings/2026-10-01.md',
                    'calendar/meetings/backend_sync.md',
                    'calendar/sprints/Q32026 sprint 3.md'):
            with self.subTest(rel=rel):
                owner, is_view = oi.owner_of(rel)
                self.assertTrue(is_view)
                self.assertTrue(owner.startswith('day:'))

    def test_a_loose_calendar_note_stays_a_view(self):
        """Only research/ is carved out; the default for calendar/ is unchanged."""
        _, is_view = oi.owner_of('calendar/stray.md')
        self.assertTrue(is_view)

    def test_atlas_notes_are_owners(self):
        owner, is_view = oi.owner_of('atlas/config/developer_tooling.md')
        self.assertEqual(owner, 'developer_tooling')
        self.assertFalse(is_view)


class TestDedupe(unittest.TestCase):
    """dedupe must use the same view rule as owner_of, not its own copy."""

    def item(self, src):
        return oi.Item(desc='wire release signing', status='open', due='',
                       raised='', owner=oi.owner_of(src)[0], src=src)

    def test_atlas_note_beats_a_day_note(self):
        kept = oi.dedupe([self.item('calendar/days/2026-10-01.md'),
                          self.item('atlas/config/developer_tooling.md')])
        self.assertEqual([i.src for i in kept], ['atlas/config/developer_tooling.md'])

    def test_research_note_beats_a_day_note(self):
        kept = oi.dedupe([self.item('calendar/days/2026-10-01.md'),
                          self.item('calendar/research/deep_linking.md')])
        self.assertEqual([i.src for i in kept], ['calendar/research/deep_linking.md'])

    def test_a_day_note_never_displaces_a_research_note(self):
        kept = oi.dedupe([self.item('calendar/research/deep_linking.md'),
                          self.item('calendar/days/2026-10-01.md')])
        self.assertEqual([i.src for i in kept], ['calendar/research/deep_linking.md'])


class TestAOnePersonVault(unittest.TestCase):
    """A vault that maps no git email in `assignees.people` is its owner's alone, so the
    digest is the owner's lane — not the unrouted-only digest of an unmapped person,
    which is what a single-user vault configured with only `assignees.self` would get."""

    def setUp(self):
        self.vault = temp_vault(self)          # `self` set, `people` empty
        patcher = mock.patch.object(oi_cli, 'scan', return_value=[
            item(desc='stefans item', assignee='stefan', due='2026-09-01'),
            item(desc='blocked on the agent', status='blocked', assignee='agent',
                 due='2026-09-01'),
            item(desc='nobodys item'),
        ])
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_main(self, *argv: str) -> str:
        out = io.StringIO()
        with mock.patch.object(oi_cli, '_git_email', return_value='anyone@example.test'), \
             mock.patch.object(oi_cli, 'read_claims', return_value={}), \
             contextlib.redirect_stdout(out):
            oi.main([*argv, '--today', '2026-09-30'], vault=self.vault)
        return out.getvalue()

    def test_the_owners_items_are_in_the_digest(self):
        out = self.run_main('--lane')
        self.assertIn('stefans item', out)
        self.assertIn('blocked on the agent', out)
        self.assertIn('nobodys item', out)

    def test_the_owner_can_claim_their_own_item(self):
        with mock.patch.object(oi_cli, 'claim', return_value=0) as claimed:
            self.run_main('--claim', oi.item_id('stefans item'))
        self.assertIsNone(claimed.call_args.kwargs['me'])

    def test_once_people_are_mapped_the_email_decides(self):
        self.vault.config['assignees'] = {'self': SELF,
                                          'people': {'stefan@example.test': 'stefan'}}
        out = self.run_main('--lane')
        self.assertNotIn('stefans item', out)
        self.assertIn('nobodys item', out)


if __name__ == '__main__':
    unittest.main()
