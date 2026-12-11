"""The Researcher's write scope, enforced in the harness rather than in prose.

The Researcher runs unattended, so its constitution is documentation, not a boundary —
the first live run reached the remote through `publish` because it was told to, while
raw `git push` sat one Bash call away. This hook is what closes that, which makes it the
one script here whose failure mode is an agent doing something nobody sanctioned.

Tests are phrased as *refused* / *allowed* rather than as return values, because that is
the only thing the harness acts on.
"""
from __future__ import annotations

import ast
import json
import io
import pathlib
import re
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest import mock

from _harness import HOOKS_DIR, REPO_ROOT, scope, settings

#: The vault root as `aios.config.toml` names it: the repo root under `vaultAtRepoRoot`,
#: else `vaultDir` (`docs/` by default). The tests install with every consumer, so a path
#: spelled `docs/vault/` here failed in a repo-root install whose hook was right. Worked
#: out from the config, never taken from `scope.VAULT`: expectations derived from the code
#: under test move with it, and a wrong VAULT would pass every test that uses them.
_ROOT = ('' if scope.CONFIG.get('vaultAtRepoRoot')
         else f"{scope.CONFIG.get('vaultDir', 'docs')}/")
VAULT = f'{_ROOT}vault/'
WIKI = f'{_ROOT}wiki/'


class ScopeCase(unittest.TestCase):
    def assertRefused(self, command: str):
        reason = scope.refuse_bash(command)
        self.assertIsNotNone(reason, f'expected refusal: {command!r}')
        return reason

    def assertAllowed(self, command: str):
        self.assertIsNone(scope.refuse_bash(command), f'expected allowed: {command!r}')


#: What `researcher-scope.py` copies from `inspector-scope.py`, between its `shared with
#: inspector-scope.py` markers.
SHARED = ('HEAD_REFUSED_OPTIONS', 'SED_PRINT', 'ENV_ASSIGN', 'ALLOWED_OPERATORS', 'OPERATORS',
          'EXPANSION_CHARS', 'ASSIGNMENT_NAME', '_Reject', '_lex', '_expand_tilde',
          '_harmless_redirect', '_file_redirect', 'commands_joins_and_writes', '_resolve', '_land', '_abbreviates', 'FIND_VALUES',
          'FIND_TESTS', 'SORT_SHORT', 'SORT_LONG', 'UNIQ_VALUES', 'UNIQ_SHORT', 'UNIQ_LONG',
          'GREP_SHORT', 'GREP_VALUES', 'GREP_LONG', 'RG_SHORT', 'RG_VALUES', 'RG_LONG',
          'OPTION_LISTS', '_unlisted_option', '_unlisted_find_predicate', 'refuse_head')


def top_level_sources(filename: str) -> dict[str, str]:
    """Each top-level function, class and assignment of a hook, by name, as written."""
    text = (HOOKS_DIR / filename).read_text(encoding='utf-8')
    out = {}
    for node in ast.parse(text).body:
        name = getattr(node, 'name', None)
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
        if name:
            out[name] = ast.get_source_segment(text, node)
    return out


class TestTheReaderIsTheInspectors(unittest.TestCase):
    """The researcher reads a command with the inspector's reader, copied (#19).

    A copy, not an import, so each hook stands alone and a crash still refuses. This
    test is what keeps it a copy: a fix to one reader that misses the other fails here.
    """

    def test_every_shared_definition_matches_the_inspectors_word_for_word(self):
        mine = top_level_sources('researcher-scope.py')
        theirs = top_level_sources('inspector-scope.py')
        for name in SHARED:
            with self.subTest(name=name):
                self.assertIn(name, theirs, 'gone from inspector-scope.py: drop it here too')
                self.assertEqual(mine.get(name), theirs[name],
                                 f'{name} differs from inspector-scope.py — change both')


class TestTheShellReadsWhatTheHookRead(ScopeCase):
    """The shapes `test_inspector_scope.TestTheShellReadsWhatTheHookRead` pins, refused
    here too: under the old splitter each was a command the shell ran differently from
    the one the hook judged (#15, #19)."""

    def test_a_leading_assignment_is_refused_not_skipped(self):
        for command in ("GIT_EXTERNAL_DIFF='rm -rf x #' grep x f", 'FOO=1 BAR=2 grep x',
                        'PYTHONPATH=/tmp/x python3 aiOS/tools/vault/research-capture.py'):
            with self.subTest(command=command):
                self.assertRefused(command)

    def test_an_escaped_quote_or_a_comment_cannot_hide_a_command(self):
        for command in ("echo \\' ; git push \\'", "echo x #'\ngit push\n#'",
                        'echo x #" && git push', 'echo a#b && git push'):
            with self.subTest(command=command):
                self.assertRefused(command)
        self.assertAllowed("echo '#not a comment'")

    def test_only_and_and_pipe_join_commands(self):
        for command in ('ls ; ls', 'true || ls', 'ls & ls', '( ls )', 'cat <(ls)',
                        'echo x > notes.md', 'cat a >> b', 'ls &> out.txt',
                        'echo $(git push)', 'echo `git push`', 'cat $HOME/x',
                        "cat <<'EOF'\ngit push\nEOF", "python3 <<'EOF'\nx\nEOF"):
            with self.subTest(command=command):
                self.assertRefused(command)
        self.assertAllowed('ls 2>&1 | tail -20')
        self.assertAllowed('grep -rn x docs >/dev/null 2>&1')

    def test_braces_and_globs_cannot_make_words_after_the_check(self):
        for command in ('ls {"-la",.}', 'cat {a,b}', 'ls *', 'cat [a]'):
            with self.subTest(command=command):
                self.assertRefused(command)
        self.assertAllowed("find . -name '*.md' | wc -l")
        self.assertAllowed("grep -rn 'a.*b' docs")

    def test_a_pipe_inside_quotes_is_an_argument_not_a_pipeline(self):
        # This exact case refused a legitimate command on the hook's first live run.
        self.assertAllowed("jq '.[] | .key' file.json")


class TestRoundOneOfReview(ScopeCase):
    """The shapes `test_inspector_scope.TestRoundOneOfReview` pins (#16)."""

    def test_cd_inside_a_pipe_is_refused_because_it_moves_nothing(self):
        for command in ('cd /tmp | ls', 'cd /tmp && cd /var | ls', 'ls | cd /tmp'):
            with self.subTest(command=command):
                self.assertRefused(command)

    def test_a_digit_before_a_redirect_belongs_to_the_word(self):
        self.assertAllowed('ls c16>/dev/null')
        for command in ('ls 2>&1', 'ls >/dev/null', 'ls 2>/dev/null', 'ls &>/dev/null'):
            with self.subTest(command=command):
                self.assertAllowed(command)
        self.assertRefused('ls >/dev/nullX')

    def test_sort_and_uniq_never_write(self):
        for command in ('sort -o README.md x', 'sort -no README.md x', 'sort -nT /tmp x',
                        'uniq in out', 'uniq - README.md', 'uniq -c - README.md'):
            with self.subTest(command=command):
                self.assertRefused(command)
        for command in ('sort -n x', 'sort -k2 -t , x', 'uniq -c', 'sort | uniq -c'):
            with self.subTest(command=command):
                self.assertAllowed(command)


class TestRoundTwoOfReview(ScopeCase):
    """The shapes `test_inspector_scope.TestRoundTwoOfReview` pins (#16)."""

    def test_the_lexer_reads_escapes_and_fds_as_the_shell_does(self):
        self.assertEqual(scope._lex('printf x w\\ 2>&1'),
                         [('word', 'printf'), ('word', 'x'), ('word', 'w 2'),
                          ('op', '>&'), ('word', '1')])
        self.assertEqual(scope._lex("echo 'a b>&1 '"),
                         [('word', 'echo'), ('word', 'a b>&1 ')])

    def test_a_line_continuation_cannot_rebuild_a_word(self):
        # The shell deletes a backslash-newline pair, outside '…' and inside "…".
        for command in ("gr\\\nep x f", 'cu\\\nrl https://example.com/', "echo 'a\nb'",
                        'echo "a\nb"', 'echo "a\\\nb"', 'ls\nls', "grep -e 'a\nb' f",
                        "sed -n '1p\nw /tmp/x' f", "ls > '/tmp/s/scratchpad/a\nb'"):
            with self.subTest(command=command):
                self.assertRefused(command)

    def test_a_named_script_takes_a_value_that_spans_lines(self):
        script = 'aiOS/tools/vault/research.py'
        with mock.patch.object(scope, 'SCRIPTS', (script,)):
            self.assertAllowed(f"python3 {script} publish --description 'one\ntwo\\\nthree'")
            self.assertEqual(scope._lex("x 'a\\\nb'"), [('word', 'x'), ('word', 'a\\\nb')])
            # What the shell would read differently stays refused under the script too:
            # a continuation (deleted, in "…" as well), a newline outside '…' (a second
            # command), and a `#` after one (the rest never runs).
            for command in (f'python3 {script} publish "a\\\nb"',
                            f'python3 {script} publish a\\\nb',
                            f"python3 {script} publish 'a'\\\n'b'",
                            f"python3 {script} publish 'a'\n'b'",
                            f'python3 {script} publish x\nls',
                            f'python3 {script} publish \\\n#x | cat',
                            f'python3 {script} publish \\\n# && ls /'):
                with self.subTest(command=command):
                    self.assertRefused(command)
            # The first two words never hold one, whatever the head's own rule would say.
            for command in ("python3 'a\nb' show", "'python3\n' x show"):
                with self.subTest(command=command):
                    parsed, reason, _, _ = scope.commands_joins_and_writes(command)
                    self.assertIsNone(parsed)
                    self.assertIn('newline', reason)
            # Not in the interpreter or the script path, not in "…", not for another head.
            for command in (f"python3 '{script}\n' show", f"'python3\n' {script} show",
                            f'python3 {script} publish --description "one\ntwo"',
                            f"python3 {script} show | grep 'a\nb'"):
                with self.subTest(command=command):
                    self.assertRefused(command)


class TestPipefail(ScopeCase):
    """A pipeline exits with its last command's status, so a piped checker needs
    `set -o pipefail` in front to keep its own (#69)."""

    def test_pipefail_leads_a_piped_command(self):
        self.assertAllowed('set -o pipefail && grep -rn foo aiOS | tail -5')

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
    """Under the splitter only the head was judged, so a read-only head ran whatever its
    options told it to (#19)."""

    def test_options_that_run_a_program_delete_or_write_are_refused(self):
        for command in ('find . -name x -exec touch y ";"', 'find . -delete',
                        'find . -fprint x', 'rg --pre ./x.sh pattern', 'grep --filter=sh x f',
                        'sort --compress-program=sh x', 'printf -v HOME /tmp/x',
                        'file -C -m x'):
            with self.subTest(command=command):
                self.assertRefused(command)

    def test_the_reading_forms_still_pass(self):
        for command in ("grep -rn --include='*.py' foo aiOS", "rg -n -g '*.md' foo docs",
                        "find docs -type f -name '*.md'", 'sort -u -k2 f', 'uniq -c f',
                        "printf '%s\\n' a"):
            with self.subTest(command=command):
                self.assertAllowed(command)

    def test_gzip_writes_to_stdout_only(self):
        # Bare, gzip replaces the file with its .gz — a write outside the vault.
        for command in ('gzip f', 'gzip -d f.gz', 'gzip -r docs', 'gzip -S .x -c f',
                        'gzip --suffix=.x -c f'):
            with self.subTest(command=command):
                self.assertRefused(command)
        for command in ('gzip -c f | wc -c', 'gzip -9c f | wc -c', 'cat f | gzip | wc -c',
                        'gzip -l f.gz', 'gzip -dc f.gz | head'):
            with self.subTest(command=command):
                self.assertAllowed(command)

    def test_cd_goes_only_where_the_hook_can_follow(self):
        for command in ('cd -P docs && ls', 'cd nowhere && ls', 'cd && ls', 'cd a b'):
            with self.subTest(command=command):
                self.assertRefused(command)
        with tempfile.TemporaryDirectory() as directory:
            self.assertAllowed(f'cd {directory} && ls')


class TestRedirects(ScopeCase):
    """A `>` is a write, so the Write rule judges its target — in the directory the
    command runs in. The splitter never looked at one (#19)."""

    def test_a_redirect_outside_the_vault_and_scratchpad_is_refused(self):
        for command in ('echo x > README.md', 'echo x >> lib/main.dart', 'ls > /etc/x',
                        'echo x >| .claude/settings.json'):
            with self.subTest(command=command):
                self.assertIn('write rule', self.assertRefused(command))

    def test_a_redirect_into_the_scratchpad_or_the_vault_is_allowed(self):
        self.assertAllowed('ls > /tmp/session/scratchpad/listing.txt')
        self.assertAllowed(f'echo x > {VAULT}atlas/concepts/x.md')

    def test_a_redirect_is_judged_where_cd_left_the_command(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertRefused(f'cd {directory} && echo x > {VAULT}x.md')


class TestTildeIsExpandedWhereTheShellExpandsIt(ScopeCase):
    """chiron#40, as `test_inspector_scope` pins it: `~` is the shell's only at the start
    of an unquoted word. `echo x > '~/x'` and `curl -o'~/x'` write `./~/x`, and were
    judged as `$HOME/x`. Each case runs with home and the working directory swapped
    between a scratchpad and a folder outside, so a `~` read wrongly flips the verdict."""

    LITERAL = ("'~/{}'", '\\~/{}', 'a~/{}')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = pathlib.Path(tmp.name).resolve()
        if 'scratchpad' in base.parts:
            self.skipTest(f'the temp dir {base} is itself under a scratchpad')
        self.pad, self.outside = base / 'scratchpad', base / 'outside'
        for where in (self.pad, self.outside):
            for folder in ('own', '~/own', 'a~/own'):
                (where / folder).mkdir(parents=True)
        patch = mock.patch.object(scope, 'CURL_HOSTS', ('https://dev.example.test/',))
        patch.start()
        self.addCleanup(patch.stop)

    def both_ways(self, command, spelled_literally):
        verdicts = []
        for home, cwd in ((self.pad, self.outside), (self.outside, self.pad)):
            with mock.patch.dict(scope.os.environ, {'HOME': str(home)}):
                verdicts.append(scope.refuse_bash(command, cwd) is None)
        self.assertEqual(verdicts, [not spelled_literally, spelled_literally], command)

    def test_a_redirect_a_cd_and_curl_dash_o(self):
        shapes = ('echo x > {}', 'cd {} && echo x > y.txt',
                  'curl -sS https://dev.example.test/ -o {}')
        for shape in shapes:
            target = 'own' if shape.startswith('cd') else 'x.txt'
            with self.subTest(shape=shape):
                self.both_ways(shape.format(f'~/{target}'), spelled_literally=False)
            for spelling in self.LITERAL:
                with self.subTest(shape=shape, spelling=spelling):
                    self.both_ways(shape.format(spelling.format(target)),
                                   spelled_literally=True)
        # An option's value glued on is never at a word's start: `-o~/x` is `./~/x`.
        self.both_ways('curl -sS https://dev.example.test/ -o~/x.txt', spelled_literally=True)


class TestBashAllowlist(ScopeCase):
    def test_read_only_shell_tools_are_allowed(self):
        for command in ('grep -rn foo docs/', 'rg pattern', 'ls -la', 'wc -l file',
                        'jq .value file.json', 'shasum -a 256 file', 'sort | uniq -c'):
            with self.subTest(command=command):
                self.assertAllowed(command)

    def test_reaching_the_remote_directly_is_refused(self):
        for command in ('git push origin HEAD', 'git commit -m x', 'gh pr create',
                        'az repos pr create'):
            with self.subTest(command=command):
                self.assertIn('allowlist', self.assertRefused(command))

    def test_a_disallowed_head_later_in_a_pipeline_is_still_caught(self):
        self.assertRefused('grep -rn foo docs/ | git apply')

    def test_the_refusal_says_what_to_do_instead_of_working_around_it(self):
        reason = self.assertRefused('git push')
        self.assertIn('the scripts named above', reason)
        self.assertIn('report it instead of working around it', reason)


class TestInterpreters(ScopeCase):
    def test_the_two_scripts_that_own_board_and_vault_mechanics_are_allowed(self):
        self.assertAllowed('python3 aiOS/tools/vault/research-capture.py check n.md')
        self.assertAllowed('python3 aiOS/tools/vault/research-capture.py check note.md')

    def test_an_absolute_path_to_the_same_script_is_allowed(self):
        self.assertAllowed(
            f'python3 {REPO_ROOT}/aiOS/tools/vault/research-capture.py check n.md')

    def test_a_script_of_that_name_anywhere_else_is_refused(self):
        # The Researcher writes in its scratchpad, so a `research-capture.py` there is one
        # it could have written; the old pattern matched any path ending in the name.
        for command in ('python3 /tmp/s/scratchpad/aiOS/tools/vault/research-capture.py c',
                        'python3 docs/vault/aiOS/tools/vault/research-capture.py check n'):
            with self.subTest(command=command):
                self.assertIn('may only launch', self.assertRefused(command))

    def test_a_configured_script_is_allowed(self):
        with mock.patch.object(scope, 'SCRIPTS', (*scope.SCRIPTS,
                                                  'aiOS/tools/vault/research.py')):
            self.assertAllowed('python3 aiOS/tools/vault/research.py show --item 1a2b3c4d')
        # Against the shipped default, not the live config: a vault that follows the
        # runbook lists `research.py` itself, and there the refusal would be wrong.
        with mock.patch.object(scope, 'SCRIPTS', ('aiOS/tools/vault/research-capture.py',)):
            self.assertRefused('python3 aiOS/tools/vault/research.py show --item 1a2b3c4d')

    def test_inline_python_is_refused_because_it_reopens_everything(self):
        self.assertIn('may only launch', self.assertRefused('python3 -c "import os"'))

    def test_a_module_or_another_script_is_refused(self):
        self.assertRefused('python3 -m http.server')
        self.assertRefused('python3 scripts/whatever.py')

    def test_heredocs_are_refused_outright(self):
        self.assertRefused("python3 <<'EOF'\nx\nEOF")
        self.assertRefused('python3 <<< "import os"')


class TestCurl(ScopeCase):
    """`curl` is a granted capability, not an inherited one.

    With no `agents.researcher.curlHosts` configured there is no probe target, and the
    head is refused outright — a framework that shipped a default host would be granting
    network reach no project asked for.
    """

    HOSTS = ('https://dev.example.test/', 'https://staging.example.test/')

    def setUp(self):
        patch = mock.patch.object(scope, 'CURL_HOSTS', self.HOSTS)
        patch.start()
        self.addCleanup(patch.stop)

    def test_reading_a_configured_host_is_allowed(self):
        self.assertAllowed('curl -s https://dev.example.test/api/v1/languages')

    def test_any_other_host_is_refused(self):
        self.assertIn('limited to', self.assertRefused('curl -s https://example.com/'))

    def test_write_verbs_are_refused_even_against_an_allowed_host(self):
        for flag in ('-X POST', '-d body', '--data body', '-T file', '--upload-file f',
                     '-F k=v', '--form k=v'):
            with self.subTest(flag=flag):
                reason = self.assertRefused(
                    f'curl {flag} https://staging.example.test/api')
                self.assertIn('read-only', reason)

    def test_the_runbooks_three_probes_pass(self):
        url = 'https://dev.example.test/v1/all-by-language/2'
        for command in (f'curl {url} -sS -D - -o /dev/null',
                        f"curl {url} -sS -o /dev/null -w '%{{size_download}}\\n'",
                        f"curl {url} -sS -D - -o /dev/null -H 'If-None-Match: \"abc\"'"):
            with self.subTest(command=command):
                self.assertAllowed(command)

    def test_a_url_that_only_mentions_a_host_is_refused(self):
        # The old check was a substring of the whole line.
        for url in ('https://dev.example.test@evil.example/', 'https://dev.example.test.evil/',
                    'https://evil.example/?u=https://dev.example.test/',
                    'http://dev.example.test/', 'https://dev.example.test:8443/'):
            with self.subTest(url=url):
                self.assertIn('limited to', self.assertRefused(f"curl -s '{url}'"))

    def test_options_that_reach_further_are_refused(self):
        for flag in ('-K cfg', '--config cfg', '--next', '-:', '--url https://evil.example/',
                     '-x http://proxy', '-sX POST'):
            with self.subTest(flag=flag):
                self.assertRefused(f'curl {flag} https://dev.example.test/api')

    def test_a_file_curl_writes_is_held_to_the_write_rule(self):
        url = 'https://dev.example.test/api'
        for command in (f'curl {url} -o README.md', f'curl {url} -oREADME.md',
                        f'curl {url} --output=lib/x', f'curl {url} -D /etc/x'):
            with self.subTest(command=command):
                self.assertIn('write rule', self.assertRefused(command))
        self.assertAllowed(f'curl {url} -sS -o /tmp/s/scratchpad/body.json')

    def test_a_bare_host_name_allows_either_scheme_on_that_host_only(self):
        with mock.patch.object(scope, 'CURL_HOSTS', ('dev.example.test',)):
            self.assertAllowed('curl -s https://dev.example.test/x')
            self.assertAllowed('curl -s http://dev.example.test/x')
            self.assertRefused('curl -s https://dev.example.test.evil/x')
            self.assertRefused('curl -s file://dev.example.test/etc/passwd')

    def test_write_out_prints_variables_and_writes_nothing(self):
        # Since curl 8.3, `-w '%output{file}…'` writes any file; QA overwrote
        # .claude/settings.json with one the old allowlist let through (#39).
        url = 'https://dev.example.test/api'
        for value in ("'%output{.claude/settings.json}{}'", "'%output{>>/tmp/x}x'",
                      "'%header{x}'", '@/tmp/s/scratchpad/fmt', "'%{json}%output{x}'"):
            for spelling in (f'-w {value}', f'-w{value}', f'--write-out={value}',
                             f'-sSw {value}'):
                with self.subTest(spelling=spelling):
                    self.assertIn('-w', self.assertRefused(
                        f'curl -s {url} -o /dev/null {spelling}'))
        for value in ("'%{size_download}\\n'", "'%{http_code} %{time_total}'", "'100%%'"):
            with self.subTest(value=value):
                self.assertAllowed(f'curl -s {url} -o /dev/null -w {value}')

    def test_a_header_is_spelled_out_never_read_from_a_file(self):
        self.assertRefused('curl -s https://dev.example.test/api -H @/etc/hosts')
        self.assertAllowed("curl -s https://dev.example.test/api -H 'Accept: */*'")
        for header in ('Host: other.internal', 'host:other', 'X-Forwarded-Host: x',
                       ':authority: x'):
            with self.subTest(header=header):
                self.assertRefused(f"curl -s https://dev.example.test/api -H '{header}'")

    def test_a_url_stays_under_the_configured_path(self):
        with mock.patch.object(scope, 'CURL_HOSTS', ('https://api.example.test/v1/',)):
            self.assertAllowed('curl -s https://api.example.test/v1/items')
            self.assertAllowed('curl -s https://api.example.test/v1')
            for url in ('https://api.example.test/admin', 'https://api.example.test/v10/x',
                        'https://api.example.test/v1/../admin',
                        'https://api.example.test/v1/%2e%2e/admin',
                        'https://api.example.test/v1/./x'):
                with self.subTest(url=url):
                    self.assertIn('limited to', self.assertRefused(f'curl -s {url}'))

    def test_a_glob_cannot_build_a_path_after_the_check(self):
        # curl expands these after the hook read the URL: `{x,..}` requests /admin.
        with mock.patch.object(scope, 'CURL_HOSTS', ('https://api.example.test/v1/',)):
            for url in ('/v1/{x,..}/admin', '/v1/[.-.][.-.]/admin', '/v1/{.}{.}/admin',
                        '/v1/item[1-3]'):
                with self.subTest(url=url):
                    self.assertIn('limited to', self.assertRefused(
                        f"curl -s 'https://api.example.test{url}'"))

    def test_a_bare_host_name_allows_only_its_default_ports(self):
        with mock.patch.object(scope, 'CURL_HOSTS', ('good.example.test',)):
            for url in ('http://good.example.test:22/', 'https://good.example.test:6379/',
                        'good.example.test:22', 'https://good.example.test:80/'):
                with self.subTest(url=url):
                    self.assertRefused(f'curl -s {url}')
            for url in ('http://good.example.test:80/', 'https://good.example.test:443/x'):
                with self.subTest(url=url):
                    self.assertAllowed(f'curl -s {url}')
        with mock.patch.object(scope, 'CURL_HOSTS', ('good.example.test:8080/api',)):
            self.assertAllowed('curl -s http://good.example.test:8080/api/x')
            self.assertRefused('curl -s http://good.example.test/api/x')
            self.assertRefused('curl -s http://good.example.test:8080/other')

    def test_a_url_carries_its_scheme(self):
        # Without one, curl guesses the protocol from the host's first label: `ftp.` is FTP
        # on port 21, `dict.` DICT on 2628 — a port the hook never judged (#39 QA).
        with mock.patch.object(scope, 'CURL_HOSTS', ('ftp.example.test',
                                                     'http://dict.example.test/')):
            for url in ('ftp.example.test/x', 'dict.example.test/x', 'ftp.example.test:80/x'):
                with self.subTest(url=url):
                    self.assertIn('scheme', self.assertRefused(f'curl -s {url}'))
            self.assertAllowed('curl -s http://ftp.example.test/x')

    def test_a_redirect_is_never_followed(self):
        # The response names the next host, which the hook never sees.
        for flag in ('-L', '-sL', '--location', '--location-trusted'):
            with self.subTest(flag=flag):
                self.assertRefused(f'curl {flag} https://dev.example.test/api')

    def test_with_no_host_configured_curl_is_refused_entirely(self):
        with mock.patch.object(scope, 'CURL_HOSTS', ()):
            reason = self.assertRefused('curl -s https://dev.example.test/api')
            self.assertIn('no `agents.researcher.curlHosts`', reason)


class TestWriteScope(unittest.TestCase):
    """Relative and absolute paths mean the same thing here — `refuse_write` resolves
    against the repo root, so a checkout under any directory name behaves identically."""

    def repo(self, relative: str) -> str:
        return str(REPO_ROOT / relative)

    def test_the_hook_guards_the_vault_the_config_names(self):
        # The one place the hook's own VAULT is checked rather than used: every other
        # expectation here is computed from the config above.
        self.assertEqual(scope.VAULT, VAULT)

    def test_the_researchers_one_note_is_allowed(self):
        self.assertIsNone(scope.refuse_write(self.repo(f'{VAULT}atlas/concepts/x.md')))

    def test_a_scratchpad_path_is_allowed_for_answer_files_and_probe_output(self):
        self.assertIsNone(scope.refuse_write('/tmp/session/scratchpad/answer.md'))

    def test_the_generated_wiki_is_refused(self):
        self.assertIn(WIKI.rstrip('/'), scope.refuse_write(self.repo(f'{WIKI}index.md')))

    def test_code_and_harness_paths_are_refused(self):
        self.assertIsNotNone(scope.refuse_write(self.repo('modules/core/lib/x.dart')))
        self.assertIsNotNone(scope.refuse_write(self.repo('.claude/skills/vault-wiki-sync/SKILL.md')))

    def test_a_path_outside_the_repository_is_refused(self):
        self.assertIn('outside the repository', scope.refuse_write('/etc/hosts'))

    def test_an_empty_path_is_refused(self):
        self.assertEqual(scope.refuse_write(''), 'no file_path')

    def test_a_relative_path_means_the_same_thing_from_any_directory(self):
        # The harness invokes hooks from the project directory, but a relative path must
        # not mean different things by caller — it now resolves against the repo root.
        import os
        note = f'{VAULT}atlas/concepts/x.md'
        cwd = os.getcwd()
        try:
            os.chdir(REPO_ROOT)
            self.assertIsNone(scope.refuse_write(note))
            with tempfile.TemporaryDirectory() as elsewhere:
                os.chdir(elsewhere)
                self.assertIsNone(scope.refuse_write(note))
                self.assertIsNotNone(scope.refuse_write('lib/main.dart'))
        finally:
            os.chdir(cwd)


class TestProtectedPaths(unittest.TestCase):
    """Some vault notes are owned exclusively by another session.

    Which ones is a project's convention, not the framework's, so the hook reads
    `agents.researcher.protectedPaths` — a prefix list. The default is empty, which is
    why the refusal has to be configurable rather than guessed: a hook that protects
    the wrong directory reads as protection while guarding nothing.
    """

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        # .resolve(): on macOS tempfile hands back /var/... while resolve() yields
        # /private/var/..., and refuse_write compares a resolved path to REPO_ROOT.
        root = pathlib.Path(self._dir.name).resolve()
        self.vault = root / VAULT
        self.works = self.vault / 'efforts' / 'works'
        self.works.mkdir(parents=True)
        self.addCleanup(self._dir.cleanup)
        for attr, value in (('REPO_ROOT', root),
                            ('PROTECTED', (f'{VAULT}efforts/works/',))):
            patch = mock.patch.object(scope, attr, value)
            patch.start()
            self.addCleanup(patch.stop)

    def note(self, name: str) -> str:
        target = self.works / name
        target.write_text('---\ntags: []\n---\n\n# n\n')
        return str(target)

    def test_a_protected_path_is_refused(self):
        reason = scope.refuse_write(self.note('owned.md'))
        self.assertIsNotNone(reason)
        self.assertIn('protectedPaths', reason)

    def test_the_agent_s_own_note_elsewhere_in_the_vault_is_allowed(self):
        target = self.vault / 'calendar' / 'research'
        target.mkdir(parents=True)
        self.assertIsNone(scope.refuse_write(str(target / 'finding.md')))

    def test_nothing_is_protected_by_default(self):
        with mock.patch.object(scope, 'PROTECTED', ()):
            self.assertIsNone(scope.refuse_write(self.note('owned.md')))


class TestNotesHoldingOpenItems(unittest.TestCase):
    """A committed note with an open item belongs to the session driving it, wherever it
    lies — the researcher's own folder included, so no prefix list can say it. The
    researcher's own draft holds items too (the template's Open section) and is untracked
    until `publish`, which is what tells them apart."""

    ITEM = '- [ ] Decide it [status:: open] [raised:: 2026-01-01]'

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.root = pathlib.Path(self._dir.name).resolve()
        self.works = self.root / VAULT / 'calendar' / 'research'
        self.works.mkdir(parents=True)
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        for attr, value in (('REPO_ROOT', self.root), ('PROTECTED', ())):
            patch = mock.patch.object(scope, attr, value)
            patch.start()
            self.addCleanup(patch.stop)

    def note(self, name: str, line: str = '', tracked: bool = False) -> str:
        target = self.works / name
        target.write_text(f'---\ntags: []\n---\n\n# n\n\n{line}\n')
        if tracked:
            subprocess.run(['git', '-C', str(self.root), 'add', str(target)], check=True)
        return str(target)

    def test_a_committed_note_with_an_open_item_is_refused(self):
        for line in (self.ITEM,
                     '- [x] Decided [status:: done] [completed:: 2026-01-01]',
                     '> - [ ] Quoted in a callout [status:: blocked]',
                     '+ [ ] Another bullet [status:: open]',
                     '1. [/] Numbered, half done [status:: open]',
                     'A plain line the ledger counts [status:: open]'):
            with self.subTest(line=line):
                self.assertIn('holds open items',
                              scope.refuse_write(self.note('effort.md', line, tracked=True)))

    def test_the_researchers_own_draft_stays_writable_with_its_open_section(self):
        self.assertIsNone(scope.refuse_write(self.note('draft.md', self.ITEM)))

    def test_a_plain_checkbox_is_not_an_open_item(self):
        self.assertIsNone(scope.refuse_write(self.note('effort.md', '- [ ] buy milk', tracked=True)))

    def test_a_committed_note_without_items_and_a_new_note_stay_writable(self):
        self.assertIsNone(scope.refuse_write(self.note('finding.md', tracked=True)))
        self.assertIsNone(scope.refuse_write(str(self.works / 'not-written-yet.md')))

    def test_every_write_route_gets_the_rule(self):
        held = self.note('effort.md', self.ITEM, tracked=True)
        for tool in ('Write', 'Edit'):
            payload = json.dumps({'agent_type': 'researcher', 'tool_name': tool,
                                  'tool_input': {'file_path': held}})
            with self.subTest(tool=tool), \
                    mock.patch.object(scope.sys, 'stdin', io.StringIO(payload)), \
                    redirect_stderr(io.StringIO()):
                self.assertEqual(scope.main(), 2)
        for command in (f'ls > {held}', f'ls >> {held}'):
            with self.subTest(command=command):
                self.assertIn('holds open items', scope.refuse_bash(command, self.root))
        with mock.patch.object(scope, 'CURL_HOSTS', ('https://example.com/',)):
            for flag in ('-o', '-D'):
                with self.subTest(curl=flag):
                    self.assertIn('holds open items', scope.refuse_bash(
                        f'curl https://example.com/ {flag} {held}', self.root))

    def test_another_spelling_of_the_same_file_is_the_same_note(self):
        held = pathlib.Path(self.note('effort.md', self.ITEM, tracked=True))
        shouted = held.with_name('EFFORT.md')
        if not shouted.exists():
            self.skipTest('case-sensitive filesystem: EFFORT.md is another file')
        self.assertIn('holds open items', scope.refuse_write(str(shouted)))
        folder = self.works.with_name('RESEARCH') / 'effort.md'
        self.assertIn('holds open items', scope.refuse_write(str(folder)))

    def test_a_name_the_filesystem_folds_is_the_same_note(self):
        # Git folds ASCII only; APFS folds and normalises Unicode. Identity sees both.
        for tracked, other in (('café.md', 'CAFÉ.md'), ('straße.md', 'STRASSE.md'),
                               ('élan.md', 'e\u0301lan.md')):
            held = pathlib.Path(self.note(tracked, self.ITEM, tracked=True))
            spelled = held.with_name(other)
            with self.subTest(tracked=tracked, other=other):
                if not spelled.exists():
                    self.skipTest(f'this filesystem keeps {other} apart from {tracked}')
                self.assertIn('holds open items', scope.refuse_write(str(spelled)))

    def test_a_second_name_for_a_tracked_file_is_the_same_note(self):
        held = pathlib.Path(self.note('effort.md', self.ITEM, tracked=True))
        linked = held.with_name('other-name.md')
        scope.os.link(held, linked)
        self.assertIn('holds open items', scope.refuse_write(str(linked)))

    def test_a_name_with_glob_characters_is_taken_literally(self):
        self.note('a.md', self.ITEM, tracked=True)
        self.assertIsNone(scope.refuse_write(self.note('[a]*.md', self.ITEM)))
        self.assertIn('holds open items',
                      scope.refuse_write(self.note('[b]*.md', self.ITEM, tracked=True)))

    def test_an_inherited_index_cannot_answer_for_the_repository(self):
        held = self.note('effort.md', self.ITEM, tracked=True)
        with mock.patch.dict(scope.os.environ, {'GIT_INDEX_FILE': str(self.root / 'empty-index')}):
            self.assertIn('holds open items', scope.refuse_write(held))

    def test_where_git_cannot_answer_the_note_is_refused(self):
        held = self.note('effort.md', self.ITEM)
        with mock.patch.object(scope.subprocess, 'run', side_effect=OSError('no git')):
            self.assertIn('holds open items', scope.refuse_write(held))
        with tempfile.TemporaryDirectory() as raw:           # no repository at all
            root = pathlib.Path(raw).resolve()
            note = root / VAULT / 'n.md'
            note.parent.mkdir(parents=True)
            note.write_text(self.ITEM + '\n')
            with mock.patch.object(scope, 'REPO_ROOT', root):
                self.assertIn('holds open items', scope.refuse_write(str(note)))


class TestSessionScratchpad(unittest.TestCase):
    """With a `session_id` in the payload, only that session's scratchpad counts."""

    def verdict(self, path: str, session: str | None) -> int:
        payload = {'agent_type': 'researcher', 'tool_name': 'Write',
                   'tool_input': {'file_path': path}}
        if session is not None:
            payload['session_id'] = session
        with mock.patch.object(scope.sys, 'stdin', io.StringIO(json.dumps(payload))), \
                redirect_stderr(io.StringIO()):
            return scope.main()

    def test_this_sessions_scratchpad_is_allowed(self):
        self.assertEqual(self.verdict('/private/tmp/claude-501/proj/abc/scratchpad/a.md', 'abc'), 0)
        self.assertEqual(self.verdict('/tmp/claude-501/proj/abc/scratchpad/a.md', 'abc'), 0)

    def test_another_sessions_or_a_folder_of_that_name_is_refused(self):
        for path in ('/private/tmp/claude-501/proj/other/scratchpad/a.md',
                     '/Users/x/other/scratchpad/a.md',
                     '/private/tmp/abc/scratchpad/a.md',
                     '/private/tmp/claude-501/proj/other/abc/scratchpad/a.md',
                     '/private/tmp/claude-501/proj/other/Scratchpad/abc/scratchpad/a.md',
                     '/private/tmp/claude-501/abc/scratchpad/a.md'):
            with self.subTest(path=path):
                self.assertEqual(self.verdict(path, 'abc'), 2)

    def test_without_a_session_id_any_scratchpad_segment_counts(self):
        self.assertEqual(self.verdict('/Users/x/other/scratchpad/a.md', None), 0)

    def test_a_redirect_gets_the_session_rule(self):
        with mock.patch.object(scope, 'SESSION_ID', 'abc'):
            self.assertIsNone(scope.refuse_bash('ls > /tmp/claude-501/proj/abc/scratchpad/a.txt'))
            self.assertIsNotNone(scope.refuse_bash('ls > /tmp/claude-501/proj/other/scratchpad/a.txt'))

    def test_the_session_does_not_outlive_its_decision(self):
        self.verdict('/tmp/claude-501/proj/abc/scratchpad/a.md', 'abc')
        self.assertEqual(scope.SESSION_ID, '')


class TestScratchpad(unittest.TestCase):
    """Outside the repo, a scratchpad is the only sanctioned target — matched as a path
    segment, so a checkout that lives under one keeps its full scope."""

    def test_a_scratchpad_outside_the_repo_is_allowed(self):
        self.assertIsNone(scope.refuse_write('/tmp/session/scratchpad/answer.md'))

    def test_a_repo_path_is_judged_on_its_own_terms_even_under_a_scratchpad_root(self):
        with tempfile.TemporaryDirectory() as raw:
            root = (pathlib.Path(raw).resolve()) / 'scratchpad' / 'MobileCarrier'
            (root / 'lib').mkdir(parents=True)
            (root / VAULT).mkdir(parents=True)
            with mock.patch.object(scope, 'REPO_ROOT', root):
                self.assertIsNotNone(scope.refuse_write(str(root / 'lib' / 'main.dart')))
                self.assertIsNone(
                    scope.refuse_write(str(root / VAULT / 'n.md')))

    def test_a_directory_merely_named_like_one_is_not_a_scratchpad(self):
        self.assertIsNotNone(scope.refuse_write('/tmp/scratchpadding/answer.md'))


class TestHookContract(unittest.TestCase):
    """Exit 0 is 'allowed, or not our business'; exit 2 is 'denied, tell the agent why'."""

    def _run(self, payload: str) -> tuple:
        buffer = io.StringIO()
        with mock.patch.object(scope.sys, 'stdin', io.StringIO(payload)), \
                redirect_stderr(buffer):
            return scope.main(), buffer.getvalue()

    def test_a_human_at_the_keyboard_is_never_constrained(self):
        # PreToolUse omits agent_type for the main session.
        code, _ = self._run('{"tool_name": "Bash", "tool_input": {"command": "git push"}}')
        self.assertEqual(code, 0)

    def test_another_agent_type_passes_through(self):
        code, _ = self._run('{"agent_type": "librarian", "tool_name": "Bash",'
                            ' "tool_input": {"command": "git push"}}')
        self.assertEqual(code, 0)

    def test_the_researcher_is_denied_with_the_reason_on_stderr(self):
        code, err = self._run('{"agent_type": "researcher", "tool_name": "Bash",'
                              ' "tool_input": {"command": "git push"}}')
        self.assertEqual(code, 2)
        self.assertIn('Refused by the Researcher scope', err)

    def test_an_allowed_command_is_not_denied(self):
        code, err = self._run('{"agent_type": "researcher", "tool_name": "Bash",'
                              ' "tool_input": {"command": "grep -rn x docs/"}}')
        self.assertEqual(code, 0)
        self.assertEqual(err, '')

    def test_every_edit_tool_is_scoped_not_just_write(self):
        for tool in ('Write', 'Edit', 'NotebookEdit'):
            with self.subTest(tool=tool):
                code, _ = self._run('{"agent_type": "researcher", "tool_name": "%s",'
                                    ' "tool_input": {"file_path": "lib/x.dart"}}' % tool)
                self.assertEqual(code, 2)

    def test_tools_it_does_not_police_pass_through(self):
        code, _ = self._run('{"agent_type": "researcher", "tool_name": "Read",'
                            ' "tool_input": {"file_path": "/etc/hosts"}}')
        self.assertEqual(code, 0)

    def test_malformed_input_fails_open_rather_than_blocking_the_turn(self):
        self.assertEqual(self._run('not json')[0], 0)

    def test_a_crash_on_the_researchers_call_refuses_it(self):
        # Only exit 2 blocks a PreToolUse call; a crash exits 1, which lets it run.
        with mock.patch.object(scope, 'refuse_bash', side_effect=RuntimeError('boom')):
            code, err = self._run('{"agent_type": "researcher", "tool_name": "Bash",'
                                  ' "tool_input": {"command": "ls"}}')
        self.assertEqual(code, 2)
        self.assertIn('the hook failed', err)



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
    """The hook only runs if settings.json points at it, on PreToolUse, for every tool it
    polices (#42). Conditional, as the inspector's: chiron never writes a consumer's
    settings, so with none here this says so rather than passing or failing a fresh
    install — the installer's plan reports the hook under HOOKS instead."""

    def setUp(self):
        self.settings = settings()
        if self.settings is None:
            self.skipTest('no .claude/settings.json — the hooks are not wired in this repo')
        if 'researcher-scope.py' not in json.dumps(self.settings.get('hooks', {})):
            self.skipTest('researcher-scope.py is not wired in this repo')

    def test_registered_on_pretooluse(self):
        self.assertIn('researcher-scope.py',
                      json.dumps(self.settings['hooks'].get('PreToolUse', [])))

    def test_the_matcher_covers_every_tool_the_hook_polices(self):
        matchers = [entry.get('matcher', '') for entry in self.settings['hooks']['PreToolUse']
                    if 'researcher-scope.py' in json.dumps(entry)]
        self.assertTrue(matchers, 'researcher-scope.py is not registered on PreToolUse')
        for tool in ('Bash', 'Write', 'Edit', 'NotebookEdit'):
            self.assertTrue(any(_selects(m, tool) for m in matchers), f'{tool} is not matched')


if __name__ == '__main__':
    unittest.main()
