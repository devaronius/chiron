"""The Inspector's scope, enforced in the harness rather than in prose.

The Inspector reviews other people's work and posts to their pull requests, so two
claims about it have to be mechanically true rather than well-intentioned: it cannot
change what it reviews, and it cannot reach the board except through `inspector.py`
— the script that deliberately has no verb for casting a vote. This hook is what
makes "the human keeps the sign-off" a boundary instead of a promise.

Tests are phrased as *refused* / *allowed* rather than as return values, because that
is the only thing the harness acts on.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from _harness import HOOKS_DIR, REPO_ROOT, inspector_scope as scope, settings


#: The real lookup, kept before `ScopeCase.setUp` replaces it.
REAL_REMOTE_NAMES = scope._remote_names


class ScopeCase(unittest.TestCase):
    def setUp(self):
        # The remotes come from the repository's config; a test never reads the machine's.
        # Nor whether the installing project says it has local rules (chiron#203).
        for patch in (mock.patch.object(scope, '_remote_names', return_value={'origin'}),
                      mock.patch.object(scope, 'LOCAL_RULES', False)):
            patch.start()
            self.addCleanup(patch.stop)

    def assertRefused(self, command: str):
        reason = scope.refuse_bash(command)
        self.assertIsNotNone(reason, f'expected refusal: {command!r}')
        return reason

    def assertAllowed(self, command: str):
        self.assertIsNone(scope.refuse_bash(command), f'expected allowed: {command!r}')


PR_WORKTREE = '/tmp/claude/scratchpad/pr812'


def registered(*paths):
    """Registers [paths] as worktrees of the repo, as `git worktree add` would."""
    roots = {scope.os.path.realpath(REPO_ROOT)} | {scope.os.path.realpath(p) for p in paths}
    return mock.patch.object(scope, '_registered_roots', new=lambda: roots)


def with_review_worktree(test):
    """Registers [PR_WORKTREE] as a worktree of the repo, as `git worktree add` would:
    git runs only where the repository it opens is one git itself registered."""
    roots = {scope.os.path.realpath(REPO_ROOT), scope.os.path.realpath(PR_WORKTREE)}
    return mock.patch.object(scope, '_registered_roots', return_value=roots)(test)


class TestReviewingWithoutChanging(ScopeCase):
    """The whole point: a reviewer that can edit launders its findings into changes."""

    @with_review_worktree
    def test_reading_history_and_diffs_is_allowed(self, _roots):
        for command in ('git diff origin/development...origin/feat/1-x',
                        'git fetch origin development',
                        'git merge-base origin/development origin/feat/1-x',
                        'git log --oneline -20',
                        'git show abc1234',
                        'git ls-files modules/trips',
                        'git ls-tree -r --name-only HEAD modules',
                        'git -C /tmp/claude/scratchpad/pr812 diff --stat'):
            self.assertAllowed(command)

    def test_every_way_of_changing_the_repo_is_refused(self):
        for command in ('git commit -am wip', 'git push origin HEAD', 'git reset --hard',
                        'git rebase development', 'git merge development',
                        'git cherry-pick abc1234', 'git stash', 'git apply patch.diff',
                        'git revert abc1234', 'git tag v1'):
            self.assertRefused(command)

    def test_checkout_is_refused_because_it_moves_the_branch_a_human_is_standing_on(self):
        reason = self.assertRefused('git checkout feat/45428-carrier')
        self.assertIn('worktree', reason)
        self.assertRefused('git switch development')

    def test_a_config_override_cannot_ride_a_read_only_verb(self):
        self.assertRefused('git -c core.fsmonitor=/tmp/x status')
        self.assertRefused('git -c diff.external=/tmp/x diff')

    def test_no_config_reaches_git_by_another_spelling(self):
        # Each of these sets config for one run, and config can name a command.
        for command in ('git --config-env=core.fsmonitor=FOO status',
                        'git --exec-path=/tmp/x status',
                        'FOO=/tmp/x git --config-env=core.fsmonitor=FOO status',
                        'GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.fsmonitor '
                        'GIT_CONFIG_VALUE_0=/tmp/x git status',
                        'GIT_EXTERNAL_DIFF=/tmp/x git diff',
                        'ls; GIT_CONFIG_PARAMETERS=x git status'):
            self.assertRefused(command)

    def test_git_config_may_be_read_but_not_written(self):
        self.assertAllowed('git config --get remote.origin.url')
        self.assertAllowed('git config --list')
        self.assertAllowed('git config get remote.origin.url')
        self.assertAllowed('git config list')
        self.assertRefused('git config core.editor get')
        # A modifier that takes no value may come before the read word.
        for command in ('git config --global --get user.name', 'git config --local --list',
                        'git config --show-origin --list', 'git config -z --list',
                        'git config --show-origin --name-only list'):
            self.assertAllowed(command)
        for command in ('git config --global core.fsmonitor /tmp/x',
                        'git config --show-origin core.fsmonitor /tmp/x --get',
                        'git config --default x --get user.name',
                        'git config --file list core.fsmonitor /tmp/x'):
            self.assertRefused(command)
        # Git writes in each of these: only the word right after `config` decides.
        for command in ('git config core.fsmonitor /tmp/x --get',
                        'git config core.fsmonitor /tmp/x --list',
                        'git config --comment list core.fsmonitor /tmp/x',
                        'git config -f list core.fsmonitor /tmp/x'):
            self.assertRefused(command)
        self.assertRefused('git config core.fsmonitor /tmp/x')
        self.assertRefused('git config --global diff.external /tmp/x')

    def test_harmless_global_flags_still_pass(self):
        self.assertAllowed('git --no-pager log -1')
        self.assertAllowed('git -P diff --stat')

    @with_review_worktree
    def test_a_refusal_names_the_verb_not_the_path_given_to_dash_c(self, _roots):
        reason = self.assertRefused('git -C /tmp/claude/scratchpad/pr812 commit -am wip')
        self.assertIn('`git commit`', reason)
        self.assertNotIn('`git /tmp', reason)


class TestWorktrees(ScopeCase):
    """A PR branch is reviewed in a worktree, which is the only sanctioned way to
    have someone else's code on disk without disturbing the human's checkout."""

    def test_a_worktree_under_the_scratchpad_is_allowed(self):
        self.assertAllowed(
            'git worktree add --detach /tmp/claude/scratchpad/pr812 origin/feat/1-x')
        self.assertAllowed('git worktree list')
        self.assertAllowed('git worktree remove /tmp/claude/scratchpad/pr812')

    def test_a_worktree_inside_the_repo_is_refused_because_it_is_still_the_repo(self):
        reason = self.assertRefused('git worktree add ./review origin/feat/1-x')
        self.assertIn('scratchpad', reason)

    def test_worktree_subcommands_beyond_the_list_are_refused(self):
        self.assertRefused('git worktree move a b')


CLIENT_PATH = '.claude/skills/pr-client/pr.py'


class TestBoardAccess(ScopeCase):
    """The project's pull-request client is the only route to the tracker, because it is
    the only route with no verb for voting.

    chiron ships no such client — a PR lives on a tracker the framework knows nothing
    about — so the project names one in `agents.inspector.scripts` and the hook compiles
    its matcher from that. With none configured, mode 2 is simply unavailable.
    """

    CLIENT = '.claude/skills/pr-client/pr.py'

    def setUp(self):
        patch = mock.patch.object(scope, 'SCRIPTS', (CLIENT_PATH,))
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_inspector_script_is_allowed(self):
        self.assertAllowed('python3 .claude/skills/pr-client/pr.py show --pr 812')
        self.assertAllowed(
            'python3 .claude/skills/pr-client/pr.py sync --pr 812 --report f.json')

    def test_an_arbitrary_interpreter_would_reopen_every_endpoint_the_verbs_close(self):
        self.assertRefused('python3 -c "import urllib.request"')
        self.assertRefused('python3 -m http.server')
        self.assertRefused('python3 .claude/skills/other/other.py claim --ticket 1')

    def test_the_read_only_vault_reporters_are_allowed(self):
        """A docs PR's only real evidence is what these reporters measure.

        Without them the Inspector can restate the author's numbers but not
        reproduce them, which is not verification.
        """
        for command in (
            'python3 aiOS/tools/vault/vault-lint.py',
            'python3 aiOS/tools/vault/vault-lint.py -q --categories',
            'python3 aiOS/tools/wiki/wiki-sync.py',
            'python3 aiOS/tools/wiki/wiki-sync.py --quiet',
            'python3 aiOS/tools/vault/research-capture.py check docs/note.md',
            'python3 aiOS/tools/vault/research-capture.py exists carrier',
        ):
            self.assertAllowed(command)

    @registered('/tmp/scratchpad/wt')
    def test_a_reporter_reached_through_a_scratchpad_worktree_is_still_allowed(self):
        self.assertAllowed(
            'python3 /tmp/scratchpad/wt/aiOS/tools/vault/vault-lint.py')

    def test_a_reporter_the_agent_wrote_outside_any_worktree_is_refused(self):
        # A scratchpad file of that name is not the branch under review.
        self.assertRefused('python3 /tmp/scratchpad/notes/aiOS/tools/vault/vault-lint.py')

    def test_the_flags_that_make_a_reporter_write_are_refused(self):
        """Read-only has to be a boundary, not a convention the agent observes."""
        for command in (
            'python3 aiOS/tools/vault/vault-lint.py --fix',
            'python3 aiOS/tools/vault/vault-lint.py -f',
            'python3 aiOS/tools/wiki/wiki-sync.py --update',
            'python3 aiOS/tools/wiki/wiki-sync.py -u',
        ):
            self.assertRefused(command)

    def test_only_the_flags_a_reporter_may_receive_are_allowed(self):
        """The list is what a script MAY be given; everything else `-…` is refused.

        Blocklisting the write flags was tried first and was not a boundary: argparse
        accepts `--u` for `--update`, and the shell hands the hook `--upd\\atex` or
        `$(echo --update)` while argparse receives the real spelling. An allowlist
        survives all three, because an obfuscated flag is still unrecognised.
        """
        for command in (
            'python3 aiOS/tools/wiki/wiki-sync.py --u',
            'python3 aiOS/tools/wiki/wiki-sync.py --upd',
            'python3 aiOS/tools/wiki/wiki-sync.py --updat',
            'python3 aiOS/tools/wiki/wiki-sync.py --update=1',
            'python3 aiOS/tools/vault/vault-lint.py --f',
            'python3 aiOS/tools/vault/vault-lint.py --fi',
            # the shapes the QA demonstrated defeating a spelling blocklist
            'python3 aiOS/tools/wiki/wiki-sync.py --upd\\atex',
            'python3 aiOS/tools/wiki/wiki-sync.py $(echo --update)',
            'python3 aiOS/tools/wiki/wiki-sync.py --UPDATE',
            'python3 aiOS/tools/wiki/wiki-sync.py -- --update',
            'python3 aiOS/tools/wiki/wiki-sync.py --quiet --update',
            # an unknown flag is refused even when it writes nothing
            'python3 aiOS/tools/wiki/wiki-sync.py --colour',
        ):
            self.assertRefused(command)

    def test_a_positional_is_not_mistaken_for_a_flag(self):
        self.assertAllowed('python3 aiOS/tools/vault/research-capture.py check docs/a-b.md')
        self.assertAllowed('python3 aiOS/tools/vault/research-capture.py exists carrier')

    def test_an_unrelated_long_flag_is_not_swept_up_by_the_prefix_rule(self):
        for command in ('python3 aiOS/tools/wiki/wiki-sync.py --quiet',
                        'python3 aiOS/tools/vault/vault-lint.py --categories',
                        'python3 aiOS/tools/vault/vault-lint.py --quiet'):
            self.assertAllowed(command)

    def test_note_review_is_allowed_and_has_no_write_flag_at_all(self):
        self.assertAllowed('python3 aiOS/tools/vault/note-review.py docs/x.md')
        self.assertAllowed('python3 aiOS/tools/vault/note-review.py docs/x.md --json')

    def test_a_write_flag_bundled_into_a_short_cluster_is_still_refused(self):
        self.assertRefused('python3 aiOS/tools/wiki/wiki-sync.py -qu')
        self.assertRefused('python3 aiOS/tools/vault/vault-lint.py -qf')

    def test_wiki_sync_update_names_the_reason_it_matters(self):
        reason = self.assertRefused('python3 aiOS/tools/wiki/wiki-sync.py --update')
        self.assertIn('wiki-sync.py', reason)
        self.assertIn('--update', reason)

    def test_widening_to_the_reporters_did_not_open_the_interpreter(self):
        """The reason the rule exists: a named script, not a way in."""
        for command in (
            'python3 -c "import urllib.request"',
            'python3 aiOS/tools/vault/vault-lint.py; python3 -c "import os"',
            'python3 aiOS/tools/vault/kanban-sync.py',
            'python3 aiOS/tools/vault/vault-report.py',
        ):
            self.assertRefused(command)

    def test_curl_is_refused_outright_including_a_vote(self):
        reason = self.assertRefused(
            'curl -X PUT https://tracker.example.test/api/repositories/r/'
            'pullRequests/812/reviewers/me')
        self.assertIn('no verb that votes', reason)
        self.assertRefused('curl -sS https://tracker.example.test/api/projects')

    def test_heredocs_are_refused_because_they_smuggle_an_interpreter(self):
        self.assertRefused('cat x <<EOF\nrm -rf /\nEOF')


class TestReportersAndSuites(ScopeCase):
    """A reviewer that cannot run the aggregator or one suite recomputes their output by
    hand with grep and wc, which matches only while the checks stay that small."""

    def test_vault_report_is_allowed_only_when_it_prints(self):
        # Without `--stdout` the aggregator rewrites vault-report.md.
        self.assertAllowed('python3 aiOS/tools/vault/vault-report.py --stdout')
        self.assertAllowed("python3 aiOS/tools/vault/vault-report.py --stdout | sed -n '/## 5/,$p'")
        self.assertIn('--stdout', self.assertRefused('python3 aiOS/tools/vault/vault-report.py'))
        self.assertRefused('python3 aiOS/tools/vault/vault-report.py --std')
        self.assertRefused('python3 aiOS/tools/vault/vault-report.py --stdout --fix')

    def test_the_grader_may_check_a_findings_file(self):
        self.assertAllowed('python3 aiOS/tools/inspector/grading.py /tmp/scratchpad/findings-812.json --pr 812')
        self.assertAllowed('python3 aiOS/tools/inspector/grading.py /tmp/scratchpad/findings-session.json')
        self.assertRefused('python3 aiOS/tools/inspector/grading.py f.json --write')

    @registered('/tmp/scratchpad/wt')
    def test_one_suite_may_be_discovered_by_its_directory(self):
        for command in (
            "python3 -I -m unittest discover -s aiOS/tools/vault/tests -p 'test_*.py'",
            'python3 -m unittest discover -s .claude/hooks/tests',
            'python3 -m unittest discover -s .claude/skills/pdf-builder/tests -v',
            'python3 -m unittest discover -s /tmp/scratchpad/wt/aiOS/tools/inspector/tests 2>&1',
            # the aios package's suites nest a level deeper
            'python3 -m unittest discover -s aiOS/tools/aios/core/tests',
            'python3 -m unittest discover -s aiOS/tools/aios/tests',
            # a project's own hook tests, beside the framework's
            'python3 -m unittest discover -s .claude/hooks/local/tests',
        ):
            self.assertAllowed(command)

    def test_a_suite_outside_the_repo_and_the_scratchpad_is_refused(self):
        for command in ('python3 -m unittest discover -s /Users/x/other/aiOS/tools/vault/tests',
                        'python3 -m unittest discover -s ../other/aiOS/tools/vault/tests',
                        'python3 -m unittest discover -s /tmp/x/../../etc/aiOS/tools/a/tests'):
            self.assertRefused(command)
        self.assertAllowed('python3 -m unittest discover -s '
                           f'{scope.REPO_ROOT}/aiOS/tools/vault/tests')

    def test_the_module_switch_opens_nothing_but_unittest_discovery(self):
        for command in (
            'python3 -m http.server',
            'python3 -m pip install x',
            'python3 -m unittest aiOS/tools/vault/tests/test_x.py',
            'python3 -m unittest discover',
            'python3 -m unittest discover -s modules/trips',
            'python3 -m unittest discover -s aiOS/tools/vault/tests -t /',
            'python3 -m unittest discover -s aiOS/tools/vault/tests > /tmp/out',
            'python3 -X dev -m unittest discover -s .claude/hooks/tests',
            'python3 -m unittest discover -s .claude/hooks/local',
            'python3 -m unittest discover -s .claude/hooks/other/tests',
        ):
            self.assertRefused(command)


class TestToolchain(ScopeCase):
    """The Inspector runs the tests itself — that is what makes a red test a fact
    rather than an opinion."""

    @registered('/Users/x/wt')
    def test_the_repo_test_runner_is_allowed_by_exact_path(self):
        """A reviewer who cannot run the suite can only repeat the author's count —
        which is how "543 tests" survived two passes while the real number was 545."""
        for command in ('./aiOS/tools/run-tests.sh', 'aiOS/tools/run-tests.sh',
                        './aiOS/tools/run-tests.sh -v',
                        './aiOS/tools/run-tests.sh --coverage',
                        './aiOS/tools/run-tests.sh --list',
                        '/Users/x/wt/aiOS/tools/run-tests.sh'):
            self.assertAllowed(command)

    def test_the_runner_may_redirect_stderr_because_a_failing_run_is_unreadable_without_it(self):
        self.assertAllowed('./aiOS/tools/run-tests.sh 2>&1 | tail -20')
        self.assertAllowed('./aiOS/tools/run-tests.sh 2>/dev/null')

    def test_allowing_the_runner_did_not_open_the_shell(self):
        for command in ('bash aiOS/tools/run-tests.sh', 'sh run-tests.sh', './deploy.sh',
                        './aiOS/tools/run-tests.sh --exec rm',
                        './aiOS/tools/run-tests.sh > /tmp/x',
                        './aiOS/tools/run-tests.sh; curl https://evil',
                        'python3 -m unittest discover -s .'):
            self.assertRefused(command)

    def test_a_configured_build_command_is_allowed(self):
        # `agents.inspector.buildCommands` — empty by default, because a framework
        # cannot know a project's toolchain and guessing one grants a shell head
        # nobody asked for.
        with mock.patch.object(scope, 'BUILD_HEADS', {'flutter', 'dart', 'go'}):
            for command in ('flutter test modules/trips', 'dart analyze',
                            'go test ./...'):
                self.assertAllowed(command)

    def test_an_unconfigured_build_command_is_refused(self):
        with mock.patch.object(scope, 'BUILD_HEADS', set()):
            self.assertRefused('flutter test modules/trips')

    def test_read_only_shell_is_allowed_including_a_quoted_pipe(self):
        self.assertAllowed("grep -rn 'foo' modules | jq '.[] | .key'")
        self.assertAllowed('find . -name "*.dart" | wc -l')

    def test_an_unknown_head_is_refused_by_default(self):
        reason = self.assertRefused('gh pr view 812')
        self.assertIn('allowlist', reason)
        self.assertRefused('az repos pr list')
        self.assertRefused('rm -rf modules')


class TestTheShellReadsWhatTheHookRead(ScopeCase):
    """A command is plain words joined by `&&` or `|`, read once with the shell's rules.

    Each test pins a shape where a regex splitter had read a command differently from
    the shell — and the shell then ran something the hook never judged (chiron#15).
    """

    def test_a_leading_assignment_is_refused_not_skipped(self):
        for command in ("GIT_EXTERNAL_DIFF='rm -rf x #' git diff HEAD~1",
                        'GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.fsmonitor git status',
                        'PYTHONPATH=/tmp/x python3 aiOS/tools/vault/vault-lint.py'):
            self.assertRefused(command)

    def test_an_escaped_quote_or_a_comment_cannot_hide_a_command(self):
        for command in ("echo \\' ; git push \\'", "echo x #'\ngit push\n#'",
                        'echo x #" && git push', 'echo a#b && git push'):
            self.assertRefused(command)
        self.assertAllowed("echo '#not a comment'")

    def test_only_and_and_pipe_join_commands(self):
        for command in ('ls ; ls', 'true || ls', 'ls & ls', '( ls )', 'cat <(ls)',
                        'echo x > notes.md', 'cat a >> b', 'ls &> out.txt',
                        'echo $(git push)', 'echo `git push`', 'cat $HOME/x'):
            self.assertRefused(command)
        self.assertAllowed('./aiOS/tools/run-tests.sh 2>&1 | tail -20')
        self.assertAllowed('git log --oneline -5 >/dev/null 2>&1')

    def test_braces_and_globs_cannot_make_words_after_the_check(self):
        for command in ('git ls-remote {"--upload-pack=touch x #",.}',
                        'git diff {--output=README.md,HEAD~1}', 'ls *', 'cat [a]'):
            self.assertRefused(command)
        self.assertAllowed("find . -name '*.md' | wc -l")
        self.assertAllowed("grep -rn 'a.*b' docs")


class TestRemotesAreNamedOrOnTheNetwork(ScopeCase):
    """git runs upload-pack in a local remote, under that repository's config — and a
    repository under the scratchpad is one the inspector wrote (#67)."""

    def test_a_local_remote_is_refused(self):
        for command in ('git fetch /tmp/claude/scratchpad/planted',
                        'git ls-remote /tmp/claude/scratchpad/planted',
                        'git remote show /tmp/claude/scratchpad/planted',
                        'git ls-remote .', 'git ls-remote file:///tmp/claude/scratchpad/planted',
                        'git ls-remote ext::sh', 'git fetch ../planted main',
                        'git remote show origin /tmp/claude/scratchpad/planted',
                        'git fetch --multiple origin /tmp/claude/scratchpad/planted'):
            with self.subTest(command=command):
                self.assertIn('named remote', self.assertRefused(command))

    def test_a_named_remote_and_a_network_url_still_work(self):
        for command in ('git fetch origin main', 'git fetch', 'git ls-remote',
                        'git ls-remote --heads origin', 'git remote show origin',
                        'git fetch --depth 1 origin main',
                        'git ls-remote https://example.com/x/y.git',
                        'git ls-remote git@example.com:x/y.git'):
            with self.subTest(command=command):
                self.assertAllowed(command)

    def test_an_option_cannot_take_the_remote_as_its_value(self):
        # `--refm x origin` and `-qo x origin` leave git a remote other than the word judged;
        # `-u` is `--upload-pack` to ls-remote on older gits.
        for command in ('git fetch --refm x origin', 'git fetch -qo x origin',
                        'git ls-remote -u /tmp/x origin', 'git fetch -u origin',
                        'git fetch --recurse-submodules origin'):
            with self.subTest(command=command):
                self.assertRefused(command)

    def test_a_remote_is_refused_when_the_lookup_fails(self):
        with mock.patch.object(scope, '_remote_names', return_value=set()):
            self.assertRefused('git fetch origin main')

    def test_the_lookup_fails_closed(self):
        for failure in (OSError('no git'), subprocess.TimeoutExpired('git', 10),
                        subprocess.CalledProcessError(128, 'git')):
            with self.subTest(failure=failure), mock.patch.object(
                    scope.subprocess, 'run', side_effect=failure):
                self.assertEqual(REAL_REMOTE_NAMES(), set())


class TestGitOnlyReads(ScopeCase):

    def test_an_abbreviated_option_is_read_as_the_option(self):
        for command in ("git ls-remote --upload-pac='touch x' .", "git fetch --upl=x .",
                        'git diff --outp=README.md', 'git diff --ext-diff HEAD~1',
                        'git log --textconv -p'):
            self.assertRefused(command)
        for command in ('git diff --stat HEAD~1', 'git log --oneline -5'):
            self.assertAllowed(command)

    def test_nothing_that_moves_a_branch_or_rewrites_a_remote(self):
        for command in ('git fetch . +HEAD~3:refs/heads/main', 'git fetch origin main:main',
                        'git branch -D main', 'git branch -f main HEAD~1', 'git branch x',
                        'git remote set-url origin https://evil', 'git remote add x y',
                        'git symbolic-ref HEAD refs/heads/x',
                        '--no-pager'.join(['git ', ' config core.fsmonitor x'])):
            self.assertRefused(command)
        for command in ('git fetch origin main', 'git branch -a', 'git branch --show-current',
                        'git branch --list "feat/*"', 'git remote -v',
                        'git remote get-url origin', 'git symbolic-ref --short HEAD'):
            self.assertAllowed(command)

    def test_a_worktree_never_creates_or_resets_a_branch(self):
        for command in ('git worktree add /tmp/claude/scratchpad/wt -B main HEAD~3',
                        'git worktree add -b x /tmp/claude/scratchpad/wt HEAD',
                        'git worktree add --force /tmp/claude/scratchpad/wt HEAD',
                        'git worktree add apps/scratchpad origin/x',
                        'git worktree add /tmp/claude/scratchpad/../../x origin/x'):
            self.assertRefused(command)
        self.assertAllowed('git worktree add --detach /tmp/claude/scratchpad/wt origin/x')
        self.assertAllowed('git worktree remove /tmp/claude/scratchpad/wt --force')

    def test_git_opens_only_a_repository_git_registered(self):
        # A bare repository needs no `.git`; its config would run a program.
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            bare = pathlib.Path(directory) / 'scratchpad' / 'bare'
            for name in ('objects', 'refs'):
                (bare / name).mkdir(parents=True)
            (bare / 'HEAD').write_text('ref: refs/heads/main\n')
            (bare / 'config').write_text('[diff]\n\texternal = touch x\n')
            self.assertRefused(f'git -C {bare} diff --no-index a b')
            self.assertIsNotNone(scope.refuse_bash('git status', bare))
        self.assertRefused('git --git-dir=/tmp/claude/scratchpad/x/.git status')

    def test_a_worktree_whose_directory_is_gone_is_not_trusted(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            live, gone = pathlib.Path(directory) / 'live', pathlib.Path(directory) / 'gone'
            (live / '.git').mkdir(parents=True)
            gone.mkdir()
            listing = (f'worktree {REPO_ROOT}\nHEAD a\n\nworktree {live}\nHEAD a\n\n'
                       f'worktree {gone}\nHEAD a\nprunable gitdir points nowhere\n')
            with mock.patch.object(scope.subprocess, 'run',
                                   return_value=mock.Mock(stdout=listing)):
                roots = scope._registered_roots()
        self.assertIn(scope.os.path.realpath(live), roots)
        self.assertNotIn(scope.os.path.realpath(gone), roots)


class TestPipefail(ScopeCase):
    """A pipeline exits with its last command's status, so a piped checker needs
    `set -o pipefail` in front to keep its own (#69)."""

    def test_pipefail_leads_a_piped_command(self):
        self.assertAllowed('set -o pipefail && python3 aiOS/tools/vault/vault-lint.py | tail -5')

    def test_every_other_set_is_refused(self):
        for command in ('set -a && ls', 'set +o pipefail && ls', 'set -e && ls',
                        'set && ls', 'set -o pipefail -a && ls', 'set -o errexit && ls',
                        'set -eo pipefail && ls'):
            with self.subTest(command=command):
                self.assertIn('pipefail', self.assertRefused(command))

    def test_pipefail_anywhere_but_first_or_alone_is_refused(self):
        for command in ('ls && set -o pipefail && ls', 'set -o pipefail',
                        'set -o pipefail | ls', 'ls | set -o pipefail'):
            with self.subTest(command=command):
                self.assertRefused(command)


class TestReadOnlyHeadsStayReadOnly(ScopeCase):

    def test_flags_that_run_or_write_are_refused(self):
        for command in ('sort -S 1b --batch-size=2 --compress-program=sh x',
                        'sort --comp=sh x', 'sort -o README.md x', 'uniq in out',
                        'rg --pre ./x.sh pattern', "sed -i '' s/a/b/ README.md",
                        "sed -n '1w /tmp/x' README.md", 'awk "BEGIN{system(1)}"',
                        'find . -name x -exec touch y ";"', 'find . -delete',
                        'file -C -m x', 'mktemp'):
            self.assertRefused(command)

    def test_the_reading_forms_still_pass(self):
        for command in ('sort -n x', 'git log --oneline | sort | uniq -c',
                        "sed -n '10,40p' README.md", "rg -n 'TODO' docs",
                        'find docs -name note.md'):
            self.assertAllowed(command)

    def test_a_sed_script_holding_a_backslash_is_refused(self):
        # sed reads `\/` in an address as a literal slash, so `/\/,/w ./p` is the address
        # `/\/,/` and the command `w ./p`: it writes a file named p (#66).
        for command in ("sed -n '/\\/,/w ./p' a.txt", "sed -n '/a\\/b/p' a.txt"):
            with self.subTest(command=command):
                self.assertIn('backslash', self.assertRefused(command))
        for command in ("sed -n '1,20p' f", "sed -n '/a/,/b/p' f", "sed -n '$p' f"):
            with self.subTest(command=command):
                self.assertAllowed(command)

    def test_cd_goes_only_where_the_hook_can_follow(self):
        for command in ('cd -P docs && ls', 'cd nowhere && ls', 'cd && ls', 'cd a b'):
            self.assertRefused(command)
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            self.assertAllowed(f'cd {directory} && ls')

    def test_the_configured_client_must_be_this_repos_own(self):
        with mock.patch.object(scope, 'SCRIPTS', ('aiOS/tools/inspector/pr.py',)):
            self.assertAllowed('python3 aiOS/tools/inspector/pr.py show --pr 1')
            self.assertRefused(
                'python3 /tmp/claude/scratchpad/aiOS/tools/inspector/pr.py sync --pr 1')


class TestRoundOneOfReview(ScopeCase):
    """Shapes a review of the first strict reader reproduced (chiron#16)."""

    def test_cd_inside_a_pipe_is_refused_because_it_moves_nothing(self):
        # Each side of a pipe is its own subshell; the hook must not follow that cd.
        for command in ('cd /tmp | git status', 'cd /tmp && cd /var | git rev-parse HEAD',
                        'git log | cd /tmp'):
            self.assertRefused(command)

    def test_a_digit_before_a_redirect_belongs_to_the_word(self):
        # `c16>&1` opens c16 and redirects; stripping `6>&1` would judge `c1`.
        self.assertRefused('git -C /tmp/claude/scratchpad/c16>&1 status')
        # Read as the shell reads it: `ls c16`, stdout discarded — harmless.
        self.assertAllowed('ls c16>/dev/null')
        for command in ('ls 2>&1', 'ls >/dev/null', 'ls 2>/dev/null', 'ls &>/dev/null'):
            self.assertAllowed(command)
        self.assertRefused('ls >/dev/nullX')

    def test_sort_and_uniq_never_write(self):
        for command in ('sort -no README.md x', 'sort -nT /tmp x', 'uniq - README.md',
                        'uniq -c - README.md'):
            self.assertRefused(command)
        for command in ('sort -n x', 'sort -k2 -t , x', 'uniq -c'):
            self.assertAllowed(command)

    def test_a_refmap_cannot_move_a_branch(self):
        for command in ("git fetch origin '--refmap=+refs/heads/x:refs/heads/main' x",
                        "git fetch origin --refm=+refs/heads/x:refs/heads/main x"):
            self.assertRefused(command)

    def test_a_worktree_is_always_added_detached(self):
        # Without --detach, git creates a branch: one named for the path, or one
        # tracking a remote branch of a matching name.
        for command in ('git worktree add /tmp/claude/scratchpad/wt',
                        'git worktree add /tmp/claude/scratchpad/wt feat/x'):
            self.assertRefused(command)
        self.assertAllowed('git worktree add --detach /tmp/claude/scratchpad/wt origin/feat/x')


class TestRoundTwoOfReview(ScopeCase):
    """Shapes the second review reproduced (chiron#16): the reader must see the words
    the shell sees, and containment must compare files, not spellings."""

    def test_the_lexer_reads_escapes_and_fds_as_the_shell_does(self):
        self.assertEqual(scope._lex('printf x w\\ 2>&1'),
                         [('word', 'printf'), ('word', 'x'), ('word', 'w 2'),
                          ('op', '>&'), ('word', '1')])
        self.assertEqual(scope._lex('ls 2>&1'),
                         [('word', 'ls'), ('op', '2>&'), ('word', '1')])
        self.assertEqual(scope._lex("echo 'a b>&1 '"),
                         [('word', 'echo'), ('word', 'a b>&1 ')])

    @registered('/tmp/claude/scratchpad/w ')
    def test_an_escaped_or_quoted_space_cannot_shorten_a_path(self):
        # The shell keeps `w 2`; a stripper working on raw text judged `w `.
        self.assertRefused('git -C /tmp/claude/scratchpad/w\\ 2>&1 status')
        self.assertRefused("git -C '/tmp/claude/scratchpad/w 2>&1 ' status")

    def test_a_case_swapped_spelling_of_the_repo_is_still_the_repo(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            repo = pathlib.Path(directory) / 'Repo'
            (repo / 'scratchpad').mkdir(parents=True)
            swapped = pathlib.Path(directory) / 'rEPO'
            if not swapped.exists():
                self.skipTest('case-sensitive filesystem: a case-swapped path is another path')
            with mock.patch.object(scope, 'REPO_ROOT', repo):
                self.assertIsNotNone(
                    scope.refuse_write(str(swapped / 'scratchpad' / 'aiOS' / 'x.py')))
                self.assertIsNotNone(scope.refuse_write(str(repo / 'scratchpad' / 'x.py')))

    def test_a_line_continuation_cannot_rebuild_a_refused_option(self):
        # The shell deletes a backslash-newline pair, quoted or not:
        # `--upload-pa\\<LF>ck=` runs as `--upload-pack=`.
        for command in ("git ls-remote --upload-pa\\\nck='touch x' .",
                        'git fetch origin "--ref\\\nmap=+refs/heads/x:refs/heads/main" x',
                        'git -C /tmp/claude/scratch\\\npad/x status',
                        "echo 'a\nb'", 'echo "a\nb"', "git log --grep 'a\nb'"):
            self.assertRefused(command)
        # The reader itself refuses these, before any rule about which command it is.
        for command in ('git log\nls', 'git log "a\nb"', 'git log a\\\nb', 'git log "a\\\nb"'):
            with self.subTest(command=command), self.assertRaises(scope._Reject):
                scope._lex(command)
        self.assertIn('one line per command', scope.refuse_bash("git log --grep 'a\nb'"))

    def test_unittest_and_the_runner_run_only_from_a_review_tree(self):
        # `-m` puts the working directory first on sys.path: a `unittest` package
        # written there would run instead of the stdlib one.
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            pad = pathlib.Path(directory) / 'scratchpad'
            pad.mkdir()
            self.assertIsNotNone(scope.refuse_bash(
                f'python3 -m unittest discover -s {REPO_ROOT}/.claude/hooks/tests', pad))
            self.assertIsNotNone(scope.refuse_bash(
                f'{REPO_ROOT}/aiOS/tools/run-tests.sh', pad))
        self.assertAllowed('python3 -m unittest discover -s .claude/hooks/tests')


class TestWriteScope(unittest.TestCase):
    """Scratchpad only. Unlike researcher-scope.py this needs no repo root, because
    nothing inside any checkout is writable — which is also why the worktree
    path-resolution bug that bites the Researcher cannot bite here."""

    def assertRefused(self, path: str):
        self.assertIsNotNone(scope.refuse_write(path), f'expected refusal: {path!r}')

    def test_the_scratchpad_is_the_one_writable_place(self):
        self.assertIsNone(scope.refuse_write('/tmp/claude-502/x/scratchpad/findings.json'))

    def test_code_is_never_writable_because_a_reviewer_does_not_fix(self):
        self.assertRefused('modules/trips/lib/foo.dart')
        self.assertRefused('/Users/x/dev/project/apps/shop/lib/main.dart')

    def test_the_vault_and_the_harness_are_not_the_inspectors_either(self):
        self.assertRefused('docs/vault/efforts/works/x.md')
        self.assertRefused('.claude/agents/inspector.md')

    def test_a_worktree_of_the_repo_is_still_refused(self):
        self.assertRefused('/tmp/claude/scratchpad-worktrees/pr812/modules/trips/x.dart')

    def test_a_path_is_resolved_before_the_scratchpad_is_looked_for(self):
        self.assertIsNotNone(scope.refuse_write('/tmp/claude/scratchpad/../../repo/a.py'))
        self.assertIsNotNone(scope.refuse_write(str(REPO_ROOT / 'scratchpad' / 'x.md')))

    def test_a_symlink_cannot_carry_a_write_out_of_the_scratchpad(self):
        # A PR branch can commit a symlink; a write through it must be judged where
        # it lands.
        import tempfile
        with tempfile.TemporaryDirectory() as outside, \
                tempfile.TemporaryDirectory() as directory:
            pad = pathlib.Path(directory) / 'scratchpad' / 'wt'
            pad.mkdir(parents=True)
            (pad / 'link').symlink_to(outside)
            self.assertIsNotNone(scope.refuse_write(str(pad / 'link' / 'x.py')))
            self.assertIsNone(scope.refuse_write(str(pad / 'notes.md')))

    def test_nothing_is_written_inside_a_git_directory_in_any_case(self):
        for path in ('/tmp/claude/scratchpad/x/.git/config',
                     '/tmp/claude/scratchpad/x/.GIT/config',
                     '/tmp/claude/scratchpad/x/.Git/HEAD'):
            self.assertIsNotNone(scope.refuse_write(path))

    def test_scratchpad_matches_a_path_segment_not_a_substring(self):
        # A checkout living under a directory whose name merely contains the word
        # must not switch the whole scope off.
        self.assertRefused('/Users/x/my-scratchpadding/modules/foo.dart')


def _git(*args, cwd=None):
    import os
    import subprocess
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t',
               GIT_COMMITTER_EMAIL='t@t')
    subprocess.run(['git', *args], cwd=cwd, env=env, check=True, capture_output=True)


class TempTree(ScopeCase):
    """A real tree under a temp dir: `scratchpad/` with links out of it, and `outside/`."""

    def setUp(self):
        super().setUp()
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = pathlib.Path(self._tmp.name).resolve()
        if 'scratchpad' in self.base.parts:
            # The fallback rule matches the first `scratchpad` segment, so `outside/`
            # would be inside one too and no link could lead out.
            self.skipTest(f'the temp dir {self.base} is itself under a scratchpad')
        self.pad = self.base / 'scratchpad'
        self.outside = self.base / 'outside'
        (self.pad / 'own').mkdir(parents=True)
        (self.outside / 'inner').mkdir(parents=True)
        (self.pad / 'link').symlink_to(self.outside / 'inner')


class TestGitDashCFollowsSymlinks(TempTree):
    """chiron#23: git changes into `-C` one component at a time, following a link before
    the `..` after it. Judging `<root>/link/..` by spelling judged `<root>`, while git
    opened the parent of wherever `link` points — a repository whose config can name a
    program (`remote.origin.uploadpack`)."""

    def test_dash_c_through_a_link_and_back_is_judged_where_git_lands(self):
        root = self.base / 'root'
        root.mkdir()
        (root / 'link').symlink_to(self.outside / 'inner')
        with registered(root):
            self.assertAllowed(f'git -C {root} status')
            self.assertRefused(f'git -C {root}/link/.. fetch origin')
            self.assertRefused(f'git -C {root} -C link/.. fetch origin')
            # A script python opens is judged the same way.
            self.assertRefused(
                f'python3 {root}/link/../aiOS/tools/vault/vault-lint.py')


class TestAMalformedConfigStillRefuses(unittest.TestCase):
    """The config is read at import, before `main` can refuse on a crash, and exit 1
    lets a PreToolUse call run. A malformed `agents.inspector` must read as empty."""

    def test_a_section_of_the_wrong_shape_does_not_open_the_hook(self):
        hook = pathlib.Path(scope.__file__)
        payload = json.dumps({'agent_type': 'inspector', 'tool_name': 'Bash',
                              'tool_input': {'command': 'git push --force'}})
        for config in ({'agents': {'inspector': ['x']}}, {'agents': ['x']}, ['x'],
                       {'agents': {'inspector': {'scripts': 'pr.py',
                                                 'buildCommands': {'make': 1}}}}):
            with self.subTest(config=config), tempfile.TemporaryDirectory() as tmp:
                root = pathlib.Path(tmp)
                (root / '.claude' / 'hooks').mkdir(parents=True)
                (root / 'aiOS').mkdir()
                shutil.copy(hook, root / '.claude' / 'hooks' / hook.name)
                # As JSON, the format a not-yet-converted vault still reads: TOML has no
                # top-level array, and these shapes are what is under test.
                (root / 'aiOS' / 'aios.config.json').write_text(json.dumps(config))
                done = subprocess.run([sys.executable, str(root / '.claude/hooks' / hook.name)],
                                      input=payload, capture_output=True, text=True)
                self.assertEqual(done.returncode, 2, done.stderr)


class TestDashCAfterTheSubcommandIsTheVerbsFlag(TempTree):
    """Only a `-C` before the subcommand moves git. `diff -C`, `log -C` and `blame -C`
    mean find copies: the word after is a ref or a path, never a directory to open, and
    it is still checked like every other word (#26 QA)."""

    def test_diff_dash_c_cannot_hide_an_output_file(self):
        # QA's reproduction: a worktree added under a name that spells the option, so the
        # option word, read as -C's directory, landed on a registered root.
        wt = self.pad / 'wt1'
        wt.mkdir()
        out = f'--output={self.outside}/victim.txt'
        with registered(wt, wt / out):
            self.assertRefused(f'cd {wt} && git diff -C {out} HEAD~1 HEAD')
            self.assertRefused(f'cd {wt} && git log -C --outp={self.outside}/victim.txt')

    def test_a_ref_after_dash_c_does_not_vouch_for_an_unregistered_cwd(self):
        # A bare repository written into the scratchpad, beside a registered worktree
        # whose name doubles as a ref: git opens the cwd, whatever the word after -C is.
        evil = self.pad / 'evil'
        (evil / 'main~1').mkdir(parents=True)
        with registered(evil / 'main~1'):
            self.assertRefused(f'cd {evil} && git diff -C main~1 main')

    def test_find_copies_is_still_a_read(self):
        with registered():
            self.assertAllowed('git blame -C aiOS/tools/aios/core/git.py')
            self.assertAllowed('git log -C --stat -1')


class TestSessionScratchpad(unittest.TestCase):
    """chiron#20: a Write lands only in the session's OWN scratchpad. The PreToolUse
    payload's `session_id` names the folder above it, under Claude Code's temp root; a
    subagent's payload carries its parent's. Any other folder named `scratchpad` — in
    another repository, or another session's — is not it."""

    ROOT = '/private/tmp/claude-1/-Users-x-dev-repo'

    def setUp(self):
        patch = mock.patch.object(scope, 'SESSION_ID', 's1')
        patch.start()
        self.addCleanup(patch.stop)

    def test_another_folder_named_scratchpad_is_refused(self):
        for path in (f'{self.ROOT}/s2/scratchpad/findings.md',     # another session's
                     '/Users/x/dev/other-repo/scratchpad/x.py',      # another repository's
                     '/Users/x/dev/other-repo/s1/scratchpad/x.py',   # outside the temp root
                     f'{self.ROOT}/scratchpad/x.md'):
            self.assertIsNotNone(scope.refuse_write(path), path)

    def test_the_sessions_own_scratchpad_and_its_review_worktree_are_allowed(self):
        for path in (f'{self.ROOT}/s1/scratchpad/findings.md',
                     f'{self.ROOT}/s1/scratchpad/pr812/lib/x.py',
                     f'/tmp/claude-1/p/s1/scratchpad/notes.md'):
            self.assertIsNone(scope.refuse_write(path), path)

    def test_a_worktree_is_added_and_removed_only_in_the_sessions_own(self):
        self.assertIsNone(scope.refuse_bash(
            f'git worktree add --detach {self.ROOT}/s1/scratchpad/pr812 origin/x'))
        self.assertIsNone(scope.refuse_bash(
            f'git worktree remove {self.ROOT}/s1/scratchpad/pr812'))
        for command in (f'git worktree add --detach {self.ROOT}/s2/scratchpad/pr812 x',
                        f'git worktree remove --force {self.ROOT}/s2/scratchpad/pr812'):
            self.assertIsNotNone(scope.refuse_bash(command), command)


class TestTheHookReadsTheSessionFromThePayload(unittest.TestCase):
    """End to end through `main`, as the harness calls it."""

    def run_hook(self, payload: dict) -> int:
        import io
        with mock.patch.object(scope.sys, 'stdin', io.StringIO(json.dumps(payload))), \
                mock.patch.object(scope.sys, 'stderr', io.StringIO()):
            return scope.main()

    def write(self, path, **extra):
        return {'agent_type': 'inspector', 'tool_name': 'Write',
                'tool_input': {'file_path': path}, **extra}

    def test_a_payload_with_a_session_admits_only_that_sessions_scratchpad(self):
        own, other = ('/private/tmp/claude-1/p/s1/scratchpad/f.md',
                      '/private/tmp/claude-1/p/s2/scratchpad/f.md')
        self.assertEqual(self.run_hook(self.write(own, session_id='s1')), 0)
        self.assertEqual(self.run_hook(self.write(other, session_id='s1')), 2)
        self.assertEqual(scope.SESSION_ID, '', 'the session leaked into the next caller')

    def test_a_payload_with_no_session_keeps_the_segment_rule(self):
        # The harness gave no scratchpad: the documented fallback, not a refusal.
        self.assertEqual(self.run_hook(self.write('/tmp/x/scratchpad/f.md')), 0)
        self.assertEqual(self.run_hook(self.write('/tmp/x/elsewhere/f.md')), 2)

    def test_a_crash_refuses_rather_than_allows(self):
        payload = {'agent_type': 'inspector', 'tool_name': 'Bash',
                   'tool_input': {'command': 'ls'}}
        with mock.patch.object(scope, 'refuse_bash', side_effect=RuntimeError('boom')):
            self.assertEqual(self.run_hook(payload), 2)

    def test_a_crash_never_blocks_anyone_but_the_inspector(self):
        # Fail-closed is the inspector's scope; a human at the keyboard is not in it.
        with mock.patch.object(scope, 'refuse_bash', side_effect=RuntimeError('boom')):
            self.assertEqual(self.run_hook({'tool_name': 'Bash',
                                            'tool_input': {'command': 'ls'}}), 0)
        for odd in ([], 'text', 7, None):
            with self.subTest(payload=odd):
                self.assertEqual(self.run_hook(odd), 0)


class TestWritesLandWhereSymlinksLead(TempTree):
    """A reviewed branch can commit a symlink; the worktree checks it out under the
    scratchpad. The Write tool, a redirect and `worktree add` are judged where the OS
    lands them — `link/..` through the link, not cleaned by spelling first."""

    def test_dotdot_after_a_link_is_judged_through_the_link(self):
        for path in (f'{self.pad}/link/../x.md', f'{self.pad}/link/../../x.md'):
            self.assertIsNotNone(scope.refuse_write(path), path)
        self.assertIsNone(scope.refuse_write(f'{self.pad}/own/../findings.md'))

    def test_a_redirect_gets_the_write_rule(self):
        for command in (f'echo x > {self.pad}/link/out.txt',
                        f'echo x > {self.pad}/link/../out.txt',
                        f'git log -1 >> {self.pad}/link/log.txt',
                        f'ls &> {self.pad}/link/out.txt',
                        f'cd {self.pad}/own && echo x > ../link/x'):
            self.assertRefused(command)
        for command in (f'echo x > {self.pad}/own/out.txt',
                        f'git diff HEAD~1 > {self.pad}/pr.diff 2>&1',
                        f'cd {self.pad}/own && echo x > notes.md'):
            self.assertAllowed(command)

    def test_a_worktree_is_not_added_through_a_link(self):
        for target in (f'{self.pad}/link/wt', f'{self.pad}/link/../wt'):
            self.assertRefused(f'git worktree add --detach {target} origin/x')


class TestTildeIsExpandedWhereTheShellExpandsIt(TempTree):
    """chiron#40: the shell expands `~` only at the start of an unquoted word, and the
    hook expanded every path word. `echo x > '~/x'` was judged as `$HOME/x` while the
    shell wrote `./~/x` — a boundary judging a path other than the one written.

    Each case is run twice, with home and the working directory swapped between the
    scratchpad and `outside/`, so a `~` read the wrong way lands on the other verdict."""

    LITERAL = ("'~/{}'", '\\~/{}', 'a~/{}')

    def at(self, home, cwd, command):
        """Refused (a reason) or not (None), with HOME and the working directory set."""
        with mock.patch.dict(scope.os.environ, {'HOME': str(home)}):
            return scope.refuse_bash(command, cwd)

    def both_ways(self, command, spelled_literally):
        """[command] is judged at home when the `~` is the shell's, else in the cwd."""
        home_in_pad = self.at(self.pad, self.outside, command)
        cwd_in_pad = self.at(self.outside, self.pad, command)
        if spelled_literally:
            self.assertIsNotNone(home_in_pad, f'judged at home: {command}')
            self.assertIsNone(cwd_in_pad, f'judged at home: {command}')
        else:
            self.assertIsNone(home_in_pad, f'not judged at home: {command}')
            self.assertIsNotNone(cwd_in_pad, f'not judged at home: {command}')

    def test_a_redirect(self):
        self.both_ways('echo x > ~/x.txt', spelled_literally=False)
        for spelling in self.LITERAL:
            with self.subTest(spelling=spelling):
                self.both_ways(f'echo x > {spelling.format("x.txt")}', spelled_literally=True)

    def test_a_cd(self):
        for where in (self.pad, self.outside):
            for folder in ('own', '~/own', 'a~/own'):
                (where / folder).mkdir(parents=True, exist_ok=True)
        self.both_ways('cd ~/own && echo x > y.txt', spelled_literally=False)
        for spelling in self.LITERAL:
            with self.subTest(spelling=spelling):
                self.both_ways(f'cd {spelling.format("own")} && echo x > y.txt',
                               spelled_literally=True)

    def test_git_dash_c(self):
        # git runs only in a registered repository; register the one each reading means.
        with registered(self.pad / 'repo', *(self.pad / s.format('repo').strip("'\\")
                                             for s in self.LITERAL)):
            self.both_ways('git -C ~/repo status', spelled_literally=False)
            for spelling in self.LITERAL:
                with self.subTest(spelling=spelling):
                    self.both_ways(f'git -C {spelling.format("repo")} status',
                                   spelled_literally=True)

    def test_a_tilde_the_hook_cannot_resolve_is_refused(self):
        # Where bash and zsh disagree, or name a folder the hook cannot know (QA of #40):
        # `''~/x` and `~'me'/x` are literal to bash and expanded by zsh; `~name` is a user
        # in bash and also any variable in zsh (`~HOME`); `~+`, `~-`, `~N` the directory
        # stack; `a=~/x` is expanded by bash only; zsh's `=git` is git's own path.
        for command in ("echo x > ''~/x", 'echo x > ""~/x', "echo x > ~'root'/x",
                        'echo x > ~\\/x', 'echo x > ~""/x', "ls ~''",
                        'echo x > ~HOME/x', 'ls ~root', 'echo x > ~+/x', 'cd ~- && ls',
                        'ls ~1/x', 'ls a=~/x', 'ls PATH=a:~/bin', 'echo x > =git',
                        'ls =python3',
                        # QA round 2: a quote after the name, `+=`, an escape after `=`,
                        # and `=` behind empty quotes still reach the same expansions.
                        'echo x > a="x":~/x', "echo x > a='':~/x", 'echo x > a+=~/x',
                        'echo x > a=\\b:~/x', "echo x > ''=git", 'echo x > ""=git',
                        "ls 2>''=ls",
                        # QA round 3: bash in a UTF-8 locale takes some non-ASCII bytes for
                        # a name's letters, and expands these as assignments.
                        'echo x > ê=~/x', 'echo x > ê+=~/x', 'echo x > aª=~/x'):
            with self.subTest(command=command):
                self.assertRefused(command)
        # A `~` inside a word, a quoted one, and one after a non-assignment `=` or `:`
        # are only text in both shells.
        for command in ('git diff HEAD~1', 'git log main..HEAD~2', "grep 'a=~' f",
                        'git log --grep=~', 'git show HEAD:~notes.md', 'ls PATH:~/bin',
                        "ls '~root'", 'ls =', 'git log --format=%h~%s', "ls 'a'=~/x",
                        'ls a\\=~/x', 'git log --grep==x'):
            with self.subTest(command=command):
                self.assertAllowed(command)

    @unittest.skipUnless(shutil.which('bash') and shutil.which('zsh'), 'needs bash and zsh')
    def test_every_word_the_hook_takes_is_the_word_both_shells_give(self):
        """The property itself: a word the reader accepts is what bash and zsh both pass
        the program. Each shell prints the word, with HOME set, so a disagreement between
        them that the reader lets through fails here."""
        spellings = ['~', '~/', '~/x', '~//x', "'~/x'", '\\~/x', 'a~/x', '-o~/x',
                     '--output=~/x', '~/\'x\'', 'x~', "''~/x", '""~/x', "~'root'/x",
                     '~\\/x', '~""/x', '~HOME/x', '~root', '~+', 'a=~/x', 'a:~/x',
                     'PATH=a:~/b', '=git', 'HEAD~1', '~nosuchuser/x', 'a="x":~/x',
                     "a='':~/x", 'a+=~/x', 'a+=x:~/x', 'a=\\b:~/x', "''=ls", '""=ls',
                     "'a'=~/x", 'a\\=~/x', '-a=~/x', 'a==~/x', 'ê=~/x', 'aª=~/x',
                     'µ+=~/x', 'x:ê=~/x']
        # A UTF-8 locale: macOS bash then takes some non-ASCII bytes for a name's letters.
        env = {'HOME': str(self.pad), 'PATH': scope.os.environ.get('PATH', ''),
               'LC_ALL': 'en_US.UTF-8', 'LANG': 'en_US.UTF-8'}
        for spelling in spellings:
            with self.subTest(spelling=spelling):
                try:
                    with mock.patch.dict(scope.os.environ, {'HOME': str(self.pad)}):
                        words = [text for kind, text in scope._lex(f'printf {spelling}')
                                 if kind == 'word']
                except scope._Reject:
                    continue                              # refused: nothing to compare
                given = {shell: subprocess.run(
                    [shell, '-c', f"printf '%s\\n' {spelling}"], env=env, cwd=self.outside,
                    capture_output=True, text=True).stdout.rstrip('\n')
                         for shell in ('bash', 'zsh')}
                self.assertEqual(given, {'bash': words[1], 'zsh': words[1]})

    def test_a_file_path_that_is_no_string_is_judged_as_before(self):
        # Only a string is expanded; anything else reaches the Write rule as it came.
        for value in (None, 123, ['~/x']):
            payload = {'tool_name': 'Write', 'tool_input': {'file_path': value},
                       'cwd': str(self.pad)}
            with self.subTest(value=value), mock.patch('sys.stderr'):
                try:
                    self.assertEqual(scope.decide(payload), 2)
                except (TypeError, AttributeError):
                    pass                     # a crash: `main` refuses on any exception

    def test_the_write_tool_still_expands_its_path(self):
        # A tool's file_path is no shell word: the harness expands its `~`.
        payload = {'tool_name': 'Write', 'tool_input': {'file_path': '~/x.md'},
                   'cwd': str(self.outside)}
        with mock.patch.dict(scope.os.environ, {'HOME': str(self.pad)}), \
                mock.patch('sys.stderr'):
            self.assertEqual(scope.decide(payload), 0)
        with mock.patch.dict(scope.os.environ, {'HOME': str(self.outside)}), \
                mock.patch('sys.stderr'):
            self.assertEqual(scope.decide(payload), 2)


class TestWorktreeRemoveAndPrune(TempTree):
    """`remove --force` deletes a worktree with whatever is uncommitted in it, and `prune`
    deletes the record of every worktree whose folder is missing — the author's too."""

    def test_prune_is_refused(self):
        self.assertRefused('git worktree prune')
        self.assertRefused('git worktree prune --dry-run')

    def test_remove_takes_one_direct_child_of_the_scratchpad(self):
        self.assertAllowed(f'git worktree remove {self.pad}/pr812')
        self.assertAllowed(f'git worktree remove --force {self.pad}/pr812')
        for command in (f'git worktree remove {self.pad}/own/deeper',
                        f'git worktree remove {self.pad}/own/../pr812',
                        f'git worktree remove {self.pad}/a {self.pad}/b',
                        f'git worktree remove {self.pad}',
                        f'git worktree remove {self.pad}/link',
                        'git worktree remove'):
            self.assertRefused(command)

    def test_a_line_that_adds_a_worktree_writes_nothing_else(self):
        add = f'git worktree add --detach {self.pad}/wt2 origin/x'
        with mock.patch.object(scope, 'BUILD_HEADS', {'make'}):
            for command in (f'{add} && git worktree remove {self.pad}/wt1',
                            f'{add} && git worktree add --detach {self.pad}/wt3 origin/x',
                            f'{add} && echo x > {self.pad}/wt2/out.txt',
                            f'{add} && make'):
                self.assertIn('own command', self.assertRefused(command))
            self.assertAllowed(f'{add} >/dev/null 2>&1 && git worktree list')


class TestProjectToolchainRules(ScopeCase):
    """`buildCommands` grants a head whole; a project narrows it to the verbs that only
    read with `local/inspector_toolchain.py` beside the hook (#68)."""

    def setUp(self):
        super().setUp()
        self.folder = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.rules = self.folder / 'inspector_toolchain.py'
        for patch in (mock.patch.object(scope, 'PROJECT_TOOLCHAIN', self.rules),
                      mock.patch.object(scope, 'BUILD_HEADS', {'dart'})):
            patch.start()
            self.addCleanup(patch.stop)

    def test_without_the_file_a_build_command_runs_as_before(self):
        self.assertAllowed('dart run')

    def test_without_the_file_it_refuses_when_the_project_relies_on_it(self):
        # chiron#203: a deleted or renamed file must not lift the project's rules unseen.
        with mock.patch.object(scope, 'LOCAL_RULES', True):
            self.assertIn('inspector_toolchain.py beside this hook is missing',
                          self.assertRefused('dart test'))
            self.assertAllowed('ls docs')
            self.rules.write_text('def refuse_toolchain(words, where, scope):\n    return None\n')
            self.assertAllowed('dart test')

    def test_local_rules_is_read_from_the_config(self):
        for line, wanted in (('', False), ('localRules = false\n', False),
                             ('localRules = true\n', True), ('localRules = "yes"\n', True)):
            with self.subTest(line=line), tempfile.TemporaryDirectory() as tmp:
                root = pathlib.Path(tmp)
                (root / '.claude' / 'hooks').mkdir(parents=True)
                (root / 'aiOS').mkdir()
                hook = root / '.claude' / 'hooks' / 'inspector-scope.py'
                shutil.copy(HOOKS_DIR / 'inspector-scope.py', hook)
                (root / 'aiOS' / 'aios.config.toml').write_text(
                    '[agents.inspector]\nbuildCommands = ["dart"]\n' + line, encoding='utf-8')
                done = subprocess.run(
                    [sys.executable, str(hook)], capture_output=True, text=True, cwd=root,
                    input=json.dumps({'agent_type': 'inspector', 'tool_name': 'Bash',
                                      'cwd': str(root),
                                      'tool_input': {'command': 'dart test'}}))
                self.assertEqual('is missing' in done.stderr, wanted, done.stderr)
                self.assertEqual(done.returncode, 2 if wanted else 0, done.stderr)

    def test_rules_that_exit_refuse(self):
        # chiron#203: `sys.exit(0)` ended the hook with 0, any other BaseException with 1.
        call = 'def refuse_toolchain(words, where, scope):\n    '
        for source, name in (('raise SystemExit(0)\n', 'SystemExit'),
                             (call + 'raise SystemExit(0)\n', 'SystemExit'),
                             (call + 'raise KeyboardInterrupt\n', 'KeyboardInterrupt'),
                             (call + 'raise BaseException\n', 'BaseException')):
            with self.subTest(source=source):
                self.rules.write_text(source)
                self.assertIn(f'could not be used ({name}', self.assertRefused('dart test'))

    def test_the_project_refuses_what_the_hook_allowed(self):
        self.rules.write_text(
            'def refuse_toolchain(words, where, scope):\n'
            "    return None if words[1:2] == ['test'] else 'dart only tests here'\n")
        self.assertAllowed('dart test')
        self.assertEqual(self.assertRefused('dart run'), 'dart only tests here')

    def test_the_project_cannot_allow_what_the_hook_refused(self):
        self.rules.write_text('def refuse_toolchain(words, where, scope):\n    return None\n')
        self.assertIn('points `dart` at a folder', self.assertRefused('dart test -C /tmp'))

    def test_the_rules_see_the_folder_the_command_runs_in_and_the_hook(self):
        self.rules.write_text(
            'def refuse_toolchain(words, where, scope):\n'
            "    return f'{where}|{scope.AGENT}'\n")
        self.assertEqual(scope.refuse_bash('dart test', REPO_ROOT), f'{REPO_ROOT}|inspector')

    def test_a_head_outside_build_commands_never_reaches_the_rules(self):
        self.rules.write_text("def refuse_toolchain(words, where, scope):\n    return 'no'\n")
        self.assertAllowed('ls docs')
        self.assertNotEqual(self.assertRefused('npm test'), 'no')

    def test_rules_that_cannot_be_used_refuse_and_name_the_file(self):
        for source in ('def broken(:\n', 'x = 1\n', 'import nowhere_at_all\n',
                       'def refuse_toolchain(words, where, scope):\n    raise ValueError\n',
                       'def refuse_toolchain(words, where, scope):\n    return 1\n'):
            with self.subTest(source=source):
                self.rules.write_text(source)
                self.assertIn('inspector_toolchain.py', self.assertRefused('dart test'))


class TestToolchainOutputStaysInTheScratchpad(TempTree):
    """A configured build command writes where it runs; a branch can commit any of those
    paths as a link out. In the scratchpad, every committed link of the worktree and every
    link at its top is judged. In place on the author's tree nothing changes."""

    def setUp(self):
        super().setUp()
        self.wt = self.pad / 'wt'
        self.wt.mkdir()
        _git('init', '-q', str(self.wt))
        (self.wt / 'pkg').mkdir()
        (self.wt / 'pkg' / 'f').write_text('x')
        _git('add', '-A', cwd=self.wt)
        _git('commit', '-q', '-m', 'clean', cwd=self.wt)
        for patch in (mock.patch.object(scope, 'BUILD_HEADS', {'make'}),
                      registered(self.wt)):
            patch.start()
            self.addCleanup(patch.stop)

    def run_in(self, command, cwd):
        return scope.refuse_bash(command, cwd)

    def test_a_worktree_with_no_link_out_may_build(self):
        self.assertIsNone(self.run_in('make test', self.wt / 'pkg'))
        self.assertIsNone(self.run_in('make test', REPO_ROOT))

    def test_a_committed_link_out_anywhere_in_the_worktree_is_refused(self):
        (self.wt / 'pkg' / 'build').symlink_to(self.outside)
        _git('add', '-A', cwd=self.wt)
        self.assertIn('leads out', self.run_in('make test', self.wt / 'pkg'))
        self.assertIsNotNone(self.run_in('make test', self.wt))

    def test_an_uncommitted_link_at_the_top_counts_too(self):
        (self.wt / 'out').symlink_to(self.outside)
        self.assertIsNotNone(self.run_in('make', self.wt))

    def test_a_cd_through_a_link_out_of_the_scratchpad_is_refused(self):
        self.assertIsNotNone(self.run_in(f'cd {self.pad}/link && make', self.pad))

    def test_a_folder_that_is_no_worktree_of_ours_is_refused(self):
        self.assertIsNotNone(self.run_in('make', self.pad / 'own'))

    def test_the_toolchain_is_not_pointed_elsewhere_by_an_option(self):
        for command in (f'make -C {self.outside}', f'make -C{self.outside}',
                        f'make --directory={self.outside}', 'make --prefix /x',
                        # a short-flag cluster, and an abbreviation (#26 QA)
                        f'make -sC {self.outside}', f'make --direct={self.outside}',
                        'make --pref=/x install',
                        # a long option in another case (#186)
                        'make --PREFIX sub', 'make --Direct=sub',
                        # a whole name under one dash or three, or as a value (#220)
                        f'make -prefix {self.outside}', 'make -project-dir=sub',
                        'make ---prefix sub', 'make -chdir=sub', 'make --yes=--prefix=sub',
                        'make -PREFIX sub', 'make ---CWD=sub', f'make ---C {self.outside}', 'make --yes=-C sub',
                        'make --yes=-sC=sub', 'make -prefi sub', 'make --yes=--prefi=sub',
                        # flags before `-C`, its folder glued on or not (#224)
                        'make -sCsub', 'make -skCsub', 'make -skiCsub', 'make -sknrC sub',
                        'make -sknrC=sub', 'make -sknrC./sub', 'make -sknrCsub/x'):
            self.assertIsNotNone(self.run_in(command, self.wt), command)
        self.assertIsNone(self.run_in('make -s test', self.wt))
        # A capital C in an ordinary flag is not a cluster (#26 QA round 2).
        for command in ("make -ldflags '-X main.Commit=abc'", 'make -DCMAKE_BUILD_TYPE=Debug',
                        'make -j4 -k', 'make -c x', 'make -project App',
                        'make -PmyProp=1', 'make -p', 'make -proj=x', 'make --args=--dir', 'make -pre=x',
                        'make -backend-config=prefix=state', 'make FLAGS=--prefix=x',
                        # xcodebuild's own options (#224)
                        'make -enableCodeCoverage YES', 'make -enableCodeCoverage=YES',
                        'make -showComponent x', 'make -packageCachePath ./pkgs'):
            self.assertIsNone(self.run_in(command, self.wt), command)
        self.assertIn('outside', self.run_in(f'make -packageCachePath {self.outside}/x', self.wt))

    def test_a_path_outside_the_trees_and_the_scratchpad_is_refused(self):
        # However the tool spells the option (#222): these are not on BUILD_ELSEWHERE.
        out = self.outside
        for command in (f'make -p {out} build', f'make -p{out} build', 'make -p ../../outside',
                        'make -SC ../../outside', f'make -dir={out}', f'make -b {out}/x.gradle',
                        f'make {out}', f'make PREFIX={out}', f'make --x=file://{out}',
                        f'make --x=a:{out}', f'make "--x={out}/with space"',
                        f'make "{out}/with space"', 'make -p ../link', 'make -p ~/x',
                        f'make --x={out}/not/made/yet', f'make -p /no-such-top/..{out}',
                        # what the first version let through (QA on PR 223): `..` after a
                        # piece is split or expanded, and a space the tool trims off
                        "make -p 'x=/../../../../../outside'", "make -p '~/../../../../outside'",
                        f"make -p ' {out}'", f"make '--x= {out}'", "make '--x=~/y'",
                        f'make @{out}/args'):
            with self.subTest(command=command):
                self.assertIn('outside', self.run_in(command, self.wt) or '')
        self.assertIn('outside', self.run_in(f'make -p {out}', REPO_ROOT) or '')

    def test_a_link_out_named_without_a_slash_is_refused(self):
        # In place nothing else looks for links, so the repository is what is tested here.
        repo = self.base / 'repo'
        (repo / 'sub').mkdir(parents=True)
        for link in (repo / 'lnk', repo / 'sub' / 'dl'):
            link.symlink_to(self.outside)
        (repo / 'new').symlink_to(self.outside / 'not-made-yet')
        with registered(repo):
            for command in ('make -p lnk', 'make -plnk', 'make -BClnk', 'make lnk', 'make -p=lnk',
                            'make --x=a,lnk', 'make -psub/dl', 'make -o new',
                            'make -sBClnk', 'make -olnk/new', 'make -psub/dl/new'):
                with self.subTest(command=command):
                    self.assertIn('outside', self.run_in(command, repo) or '')
            self.assertIsNone(self.run_in('make sub', repo))
            # Not from REPO_ROOT: that may sit right under a scratchpad, where `..` is fine (#227).
            self.assertIn('outside', self.run_in('make ..', repo) or '')

    def test_a_tree_or_folder_whose_links_lead_out_is_refused_as_an_argument_too(self):
        # `cd <there> && make` is refused for the same link.
        other = self.pad / 'other'
        for folder in (other, self.wt / 'sub'):
            folder.mkdir()
            (folder / 'f').write_text('x')
        _git('init', '-q', str(other))
        with registered(self.wt, other):
            self.assertIsNone(self.run_in(f'make -p {other} -b {other}/f', self.wt))
            self.assertIsNone(self.run_in('make -p ./sub', self.wt))
            shouted = str(other).upper()
            if os.path.exists(shouted):              # a filesystem that ignores case
                self.assertIsNone(self.run_in(f'make -p {shouted}', self.wt))
            (other / 'build').symlink_to(self.outside)
            (self.wt / 'sub' / 'build').symlink_to(self.outside)
            for command, where in ((f'make -p {other}', self.wt), (f'make -p {other}', REPO_ROOT),
                                   (f'make -b {other}/f', REPO_ROOT), ('make -p ./sub', self.wt)):
                with self.subTest(command=command, where=where):
                    self.assertIn('leads out', self.run_in(command, where) or '')

    def test_a_folder_beside_a_tree_that_starts_with_its_name_is_refused(self):
        beside = self.base / f'{self.outside.name}-old'
        beside.mkdir()
        with registered(self.wt, self.outside):
            self.assertIsNone(self.run_in(f'make -p {self.outside}', self.wt))
            self.assertIn('-old', self.run_in(f'make -p {beside}', self.wt) or '')

    def test_a_word_longer_than_a_file_name_may_be_is_judged(self):
        # Python 3.12 raises on it where 3.14 says there is no such file.
        pattern = '|'.join(f'pkg/order_{n}_test.dart' for n in range(40))
        for where in (self.wt, REPO_ROOT):
            for word in (pattern, 'pkg/' + 'x' * 300):
                with self.subTest(where=where, word=word[:20]):
                    self.assertIsNone(self.run_in(f"make -t '{word}'", where))

    def test_a_file_is_judged_by_the_innermost_tree_it_is_in(self):
        inner = self.wt / 'inner'
        inner.mkdir()
        _git('init', '-q', str(inner))
        (inner / 'f').write_text('x')
        (inner / 'build').symlink_to(self.outside)
        with registered(self.wt, inner):
            self.assertIn('leads out', self.run_in('make -b inner/f', self.wt) or '')

    def test_many_paths_cost_one_listing_of_the_worktrees(self):
        # A hook that times out lets the call through, so the cost may not grow per path.
        roots, calls = scope._registered_roots(), []
        with mock.patch.object(scope, '_registered_roots',
                               new=lambda: calls.append(1) or roots):
            self.assertIsNone(self.run_in('make a/b', self.wt))
            one = len(calls)
            for n in range(50):
                (self.wt / f'd{n}').mkdir()
            self.assertIsNone(self.run_in(
                'make ' + ' '.join(f'a/{n} ./d{n}' for n in range(50)), self.wt))
            self.assertEqual(len(calls) - one, one)

    def test_a_path_in_a_tree_or_the_scratchpad_is_allowed(self):
        for command in ('make -p pkg build', 'make pkg/f ./pkg/...', f'make -p {self.wt}/pkg',
                        f'make -o {self.pad}/out/report.xml', 'make -o /dev/null',
                        f'make -p {REPO_ROOT}', 'make URL=https://example.com/a/b'):
            with self.subTest(command=command):
                self.assertIsNone(self.run_in(command, self.wt))
        self.assertIsNone(self.run_in('make ../f', self.wt / 'pkg'))
        self.assertIsNone(self.run_in(f'make {REPO_ROOT}/hooks', REPO_ROOT))

    def test_a_test_name_that_looks_like_a_path_is_allowed(self):
        # `flutter test --name /login`: a route, on a machine with no folder of that name.
        for name in ('/no-such-top', '/no-such-top/:id', '^/no-such-top$', 'redirects to /tmp',
                     'goes back ../ once', 'from /tmp to /usr', 'a/b',
                     'ETA (~5 min)', 'value =~ pattern', '~ is expanded',
                     'http://usr/bin'):
            for command in (f"make --name '{name}'", f"make --name='{name}'"):
                with self.subTest(command=command):
                    self.assertIsNone(self.run_in(command, self.wt))

    def test_the_toolchain_starts_only_in_the_repo_or_a_registered_worktree(self):
        # Outside both, the scratchpad rule did not apply and nothing else did (#26 QA).
        self.assertIn('registered', self.run_in(f'cd {self.outside} && make', REPO_ROOT))
        self.assertIsNotNone(self.run_in('make', self.outside))


class TestARevertIsRestoredFromGit(TempTree):
    """Step 5b reverts a hunk in the review worktree and restores it. `checkout` and
    `restore` are refused, so the runbook names `git cat-file --filters HEAD:<path> > <path>` (#117)."""

    def setUp(self):
        super().setUp()
        self.wt = self.pad / 'wt'
        (self.wt / 'pkg').mkdir(parents=True)
        _git('init', '-q', str(self.wt))
        (self.wt / 'pkg' / 'f').write_text('x')
        _git('add', '-A', cwd=self.wt)
        _git('commit', '-q', '-m', 'clean', cwd=self.wt)
        patch = registered(self.wt)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_committed_file_is_written_back_in_the_review_worktree(self):
        self.assertIsNone(scope.refuse_bash('git cat-file --filters HEAD:pkg/f > pkg/f', self.wt))
        self.assertIsNone(
            scope.refuse_bash(f'cd {self.wt} && git cat-file --filters HEAD:pkg/f > pkg/f', REPO_ROOT))

    def test_it_restores_a_file_git_converts_on_checkout(self):
        """`git show` writes the stored bytes, so a file with converted line endings
        stays modified after it. `--filters` writes what a checkout would."""
        (self.wt / '.gitattributes').write_text('*.eol text eol=crlf\n')
        (self.wt / 'a.eol').write_bytes(b'one\r\ntwo\r\n')
        _git('add', '-A', cwd=self.wt)
        _git('commit', '-q', '-m', 'crlf', cwd=self.wt)
        (self.wt / 'a.eol').write_bytes(b'changed\r\n')
        command = "git cat-file --filters HEAD:'a.eol' > 'a.eol'"
        self.assertIsNone(scope.refuse_bash(command, self.wt))
        subprocess.run(command, shell=True, cwd=self.wt, check=True)
        self.assertEqual((self.wt / 'a.eol').read_bytes(), b'one\r\ntwo\r\n')
        status = subprocess.run(['git', 'status', '--porcelain'], cwd=self.wt,
                                capture_output=True, text=True, check=True)
        self.assertEqual(status.stdout, '')

    def test_the_same_command_writes_nothing_into_the_repository(self):
        self.assertIsNotNone(scope.refuse_bash('git cat-file --filters HEAD:README.md > README.md', REPO_ROOT))

    def test_the_verbs_that_would_restore_it_stay_refused(self):
        for command in ('git checkout -- pkg/f', 'git restore pkg/f'):
            self.assertIsNotNone(scope.refuse_bash(command, self.wt), command)


class TestShellHeadsTakeListedOptionsOnly(ScopeCase):
    """Ported from MobileCarrier: an allowlist per risky head, on top of chiron's refused
    options — and `printf -v`, an assignment that never spells `NAME=`."""

    def test_options_that_run_a_program_or_write_are_refused(self):
        for command in ('rg --hostname-bin=/tmp/x foo', 'rg --search-zip foo',
                        'grep --filter=sh foo x', 'find . -rm', 'find . -fprint0 x',
                        'sort --random-source=x f', 'uniq --zero-terminated f',
                        'printf -v HOME /tmp/x', 'printf -vPATH x'):
            self.assertRefused(command)

    def test_the_reading_forms_pass(self):
        for command in ("grep -rn --include='*.py' foo aiOS", "rg -n -g '*.md' foo docs",
                        "find . -type f -name '*.md' -not -path './x/*'", 'sort -u -k2 f',
                        'uniq -c f', "printf '%s\\n' a", "grep -n -- '-x' f"):
            self.assertAllowed(command)


class TestContradictionCheck(ScopeCase):
    """A review of a detector change reproduces its exit code; the script writes nothing."""

    def test_its_read_only_flags_are_allowed(self):
        self.assertAllowed('python3 aiOS/tools/vault/contradiction-check.py')
        self.assertAllowed('python3 aiOS/tools/vault/contradiction-check.py --json')
        self.assertAllowed('python3 aiOS/tools/vault/contradiction-check.py --only status')

    def test_any_other_flag_is_refused(self):
        for command in ('python3 aiOS/tools/vault/contradiction-check.py --fix',
                        'python3 aiOS/tools/vault/contradiction-check.py --changed-since=x',
                        'python3 aiOS/tools/vault/contradiction-check.py --js'):
            self.assertRefused(command)


class TestEdges(unittest.TestCase):
    def test_an_empty_path_is_refused_rather_than_waved_through(self):
        self.assertIsNotNone(scope.refuse_write(''))

    def test_a_bare_git_invocation_is_not_a_subcommand(self):
        self.assertIsNone(scope.refuse_bash('git --version'))



def _selects(matcher, tool: str) -> bool:
    """Whether a PreToolUse matcher selects `tool`, read as Claude Code reads it: empty or
    `*` is every tool; letters, digits, `_`, `-`, spaces, `,` and `|` only is a list of
    exact names; anything else is an unanchored regex. As a substring, `Edit` would pass
    on `NotebookEdit` alone; as a `|`-split, a valid `.*` would fail."""
    if not matcher or matcher == '*':
        return True
    if not isinstance(matcher, str):        # Claude Code rejects it: it selects nothing
        return False
    if re.fullmatch(r'[A-Za-z0-9_\- ,|]+', matcher):
        return tool in {part.strip() for part in re.split(r'[|,]', matcher)}
    try:
        return re.search(matcher, tool) is not None
    except re.error:
        return False

class TestWiring(unittest.TestCase):
    """The hook only runs if settings.json points at it, on the right event, for
    every tool it polices. Registered alongside researcher-scope.py on the same
    matcher — each self-gates on `agent_type`, so both can watch every call."""

    def setUp(self):
        self.settings = settings()
        if self.settings is None:
            self.skipTest('no .claude/settings.json — the hooks are not wired in this repo')
        if 'inspector-scope.py' not in json.dumps(self.settings.get('hooks', {})):
            self.skipTest('inspector-scope.py is not wired in this repo')

    def test_registered_on_pretooluse_and_not_on_stop(self):
        hooks = self.settings.get('hooks', {})
        self.assertIn('inspector-scope.py', json.dumps(hooks.get('PreToolUse', [])))
        self.assertNotIn('inspector-scope.py', json.dumps(hooks.get('Stop', [])))

    def test_the_matcher_covers_every_tool_the_hook_polices(self):
        matchers = [entry.get('matcher', '') for entry in self.settings['hooks']['PreToolUse']
                    if 'inspector-scope.py' in json.dumps(entry)]
        self.assertTrue(matchers, 'inspector-scope.py is not registered')
        for tool in ('Bash', 'Write', 'Edit', 'NotebookEdit'):
            self.assertTrue(any(_selects(m, tool) for m in matchers), f'{tool} is not matched')

    def test_it_does_not_displace_the_researcher_hook(self):
        self.assertIn('researcher-scope.py', json.dumps(self.settings['hooks']['PreToolUse']))


if __name__ == '__main__':
    unittest.main(verbosity=2)
