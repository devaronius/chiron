"""contradiction-check's status, deadline, contract and method detectors.

The status detector flags one item carrying two statuses. The deadline detector pairs
an open item with any line sharing three keywords, then flags a different date on that
line. A dated audit-trail line or table row shares keywords with the item
it records, so the date on it is the date something happened — not a competing deadline.
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault import contradiction_check as cc  # noqa: E402
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault  # noqa: E402

ITEM = ('- [ ] Delete the navigation guard once the router lands '
        '[status:: open] [due:: 2026-10-28] [raised:: 2026-10-01]')


def note(path: str, *lines: str) -> dict:
    return {'path': path, 'basename': pathlib.Path(path).stem, 'body': '\n'.join(lines)}


def conflicts(*lines: str) -> list[dict]:
    notes = [note('efforts/owner.md', ITEM), note('atlas/other.md', *lines)]
    return cc.find_deadline_conflicts(notes)


class GivenOneItemInTwoNotes(unittest.TestCase):
    def test_when_the_statuses_disagree_then_it_is_a_critical_status_conflict(self):
        notes = [note('efforts/a.md', ITEM),
                 note('efforts/b.md', ITEM.replace('[status:: open]', '[status:: blocked]'))]
        found = cc.find_status_conflicts(notes)
        self.assertEqual([(f['kind'], f['severity']) for f in found], [('status', 'critical')])


class TestDatedRecordsAreNotDeadlines(unittest.TestCase):
    def test_a_prose_line_giving_a_different_due_date_is_still_flagged(self):
        found = conflicts('The navigation guard goes once the router lands, due 2026-10-06.')
        self.assertEqual(len(found), 1)

    def test_a_prose_line_giving_a_different_by_date_is_still_flagged(self):
        found = conflicts('The navigation guard goes by 2026-10-06, once the router lands.')
        self.assertEqual(len(found), 1)

    def test_a_history_stamp_is_not_flagged(self):
        self.assertEqual(
            conflicts('- **Progress, 2026-10-06 (stéfan klerkx):** the navigation guard '
                      'stays until the router lands'), [])

    def test_a_line_in_the_schema_note_is_not_flagged(self):
        notes = [note('efforts/owner.md', ITEM),
                 note('atlas/concepts/open_item.md',
                      'An unreadable due date for the navigation guard once the router lands, '
                      'such as `[due:: 2026-10-32]`, is a lint error.')]
        self.assertEqual(cc.find_deadline_conflicts(notes), [])

    def test_an_audit_trail_line_is_not_flagged(self):
        self.assertEqual(
            conflicts('      → 2026-10-06 parked: navigation guard stays until the router lands'), [])

    def test_a_dated_table_row_is_not_flagged(self):
        self.assertEqual(
            conflicts('| 12 | 2026-10-05 | none | navigation guard, router lands first |'), [])


class TestCommonWordsDoNotPairNotes(unittest.TestCase):
    """Three shared keywords pair an item with a line, so words most notes use cannot count."""

    def crowd(self, *words: str) -> list[dict]:
        return [note(f'atlas/filler_{n}.md', ' '.join(words)) for n in range(40)]

    def test_a_line_sharing_only_vault_wide_words_is_not_flagged(self):
        notes = [note('efforts/owner.md', ITEM),
                 note('atlas/other.md', 'The router guard lands due 2026-10-06.'),
                 *self.crowd('router', 'guard', 'lands')]
        self.assertEqual(cc.find_deadline_conflicts(notes), [])

    def test_the_same_line_is_flagged_when_the_words_are_rare(self):
        notes = [note('efforts/owner.md', ITEM),
                 note('atlas/other.md', 'The router guard lands due 2026-10-06.'),
                 *self.crowd('unrelated')]
        self.assertEqual(len(cc.find_deadline_conflicts(notes)), 1)


def swagger_note(schemas: dict) -> dict:
    spec = json.dumps({'components': {'schemas': schemas}}, indent=2)
    return note('atlas/apis/orders_api.md', '```json', spec, '```')


ENUM_SPEC = swagger_note({
    'ShipperOrderStatus': {
        'enum': [0, 3, 4], 'type': 'integer',
        'x-enum-varnames': ['New', 'InTransit', 'MissingPOD'],
    },
})


def contract_conflicts(*lines: str, spec: dict = ENUM_SPEC, config=DEFAULT_CONFIG) -> list[str]:
    notes = [spec, note('atlas/concepts/orders.md', *lines)]
    with tempfile.TemporaryDirectory() as tmp:
        # The default config over a vault whose wiki is empty: nothing here reads the
        # config of the repo the tests happen to run in.
        repo = pathlib.Path(tmp)
        vault = Vault(config, repo_root=repo, aios_dir=repo / 'aiOS')
        vault.wiki.mkdir(parents=True)
        return [f['item'] for f in cc.find_contract_conflicts(notes, vault)]


class TestEnumMembersMatchTheirVarnames(unittest.TestCase):
    def test_a_camel_case_member_of_a_pascal_case_enum_is_not_flagged(self):
        self.assertEqual(
            contract_conflicts('**ShipperOrderStatus** — `inTransit`, `missingPOD`.'), [])

    def test_a_member_the_enum_does_not_have_is_still_flagged(self):
        self.assertEqual(
            contract_conflicts('**ShipperOrderStatus** — `inTransit`, `newShipper`.'),
            ['ShipperOrderStatus.newShipper'])


    def test_a_member_only_another_enum_declares_is_still_flagged(self):
        two_enums = swagger_note({
            'ShipperOrderStatus': {'x-enum-varnames': ['New', 'InTransit']},
            'PodStatus': {'x-enum-varnames': ['Undefined']},
        })
        self.assertEqual(
            contract_conflicts('**ShipperOrderStatus** — `undefined`.', spec=two_enums),
            ['ShipperOrderStatus.undefined'])

    def test_a_member_the_note_calls_client_only_elsewhere_is_not_flagged(self):
        self.assertEqual(
            contract_conflicts(
                '**ShipperOrderStatus** — `inTransit`, `undefined`.',
                '',
                'The backend names the members `New`, `InTransit`; `undefined` is client-only.'),
            [])

    def test_a_client_only_mention_inside_the_listing_does_not_excuse_its_other_members(self):
        self.assertEqual(
            contract_conflicts(
                '**ShipperOrderStatus** — `inTransit`, `newShipper`; `undefined` is client-only.'),
            ['ShipperOrderStatus.newShipper'])

    def test_a_project_adds_its_own_client_only_phrase_in_config(self):
        lines = ('**ShipperOrderStatus** — `inTransit`, `undefined`.', '',
                 'The member `undefined` is the kotlin name for an unset status.')
        self.assertEqual(contract_conflicts(*lines), ['ShipperOrderStatus.undefined'])
        config = {**DEFAULT_CONFIG, 'clientOnlyMarkers': ['Kotlin name']}
        self.assertEqual(contract_conflicts(*lines, config=config), [])

    def test_a_client_only_note_about_another_member_does_not_excuse_this_one(self):
        self.assertEqual(
            contract_conflicts(
                '**ShipperOrderStatus** — `inTransit`, `newShipper`.',
                '',
                'The member `undefined` is client-only.'),
            ['ShipperOrderStatus.newShipper'])


TRIPS_CLIPPING = note('atlas/apis/shipments_api.md',
                      '| Method | Path | Summary |',
                      '|---|---|---|',
                      '| POST | `/api/v2/Mobile/paginated-trips` | Get paginated trips |',
                      '| GET | `/api/v2/Mobile/trip-details/{tripId}` | Get trip details |')


USERS_CLIPPING = note('atlas/apis/accounts_api.md',
                      '| GET | `/api/v1/Mobile/settings` | Get settings |')
SHARED_PATH_TRIPS = note('atlas/apis/shipments_api.md',
                         '| POST | `/api/v1/Mobile/settings` | Save settings |')


def method_conflicts(wiki_text: str, clippings: tuple = (TRIPS_CLIPPING,)) -> list[dict]:
    with tempfile.TemporaryDirectory() as tmp:
        repo = pathlib.Path(tmp)
        vault = Vault(DEFAULT_CONFIG, repo_root=repo, aios_dir=repo / 'aiOS')
        (vault.wiki / 'entities').mkdir(parents=True)
        (vault.wiki / 'entities' / 'shipments-api.md').write_text(wiki_text, encoding='utf-8')
        return cc.find_method_conflicts(list(clippings), vault)


class TestWikiEndpointMethodsMatchTheirClipping(unittest.TestCase):
    def test_a_method_the_clipping_does_not_list_is_reported(self):
        # Given a wiki line that says GET where the clipping says POST
        found = method_conflicts(
            '- `GET /api/v2/Mobile/paginated-trips` — the trips overview list')
        # Then the note, the path and both methods are reported
        self.assertEqual(len(found), 1)
        finding = found[0]
        self.assertEqual(finding['item'], '/api/v2/Mobile/paginated-trips')
        self.assertIn('GET', finding['detail'])
        self.assertIn('POST', finding['detail'])
        self.assertEqual(finding['evidence'], ['wiki/entities/shipments-api.md'])

    def test_a_wiki_matching_its_clipping_reports_nothing(self):
        self.assertEqual(method_conflicts(
            '- `POST /api/v2/Mobile/paginated-trips` — the trips overview list\n'
            '- `GET /api/v2/Mobile/trip-details/{tripId}` — the trip detail payload'), [])

    def test_a_path_prefixed_with_its_service_is_still_compared(self):
        found = method_conflicts('`GET /shipments/api/v2/Mobile/paginated-trips`')
        self.assertEqual([f['item'] for f in found], ['/api/v2/Mobile/paginated-trips'])

    def test_a_path_with_a_query_string_is_still_compared(self):
        found = method_conflicts('`GET /api/v2/Mobile/paginated-trips?page=0`')
        self.assertEqual([f['item'] for f in found], ['/api/v2/Mobile/paginated-trips'])

    def test_a_path_no_clipping_lists_is_not_reported(self):
        self.assertEqual(method_conflicts('`GET /me/pending-context`'), [])

    def test_a_path_differing_from_its_clipping_only_in_case_is_still_compared(self):
        found = method_conflicts('`GET /api/v2/mobile/paginated-trips`')
        self.assertEqual([f['item'] for f in found], ['/api/v2/Mobile/paginated-trips'])

    def test_a_claim_repeated_in_one_note_is_reported_once(self):
        found = method_conflicts('`GET /api/v2/Mobile/paginated-trips`\n'
                                 'Again: `GET /api/v2/Mobile/paginated-trips`.')
        self.assertEqual(len(found), 1)


class TestAServicePrefixPicksItsOwnClipping(unittest.TestCase):
    """Two services may list one path; a prefixed claim is held to its own service only."""

    def test_a_method_only_another_service_lists_is_reported(self):
        found = method_conflicts('`GET /shipments/api/v1/Mobile/settings`',
                                 clippings=(USERS_CLIPPING, SHARED_PATH_TRIPS))
        self.assertEqual(len(found), 1)
        self.assertIn('shipments', found[0]['detail'])

    def test_a_path_its_own_service_does_not_list_is_not_reported(self):
        self.assertEqual(
            method_conflicts('`GET /accounts/api/v2/Mobile/paginated-trips`'), [])

    def test_an_unprefixed_path_two_services_list_accepts_either_method(self):
        self.assertEqual(method_conflicts('`GET /api/v1/Mobile/settings`',
                                          clippings=(USERS_CLIPPING, SHARED_PATH_TRIPS)), [])


if __name__ == '__main__':
    unittest.main()
