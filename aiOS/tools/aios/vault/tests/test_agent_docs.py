"""vault-report's writing-for-agents checks — the mechanical rules of that skill.

Three rules a tool can hold: a user-only skill's description is human-facing (a
`retrospective` skill once shipped with a model-facing one, written with the reference
text open); where the project has retired commands (`agentDocs.commandsRetired`), no file
sits under `.claude/commands/`; a document past the sprawl line is flagged as a signal. And the `[PATH]` walk now covers `.claude/**/*.md`
and `AGENTS.md`, where seven of the fourteen steering-file-rename strandings sat.

Fixtures are written into a temp directory and a `Vault` is built over it, so nothing
here depends on what the real `.claude/` happens to contain.
"""
from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault import vault_report as vr  # noqa: E402
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault  # noqa: E402


class AgentDocsCase(unittest.TestCase):
    """A throwaway repo root with empty aiOS/ and .claude/ trees per test."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self._tmp.name)
        self.root = root
        self.skills = root / '.claude' / 'skills'
        self.commands = root / '.claude' / 'commands'
        self.aios = root / 'aiOS'
        for d in (self.skills, self.commands, self.aios):
            d.mkdir(parents=True)
        self.vault = Vault(DEFAULT_CONFIG, repo_root=root, aios_dir=self.aios)

    def tearDown(self):
        self._tmp.cleanup()

    def skill(self, name: str, description: str, user_only: bool = False, body: str = 'Body.\n'):
        d = self.skills / name
        d.mkdir()
        flag = 'disable-model-invocation: true\n' if user_only else ''
        (d / 'SKILL.md').write_text(
            f'---\nname: {name}\ndescription: "{description}"\n{flag}---\n\n{body}')


class TestUserOnlyDescription(AgentDocsCase):
    LONG = 'Use when ' + 'asked to do a thing, or another thing, ' * 5

    def test_a_short_human_facing_description_passes(self):
        self.skill('retro', 'Retrospective on a finished session.', user_only=True)
        self.assertEqual(vr.check_agent_docs(self.vault), [])

    def test_a_model_facing_description_on_a_user_only_skill_is_reported(self):
        self.skill('retro', self.LONG, user_only=True)
        issues = vr.check_agent_docs(self.vault)
        self.assertEqual(len(issues), 1, issues)
        self.assertIn('[DOC] .claude/skills/retro/SKILL.md', issues[0])
        self.assertIn(str(len(self.LONG)), issues[0])

    def test_a_model_invoked_skill_may_carry_a_long_description(self):
        # Branch count is not measurable; a long pointer with real branches is correct.
        self.skill('cca-tdd', self.LONG)
        self.assertEqual(vr.check_agent_docs(self.vault), [])


class TestCommandsAreAllowedUnlessRetired(AgentDocsCase):
    """chiron's skill-map seed still documents `.claude/commands/`: a project that has not
    retired them must not have every command reported."""

    def test_a_command_passes_by_default(self):
        (self.commands / 'deploy.md').write_text('# Deploy\n')
        self.assertEqual(vr.check_agent_docs(self.vault), [])


class TestNoNewCommands(AgentDocsCase):
    def setUp(self):
        super().setUp()
        config = {**DEFAULT_CONFIG, 'agentDocs': {'commandsRetired': True}}
        self.vault = Vault(config, repo_root=self.root, aios_dir=self.aios)

    def test_an_empty_commands_directory_passes(self):
        self.assertEqual(vr.check_agent_docs(self.vault), [])

    def test_any_command_is_reported(self):
        (self.commands / 'deploy.md').write_text('# Deploy\n')
        issues = vr.check_agent_docs(self.vault)
        self.assertEqual(len(issues), 1, issues)
        self.assertIn('[DOC] .claude/commands/deploy.md', issues[0])
        self.assertIn('user-only skill', issues[0])

    def test_the_last_command_is_no_longer_grandfathered(self):
        # Once the last command became a user-only skill, the allowance that named it
        # died with it, so putting the file back is reported like any other.
        (self.commands / 'create-model.md').write_text('# Create model\n')
        issues = vr.check_agent_docs(self.vault)
        self.assertEqual(len(issues), 1, issues)
        self.assertIn('[DOC] .claude/commands/create-model.md', issues[0])


class TestSprawl(AgentDocsCase):
    def test_a_document_at_the_line_passes(self):
        (self.aios / 'runbook.md').write_text('x\n' * vr.SPRAWL_LINES)
        self.assertEqual(vr.check_agent_docs(self.vault), [])

    def test_a_document_past_the_line_is_a_signal_not_a_failure(self):
        (self.aios / 'runbook.md').write_text('x\n' * (vr.SPRAWL_LINES + 1))
        issues = vr.check_agent_docs(self.vault)
        self.assertEqual(len(issues), 1, issues)
        self.assertTrue(issues[0].startswith('[INFO] SPRAWL aiOS/runbook.md'), issues[0])

    def test_the_steering_file_and_skills_are_in_scope(self):
        (self.root / 'AGENTS.md').write_text('x\n' * (vr.SPRAWL_LINES + 1))
        self.skill('big', 'Big.', body='x\n' * (vr.SPRAWL_LINES + 1))
        found = {i.split(' ')[2].rstrip(':') for i in vr.check_agent_docs(self.vault)}
        self.assertEqual(found, {'AGENTS.md', '.claude/skills/big/SKILL.md'})


class TestPathWalkCoversTheInstructionSurface(AgentDocsCase):
    def test_a_dead_vault_root_link_in_a_skill_is_reported(self):
        self.skill('s', 'S.', body='See [map](/aiOS/maps/gone.md).\n')
        issues = vr.check_aios_paths(self.vault)
        self.assertEqual(len(issues), 1, issues)
        self.assertIn('[PATH] .claude/skills/s/SKILL.md', issues[0])

    def test_a_dead_absolute_path_in_the_steering_file_is_reported(self):
        (self.root / 'AGENTS.md').write_text('Run /Users/nobody/dev/gone/tool.py first.\n')
        issues = vr.check_aios_paths(self.vault)
        self.assertEqual(len(issues), 1, issues)
        self.assertIn('[PATH] AGENTS.md', issues[0])

    def test_a_feature_folder_named_home_is_not_a_home_dir(self):
        # First run against real skills: `test/feats/home/home_banner_test.py` read as
        # a dead `/home/` root.
        self.skill('s', 'S.', body='See `apps/x/test/feats/home/home_banner_test.py`.\n')
        self.assertEqual(vr.check_aios_paths(self.vault), [])

    def test_a_live_link_from_a_skill_passes(self):
        (self.aios / 'maps').mkdir()
        (self.aios / 'maps' / 'vault-map.md').write_text('# map\n')
        self.skill('s', 'S.', body='See [map](/aiOS/maps/vault-map.md).\n')
        self.assertEqual(vr.check_aios_paths(self.vault), [])


if __name__ == '__main__':
    unittest.main()
