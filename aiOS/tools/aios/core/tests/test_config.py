"""Config — the one loader for aios.config.toml, strict unless given defaults."""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.core.config import CONFIG_PATH, Config, config_path  # noqa: E402


class GivenAReadableConfigFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = pathlib.Path(self.tmp.name, 'aios.config.toml')
        self.path.write_text('a = 1\n[nested]\nb = 2\n', encoding='utf-8')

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
        self.missing = pathlib.Path(self.tmp.name, 'absent.toml')
        self.broken = pathlib.Path(self.tmp.name, 'broken.toml')
        self.broken.write_text('a = [unclosed', encoding='utf-8')

    def test_when_a_missing_file_is_loaded_strictly_then_it_raises(self):
        with self.assertRaises(OSError):
            Config.load(self.missing)

    def test_when_a_malformed_file_is_loaded_strictly_then_it_raises(self):
        with self.assertRaises(ValueError):          # tomllib.TOMLDecodeError
            Config.load(self.broken)

    def test_when_a_missing_file_is_loaded_with_defaults_then_it_is_the_defaults(self):
        self.assertEqual(dict(Config.load(self.missing, defaults={'a': 0})), {'a': 0})

    def test_when_a_malformed_file_is_loaded_with_defaults_then_it_is_the_defaults(self):
        self.assertEqual(dict(Config.load(self.broken, defaults={'a': 0})), {'a': 0})


class GivenAJsonConfigFromBefore400(unittest.TestCase):
    """A vault whose JSON config the upgrade could not convert keeps running on it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.aios = pathlib.Path(self.tmp.name)
        self.legacy = self.aios / 'aios.config.json'
        self.legacy.write_text(json.dumps({'a': None, 'b': [1]}), encoding='utf-8')

    def test_when_there_is_no_toml_then_the_json_is_the_config(self):
        self.assertEqual(config_path(self.aios), self.legacy)
        self.assertEqual(dict(Config.load(self.legacy)), {'a': None, 'b': [1]})

    def test_when_both_exist_then_the_toml_wins(self):
        toml = self.aios / 'aios.config.toml'
        toml.write_text('a = 2\n', encoding='utf-8')
        self.assertEqual(config_path(self.aios), toml)

    def test_when_neither_exists_then_the_toml_is_named(self):
        self.legacy.unlink()
        self.assertEqual(config_path(self.aios).name, 'aios.config.toml')

    def test_when_the_json_is_malformed_then_it_raises_a_ValueError_too(self):
        self.legacy.write_text('{not json', encoding='utf-8')
        with self.assertRaises(ValueError):
            Config.load(self.legacy)


class GivenTheRepository(unittest.TestCase):
    def test_when_the_default_path_is_read_then_it_is_the_repos_aios_config(self):
        self.assertEqual(CONFIG_PATH.relative_to(CONFIG_PATH.parents[1]).as_posix(),
                         'aiOS/aios.config.toml')
        # Read with defaults: chiron's own source tree carries the config only as a seed,
        # and an installed vault may run on defaults alone.
        self.assertEqual(Config.load(defaults={'probe': 1}).path, config_path())


if __name__ == '__main__':
    unittest.main()
