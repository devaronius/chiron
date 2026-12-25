"""Characterisation of wiki-sync's report — pinned before the aios move.

wiki-sync had no test at all, so "behaviour-neutral" could not be checked for it.
These tests pin the report it prints and the exit code it returns for each drift
state, over a throwaway vault. They were written against the pre-move script and
pass unchanged against `aios.vault.wiki_sync` — only the setup changed, from
patching module globals to passing a Vault.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault import wiki_sync as ws  # noqa: E402
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault  # noqa: E402


class WikiSyncCase(unittest.TestCase):
    """A docs/ root with vault/ and wiki/ in a temp dir, and a Vault over it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        repo = pathlib.Path(self.tmp.name)
        self.vault = Vault(DEFAULT_CONFIG, repo_root=repo, aios_dir=repo / 'aiOS')
        self.vault_dir = self.vault.source
        self.wiki = self.vault.wiki
        (self.vault_dir / 'atlas').mkdir(parents=True)
        (self.wiki / 'concepts').mkdir(parents=True)

    def source(self, rel: str, updated: str = '2026-10-01', body: str = 'body') -> None:
        path = self.vault_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'---\nupdated: {updated}\n---\n{body}\n', encoding='utf-8')

    def note(self, note_id: str, sources: list[str], updated: str = '2026-10-01') -> None:
        (self.wiki / 'concepts' / f'{note_id}.md').write_text(
            f'---\nupdated: {updated}\n---\n# {note_id}\n', encoding='utf-8')
        with (self.wiki / 'wiki.catalog.jsonl').open('a', encoding='utf-8') as fh:
            fh.write(json.dumps({'id': note_id, 'sources': sources}) + '\n')

    def run_cli(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = ws.main(list(argv), vault=self.vault)
        return code, out.getvalue().replace(str(self.vault_dir), '<VAULT>')

    def baseline(self) -> None:
        # --force: these fixtures re-baseline on purpose, uncited sources and all. The
        # refusal it bypasses is pinned in GivenAnUpdateOverUncompiledSources.
        with contextlib.redirect_stdout(io.StringIO()):
            ws.main(['--update', '--force'], vault=self.vault)

    def manifest_files(self) -> list[str]:
        return sorted(json.loads((self.wiki / '.wiki-sync.json').read_text())['files'])


class GivenNoManifestYet(WikiSyncCase):
    def setUp(self):
        super().setUp()
        self.source('atlas/a.md')

    def test_when_checked_then_it_asks_for_a_baseline_and_exits_0(self):
        code, out = self.run_cli()
        self.assertEqual(code, 0)
        self.assertEqual(out, (
            'Wiki ↔ vault sync   (<VAULT>)\n\n'
            "⚠ No manifest yet — 'NEW/CHANGED/DELETED' can't be computed.\n"
            '  Run with `--update` to create the baseline.\n\n'
            '• UNCOVERED (no wiki note cites this source) (1)\n'
            '  atlas/a.md\n\n'
            '\nSummary: 1 new, 0 changed, 0 deleted, 1 uncovered.'
            '  Run with --update after reconciling the wiki.\n'))

    # The first run is exempt from the --update guard: atlas/a.md is cited by no note,
    # and there is nothing yet to baseline against.
    def test_when_updated_then_the_manifest_holds_every_source(self):
        code, out = self.run_cli('--update')
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith('✓ Snapshotted 1 source files → '))
        manifest = json.loads((self.wiki / '.wiki-sync.json').read_text())
        self.assertEqual(sorted(manifest), ['files', 'generated'])
        self.assertEqual(sorted(manifest['files']), ['atlas/a.md'])
        self.assertEqual(sorted(manifest['files']['atlas/a.md']), ['sha256', 'size'])


class GivenAWikiInSync(WikiSyncCase):
    def setUp(self):
        super().setUp()
        self.source('atlas/a.md')
        self.note('a-note', ['a'])
        self.baseline()

    def test_when_checked_then_it_reports_in_sync_and_exits_0(self):
        code, out = self.run_cli()
        self.assertEqual(code, 0)
        self.assertEqual(out, (
            'Wiki ↔ vault sync   (<VAULT>)\n\n'
            '  unchanged: 1\n'
            '\nSummary: 0 new, 0 changed, 0 deleted, 0 uncovered.  Wiki is in sync.\n'))

    def test_when_checked_quietly_then_only_the_summary_prints(self):
        self.assertEqual(self.run_cli('--quiet'), (
            0, '\nSummary: 0 new, 0 changed, 0 deleted, 0 uncovered.  Wiki is in sync.\n'))

    def test_when_a_flag_is_abbreviated_then_argparse_refuses_it(self):
        with self.assertRaises(SystemExit) as caught, \
                contextlib.redirect_stderr(io.StringIO()):
            self.run_cli('--up')
        self.assertEqual(caught.exception.code, 2)


class GivenEveryKindOfDrift(WikiSyncCase):
    def setUp(self):
        super().setUp()
        self.source('atlas/changed.md', updated='2026-10-01')
        self.source('atlas/gone.md')
        self.note('changed-note', ['changed'], updated='2026-10-01')
        self.note('gone-note', ['gone.md'])
        self.baseline()
        self.source('atlas/changed.md', updated='2026-10-05', body='edited')
        (self.vault_dir / 'atlas' / 'gone.md').unlink()
        self.source('atlas/fresh.md')

    def test_when_checked_then_each_bucket_and_the_unreconciled_note_print_and_it_exits_1(self):
        code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertEqual(out, (
            'Wiki ↔ vault sync   (<VAULT>)\n\n'
            '＋ NEW (needs a wiki note) (1)\n'
            '  atlas/fresh.md\n\n'
            '～ CHANGED (wiki note may be stale) (1)\n'
            '  atlas/changed.md\n'
            '      affects: changed-note\n\n'
            '－ DELETED (wiki note orphaned) (1)\n'
            '  atlas/gone.md\n'
            '      affects: gone-note\n\n'
            '• UNCOVERED (no wiki note cites this source) (1)\n'
            '  atlas/fresh.md\n\n'
            '✗ NOT RECONCILED (1)\n'
            '  atlas/changed.md\n'
            '      changed-note (updated 2026-10-01 < source 2026-10-05)\n'
            '  The source moved and its summary did not. Re-read the note end to end before'
            ' --update, or the rest of it is baselined as current.\n\n'
            '  unchanged: 0\n'
            '\nSummary: 1 new, 1 changed, 1 deleted, 1 uncovered, ⚠ 1 NOT RECONCILED.'
            '  Run with --update after reconciling the wiki.\n'))

    def test_when_the_compiled_note_is_bumped_then_it_is_no_longer_unreconciled(self):
        (self.wiki / 'concepts' / 'changed-note.md').write_text(
            '---\nupdated: 2026-10-05\n---\n# note\n', encoding='utf-8')
        code, out = self.run_cli('--quiet')
        self.assertEqual(code, 1)
        self.assertEqual(out, '\nSummary: 1 new, 1 changed, 1 deleted, 1 uncovered.'
                              '  Run with --update after reconciling the wiki.\n')


class GivenAWikiNoteOverTheSizeLimit(WikiSyncCase):
    # A note read whole to answer one question is the cost: measured in a consumer vault,
    # 12.507 characters read for a 1.224-character answer.
    def setUp(self):
        super().setUp()
        self.source('atlas/a.md')
        self.note('long-note', ['a'])
        self.note('limit-note', ['a'])
        long_text = (self.wiki / 'concepts' / 'long-note.md').read_text(encoding='utf-8')
        (self.wiki / 'concepts' / 'long-note.md').write_text(
            long_text + 'x' * (8001 - len(long_text)), encoding='utf-8')
        limit_text = (self.wiki / 'concepts' / 'limit-note.md').read_text(encoding='utf-8')
        (self.wiki / 'concepts' / 'limit-note.md').write_text(
            limit_text + 'x' * (8000 - len(limit_text)), encoding='utf-8')
        self.baseline()

    def test_when_checked_then_only_the_note_over_the_limit_is_listed_and_it_still_exits_0(self):
        code, out = self.run_cli()
        self.assertEqual(code, 0)
        self.assertEqual(out, (
            'Wiki ↔ vault sync   (<VAULT>)\n\n'
            '⚠ LONG (wiki note over 8000 characters: split it) (1)\n'
            '  concepts/long-note.md  8001\n\n'
            '  unchanged: 1\n'
            '\nSummary: 0 new, 0 changed, 0 deleted, 0 uncovered, ⚠ 1 long.'
            '  Wiki is in sync.\n'))

    def test_when_checked_quietly_then_the_summary_still_counts_it(self):
        self.assertEqual(self.run_cli('--quiet'), (
            0, '\nSummary: 0 new, 0 changed, 0 deleted, 0 uncovered, ⚠ 1 long.'
               '  Wiki is in sync.\n'))

    # The librarian reads vault-report, which recomputes wiki-sync's buckets rather than
    # printing its output, so a note wiki-sync flags is invisible to it unless listed here.
    def test_when_the_vault_report_renders_the_wiki_section_then_it_lists_the_note_to_split(self):
        from aios.vault import vault_report
        lines, counts = vault_report.render_wiki(ws, self.vault)
        self.assertIn('### LONG — over 8000 characters, split it (1)', lines)
        self.assertIn('- `concepts/long-note.md` — 8001 characters', lines)
        self.assertNotIn('- `concepts/limit-note.md` — 8000 characters', lines)
        self.assertEqual(counts, {'new': 0, 'changed': 0, 'deleted': 0, 'uncovered': 0,
                                  'lost': 0})


class GivenAWikiPageThatLostItsText(WikiSyncCase):
    """The buckets compare sources, so an emptied page read "in sync" (#169)."""

    def setUp(self):
        super().setUp()
        self.source('atlas/a.md')
        self.note('a-note', ['a'])
        self.baseline()
        self.page = self.wiki / 'concepts' / 'a-note.md'

    def row(self, **fields) -> None:
        (self.wiki / 'wiki.catalog.jsonl').write_text(
            json.dumps({'id': 'a-note', 'sources': ['a'], **fields}) + '\n', encoding='utf-8')

    def test_when_the_page_is_empty_then_it_is_lost_and_the_check_fails(self):
        for text in ('', ' \n\n', '---\nupdated: 2026-10-05\n---\n', '---\nup: x\n---',
                     '---\nup: [[a', '---\n---\n', '---\nup: x\n--- \n', '\ufeff',
                     '\ufeff---\nup: x\n---\n', '--- \nup: x\n---\n'):
            self.page.write_text(text, encoding='utf-8')
            with self.subTest(text=text):
                self.assertEqual(self.run_cli(), (1, (
                    'Wiki ↔ vault sync   (<VAULT>)\n\n'
                    '  unchanged: 1\n'
                    '\n✗ LOST (wiki page with no text: restore or recompile it) (1)\n'
                    '  concepts/a-note.md  no body\n'
                    '\nSummary: 0 new, 0 changed, 0 deleted, 0 uncovered, ✗ 1 LOST.'
                    '  Restore the LOST pages.\n')))

    def test_when_the_page_holds_text_then_it_is_not_lost(self):
        for text in ('text', '---\nup: x\n---\ntext', '\ufeff---\nup: x\n---\n\ntext\n',
                     '---\nup: x\n---\n---\ntext', '---\nup: x\n---\ntext\n---\n',
                     '---\nup: x\n--- \ntext'):
            self.page.write_text(text, encoding='utf-8')
            with self.subTest(text=text):
                self.assertEqual(self.run_cli('--quiet')[0], 0)

    def test_when_an_empty_page_has_no_catalog_row_then_it_is_lost_too(self):
        (self.wiki / 'index.md').write_text('', encoding='utf-8')
        code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn('  index.md  no body\n', out)

    def test_when_the_page_a_row_names_is_missing_then_it_is_lost(self):
        self.page.unlink()
        for fields, named in (({'path': 'concepts/a-note.md'}, 'concepts/a-note.md'),
                              ({}, 'a-note.md')):
            self.row(**fields)
            with self.subTest(fields=fields):
                code, out = self.run_cli()
                self.assertEqual(code, 1)
                self.assertIn(f'  {named}  missing, but the catalog row `a-note` names it\n', out)

    def test_when_the_page_a_row_names_is_there_then_it_is_in_sync(self):
        self.row(path='concepts/a-note.md')
        self.assertEqual(self.run_cli('--quiet'), (
            0, '\nSummary: 0 new, 0 changed, 0 deleted, 0 uncovered.  Wiki is in sync.\n'))

    def test_when_there_is_no_manifest_yet_then_it_still_fails(self):
        (self.wiki / '.wiki-sync.json').unlink()
        self.page.write_text('', encoding='utf-8')
        code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn('  concepts/a-note.md  no body\n', out)

    def test_when_updated_then_it_refuses_unless_forced(self):
        self.page.write_text('', encoding='utf-8')
        code, out = self.run_cli('--update')
        self.assertEqual(code, 1)
        self.assertEqual(out, (
            '✗ Refusing --update: the wiki has pages with no text.\n'
            '  LOST: concepts/a-note.md (no body)\n'
            '  Restore each LOST page, or pass --force to baseline without it.\n'))
        self.assertEqual(self.run_cli('--update', '--force')[0], 0)

    # The librarian reads vault-report, not wiki-sync's own output.
    def test_when_the_vault_report_renders_it_then_it_lists_the_page_and_is_not_in_sync(self):
        from aios.vault import vault_report
        self.page.write_text('', encoding='utf-8')
        lines, counts = vault_report.render_wiki(ws, self.vault)
        self.assertIn('- `concepts/a-note.md` — no body', lines)
        self.assertNotIn('_Wiki is in sync._', lines)
        self.assertEqual(counts['lost'], 1)
        self.assertIn(' · 1 wiki drift · ', vault_report.build(self.vault)[0])


class GivenASourceWhoseUpdatedDateMoves(WikiSyncCase):
    """The date is bookkeeping, not content: a sweep that only bumps it must not read as drift.

    Hashing the whole file made every `updated:` bump a CHANGED source, and then a
    NOT RECONCILED compiled note that already held the content.
    """

    def setUp(self):
        super().setUp()
        self.source('atlas/a.md', updated='2026-10-01', body='body')
        self.note('a-note', ['a'], updated='2026-10-01')
        self.baseline()

    def test_when_only_the_updated_line_changes_then_the_wiki_is_in_sync(self):
        self.source('atlas/a.md', updated='2026-10-09', body='body')
        code, out = self.run_cli('--quiet')
        self.assertEqual(code, 0)
        self.assertEqual(out, '\nSummary: 0 new, 0 changed, 0 deleted, 0 uncovered.'
                              '  Wiki is in sync.\n')

    def test_when_the_body_changes_and_the_date_does_not_then_the_source_is_changed(self):
        self.source('atlas/a.md', updated='2026-10-01', body='edited')
        code, out = self.run_cli('--quiet')
        self.assertEqual(code, 1)
        self.assertEqual(out, '\nSummary: 0 new, 1 changed, 0 deleted, 0 uncovered.'
                              '  Run with --update after reconciling the wiki.\n')

    def test_when_a_body_line_reads_updated_then_it_still_counts_as_content(self):
        # Only the frontmatter line is bookkeeping. A line in the prose that happens to
        # start with `updated:` is text a reader sees.
        path = self.vault_dir / 'atlas' / 'b.md'
        path.write_text('---\nup: []\n---\nupdated: 2026-10-01\n', encoding='utf-8')
        self.baseline()
        path.write_text('---\nup: []\n---\nupdated: 2026-10-09\n', encoding='utf-8')
        code, out = self.run_cli('--quiet')
        self.assertEqual(code, 1)
        self.assertEqual(out, '\nSummary: 0 new, 1 changed, 0 deleted, 1 uncovered.'
                              '  Run with --update after reconciling the wiki.\n')


class GivenABaselineWrittenBeforeTheDateWasLeftOut(WikiSyncCase):
    """chiron 3.x hashed the whole file. Upgraded, its baseline must still read as in sync,
    or every note carrying `updated:` is CHANGED the day the new hash lands (#25 QA)."""

    def setUp(self):
        super().setUp()
        self.source('atlas/a.md', updated='2026-10-01', body='body')
        self.note('a-note', ['a'])
        self.baseline()
        path = self.wiki / '.wiki-sync.json'
        manifest = json.loads(path.read_text())
        whole = hashlib.sha256((self.vault_dir / 'atlas' / 'a.md').read_bytes()).hexdigest()
        manifest['files']['atlas/a.md']['sha256'] = whole      # as 3.x wrote it
        path.write_text(json.dumps(manifest))

    def test_when_nothing_moved_then_the_old_baseline_is_in_sync(self):
        code, out = self.run_cli('--quiet')
        self.assertEqual((code, '0 changed' in out), (0, True), out)

    def test_when_the_body_moved_then_it_is_still_changed(self):
        self.source('atlas/a.md', updated='2026-10-01', body='edited')
        code, out = self.run_cli('--quiet')
        self.assertEqual((code, '1 changed' in out), (1, True), out)

    # The librarian reads vault-report, which recomputes the buckets itself: without the
    # same fallback it listed every source as CHANGED while wiki-sync said in sync (#76).
    def test_when_the_vault_report_renders_it_then_nothing_reads_as_changed(self):
        from aios.vault import vault_report
        _, counts = vault_report.render_wiki(ws, self.vault)
        self.assertEqual(counts['changed'], 0)

    def test_when_the_body_moved_then_the_vault_report_still_lists_it(self):
        from aios.vault import vault_report
        self.source('atlas/a.md', updated='2026-10-01', body='edited')
        _, counts = vault_report.render_wiki(ws, self.vault)
        self.assertEqual(counts['changed'], 1)


class GivenANoteInTheInbox(WikiSyncCase):
    """`+/` holds unfiled captures — in one consumer, raw mail with personal data, so it
    is gitignored. Its paths must never reach the committed manifest, and nothing in it
    is compiled until it is filed (#77)."""

    def setUp(self):
        super().setUp()
        self.source('atlas/a.md')
        self.note('a-note', ['a'])
        self.baseline()
        self.source('+/2026-12-10-mail.md')

    def test_when_checked_then_it_is_neither_new_nor_uncovered(self):
        self.assertEqual(self.run_cli('--quiet'), (
            0, '\nSummary: 0 new, 0 changed, 0 deleted, 0 uncovered.  Wiki is in sync.\n'))

    def test_when_updated_then_the_manifest_leaves_it_out(self):
        self.assertEqual(self.run_cli('--update')[0], 0)
        self.assertEqual(self.manifest_files(), ['atlas/a.md'])


class GivenAnUpdateOverUncompiledSources(WikiSyncCase):
    """--update refuses to baseline sources the wiki does not reflect, unless --force.

    The baseline means "this is compiled". A NEW source that no wiki note cites, or a
    NOT RECONCILED one, would be hidden from every later run once baselined.
    """

    def setUp(self):
        super().setUp()
        self.source('atlas/a.md', updated='2026-10-01')
        self.note('a-note', ['a'], updated='2026-10-01')
        self.baseline()

    def test_when_a_new_source_no_note_cites_then_it_refuses_and_keeps_the_baseline(self):
        self.source('atlas/b.md')
        code, out = self.run_cli('--update')
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith('✗ Refusing --update: the wiki does not reflect these sources yet.\n'))
        self.assertIn('  NEW, no wiki note cites it: atlas/b.md\n', out)
        self.assertIn('or pass --force if leaving them uncovered is deliberate.', out)
        self.assertNotIn('LOST', out)
        self.assertEqual(self.manifest_files(), ['atlas/a.md'])

    def test_when_it_refuses_then_the_catalog_is_left_alone(self):
        (self.wiki / 'concepts' / 'a-note.md').write_text(
            '---\nupdated: 2026-10-01\n---\nuses `fooBar`\n', encoding='utf-8')
        (self.wiki / 'wiki.catalog.jsonl').write_text(
            json.dumps({'id': 'a-note', 'path': 'concepts/a-note.md', 'sources': ['a']}) + '\n',
            encoding='utf-8')
        before = (self.wiki / 'wiki.catalog.jsonl').read_bytes()
        self.source('atlas/b.md')
        self.assertEqual(self.run_cli('--update')[0], 1)
        self.assertEqual((self.wiki / 'wiki.catalog.jsonl').read_bytes(), before)

    def test_when_a_source_is_not_reconciled_then_it_refuses(self):
        self.source('atlas/a.md', updated='2026-10-05', body='edited')
        code, out = self.run_cli('--update')
        self.assertEqual(code, 1)
        self.assertIn('  NOT RECONCILED: atlas/a.md → a-note (updated 2026-10-01 < source 2026-10-05)\n',
                      out)

    def test_when_the_new_source_is_compiled_then_it_baselines(self):
        self.source('atlas/b.md')
        self.note('b-note', ['b'])
        code, out = self.run_cli('--update')
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith('✓ Snapshotted 2 source files → '))
        self.assertEqual(self.manifest_files(), ['atlas/a.md', 'atlas/b.md'])

    def test_when_the_changed_source_is_reconciled_then_it_baselines(self):
        self.source('atlas/a.md', updated='2026-10-05', body='edited')
        (self.wiki / 'concepts' / 'a-note.md').write_text('---\nupdated: 2026-10-05\n---\n# note\n',
                                                          encoding='utf-8')
        self.assertEqual(self.run_cli('--update')[0], 0)

    def test_when_forced_then_it_baselines_the_uncited_source(self):
        self.source('atlas/b.md')
        code, _ = self.run_cli('--update', '--force')
        self.assertEqual(code, 0)
        self.assertEqual(self.manifest_files(), ['atlas/a.md', 'atlas/b.md'])

    def test_when_force_is_abbreviated_then_argparse_refuses_it(self):
        with self.assertRaises(SystemExit) as caught, \
                contextlib.redirect_stderr(io.StringIO()):
            self.run_cli('--update', '--for')
        self.assertEqual(caught.exception.code, 2)


class GivenANoteThatNamesCodeIdentifiers(WikiSyncCase):
    """--update adds the code identifiers a note names in backticks to its catalog row's
    aliases, so `wiki-find` matches a question that names one (Azure DevOps 51420 in MobileCarrier).
    """

    BODY = ('The pane is filled by `DashboardPaneModel` via `detailBuilder()`; '
            'see `docs/wiki/x_y.md`, the `flutter` tool and `kIsW`.\n')

    def setUp(self):
        super().setUp()
        self.source('atlas/a.md')
        (self.wiki / 'concepts' / 'pane.md').write_text(
            f'---\nupdated: 2026-10-01\naliases: ["`HiddenInFrontmatter`"]\n---\n# Pane\n{self.BODY}',
            encoding='utf-8')
        self.row = {'id': 'pane', 'type': 'concept', 'path': 'concepts/pane.md', 'title': 'Pane',
                    'desc': 'The tablet pane.', 'sources': ['a'], 'aliases': ['tablet pane']}
        self.write_catalog(json.dumps(self.row) + '\n')

    def write_catalog(self, text: str) -> None:
        (self.wiki / 'wiki.catalog.jsonl').write_text(text, encoding='utf-8')

    def catalog_text(self) -> str:
        return (self.wiki / 'wiki.catalog.jsonl').read_text(encoding='utf-8')

    def aliases(self) -> list[str]:
        return json.loads(self.catalog_text())['aliases']

    def test_when_updated_then_wiki_find_lists_the_note_for_an_identifier(self):
        from aios.vault import wiki_find
        code, out = self.run_cli('--update')
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith('✓ Added 2 code identifiers to the aliases of 1 catalog rows\n'))
        found = io.StringIO()
        with contextlib.redirect_stdout(found):
            self.assertEqual(wiki_find.main(['DashboardPaneModel'], vault=self.vault), 0)
        self.assertTrue(found.getvalue().startswith('pane · concept · concepts/pane.md'))

    def test_when_a_recompile_drops_them_then_update_brings_them_back_after_the_source_aliases(self):
        self.run_cli('--update')
        self.write_catalog(json.dumps(self.row) + '\n')
        self.run_cli('--update')
        self.assertEqual(self.aliases(), ['tablet pane', 'DashboardPaneModel', 'detailBuilder'])

    def test_when_updated_twice_then_the_second_run_changes_no_line(self):
        self.run_cli('--update')
        first = self.catalog_text()
        code, out = self.run_cli('--update')
        self.assertEqual(code, 0)
        self.assertNotIn('code identifiers', out)
        self.assertEqual(self.catalog_text(), first)

    def test_when_updated_then_paths_plain_words_short_tokens_and_frontmatter_are_left_out(self):
        self.run_cli('--update')
        self.assertEqual(self.aliases(), ['tablet pane', 'DashboardPaneModel', 'detailBuilder'])

    def test_when_a_name_starts_with_an_acronym_then_it_is_an_identifier(self):
        self.assertEqual(ws.code_identifiers('`HTTPClient` and `URLSession` but `HTTPS`'),
                         ['HTTPClient', 'URLSession'])

    def test_when_a_name_is_dart_private_or_generic_then_it_is_an_identifier(self):
        self.assertEqual(ws.code_identifiers('`_buildHeader` `_DashboardState` `DashboardCubit<State>` '
                                              '`_this_device` `_auth`'),
                         ['_buildHeader', '_DashboardState', 'DashboardCubit', '_this_device'])

    def test_when_a_value_looks_like_another_style_then_the_row_keeps_its_own(self):
        compact = json.dumps({**self.row, 'desc': 'say "x": y'}, separators=(',', ':'))
        spaced = json.dumps({**self.row, 'id': 'pane2', 'desc': 'C:\\users café'}, ensure_ascii=False)
        self.write_catalog(compact + '\n' + spaced + '\n')
        self.run_cli('--update')
        first, second = self.catalog_text().splitlines()
        self.assertIn('"desc":"say \\"x\\": y"', first)
        self.assertIn('"aliases":["tablet pane","DashboardPaneModel","detailBuilder"]', first)
        self.assertIn('café', second)
        self.assertIn('"aliases": ["tablet pane", "DashboardPaneModel", "detailBuilder"]', second)

    def test_when_a_row_escapes_non_ascii_then_it_stays_escaped(self):
        self.write_catalog(json.dumps({**self.row, 'desc': 'café'}) + '\n')
        self.run_cli('--update')
        self.assertIn('"desc": "caf\\u00e9"', self.catalog_text())

    def test_when_an_identifier_is_in_the_note_id_then_it_is_not_an_alias(self):
        self.write_catalog(json.dumps({**self.row, 'id': 'detailbuilder-pane'}) + '\n')
        self.run_cli('--update')
        self.assertEqual(self.aliases(), ['tablet pane', 'DashboardPaneModel'])

    def test_when_a_digit_comes_before_the_inner_capital_then_it_is_an_identifier(self):
        self.assertEqual(ws.code_identifiers('`Base64Encoder` `Utf8Decoder` `AES256GCM` `A1B2C3D4`'),
                         ['Base64Encoder', 'Utf8Decoder'])

    def test_when_a_path_is_not_a_string_then_the_row_is_left_alone(self):
        line = json.dumps({**self.row, 'path': 5}) + '\n'
        self.write_catalog(line)
        self.assertEqual(self.run_cli('--update')[0], 0)
        self.assertEqual(self.catalog_text(), line)

    def test_when_a_note_is_frontmatter_only_then_nothing_is_taken_from_it(self):
        self.assertEqual(ws.body_of('---\naliases: ["`hiddenFront`"]\n---'), '')

    def test_when_aliases_is_a_string_then_it_is_kept_as_one_alias(self):
        self.write_catalog(json.dumps({**self.row, 'aliases': 'tablet pane'}) + '\n')
        self.run_cli('--update')
        self.assertEqual(self.aliases(), ['tablet pane', 'DashboardPaneModel', 'detailBuilder'])

    def test_when_aliases_is_not_a_list_of_strings_then_the_row_is_left_alone(self):
        for bad in (None, [1, 2]):
            line = json.dumps({**self.row, 'aliases': bad}) + '\n'
            self.write_catalog(line)
            self.run_cli('--update')
            expected = ['DashboardPaneModel', 'detailBuilder'] if bad is None else bad
            self.assertEqual(self.aliases(), expected)

    def test_when_the_catalog_has_crlf_lines_then_each_row_keeps_its_ending(self):
        other = '{"id":"other","sources":["a"]}\r\n'
        (self.wiki / 'wiki.catalog.jsonl').write_bytes(
            (other + json.dumps(self.row) + '\r\n').encode('utf-8'))
        self.run_cli('--update')
        first, second = (self.wiki / 'wiki.catalog.jsonl').read_bytes().decode('utf-8').split('\r\n')[:2]
        self.assertEqual(first + '\r\n', other)
        self.assertIn('DashboardPaneModel', second)
        self.assertTrue((self.wiki / 'wiki.catalog.jsonl').read_bytes().endswith(b'"]}\r\n'))

    def test_when_a_row_is_compact_json_then_only_that_row_changes_and_keeps_its_style(self):
        other = '{"id":"other","sources":["a"]}\n'
        self.write_catalog(other + json.dumps(self.row, separators=(',', ':')) + '\n')
        self.run_cli('--update')
        first, second = self.catalog_text().splitlines(keepends=True)
        self.assertEqual(first, other)
        self.assertIn('"aliases":["tablet pane","DashboardPaneModel","detailBuilder"]', second)


class GivenNoVaultDirectory(WikiSyncCase):
    def test_when_checked_then_it_exits_naming_the_missing_directory(self):
        self.vault_dir.joinpath('atlas').rmdir()
        self.vault_dir.rmdir()
        with self.assertRaises(SystemExit) as caught:
            self.run_cli()
        self.assertEqual(caught.exception.code, f'vault not found at {self.vault_dir}')


if __name__ == '__main__':
    unittest.main()
