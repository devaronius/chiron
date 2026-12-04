#!/usr/bin/env python3
"""The worked example must keep obeying the house rules it teaches, and the SVG c4svg
writes must stay well-formed whatever text a label carries."""
from __future__ import annotations

import pathlib
import sys
import unittest
import xml.etree.ElementTree as ET

SKILL = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL))

import example_shop  # noqa: E402
from c4svg import Svg  # noqa: E402

NS = '{http://www.w3.org/2000/svg}'
LEVELS = (example_shop.level1, example_shop.level2, example_shop.level3)


def parse(div: str) -> ET.Element:
    return ET.fromstring(div.removeprefix('<div class="c4-diagram">\n').removesuffix('\n</div>'))


def externals(root: ET.Element) -> set[str]:
    """The names of the external boxes: the bold text just above an `[…, external]` tag."""
    texts = [t.text or '' for t in root.iter(f'{NS}text')]
    return {texts[i - 1] for i, t in enumerate(texts) if t.endswith(', external]')}


class TestWorkedExample(unittest.TestCase):

    def test_every_level_is_well_formed_svg(self):
        # Given each level the worked example draws
        for level in LEVELS:
            # When it is parsed as XML, then it parses
            with self.subTest(level=level.__name__):
                parse(level())

    def test_every_external_on_a_lower_level_is_on_level_one(self):
        # Given the externals each level draws
        context = externals(parse(example_shop.level1()))
        for level in LEVELS[1:]:
            # Then zooming in adds no new neighbour outside the boundary
            with self.subTest(level=level.__name__):
                self.assertLessEqual(externals(parse(level())), context)

    def test_the_example_writes_three_files(self):
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as out:
            subprocess.run([sys.executable, '-I', str(SKILL / 'example_shop.py'), out], check=True)
            self.assertEqual(sorted(p.name for p in pathlib.Path(out).iterdir()),
                             ['l1.svg.html', 'l2.svg.html', 'l3.svg.html'])


class TestLegend(unittest.TestCase):

    def swatches(self, level) -> set[str]:
        texts = [t.text or '' for t in parse(level()).iter(f'{NS}text')]
        return {t for t in texts if t in ('person', 'external', 'designed')}

    def test_the_key_explains_only_the_kinds_a_level_draws(self):
        # Level 2 draws no designed box (only a designed line), level 3 no person
        self.assertEqual(self.swatches(example_shop.level2), {'person', 'external'})
        self.assertEqual(self.swatches(example_shop.level3), {'external', 'designed'})


class TestEscaping(unittest.TestCase):

    def test_a_label_with_quotes_and_ampersands_stays_well_formed(self):
        # Given a diagram whose accessible label holds a quote and an ampersand
        s = Svg('t1', 100, 100, 'Links "and" installs & more')
        s.box(0, 0, 50, 50, 'A & B', 'Software System', ['say "hi"'], 'ext')
        # When it is parsed, then it parses and keeps the label's text
        root = parse(s.done())
        self.assertEqual(root.get('aria-label'), 'Links "and" installs & more')


if __name__ == '__main__':
    unittest.main()
