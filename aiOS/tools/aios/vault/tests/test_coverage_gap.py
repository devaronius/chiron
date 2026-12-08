"""coverage-gap's config wiring, its blind-spot reporting, and its calendar cadence.

The first two exist because of the same failure. `kanban-sync.py` reconciled a board
this repo never had, from three call sites, for months — nothing flagged it, because a
check that finds no input reports success. The audit that followed found the same shape
in this script: aios.config.toml declared `apiClassMarker`, `sourceExt` and friends
while the script carried its own hardcoded copies, so the config was dead and could not
have changed anything.

Everything but `TestThisVaultsConfigIsLive` runs over a temp repo built per test, so it
runs the same in chiron's source tree and in an installed vault.
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest
from datetime import date

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.core.config import CONFIG_PATH, REPO_ROOT, Config  # noqa: E402
from aios.vault import coverage_gap as cg  # noqa: E402
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault  # noqa: E402

#: chiron's own source tree, which carries the config only as a seed. Marked by the
#: installer, which is never itself installed — a vault running on defaults, with no
#: aios.config.toml, is still a vault and still runs these checks.
SOURCE_TREE = (REPO_ROOT / 'tools' / 'chiron-install.py').is_file()

#: Each `code` key and how to read its value off the code layout. A key a config carries
#: must appear here, and every entry here must reach the layout — a config key that
#: cannot change behaviour is worse than none, because it reads as though it can.
CONSUMERS = {
    'sourceExt': lambda c: c['source_ext'],
    'testSuffix': lambda c: c['test_suffix'],
    'apiClassMarker': lambda c: c['api_class_marker'],
    'apiClassExclude': lambda c: sorted(c['api_class_exclude']),
    'featureDir': lambda c: c['feature_dir'],
    'packagePattern': lambda c: c['package_pattern'],
    'appNoteSuffix': lambda c: c['app_note_suffix'],
    'packageDir': lambda c: c['modules_dir'].name if c['modules_dir'] else '',
    'appDir': lambda c: c['apps_dir'].name if c['apps_dir'] else '',
    # Read by verify-claims, not by coverage-gap; listed so it is not an orphan.
    'testCommand': None,
}

#: A neutral project shape, every key set.
CODE = {
    'packageDir': 'packages',
    'appDir': 'apps',
    'featureDir': 'src/features',
    'sourceExt': '.py',
    'testSuffix': '_test.py',
    'apiClassMarker': '(BaseApi)',
    'apiClassExclude': ['base_api', 'base_api_test'],
    'packagePattern': r'shop_[a-z_]+',
    'appNoteSuffix': '-app',
}


def write(path: pathlib.Path, text: str = '') -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


class TempRepo(unittest.TestCase):
    """A repo with an empty vault under docs/, configured per test."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = pathlib.Path(self.tmp.name)
        (self.repo / 'docs' / 'vault').mkdir(parents=True)

    def vault(self, code: dict | None = None, calendar: dict | None = None) -> Vault:
        config = {**DEFAULT_CONFIG, 'code': code if code is not None else {}}
        if calendar is not None:
            config['calendar'] = calendar
        return Vault(config, repo_root=self.repo, aios_dir=self.repo / 'aiOS')

    def note(self, rel: str, body: str = 'x') -> pathlib.Path:
        return write(self.repo / 'docs' / 'vault' / rel, body)


class TestThisVaultsConfigIsLive(unittest.TestCase):
    """The installed vault's `code` block and the module that reads it cannot drift apart.

    Written against whatever this vault actually configures, not a fixed key set: a vault
    with no code to scan configures nothing, and the checks it would drive are off by
    design rather than broken.
    """

    def setUp(self):
        if SOURCE_TREE:
            self.skipTest("chiron's source tree carries aios.config.toml only as a seed; "
                          'tools/selftest.sh runs this inside an installed vault')
        self.code = (Config.load().get('code') or {}
                     if CONFIG_PATH.is_file() else {})
        self.layout = cg.code_layout(Vault.default())

    def test_every_config_key_drives_a_constant(self):
        for key, value in self.code.items():
            with self.subTest(key=key):
                self.assertIn(key, CONSUMERS, f'`code.{key}` reaches nothing')
                if CONSUMERS[key] is None:
                    continue
                expected = sorted(value) if isinstance(value, list) else value
                self.assertEqual(CONSUMERS[key](self.layout), expected)

    def test_no_orphan_keys(self):
        # A key the config carries that nothing consumes is decorative; the next reader
        # has to learn that before trusting it, and this is where they learn it.
        self.assertEqual(set(self.code) - set(CONSUMERS), set())


class TestEveryKeyIsLive(TempRepo):
    """The same contract, over a config that sets every key — so it holds in the source
    tree too, where there is no installed config to read."""

    def test_every_key_reaches_the_layout(self):
        layout = cg.code_layout(self.vault(CODE))
        for key, value in CODE.items():
            with self.subTest(key=key):
                expected = sorted(value) if isinstance(value, list) else value
                self.assertEqual(CONSUMERS[key](layout), expected)

    def test_the_fixture_covers_every_consumer(self):
        self.assertEqual(set(CONSUMERS) - {'testCommand'}, set(CODE))


class TestNoLanguageDefaults(TempRepo):
    """An unset key means "this repo is not shaped that way". A language default would
    turn every directory of an unrelated repo into a gap."""

    def test_an_unset_code_block_turns_every_code_check_off(self):
        write(self.repo / 'packages' / 'core' / 'features' / 'login' / 'a.txt')
        write(self.repo / 'apps' / 'shop' / 'main.txt')
        layout = cg.code_layout(self.vault())
        for key in ('source_ext', 'test_suffix', 'feature_dir', 'package_dir', 'app_dir',
                    'package_pattern', 'api_class_marker'):
            with self.subTest(key=key):
                self.assertEqual(layout[key], '')
        self.assertIsNone(layout['modules_dir'])
        self.assertIsNone(layout['apps_dir'])
        self.assertEqual(cg.collect(True, False, self.vault()), [])

    def test_an_unconfigured_detector_is_off_not_blind(self):
        # "Inspected nothing" on every run of an unconfigured vault would be noise.
        self.assertEqual(cg.vacuous_lines(cg.code_layout(self.vault())), [])


class TestBlindSpotReporting(TempRepo):
    def layout(self):
        write(self.repo / 'packages' / 'shop_cart' / 'cart.py', 'nothing here')
        return cg.code_layout(self.vault(CODE))

    def test_a_marker_matching_nothing_is_reported(self):
        lines = cg.vacuous_lines(self.layout())
        self.assertIn('matched nothing', lines[0])
        self.assertTrue(any('apiClassMarker' in line for line in lines))
        self.assertTrue(any('src/features/' in line for line in lines))

    def test_blind_spots_appear_in_a_complete_report(self):
        layout = self.layout()
        report = cg.format_report([], note_count=1, code=layout)
        self.assertIn('Health: COMPLETE', report)
        for line in cg.vacuous_lines(layout):
            self.assertIn(line, report)

    def test_blind_spots_appear_alongside_real_gaps_too(self):
        layout = self.layout()
        gap = [{'type': 'x', 'item': 'y', 'severity': 'high', 'detail': 'd'}]
        report = cg.format_report(gap, note_count=1, code=layout)
        self.assertIn('NEEDS ATTENTION', report)
        for line in cg.vacuous_lines(layout):
            self.assertIn(line, report)

    def test_an_empty_marker_is_not_reported_as_blind(self):
        # An empty marker means "this project has no such pattern", which is a
        # statement, not an oversight.
        layout = {**self.layout(), 'api_class_marker': ''}
        self.assertFalse(any('apiClassMarker' in line for line in cg.vacuous_lines(layout)))


class TestStalePackageNotes(TempRepo):
    """A note named like a package is not an entity note for one.

    The stale-note check once matched the package pattern against every basename in the
    vault, so research notes that happened to share the prefix were reported as entity
    notes for absent packages.
    """

    def stale(self, names, entity_names, code=CODE):
        layout = cg.code_layout(self.vault(code))
        return {g['item'] for g in cg.check_packages(names, entity_names, code=layout)
                if g['type'] == 'note-stale-package'}

    def test_a_package_named_note_outside_the_entity_folders_is_not_stale(self):
        self.assertEqual(self.stale({'shop_prototype_handover'}, entity_names=set()), set())

    def test_an_entity_note_for_an_absent_package_is_still_reported(self):
        self.assertEqual(self.stale({'shop_long_gone'}, entity_names={'shop_long_gone'}),
                         {'shop_long_gone'})

    def test_an_entity_note_for_a_present_package_is_not_stale(self):
        (self.repo / 'packages' / 'shop_cart').mkdir(parents=True)
        self.assertEqual(self.stale({'shop_cart'}, entity_names={'shop_cart'}), set())

    def test_without_a_pattern_the_stale_direction_is_off(self):
        code = {k: v for k, v in CODE.items() if k != 'packagePattern'}
        self.assertEqual(self.stale({'shop_long_gone'}, {'shop_long_gone'}, code), set())


class TestPackagesAndFeatures(TempRepo):
    def test_missing_entity_notes_name_the_configured_dirs(self):
        (self.repo / 'packages' / 'shop_cart').mkdir(parents=True)
        (self.repo / 'apps' / 'storefront').mkdir(parents=True)
        gaps = cg.collect(True, False, self.vault(CODE))
        details = {g['item']: g['detail'] for g in gaps}
        self.assertEqual(details['shop_cart'], 'packages/shop_cart/ has no entity note')
        self.assertIn('apps/storefront/', details['storefront'])
        self.assertIn("'storefront-app'", details['storefront'])

    def test_a_named_feature_is_covered_and_an_unnamed_one_is_not(self):
        write(self.repo / 'packages' / 'shop_cart' / 'src' / 'features' / 'checkout' / 'a.py')
        write(self.repo / 'packages' / 'shop_cart' / 'src' / 'features' / 'refunds' / 'a.py')
        self.note('atlas/modules/shop_cart.md', 'Owns checkout.')
        gaps = cg.collect(True, False, self.vault(CODE))
        feats = {g['item']: g['detail'] for g in gaps if g['type'] == 'feature-undocumented'}
        self.assertEqual(set(feats), {'shop_cart/refunds'})
        self.assertIn('packages/shop_cart/src/features/refunds/', feats['shop_cart/refunds'])


class TestApiContracts(TempRepo):
    def classes(self):
        root = self.repo / 'packages' / 'shop_cart'
        # The base carries the marker too (a doc line, a subclass of its own), so only
        # `apiClassExclude` keeps it out — the fixture must not pass without it (#25 QA).
        write(root / 'base_api.py', 'class BaseApi:  # the base, not a contract\n'
                                    'class _Default(BaseApi): ...')
        write(root / 'billing_base_api.py', 'class Billing(BaseApi): ...')
        write(root / 'ledger_api.py', 'class Ledger(BaseApi): ...')
        write(root / 'ledger_api_test.py', 'class Fake(BaseApi): ...')
        write(root / 'shipping_api.py', 'class Shipping(BaseApi): ...')
        return cg.code_layout(self.vault(CODE))

    def test_the_excluded_base_class_and_tests_are_not_contracts(self):
        self.assertEqual(cg.api_classes(self.classes()),
                         {'billing_base_api', 'ledger_api', 'shipping_api'})

    def test_a_clipping_filed_under_the_service_documents_the_class(self):
        layout = self.classes()
        self.note('atlas/apis/billing.md', 'Billing endpoints.')
        self.note('atlas/apis/ledger.md', 'Ledger endpoints.')
        gaps = cg.collect(True, False, self.vault(CODE))
        undocumented = {g['item'] for g in gaps if g['type'] == 'api-undocumented'}
        self.assertEqual(undocumented, {'shipping_api'})
        self.assertEqual(cg.api_service('billing_base_api', layout), 'billing')
        self.assertEqual(cg.api_service('ledger_api', layout), 'ledger')


class TestCalendarCadence(TempRepo):
    """A day note and a briefing for every working day since the first of each."""

    MON = date(2026, 11, 2)

    def days(self, *isos: str, kind: str = 'days'):
        for iso in isos:
            self.note(f'calendar/{kind}/{iso}.md', f'# {iso}')

    def gaps(self, vault: Vault, on: date) -> list[dict]:
        return cg.collect(False, True, vault, on=on)

    def test_a_missing_working_day_is_a_gap_and_a_weekend_is_not(self):
        self.days('2026-11-02', '2026-11-04', '2026-11-09')   # Mon, Wed, next Mon
        items = {g['item'] for g in self.gaps(self.vault(), date(2026, 11, 9))
                 if g['type'] == 'day-note-missing'}
        self.assertEqual(items, {'2026-11-03', '2026-11-05', '2026-11-06'})

    def test_the_check_starts_at_the_first_note(self):
        self.days('2026-11-04')
        self.assertEqual(self.gaps(self.vault(), date(2026, 11, 4)), [])

    def test_briefings_are_checked_on_their_own_and_rank_low(self):
        self.days('2026-11-02', kind='briefings')
        gaps = self.gaps(self.vault(), date(2026, 11, 3))
        self.assertEqual([(g['type'], g['item'], g['severity']) for g in gaps],
                         [('briefing-missing', '2026-11-03', 'low')])

    def test_a_kind_left_out_of_cadence_is_not_checked(self):
        # A project whose day notes are optional scratch, or which retired the briefing.
        self.days('2026-11-02')
        self.days('2026-11-02', kind='briefings')
        vault = self.vault(calendar={'absences': [], 'cadence': []})
        self.assertEqual(self.gaps(vault, date(2026, 11, 6)), [])

    def test_a_calendar_block_without_cadence_keeps_the_default(self):
        # The loader merges top-level keys only; the vault's own `calendar` must not
        # silently drop the cadence default.
        self.days('2026-11-02')
        vault = self.vault(calendar={'absences': []})
        self.assertEqual(cg.cadence(vault), ['days', 'briefings'])
        self.assertTrue(self.gaps(vault, date(2026, 11, 3)))

    def test_sprint_parents_are_checked_whatever_the_cadence(self):
        self.days('2026-11-02')
        self.note('calendar/days/2026-11-02.md', 'up: [[Sprint 42]]')
        vault = self.vault(calendar={'cadence': []})
        self.assertEqual([g['type'] for g in self.gaps(vault, date(2026, 11, 2))],
                         ['sprint-note-missing'])


class TestCalendarAbsences(TempRepo):
    """Leave is declared, not backfilled: a declared absence is not a working day, and
    the report says what it removed so the check is seen to narrow, not weaken."""

    AWAY = {'from': '2026-11-03', 'to': '2026-11-05', 'why': 'on leave'}

    def setUp(self):
        super().setUp()
        for iso in ('2026-11-02', '2026-11-06'):
            self.note(f'calendar/days/{iso}.md', f'# {iso}')

    def test_days_inside_an_absence_are_not_gaps(self):
        vault = self.vault(calendar={'absences': [self.AWAY]})
        self.assertEqual(cg.collect(False, True, vault, on=date(2026, 11, 6)), [])

    def test_without_the_absence_they_are(self):
        gaps = cg.collect(False, True, self.vault(), on=date(2026, 11, 6))
        self.assertEqual({g['item'] for g in gaps}, {'2026-11-03', '2026-11-04', '2026-11-05'})

    def test_the_report_names_each_range_and_what_it_removed(self):
        vault = self.vault(calendar={'absences': [self.AWAY]})
        report = cg.format_report([], 2, cg.code_layout(vault), vault)
        self.assertIn('Calendar absences honoured', report)
        self.assertIn('2026-11-03 → 2026-11-05 — 3 working day(s) skipped · on leave', report)

    def test_the_report_names_absences_alongside_gaps_too(self):
        vault = self.vault(calendar={'absences': [self.AWAY]})
        gap = [{'type': 'x', 'item': 'y', 'severity': 'low', 'detail': 'd'}]
        self.assertIn('Calendar absences honoured',
                      cg.format_report(gap, 2, cg.code_layout(vault), vault))

    def test_a_malformed_entry_is_dropped_not_raised(self):
        # A typo must not take the check offline; it shows up as the gaps it failed to hide.
        vault = self.vault(calendar={'absences': [
            {'from': '2026-11-03'}, {'from': 'soon', 'to': '2026-11-05'}, 'oops', self.AWAY]})
        self.assertEqual(len(cg.absences(vault)), 1)
        self.assertEqual(cg.collect(False, True, vault, on=date(2026, 11, 6)), [])

    def test_a_date_written_bare_in_TOML_counts_like_a_quoted_one(self):
        # `from = 2026-11-03` in aios.config.toml reads as a date, not a string.
        import tomllib
        away = tomllib.loads('absences = [{ from = 2026-11-03, to = 2026-11-05, why = "on '
                             'leave" }]')['absences']
        vault = self.vault(calendar={'absences': away})
        self.assertEqual(cg.absences(vault), [(date(2026, 11, 3), date(2026, 11, 5), 'on leave')])
        self.assertEqual(cg.collect(False, True, vault, on=date(2026, 11, 6)), [])

    def test_no_absences_means_no_absence_lines(self):
        vault = self.vault()
        self.assertNotIn('absences', cg.format_report([], 2, cg.code_layout(vault), vault))


class TestCommandLine(TempRepo):
    def test_exit_code_is_one_with_gaps_and_zero_without(self):
        import contextlib
        import io
        vault = self.vault(CODE)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cg.main(['--code'], vault=vault), 0)
        (self.repo / 'packages' / 'shop_cart').mkdir(parents=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cg.main(['--code', '--json'], vault=vault), 1)
        self.assertEqual(json.loads(out.getvalue())['total'], 1)


if __name__ == '__main__':
    unittest.main()
