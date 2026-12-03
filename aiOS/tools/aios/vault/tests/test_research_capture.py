"""research-capture's per-note gate: the [DOC-KIND] rule and the folder vocabulary.

`check` is what the Stop hook runs on every touched note, so the kind rule has to live
here as well as in vault-lint — otherwise filing a note into atlas/documents/ without a
kind would pass the turn and only surface on the next full lint.
"""
from __future__ import annotations

import contextlib
import io
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault import research_capture as capture  # noqa: E402
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault  # noqa: E402

BODY = 'A body long enough to pass the empty-note check, and then some more.\n'


class TestCheckDocumentKind(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        repo = pathlib.Path(self._dir.name)
        self.vault = Vault(DEFAULT_CONFIG, repo_root=repo, aios_dir=repo / 'aiOS')

    def write(self, relative: str, extra: str = '') -> pathlib.Path:
        path = self.vault.source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'---\nup: []\nrelated: []\ncreated: 2026-09-29\n{extra}---\n\n{BODY}')
        return path

    def kind_issues(self, path: pathlib.Path) -> list:
        return [i for i in capture.check_note_ready(path, self.vault) if i.startswith('[DOC-KIND]')]

    def test_a_document_without_a_kind_is_not_ready(self):
        self.assertEqual(len(self.kind_issues(self.write('atlas/documents/corax.md'))), 1)

    def test_a_document_with_an_allowed_kind_is_ready(self):
        path = self.write('atlas/documents/corax.md', 'kind: external\n')
        self.assertEqual(capture.check_note_ready(path, self.vault), [])

    def test_a_kind_outside_the_list_is_not_ready(self):
        path = self.write('atlas/documents/a.md', 'kind: guide\n')
        self.assertIn('`kind: guide` is not allowed', self.kind_issues(path)[0])

    def test_other_folders_need_no_kind(self):
        self.assertEqual(self.kind_issues(self.write('atlas/config/a.md')), [])
        self.assertEqual(self.kind_issues(self.write('+/b.md')), [])

    def concept_issues(self, path: pathlib.Path) -> list:
        return [i for i in capture.check_note_ready(path, self.vault) if i.startswith('[CONCEPT-KIND]')]

    def test_a_concept_without_a_kind_is_not_ready(self):
        self.assertEqual(len(self.concept_issues(self.write('atlas/concepts/stop.md'))), 1)

    def test_a_concept_with_a_kind_is_ready(self):
        path = self.write('atlas/concepts/stop.md', 'kind: domain\n')
        self.assertEqual(capture.check_note_ready(path, self.vault), [])

    def test_open_item_needs_no_kind(self):
        self.assertEqual(self.concept_issues(self.write('atlas/concepts/open_item.md')), [])


class TestSuggestVocabulary(unittest.TestCase):
    """The generic words that used to route design notes into documents/."""

    def best(self, text: str) -> str:
        return next(iter(capture.suggest_location(text)))

    def test_architecture_and_structure_point_at_concepts(self):
        self.assertEqual(self.best('the offline architecture and its structure'),
                         'atlas/concepts')

    def test_an_external_vendor_points_at_documents(self):
        self.assertEqual(self.best('an external system from a third party vendor'),
                         'atlas/documents')

    def test_a_dated_upgrade_check_points_at_research(self):
        self.assertEqual(
            self.best('does bumping the sdk force an upgrade? bottom line: nothing changes'),
            'calendar/research')

    def test_generic_guide_words_no_longer_score_documents(self):
        scores = capture.suggest_location('a guide to the build setup')
        self.assertNotIn('atlas/documents', scores)


class TestCheckResearchAuthor(unittest.TestCase):
    """The Stop hook's gate carries the author rule too, so a research note filed
    without one fails the turn rather than the next full lint."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        repo = pathlib.Path(self._dir.name)
        self.vault = Vault(DEFAULT_CONFIG, repo_root=repo, aios_dir=repo / 'aiOS')

    def write(self, relative: str, extra: str = '') -> pathlib.Path:
        path = self.vault.source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'---\nup: []\nrelated: []\ncreated: 2026-09-29\n{extra}---\n\n{BODY}')
        return path

    def author_issues(self, path: pathlib.Path) -> list:
        return [i for i in capture.check_note_ready(path, self.vault)
                if i.startswith('[RESEARCH-AUTHOR]')]

    def test_a_research_note_without_an_author_is_not_ready(self):
        self.assertEqual(len(self.author_issues(self.write('calendar/research/x.md'))), 1)

    def test_a_research_note_with_an_author_is_ready(self):
        path = self.write('calendar/research/x.md', 'author: "Ann Bee"\n')
        self.assertEqual(self.author_issues(path), [])

    def test_other_folders_need_no_author(self):
        self.assertEqual(self.author_issues(self.write('atlas/config/a.md')), [])


class TestExistingTerm(unittest.TestCase):
    """`exists` finds a note by the term a person would type, once per note."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        repo = pathlib.Path(self._dir.name)
        self.vault = Vault(DEFAULT_CONFIG, repo_root=repo, aios_dir=repo / 'aiOS')

    def write(self, relative: str, body: str, aliases: str = '') -> None:
        path = self.vault.source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        extra = f'aliases: {aliases}\n' if aliases else ''
        path.write_text(f'---\nup: []\n{extra}---\n\n{body}\n', encoding='utf-8')

    # Vault basenames are snake_case, so exact equality only ever fired for the
    # literal filename — never for the term a person types.
    def test_a_spaced_or_hyphenated_term_matches_a_snake_case_basename(self):
        self.write('atlas/concepts/person_identity.md', 'No heading here.')
        for term in ('person identity', 'person-identity', 'Person_Identity'):
            self.assertEqual(capture.check_existing_term(term, self.vault),
                             ['atlas/concepts/person_identity.md (basename match)'], term)

    def test_a_note_hit_on_several_axes_is_one_line_naming_each(self):
        self.write('atlas/concepts/retry_budget.md', '# Retry budget — three attempts',
                   aliases='["retry budget"]')
        self.assertEqual(capture.check_existing_term('retry budget', self.vault), [
            "atlas/concepts/retry_budget.md (basename match; "
            "title match: 'Retry budget — three attempts'; alias match: 'retry budget')"])

    def test_title_and_alias_stay_substring_matches(self):
        self.write('atlas/concepts/person_identity.md', '# Person identity — what personRefId is')
        self.assertEqual(len(capture.check_existing_term('personRefId', self.vault)), 1)

    def test_the_cli_counts_notes_not_axes(self):
        self.write('atlas/concepts/retry_budget.md', '# Retry budget', aliases='["retry budget"]')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = capture.main(['exists', 'retry budget'], vault=self.vault)
        self.assertEqual(code, 0)
        self.assertIn("Found 1 match(es) for 'retry budget'", out.getvalue())


class TestSuggestCaptureKeywords(unittest.TestCase):
    """`captureKeywords` extends the shipped taxonomy for the configured vault only."""

    def test_configured_words_extend_a_folder_without_touching_the_shipped_list(self):
        taxonomy = capture.build_taxonomy({'atlas/concepts': ['widget']})
        self.assertIn('widget', taxonomy['atlas/concepts'])
        self.assertIn('architecture', taxonomy['atlas/concepts'])
        self.assertNotIn('widget', capture.TAXONOMY['atlas/concepts'])
        self.assertEqual(next(iter(capture.suggest_location('a widget', taxonomy))),
                         'atlas/concepts')


if __name__ == '__main__':
    unittest.main()
