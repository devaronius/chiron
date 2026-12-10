"""research.plan: what a researcher's publish writes into the effort, and what it refuses.

The researcher closes its own `research` item and leaves its findings under the paired
`review` item, by script, in the commit that carries its note. These tests pin which
items qualify, what the effort note looks like afterwards, and the command line: `show`
reads the base branch, and `publish` refuses when no tracker is joined to it.
"""
from __future__ import annotations

import contextlib
import io
import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault import research  # noqa: E402
from aios.vault.open_items.items import item_id, scan_notes  # noqa: E402
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault  # noqa: E402

RESEARCH = 'Find out how long an activation code lives'
REVIEW = 'Route the code-lifetime findings into the effort'
RID, VID = item_id(RESEARCH), item_id(REVIEW)
EFFORT = 'efforts/works/entry_flows_ui.md'
NOTE = 'calendar/research/code-lifetime.md'


def effort(research_fields: str = '[needs:: research] [status:: open]',
           review_fields: str = f'[needs:: review] [after:: {RID}] [status:: open]') -> str:
    return (f'## Open items\n\n'
            f'- [ ] {RESEARCH}. {research_fields} [raised:: 2026-11-01]\n'
            f'- [ ] {REVIEW}. {review_fields} [raised:: 2026-11-01]\n')


class TestWhatAPublishWrites(unittest.TestCase):
    """The research item is done and the review names the note, by script."""

    def published(self, text: str) -> tuple[dict, dict]:
        """The plan, which rewrites exactly the effort note, and its items by id."""
        planned = research.plan([(EFFORT, text)], RID, VID, NOTE, '2026-11-11')
        self.assertEqual(list(planned), [EFFORT])
        return planned, {item_id(it.desc): it for it in scan_notes(list(planned.items()))}

    def test_the_research_is_done_and_the_review_still_open(self):
        _, items = self.published(effort())
        self.assertEqual((items[RID].status, items[VID].status), ('done', 'open'))

    def test_the_review_names_the_findings_note(self):
        planned, _ = self.published(effort())
        lines = planned[EFFORT].splitlines()
        at = next(i for i, line in enumerate(lines) if REVIEW in line)
        self.assertEqual(lines[at + 1], '  → 2026-11-11 findings: [[code-lifetime]]')

    def test_the_research_item_points_at_its_note_too(self):
        planned, _ = self.published(effort())
        lines = planned[EFFORT].splitlines()
        at = next(i for i, line in enumerate(lines) if RESEARCH in line)
        self.assertEqual(lines[at + 1], '  → 2026-11-11 done: findings in [[code-lifetime]]')


class TestWhatAPublishRefuses(unittest.TestCase):
    def refused(self, text: str, why: str) -> None:
        with self.assertRaises(research.ResearchError) as caught:
            research.plan([(EFFORT, text)], RID, VID, NOTE, '2026-11-11')
        self.assertIn(why, str(caught.exception))

    def test_an_item_that_is_not_research(self):
        self.refused(effort(research_fields='[needs:: grill] [status:: open]'),
                     'is not a `needs:: research` item')

    def test_research_already_done(self):
        self.refused(effort(research_fields='[needs:: research] [status:: done]'),
                     'is already done')

    def test_a_review_that_does_not_wait_on_the_research(self):
        self.refused(effort(review_fields='[needs:: review] [status:: open]'),
                     f'does not wait on {RID}')

    def test_a_review_that_is_not_a_review(self):
        self.refused(effort(review_fields=f'[needs:: task] [after:: {RID}] [status:: open]'),
                     'is not a `needs:: review` item')

    def test_an_id_that_names_no_item(self):
        with self.assertRaises(research.ResearchError) as caught:
            research.plan([(EFFORT, effort())], 'deadbeef', VID, NOTE, '2026-11-11')
        self.assertIn('deadbeef names no open item', str(caught.exception))


class TestShowingTheItem(unittest.TestCase):
    def test_it_gives_the_question_the_effort_and_the_review_to_publish_to(self):
        items = scan_notes([(EFFORT, effort())])
        self.assertEqual(research.show(items, RID).splitlines(), [
            f'{RID}  {RESEARCH}',
            f'  needs:: research   status:: open   effort: {EFFORT}',
            f'  review: {VID}  {REVIEW}',
        ])

    def test_an_unknown_id_says_so(self):
        with self.assertRaises(research.ResearchError):
            research.show(scan_notes([(EFFORT, effort())]), 'deadbeef')


class CommandLineCase(unittest.TestCase):
    """A bare `origin` whose base branch (`trunk`, not the default) holds the effort, and a
    clone of it the command runs in. Nothing here imports a tracker."""

    BASE = 'trunk'
    AT_REPO_ROOT = False

    def git(self, *args: str) -> str:
        return subprocess.run(['git', '-C', str(self.repo), *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        origin, self.repo = root / 'origin.git', root / 'repo'
        subprocess.run(['git', 'init', '-q', '--bare', '-b', self.BASE, str(origin)], check=True)
        subprocess.run(['git', 'clone', '-q', str(origin), str(self.repo)], check=True,
                       capture_output=True)
        self.git('config', 'user.email', 't@t')
        self.git('config', 'user.name', 't')
        config = {**DEFAULT_CONFIG, 'baseBranch': self.BASE, 'vaultAtRepoRoot': self.AT_REPO_ROOT}
        self.vault = Vault(config, repo_root=self.repo, aios_dir=self.repo / 'aiOS')
        note = self.vault.source / EFFORT
        note.parent.mkdir(parents=True)
        note.write_text(effort(), encoding='utf-8')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'effort')
        self.git('push', '-q', 'origin', f'HEAD:{self.BASE}')

    def run_main(self, *argv: str, publish=None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = research.main(list(argv), publish=publish, vault=self.vault)
        return code, out.getvalue(), err.getvalue()

    def publish_argv(self) -> list[str]:
        return ['publish', '--item', RID, '--review', VID, '--slug', 'code-lifetime',
                '--note', f"{self.vault.rel('vault')}/{NOTE}", '--title', 'code lifetime']


class TestShowOnTheCommandLine(CommandLineCase):
    def test_it_reads_the_item_from_the_base_branch(self):
        code, out, _ = self.run_main('show', '--item', RID)
        self.assertEqual(code, 0)
        self.assertIn(f'review: {VID}', out)

    def test_an_uncommitted_edit_is_not_what_it_reads(self):
        # The dispatcher may be mid-edit on the effort note; the researcher reads the base.
        (self.vault.source / EFFORT).write_text('', encoding='utf-8')
        code, out, _ = self.run_main('show', '--item', RID)
        self.assertEqual(code, 0)
        self.assertIn(RESEARCH, out)

    def test_an_unknown_id_exits_1_with_a_message(self):
        code, _, err = self.run_main('show', '--item', 'deadbeef')
        self.assertEqual(code, 1)
        self.assertIn('deadbeef names no open item', err)


class TestPublishWithoutATracker(CommandLineCase):
    """A project that has joined no tracker: `publish` says so, and exits 1."""

    def test_it_refuses_with_a_message_not_a_traceback(self):
        code, out, err = self.run_main(*self.publish_argv())
        self.assertEqual(code, 1)
        self.assertIn('publish needs a tracker', err)
        self.assertNotIn('Traceback', out + err)

    def test_it_changes_nothing(self):
        before = self.git('rev-parse', 'HEAD')
        self.run_main(*self.publish_argv())
        self.assertEqual(self.git('rev-parse', 'HEAD'), before)
        self.assertEqual(self.git('status', '--porcelain'), '')


class TestPublishHandsTheTrackerTheEdits(CommandLineCase):
    def published(self) -> dict:
        handed = {}
        code, _, err = self.run_main(*self.publish_argv(), publish=lambda **kw: handed.update(kw))
        self.assertEqual(code, 0, err)
        return handed

    def test_the_edits_are_repo_relative_paths_of_the_vault(self):
        edits = self.published()['edits'](self.vault.base_ref)
        self.assertEqual(list(edits), [f"{self.vault.rel('vault')}/{EFFORT}"])
        self.assertIn('findings: [[code-lifetime]]', next(iter(edits.values())))

    def test_the_note_is_passed_on_as_given(self):
        self.assertEqual(self.published()['note'], f"{self.vault.rel('vault')}/{NOTE}")


class TestPublishThroughTheProjectsOwnFile(CommandLineCase):
    """A project joins its tracker in `local/research_publish.py`, which is its own file:
    the entry script stays chiron's."""

    def join(self, source: str) -> None:
        path = self.vault.aios_dir / research.PUBLISH_JOIN
        path.parent.mkdir(parents=True)
        path.write_text(source, encoding='utf-8')

    def test_its_publish_is_called_with_the_arguments_and_the_edits(self):
        seen = self.repo / 'seen.txt'
        self.join('def publish(**kw):\n'
                  f'    open({str(seen)!r}, "w").write(kw["slug"] + " " + str(callable(kw["edits"])))\n')
        code, _, err = self.run_main(*self.publish_argv())
        self.assertEqual(code, 0, err)
        self.assertEqual(seen.read_text(), 'code-lifetime True')

    def test_a_publish_handed_in_wins_over_the_file(self):
        self.join('def publish(**kw):\n    raise SystemExit("the file was used")\n')
        handed = {}
        code, _, err = self.run_main(*self.publish_argv(), publish=lambda **kw: handed.update(kw))
        self.assertEqual(code, 0, err)
        self.assertEqual(handed['slug'], 'code-lifetime')

    def test_a_file_that_does_not_load_refuses_and_does_not_read_as_no_tracker(self):
        self.join('import a_module_nobody_has\n')
        code, out, err = self.run_main(*self.publish_argv())
        self.assertEqual(code, 1)
        self.assertIn('did not load', err)
        self.assertNotIn('publish needs a tracker', err)
        self.assertNotIn('Traceback', out + err)

    def test_a_file_without_a_publish_function_refuses(self):
        self.join('publish = "not a function"\n')
        code, _, err = self.run_main(*self.publish_argv())
        self.assertEqual(code, 1)
        self.assertIn('defines no `publish` function', err)

    def test_what_its_publish_refuses_is_a_message_and_exit_1(self):
        self.join('from aios.vault.research import ResearchError\n'
                  'def publish(**kw):\n    raise ResearchError("the board said no")\n')
        code, out, err = self.run_main(*self.publish_argv())
        self.assertEqual(code, 1)
        self.assertIn('the board said no', err)
        self.assertNotIn('Traceback', out + err)

    def test_show_does_not_load_it(self):
        self.join('raise SystemExit("loaded for show")\n')
        code, _, _ = self.run_main('show', '--item', RID)
        self.assertEqual(code, 0)


class TestPublishAtTheRepoRoot(TestPublishHandsTheTrackerTheEdits):
    """The same, for a vault at the repo root: its notes are under `vault/`, not `docs/`."""

    AT_REPO_ROOT = True

    def test_the_prefix_is_the_root_vaults(self):
        edits = self.published()['edits'](self.vault.base_ref)
        self.assertEqual(list(edits), [f'vault/{EFFORT}'])


if __name__ == '__main__':
    unittest.main()
