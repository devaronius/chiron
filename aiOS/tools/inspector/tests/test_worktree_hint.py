"""The worktree command the client hands the inspector, judged by the inspector's own hook.

`pr.py tree` answers `in-place: NO` with a `git worktree add` line for the inspector to
run, and `inspector-scope.py` decides whether it may. The two were written apart and
disagreed (#21): the hook requires `--detach`, the hint lacked it, so the inspector was
refused the command its own client told it to run. A substring check would pin today's
spelling of the rule; this pins the agreement — each adapter's hint, with the placeholder
filled in, goes through the hook's real decision function as a PreToolUse payload.
"""
from __future__ import annotations

import importlib.util
import io
import os
import pathlib
import sys
import unittest
from contextlib import redirect_stderr
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))  # aiOS/tools, home of aios

from aios.inspector.client.ado import Ado  # noqa: E402
from aios.inspector.client.github import GitHub  # noqa: E402

REPO = pathlib.Path(__file__).resolve().parents[4]
# chiron's source tree ships the hook at `hooks/`; an installed vault at `.claude/hooks/`.
HOOK = next((p for p in (REPO / '.claude' / 'hooks' / 'inspector-scope.py',
                         REPO / 'hooks' / 'inspector-scope.py') if p.is_file()), None)
SESSION = 'a1b2c3d4-0000-4000-8000-000000000021'
# What a real session's scratchpad looks like, so the hook's session-bound rule applies
# rather than its weaker no-session fallback.
SCRATCHPAD = f'/private/tmp/claude-501/-Users-dev-repo/{SESSION}/scratchpad'


def load_hook():
    spec = importlib.util.spec_from_file_location('inspector_scope_for_hint', HOOK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class GivenTheTreeVerbsWorktreeHint(unittest.TestCase):
    def setUp(self):
        if HOOK is None:
            self.skipTest('inspector-scope.py is not installed here')
        self.hook = load_hook()
        root = os.path.realpath(REPO)
        # Run as from the repository root, which git registered — the hook asks git for
        # that list and for the remotes, so both are stubbed with what git would say.
        for name, value in (('REPO_ROOT', pathlib.Path(root)),
                            ('_registered_roots', lambda: {root}),
                            ('_remote_names', lambda: {'origin'})):
            patcher = mock.patch.object(self.hook, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def decide(self, command: str) -> tuple[int, str]:
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            code = self.hook.check({'tool_name': 'Bash', 'session_id': SESSION,
                                    'cwd': str(REPO), 'tool_input': {'command': command}})
        return code, stderr.getvalue()

    def assertHookAllows(self, hint: str):
        self.assertIn('<scratchpad>', hint, 'the hint no longer names the scratchpad')
        command = hint.replace('<scratchpad>', SCRATCHPAD)
        code, reason = self.decide(command)
        self.assertEqual(code, 0, f'the hook refuses the hint the client prints:\n'
                                  f'  {command}\n  {reason.strip()}')

    def test_WHEN_github_prints_the_hint_THEN_the_inspector_hook_allows_it(self):
        pr = {'number': 7, 'head_sha': 'dd702d63afab0123456789abcdef0123456789ab'}
        self.assertHookAllows(GitHub({}, run=lambda *a, **k: '').worktree_hint(pr))

    def test_WHEN_ado_prints_the_hint_THEN_the_inspector_hook_allows_it(self):
        client = Ado({'ado': {'org': 'acme', 'project': 'Cargo App', 'repoName': 'mobile'}},
                     request=lambda *a, **k: {}, run_git=lambda *a: '', auth=lambda: 'Basic x')
        self.assertHookAllows(client.worktree_hint({'head': 'feat/5-x'}))

    def test_the_hook_still_refuses_a_worktree_without_detach(self):
        # Without this the two tests above could pass against a hook that allows anything.
        code, reason = self.decide(f'git worktree add {SCRATCHPAD}/wt dd702d63afab')
        self.assertEqual(code, 2)
        self.assertIn('--detach', reason)


if __name__ == '__main__':
    unittest.main()
