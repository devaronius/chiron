"""wiki-find — a catalog search that matches what a row is about, not what it links to.

Measured in a consumer vault, grepping the raw catalog matched 21 of 34 rows only through
`related` or `sources`, and it could not show how long a note was before an agent opened
it whole.
"""
from __future__ import annotations

import contextlib
import io
import json
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault import wiki_find as wf  # noqa: E402
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault  # noqa: E402


class WikiFindCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        repo = pathlib.Path(self.tmp.name)
        self.vault = Vault(DEFAULT_CONFIG, repo_root=repo, aios_dir=repo / 'aiOS')
        self.wiki = self.vault.wiki
        self.wiki.mkdir(parents=True)

    def row(self, note_id: str, type_: str = 'concept', lines: int = 3, **fields) -> None:
        folder = {'concept': 'concepts', 'entity': 'entities',
                  'topic': 'topics', 'project': 'projects'}[type_]
        path = self.wiki / folder / f'{note_id}.md'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('line\n' * lines, encoding='utf-8')
        record = {'id': note_id, 'type': type_, 'path': f'{folder}/{note_id}.md',
                  'title': fields.get('title', note_id), 'desc': fields.get('desc', ''),
                  'sources': fields.get('sources', []), 'related': fields.get('related', []),
                  'aliases': fields.get('aliases', [])}
        with (self.wiki / 'wiki.catalog.jsonl').open('a', encoding='utf-8') as fh:
            fh.write(json.dumps(record) + '\n')

    def run_cli(self, *argv: str) -> tuple[int, str]:
        code, out, _ = self.run_cli_with_stderr(*argv)
        return code, out

    def run_cli_with_stderr(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = wf.main(list(argv), vault=self.vault)
        return code, out.getvalue(), err.getvalue()


class GivenRowsThatMentionTheTermInDifferentFields(WikiFindCase):
    def setUp(self):
        super().setUp()
        self.row('connectivity', title='Connectivity', desc='No connectivity service here.')
        self.row('by-related', related=['connectivity'])
        self.row('by-source', sources=['connectivity'])
        self.row('by-alias', aliases=['Connectivity check'])
        self.row('by-desc', desc='Mentions CONNECTIVITY in passing.')

    def test_when_searched_then_only_id_title_alias_and_desc_hits_print(self):
        code, out = self.run_cli('connectivity')
        self.assertEqual(code, 0)
        self.assertEqual([line.split(' · ')[0] for line in out.splitlines()],
                         ['connectivity', 'by-alias', 'by-desc'])

    # Two of five observed lookups passed `-i`, were refused, and paid a whole turn to
    # retry. The search is already case-insensitive, so `-i` is accepted and changes nothing.
    def test_when_searched_with_dash_i_then_it_prints_the_same_hits(self):
        self.assertEqual(self.run_cli('-i', 'connectivity'), self.run_cli('connectivity'))


class GivenHitsOfEveryType(WikiFindCase):
    def setUp(self):
        super().setUp()
        self.row('auth-topic', type_='topic')
        self.row('auth-project', type_='project')
        self.row('auth-entity', type_='entity')
        self.row('auth-concept', type_='concept')

    def test_when_searched_then_concepts_and_entities_come_first_and_topic_hubs_last(self):
        _, out = self.run_cli('auth')
        self.assertEqual([line.split(' · ')[0] for line in out.splitlines()],
                         ['auth-concept', 'auth-entity', 'auth-project', 'auth-topic'])


class GivenOneHit(WikiFindCase):
    def setUp(self):
        super().setUp()
        self.row('onboarding', lines=42, title='User onboarding', desc='d' * 200)

    def test_when_searched_then_its_line_shows_type_path_line_count_title_and_a_cut_desc(self):
        _, out = self.run_cli('onboarding')
        self.assertEqual(out, 'onboarding · concept · concepts/onboarding.md · 42 lines · '
                              'User onboarding — ' + 'd' * 140 + '\n')


class GivenNoRowMatches(WikiFindCase):
    def setUp(self):
        super().setUp()
        self.row('connectivity')

    # A silent empty result left the agent guessing what was searched, and it spent a turn on it.
    def test_when_searched_then_stdout_is_empty_stderr_names_what_was_searched_and_it_exits_1(self):
        self.assertEqual(self.run_cli_with_stderr('pagination'), (
            1, '', "no match for 'pagination' in id, title, aliases or desc (case-insensitive)\n"))


class GivenNoCatalog(WikiFindCase):
    # A traceback named neither the file nor the fix; wiki-sync says the same of a missing vault.
    def test_when_searched_then_it_exits_naming_the_missing_catalog(self):
        with self.assertRaises(SystemExit) as caught:
            self.run_cli('anything')
        self.assertEqual(caught.exception.code,
                         f"wiki catalog not found at {self.wiki / 'wiki.catalog.jsonl'}")


if __name__ == '__main__':
    unittest.main()
