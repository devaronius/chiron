"""Config — the one loader for aios.config.json, strict unless given defaults."""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.core.config import AIOS_DIR, CONFIG_PATH, REPO_ROOT, Config  # noqa: E402


class GivenAReadableConfigFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = pathlib.Path(self.tmp.name, 'aios.config.json')
        self.path.write_text(json.dumps({'a': 1, 'nested': {'b': 2}}), encoding='utf-8')

    def test_when_loaded_strictly_then_it_holds_the_file_and_its_path(self):
        config = Config.load(self.path)
        self.assertEqual(dict(config), {'a': 1, 'nested': {'b': 2}})
        self.assertEqual(config.path, self.path)

    def test_when_loaded_with_defaults_then_file_keys_win_and_other_defaults_stay(self):
        config = Config.load(self.path, defaults={'a': 0, 'c': 3})
        self.assertEqual(dict(config), {'a': 1, 'nested': {'b': 2}, 'c': 3})

    def test_when_loaded_with_defaults_then_the_defaults_mapping_is_untouched(self):
        defaults = {'a': 0}
        Config.load(self.path, defaults=defaults)
        self.assertEqual(defaults, {'a': 0})


class GivenNoUsableConfigFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.missing = pathlib.Path(self.tmp.name, 'absent.json')
        self.broken = pathlib.Path(self.tmp.name, 'broken.json')
        self.broken.write_text('{not json', encoding='utf-8')

    def test_when_a_missing_file_is_loaded_strictly_then_it_raises(self):
        with self.assertRaises(OSError):
            Config.load(self.missing)

    def test_when_a_malformed_file_is_loaded_strictly_then_it_raises(self):
        with self.assertRaises(json.JSONDecodeError):
            Config.load(self.broken)

    def test_when_a_missing_file_is_loaded_with_defaults_then_it_is_the_defaults(self):
        self.assertEqual(dict(Config.load(self.missing, defaults={'a': 0})), {'a': 0})

    def test_when_a_malformed_file_is_loaded_with_defaults_then_it_is_the_defaults(self):
        self.assertEqual(dict(Config.load(self.broken, defaults={'a': 0})), {'a': 0})


class GivenTheRepository(unittest.TestCase):
    def test_when_the_default_path_is_derived_then_it_is_the_repos_aios_config(self):
        self.assertEqual(CONFIG_PATH.relative_to(CONFIG_PATH.parents[1]).as_posix(),
                         'aiOS/aios.config.json')
        self.assertEqual(CONFIG_PATH, AIOS_DIR / 'aios.config.json')
        self.assertEqual(AIOS_DIR.parent, REPO_ROOT)

    def test_when_loaded_without_a_path_then_it_reads_the_default_path(self):
        # chiron's own source tree carries the config only as a seed, so this cannot
        # assert on an installed config's contents — only that the default is the path.
        self.assertEqual(Config.load(defaults={}).path, CONFIG_PATH)


if __name__ == '__main__':
    unittest.main()
