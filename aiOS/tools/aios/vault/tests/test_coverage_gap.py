"""coverage-gap's config wiring and its blind-spot reporting.

Both exist because of the same failure. `kanban-sync.py` reconciled a board this repo
never had, from three call sites, for months — nothing flagged it, because a check that
finds no input reports success. The audit that followed found the same shape in this
script: aios.config.json declared `apiClassMarker`, `sourceExt` and friends while the
script carried its own hardcoded copies, so the config was dead and could not have
changed anything.
"""
from __future__ import annotations

import json
import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.core.config import CONFIG_PATH  # noqa: E402
from aios.vault import coverage_gap as cg  # noqa: E402
from aios.vault.vault_lib import Vault  # noqa: E402

CONFIG = json.loads(CONFIG_PATH.read_text(encoding='utf-8'))
CODE = CONFIG['code']
# This repo's code layout, as the entry script derives it.
LAYOUT = cg.code_layout(Vault.default())


class TestConfigIsLive(unittest.TestCase):
    """Every key under `code` must reach the code layout. A config key that cannot
    change behaviour is worse than none, because it reads as though it can."""

    def test_every_config_key_drives_a_constant(self):
        self.assertEqual(LAYOUT['source_ext'], CODE['sourceExt'])
        self.assertEqual(LAYOUT['test_suffix'], CODE['testSuffix'])
        self.assertEqual(LAYOUT['api_class_marker'], CODE['apiClassMarker'])
        self.assertEqual(LAYOUT['feature_dir'], CODE['featureDir'])
        self.assertEqual(LAYOUT['app_note_suffix'], CODE['appNoteSuffix'])
        self.assertEqual(LAYOUT['modules_dir'].name, CODE['packageDir'])
        self.assertEqual(LAYOUT['apps_dir'].name, CODE['appDir'])

    def test_no_orphan_keys(self):
        # If a key is added to the config it must be consumed, or this fails and the
        # next reader learns it is decorative before trusting it.
        expected = {'packageDir', 'appDir', 'featureDir', 'sourceExt',
                    'testSuffix', 'apiClassMarker', 'appNoteSuffix'}
        self.assertEqual(set(CODE), expected)


class TestBlindSpotReporting(unittest.TestCase):
    def test_a_marker_matching_nothing_is_reported(self):
        lines = cg.vacuous_lines(LAYOUT)
        if not lines:
            self.skipTest('every detector matched something in this repo')
        self.assertIn('matched nothing', lines[0])

    def test_blind_spots_appear_in_a_complete_report(self):
        report = cg.format_report([], note_count=1, code=LAYOUT)
        self.assertIn('Health: COMPLETE', report)
        for line in cg.vacuous_lines(LAYOUT):
            self.assertIn(line, report)

    def test_blind_spots_appear_alongside_real_gaps_too(self):
        gap = [{'type': 'x', 'item': 'y', 'severity': 'high', 'detail': 'd'}]
        report = cg.format_report(gap, note_count=1, code=LAYOUT)
        self.assertIn('NEEDS ATTENTION', report)
        for line in cg.vacuous_lines(LAYOUT):
            self.assertIn(line, report)

    def test_an_empty_marker_is_not_reported_as_blind(self):
        # An empty marker means "this project has no such pattern", which is a
        # statement, not an oversight.
        layout = {**LAYOUT, 'api_class_marker': ''}
        self.assertFalse(any('apiClassMarker' in l for l in cg.vacuous_lines(layout)))


if __name__ == '__main__':
    unittest.main()


class TestStalePackageNotes(unittest.TestCase):
    """A note named like a package is not an entity note for one.

    `check_packages` matched `cca_[a-z_]+` against every basename in the vault, so two
    research notes that happen to start `cca_` (`cca_prototype_handover`, a handover
    under `calendar/research/`) were reported as entity notes for absent packages.
    """

    def stale(self, names, entity_names):
        return {g['item'] for g in cg.check_packages(names, entity_names, code=LAYOUT)
                if g['type'] == 'note-stale-package'}

    def test_a_cca_named_note_outside_the_entity_folders_is_not_stale(self):
        names = {'cca_prototype_handover'}
        self.assertEqual(self.stale(names, entity_names=set()), set())

    def test_an_entity_note_for_an_absent_package_is_still_reported(self):
        names = {'cca_long_gone'}
        self.assertEqual(self.stale(names, entity_names={'cca_long_gone'}), {'cca_long_gone'})
