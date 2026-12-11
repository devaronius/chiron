"""vault-report's schedule capability check.

`aiOS/` is the vendor-neutral ring, and a schedule is the one thing in it allowed to
name a concrete harness — the daily briefing drives a browser at the Firebase console,
the day note reads Teams through an MCP connector. Undeclared, that dependency is
invisible until a run under a harness lacking it produces an empty section, and a stale
Crashlytics table reads as a fresh one.

Schedules are written into a temp directory and a `Vault` is built over it, so
nothing here depends on what the real `aiOS/schedules/` happens to contain.
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault import vault_report as vr  # noqa: E402
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault  # noqa: E402

WITHOUT = '## Without browser-control\n\nFall back to the last dated snapshot.\n'


class ScheduleCapabilityCase(unittest.TestCase):
    """Writes one schedule per test and runs the check against it alone."""

    def check(self, frontmatter: str, body: str = '') -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            d = root / 'aiOS' / 'schedules'
            d.mkdir(parents=True)
            (d / 'probe.md').write_text(f'---\nname: probe\n{frontmatter}---\n\nPrompt.\n\n{body}')
            # The repo root is the temp dir too: the check reports paths relative to the
            # repo, so a temp dir outside it would raise rather than report.
            vault = Vault(DEFAULT_CONFIG, repo_root=root, aios_dir=root / 'aiOS')
            return vr.check_schedule_capabilities(vault)

    def only(self, *args, **kwargs) -> str:
        issues = self.check(*args, **kwargs)
        self.assertEqual(len(issues), 1, f'expected exactly one issue, got {issues}')
        return issues[0]


class TestDeclaration(ScheduleCapabilityCase):
    def test_a_portable_schedule_declares_an_empty_list_and_passes(self):
        self.assertEqual(self.check('requires: []\n'), [])

    def test_omitting_requires_is_reported_rather_than_assumed_portable(self):
        # The whole point: silence must not read as "any harness can run this".
        self.assertIn('no `requires:`', self.only(''))

    def test_an_unknown_capability_is_named_in_the_message(self):
        self.assertIn('telepathy', self.only('requires: ["telepathy"]\n', WITHOUT))


class TestKnownCapabilities(ScheduleCapabilityCase):
    def test_browser_control_with_its_section_passes(self):
        self.assertEqual(self.check('requires: ["browser-control"]\n', WITHOUT), [])

    def test_any_mcp_server_is_accepted_as_a_family(self):
        body = '## Without mcp:microsoft-365\n\nDefer to step 6.\n'
        self.assertEqual(self.check('requires: ["mcp:microsoft-365"]\n', body), [])

    def test_each_declared_capability_needs_its_own_section(self):
        body = '## Without browser-control\n\nFall back.\n'
        issue = self.only('requires: ["browser-control", "mcp:teams"]\n', body)
        self.assertIn('mcp:teams', issue)


class TestWithoutSectionIsAHeading(ScheduleCapabilityCase):
    """Regression: the first cut matched a substring and so passed on a mention.

    daily-briefing step 5 says "if the fetch fails, see `## Without browser-control`".
    A substring check accepted that backticked reference as the section itself, and
    reported green with the section absent — the exact failure the check exists to
    catch, hidden by the prose that points at it.
    """

    def test_a_declared_capability_with_no_section_at_all_is_reported(self):
        self.assertIn('## Without browser-control',
                      self.only('requires: ["browser-control"]\n'))

    def test_a_backticked_mention_does_not_count_as_the_section(self):
        body = 'If the fetch fails, see `## Without browser-control`.\n'
        self.assertIn('has no', self.only('requires: ["browser-control"]\n', body))

    def test_a_wrong_heading_level_does_not_count(self):
        body = '### Without browser-control\n\nFall back.\n'
        self.assertIn('has no', self.only('requires: ["browser-control"]\n', body))

    def test_a_heading_with_trailing_whitespace_still_counts(self):
        self.assertEqual(self.check('requires: ["browser-control"]\n',
                                    '## Without browser-control   \n\nFall back.\n'), [])


class TestSchedulesSwitchedOff(unittest.TestCase):
    """`schedules.off` in the config switches a shipped schedule off.

    A project that retired a shipped schedule by editing it (`enabled: false`) made the
    file a CONFLICT no upgrade updated again, and one that deleted it got it back on the
    next upgrade. The switch lives in the config, and the schedule's own first lines read
    it. A switch nothing reads is the failure worth a check: the name is listed, the
    report is green, and the routine runs anyway.
    """

    GUARD = ('**Stop first when this schedule is switched off:** if `schedules.off` in '
             '`aiOS/aios.config.toml` lists `probe`, report it and stop.\n')

    def check(self, off: list[str], body: str = '') -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            d = root / 'aiOS' / 'schedules'
            d.mkdir(parents=True)
            (d / 'probe.md').write_text(f'---\nname: probe\nrequires: []\n---\n\n{body}Prompt.\n')
            config = {**DEFAULT_CONFIG, 'schedules': {'off': off}}
            vault = Vault(config, repo_root=root, aios_dir=root / 'aiOS')
            return vr.check_schedule_capabilities(vault)

    def test_nothing_switched_off_reports_nothing(self):
        self.assertEqual(self.check([]), [])

    def test_a_schedule_that_reads_the_switch_may_be_switched_off(self):
        self.assertEqual(self.check(['probe'], self.GUARD), [])

    def test_switching_off_a_schedule_that_never_reads_the_switch_is_reported(self):
        issues = self.check(['probe'])
        self.assertEqual(len(issues), 1, issues)
        self.assertIn('never reads `schedules.off`', issues[0])

    def test_a_name_with_no_schedule_file_is_reported(self):
        issues = self.check(['gone'])
        self.assertEqual(len(issues), 1, issues)
        self.assertIn("'gone'", issues[0])

    def test_every_shipped_schedule_reads_the_switch(self):
        # In an installed vault the folder also holds the project's own schedules, which
        # owe the switch nothing until `schedules.off` names one (the report's `[SCHED]`).
        # The manifest says which files are chiron's; chiron's own tree has no manifest,
        # and there every file in the folder is shipped.
        aios = pathlib.Path(__file__).resolve().parents[4]
        manifest = aios / '.chiron-install.json'
        shipped = sorted(aios.glob('schedules/*.md'))
        if manifest.is_file():
            files = json.loads(manifest.read_text(encoding='utf-8'))['files']
            managed = {rec.get('installedAs', rel) for rel, rec in files.items()
                       if rec.get('cls') == 'managed'}
            shipped = [p for p in shipped if f'aiOS/schedules/{p.name}' in managed]
        self.assertTrue(shipped, 'no schedules found — the path is wrong')
        for path in shipped:
            with self.subTest(schedule=path.name):
                self.assertTrue(vr.reads_the_off_switch(path.read_text(encoding='utf-8'), path.stem))


class TestEverySchedulesLockDiscipline(unittest.TestCase):
    """A schedule that writes a locked worktree must take and give back its lock.

    `docs-branch.sh` and `queue-worktree.sh` are a project's own worktree scripts
    (`aiOS/tools/vault/local/`); chiron ships neither, so in a vault whose schedules
    never call them these checks find nothing to hold.

    Added after a QA pass. Putting `hold` on `docs-branch.sh`'s writers
    silently broke `daily-briefing` and `daily-day-note` — both call `ensure`, neither
    called `lock`, and both are `enabled: true`. Nothing failed, because nothing on
    this machine schedules anything yet; it would have surfaced as two dead routines
    the day a scheduler was wired, which is the whole point of the lock.

    This reads the real `aiOS/schedules/`, deliberately — the invariant is about what
    is actually shipped, and a fixture would pass while the shipped set rots.
    """

    SCHEDULES = sorted((pathlib.Path(__file__).resolve().parents[4] / 'schedules').glob('*.md'))

    def test_the_schedules_directory_was_found(self):
        # A glob matching nothing passes every test below without checking anything.
        self.assertTrue(self.SCHEDULES, 'no schedules found — the path is wrong')

    @staticmethod
    def commands(body: str) -> str:
        """Only the fenced blocks. A schedule is executed, so a *mention* of `lock`
        in prose is not a lock step — the same substring trap
        TestWithoutSectionIsAHeading above exists for, found again by the
        2026-10-09 re-QA on the first cut of this very check."""
        out, fenced = [], False
        for line in body.splitlines():
            if line.lstrip().startswith('```'):
                fenced = not fenced
                continue
            if fenced:
                out.append(line)
        return '\n'.join(out)

    def test_a_schedule_that_ensures_a_locked_worktree_also_locks_and_releases(self):
        for path in self.SCHEDULES:
            commands = self.commands(path.read_text(encoding='utf-8'))
            for script in ('docs-branch.sh', 'queue-worktree.sh'):
                if f'{script} ensure' not in commands:
                    continue
                with self.subTest(schedule=path.name, script=script):
                    self.assertIn(f'{script} lock', commands,
                                  f'{path.name} ensures {script} but never locks it')
                    self.assertIn(f'{script} release', commands,
                                  f'{path.name} locks {script} but never releases it')

    def test_no_schedule_releases_without_the_run_id(self):
        # `release` with no id was the bare unlink that let a refused run free the
        # holder's worktree. There must be no example of the old spelling left.
        for path in self.SCHEDULES:
            for line in self.commands(path.read_text(encoding='utf-8')).splitlines():
                if 'release' in line and ('docs-branch.sh' in line or 'queue-worktree.sh' in line):
                    with self.subTest(schedule=path.name, line=line.strip()[:60]):
                        self.assertRegex(line.strip(), r'release\s+\S',
                                         'release needs the run id `lock` printed')


    def test_every_writer_in_a_schedule_carries_the_run_id(self):
        """`require` can only check ownership if the caller says who it is.

        A run that outlives its TTL and is taken over used to sail through `require`
        on the successor's lock and reset the tree the successor was writing in. The
        fix is that every writer takes the id its `lock` printed — which only works if
        the schedules, which are what an agent actually follows, pass it.
        """
        writers = ('ensure', 'bootstrap', 'start', 'commit')
        for path in self.SCHEDULES:
            for line in self.commands(path.read_text(encoding='utf-8')).splitlines():
                for script in ('docs-branch.sh', 'queue-worktree.sh'):
                    for writer in writers:
                        token = f'{script} {writer}'
                        if token not in line:
                            continue
                        rest = line.split(token, 1)[1].strip()
                        with self.subTest(schedule=path.name, line=line.strip()[:60]):
                            self.assertTrue(
                                rest and not rest.startswith('#'),
                                f'{writer} needs the run id `lock` printed, first')


if __name__ == '__main__':
    unittest.main()
