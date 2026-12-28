#!/usr/bin/env python3
"""
PreToolUse hook — enforce the Inspector's scope in the harness, not in prose.

The Inspector reviews other people's work and posts to their pull requests, so
two things must be true of it mechanically rather than by good intentions:

  * **It cannot change what the author ships.** No `Edit` tool is granted at all;
    this closes the shell route to the same thing — no `git commit`, no `push`,
    no `checkout` that would flip the branch a human is standing on. (It *may*
    mutate its own scratchpad worktree; see "On worktrees" below for why, and for
    what still holds.)
  * **It cannot reach a tracker except through the client the project configures**
    (`agents.inspector.scripts`). That client exposes no verb that casts a vote or
    moves a work item's state, which is how "the human keeps the sign-off" stops
    being a promise. Raw `curl` at the tracker's API would walk straight around it.

Scoped by `agent_type`, which PreToolUse carries for subagent calls and omits for
the main session — so nothing here constrains a human at the keyboard.

Two rules:
  Bash  — an ALLOWLIST of command heads, plus a per-subcommand allowlist for git.
          Arbitrary interpreters are refused, because `python3 -c "import
          urllib..."` reopens every endpoint the verb list closes. Named scripts
          are the exception, and only those that read: the configured tracker
          client, the vault reporters and the grader with their write flags
          refused, and `unittest discover` over one of the repo's own test
          directories.
  Write — the session scratchpad only. The findings file and working notes; never
          the repository, in any checkout of it. A `>` redirect, `git worktree add` and
          `remove` get the same rule, and every path is judged where the OS lands it —
          symlinks followed, and a `..` read after the link before it, never cleaned by
          spelling first.

Which scratchpad. The harness names it: the PreToolUse payload's `session_id` is the
folder above `scratchpad` under Claude Code's temp root (`/tmp/claude-<uid>/<project>/
<session_id>/scratchpad`), and a subagent's payload carries its parent's. So a folder
named `scratchpad` in another repository, or another session's, is refused (#20).
**Where the harness sends no `session_id`, the hook falls back to the older rule — any
path with a `scratchpad` segment, outside the repository** — because that is all it can
know; a harness that sends one gets the stricter rule.

On worktrees: the Inspector reviews a PR branch in a worktree it creates under the
scratchpad (`git worktree add --detach`), never by checking out in place. It removes
only `<scratchpad>/<name>`, and never runs `worktree prune`, which would delete the
record of every worktree whose folder is missing, the author's included. A line that
adds a worktree does nothing else that writes: the checkout can plant a committed
symlink where a later write on the same line lands, after the hook judged it.

On the toolchain (`agents.inspector.buildCommands`): a build tool runs code — the
branch's build scripts, `npm install`'s lifecycle hooks, a Makefile — so listing one
there grants the inspector that execution, as running a test suite always has. What the
hook adds is *where* it starts: in this repository or a worktree git registered, never
another folder; in the scratchpad only in such a worktree whose committed links, and the
links at its top, all stay in the scratchpad. It refuses the common options that point a
tool elsewhere (`-C`, `--directory`, `--prefix`, … abbreviated or in a short-flag
cluster), but it cannot know every tool's options (`make -f`, `go build -o`, `npm exec`),
so this is a guard on the obvious routes, not a sandbox: list only tools you would let
the inspector run. Temp files: `mktemp` and every
`NAME=value` (`TMPDIR=` included) stay refused outright, so nothing is created in the
system temp dir by a command the hook allowed.

Note precisely what that means for writes, because it is easy to read the rule as
stronger than it is. `refuse_write` allows a path in the session scratchpad, so
a write *into that worktree* is allowed — it is a checkout, but it is the agent's
own disposable one. This is deliberate rather than an oversight: reverting a hunk
and re-running the test is how the Inspector checks that a test would actually have
failed without the change (runbook Step 5b), and that is impossible if every
checkout is closed to it.

The guarantee that carries the weight is therefore not "it cannot write to a
checkout" but "no edit of its can reach the author's branch or the remote":
`commit`, `push`, `checkout`, `reset`, `rebase`, `merge` and `cherry-pick` are all
refused below, and the repository proper is closed because it has no `scratchpad`
segment. A worktree parked anywhere else is closed for the same reason.

Exit codes (PreToolUse contract):
  0 — allowed, or not our business
  2 — denied, or the hook crashed (fail closed); stderr goes back to the agent
"""
from __future__ import annotations

import json
import pathlib
import os
import re
import subprocess
import sys

AGENT = 'inspector'
REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


#: Why the config could not be read, when a config file exists and could not be: every
#: call this hook judges is then refused. Read as empty instead, the boundaries the
#: project configured (`protectedPaths`, the vault's own path) would silently lift.
CONFIG_ERROR = ''


def _config() -> dict:
    """`aios.config.toml` (or a not-yet-converted `aios.config.json`), or an empty config
    if the aiOS is not installed here. A file that exists but cannot be read — it does
    not parse, or this interpreter predates Python 3.11's TOML parser — sets
    CONFIG_ERROR, and the hook refuses rather than run unconfigured."""
    global CONFIG_ERROR
    aios = REPO_ROOT / 'aiOS'
    toml, legacy = aios / 'aios.config.toml', aios / 'aios.config.json'
    path = legacy if not toml.exists() and legacy.exists() else toml
    if not path.exists():
        return {}
    try:
        if path is legacy:
            return json.loads(legacy.read_text(encoding='utf-8'))
        import tomllib
        return tomllib.loads(toml.read_text(encoding='utf-8'))
    except ImportError:
        CONFIG_ERROR = (f'aiOS/{path.name} needs Python 3.11 or newer to read, and this hook '
                        f'runs on {sys.version.split()[0]} ({sys.executable}). Wire the hook '
                        f'to a newer python3.')
    except (OSError, ValueError, RecursionError) as error:
        CONFIG_ERROR = (f'aiOS/{path.name} cannot be read ({type(error).__name__}), so the '
                        f'boundaries it configures are unknown. Fix the file.')
    return {}


def _section(config) -> dict:
    """`agents.inspector`, or {} when any level of it is not an object. Read at import,
    before `main` can refuse on a crash — a malformed config must not exit 1, which lets
    the call run."""
    agents = config.get('agents') if isinstance(config, dict) else None
    section = agents.get(AGENT) if isinstance(agents, dict) else None
    return section if isinstance(section, dict) else {}


def _names(value) -> tuple[str, ...]:
    return tuple(v for v in value if isinstance(v, str)) if isinstance(value, list) else ()


_AGENTS = _section(_config())

# Read-only shell. Nothing here writes to the repo, the remote, or the board — and
# the heads that *can* run a program or write a file through some flag (`sort`, `uniq`,
# `rg`, `sed`, `find`) are judged by `refuse_head`, not waved through. Gone entirely:
# `awk` (`system()`), `file` (`-C` writes), `mktemp`.
ALLOWED_HEADS = {
    'grep', 'egrep', 'fgrep', 'rg', 'find', 'ls', 'cat', 'head', 'tail', 'wc',
    'sort', 'uniq', 'cut', 'tr', 'jq', 'shasum', 'sha256sum', 'stat',
    'basename', 'dirname', 'echo', 'printf', 'true', 'diff', 'date', 'pwd', 'sed',
}
# The command reader and the read-only heads' option lists below are copied, unchanged,
# into researcher-scope.py (#19); `test_researcher_scope.TestTheReaderIsTheInspectors`
# lists them and fails when the copies differ. Change both, or neither.
# Options that make an otherwise read-only head run a program or write a file. Matched
# by prefix, because GNU long options accept any unambiguous abbreviation.
HEAD_REFUSED_OPTIONS = {
    'sort': ('--output', '--compress-program', '--batch-size', '--temporary-directory',
             '-o', '-T'),
    'rg': ('--pre',),
    'find': ('-exec', '-execdir', '-ok', '-okdir', '-delete', '-fprint', '-fprintf',
             '-fls'),
}
# `sed` reads a line range and nothing else: `-i` edits in place and a `w` command
# writes, so only `sed -n '<range>p' <file>` is let through. An address holds no backslash:
# sed reads `\/` as a literal slash, so `/\/,/w ./p` is one address and a `w` (#66).
SED_PRINT = re.compile(r'^(?:\d+|\$|/[^/\\]*/)(?:,(?:\d+|\$|/[^/\\]*/))?p$')

#: The toolchain the Inspector runs to turn opinions into facts — `agents.inspector.
#: buildCommands` in aios.config.toml, e.g. ["flutter", "dart", "go", "npm"]. Empty by
#: default: a framework cannot know a project's build tool, and guessing one grants a
#: shell head nobody asked for. With none configured the Inspector can still read the
#: diff and run the aiOS suites; it reports that it could not run the project's own.
BUILD_HEADS = set(_names(_AGENTS.get('buildCommands')))

# git subcommands that only read, plus `worktree` — which is how a PR branch gets
# reviewed without touching the checkout a human is working in. `checkout` and
# `switch` are absent on purpose: either would move someone's branch under them.
GIT_READONLY = {
    'fetch', 'diff', 'log', 'show', 'status', 'rev-parse', 'ls-remote', 'ls-files',
    'merge-base', 'blame', 'describe', 'cat-file', 'branch', 'remote', 'shortlog',
    'rev-list', 'name-rev', 'symbolic-ref', 'config', 'ls-tree',
}
# Global options that take a value, so the value is not mistaken for the subcommand.
# `-c key=value` is deliberately absent: a config override can run a command
# (`core.fsmonitor`, `diff.external`), so `git -c … diff` stays refused. So are
# `--git-dir` and `--work-tree`: git must open a repository the hook picked.
GIT_VALUE_OPTIONS = {'-C', '--namespace'}
# Options that run a program or write a file, on whichever read verb carries them —
# `fetch --upload-pack='<cmd>' .` runs <cmd>, `diff --output=<file>` overwrites it.
# Matched by prefix, since git accepts any unambiguous abbreviation (`--upload-pac`).
GIT_REFUSED_OPTIONS = ('--upload-pack', '--receive-pack', '--exec', '--output',
                       '--ext-diff', '--textconv', '--refmap')
# The forms of the three dual-use verbs that only read.
GIT_BRANCH_READ = {'-a', '--all', '-r', '--remotes', '-v', '-vv', '--verbose',
                   '--show-current', '--list', '-l', '--contains', '--no-contains',
                   '--merged', '--no-merged', '--points-at', '--sort', '--format'}
GIT_REMOTE_READ = {'show', 'get-url', '-v', '--verbose'}
# The only other global options let through. Anything else before the subcommand is
# refused rather than skipped: `-c` and `--config-env` set config for one run, and config
# can name a command (`core.fsmonitor`, `diff.external`) that the read-only verb then runs.
GIT_GLOBAL_FLAGS = {'--no-pager', '-P', '--version', '--help'}
# `git config` reads or writes; only the reading forms are let through, because a written
# `core.fsmonitor` is run by the very next `git status`.
GIT_CONFIG_READ = {'--get', '--get-all', '--get-regexp', '--list', '-l'}
GIT_CONFIG_READ_VERBS = {'get', 'list'}          # the subcommand syntax of newer git
# Options that take no value and only say where to read or how to print. They may come
# before the read word; one that takes a value (`--file f`, `--default x`) may not, since
# the hook would have to know which word is its value.
GIT_CONFIG_MODIFIERS = {'--global', '--local', '--system', '--worktree', '--show-origin',
                        '--show-scope', '--name-only', '--null', '-z'}
#: The heads whose arguments may hold a quoted newline (`commands_joins_and_writes`).
#: Each hook names its own: a multi-line value is safe only where the hook knows the
#: program takes it as one value.
MULTILINE_HEADS = ()
# The options fetch, ls-remote and remote show may be given, spelled in full. git also
# takes a shortened long option (`--refm`) and a cluster of short ones (`-qo`), and either
# can turn the word the hook reads as the remote into an option's value, leaving git a
# different remote. So every other `-…` word is refused — `-u` among them, which older
# gits read on ls-remote as `--upload-pack` (#67).
# Those whose value may be the next word, so the value is not read as the remote:
GIT_REMOTE_VALUE_OPTIONS = {
    '--depth', '--deepen', '--shallow-since', '--shallow-exclude', '-o',
    '--server-option', '--negotiation-tip', '-j', '--jobs', '--filter', '--sort',
}
GIT_REMOTE_FLAGS = {
    '-q', '--quiet', '-v', '--verbose', '--all', '--multiple', '-p', '--prune', '-P',
    '--prune-tags', '-t', '--tags', '-n', '--no-tags', '--dry-run', '-f', '--force',
    '--atomic', '--unshallow', '--update-shallow', '--progress', '--no-progress',
    '--porcelain', '--write-fetch-head', '--no-write-fetch-head', '-k', '--keep', '-a',
    '--append', '--no-recurse-submodules', '--show-forced-updates',
    '--no-show-forced-updates', '--refetch', '-4', '--ipv4', '-6', '--ipv6',
    '--heads', '--branches', '--refs', '--get-url', '--symref', '--exit-code',
}
# A remote git reaches over the network: `scheme://` other than file, or scp-like
# `[user@]host:path` (a colon before any slash). `<helper>::` is neither.
NETWORK_REMOTE = re.compile(r'^(?!file:)(?:[a-z][a-z0-9+.-]*://|[^/:<>=]+:(?!:))')
# `prune` is not here: it deletes the records of every worktree whose folder is missing —
# the author's and any other agent's included — and a review has no use for it (#26).
GIT_WORKTREE_OK = {'add', 'list', 'remove'}

# `python3` is allowed ONLY as a launcher for a named script — never `-c`, never a
# heredoc, never a module. Two kinds are named.
#
# The project's pull-request client, from `agents.inspector.scripts` — chiron's own
# `aiOS/tools/inspector/pr.py`, or one the project wrote. Its verb list is what keeps the
# sign-off with the human. With none configured, mode 2 (review a pull request) is
# simply unavailable and the runbook says so.
SCRIPTS = _names(_AGENTS.get('scripts'))
# The vault reporters. Without these a review of a docs change cannot reproduce the
# one class of evidence such a PR actually carries — lint state, wiki drift, whether
# a note is capture-ready — so the Inspector is left restating the author's own
# numbers back at them, which is not verification. `researcher-scope.py` already
# admits `research-capture.py` on the same reasoning.
#
# **Each maps to the flags it MAY be given, and every other `-…` word is refused.**
# This is an allowlist on purpose. Blocklisting the write flags was tried first and
# was not a boundary: argparse accepts `--u` for `--update`, and the shell hands the
# hook `--upd\atex` or `$(echo --update)` while argparse receives the real spelling.
# Enumerating what may be passed survives both, because an obfuscated flag is still
# an unrecognised `-…` word.
#
# `commands()` refuses `&`, `$(…)` and every other shape it cannot read as plain
# words, so the flags checked here are the flags the script receives.
#
#   vault-lint.py   --fix     rewrites `created:` frontmatter
#   wiki-sync.py    --update  re-snapshots the drift baseline, which would let a
#                             reviewer silently bless the drift it was sent to find
# `research-capture.py` and `note-review.py` have no write verb at all.
READ_ONLY_FLAGS = {
    'aiOS/tools/vault/vault-lint.py': ('-q', '--quiet', '-c', '--categories'),
    'aiOS/tools/wiki/wiki-sync.py': ('-q', '--quiet'),
    'aiOS/tools/vault/research-capture.py': (),
    'aiOS/tools/vault/note-review.py': ('--json',),
    # No write path except `--fix`, which is absent from this list and therefore
    # refused. A reviewer is asked to reproduce a PR body's numbers; this is the
    # tool that measures them.
    'aiOS/tools/vault/verify-claims.py': (),
    # Writes nothing; a review of a detector change reproduces its exit code (#26). Its
    # whole option list is `--json` and `--only <check>`, so there is no write flag to keep
    # out — the list is still an allowlist, so a flag it gains later is refused until named.
    'aiOS/tools/vault/contradiction-check.py': ('--json', '--only'),
    # The aiOS invariants in the report's last section live nowhere else. Bare, it
    # rewrites vault-report.md, so `--stdout` is not just allowed but required.
    'aiOS/tools/vault/vault-report.py': ('--stdout',),
    # Reads a findings file and prints a verdict on it; it has no write path at all.
    'aiOS/tools/inspector/grading.py': ('--pr',),
}
ALWAYS_OK = ('-h', '--help')
# A reporter whose *default* is to write: allowed only with the flag that makes it print.
REQUIRED_FLAGS = {'aiOS/tools/vault/vault-report.py': '--stdout'}

# `python3 -m` is otherwise refused (`-m http.server`, `-m pip`), with one shape let
# through: unittest discovery over a test directory of this repo's own Python — the same
# thing `aiOS/tools/run-tests.sh` does per suite, which is already allowed. Running one
# suite is what lets a reviewer re-run the test a PR body names, or a guard check,
# without waiting on all of them. `-I` isolates the interpreter from the cwd and is
# harmless; `-t` would move the import root and is refused by not being matched. The
# package's suites nest (`aiOS/tools/aios/core/tests`), so a tools path may be deep.
# A project's own hook tests sit in `.claude/hooks/local/tests`, which the runner runs too.
UNITTEST_RE = re.compile(
    r'^python3?\s+(?:-I\s+)?-m\s+unittest\s+discover\s+-s\s+'
    r'(\S*(?:\.claude/hooks/(?:local/)?tests|\.claude/skills/[\w-]+/tests|aiOS/tools/(?:[\w-]+/)+tests))/?'
    r'(?:\s+-p\s+[\w*.]+)?(?:\s+-v)?(?:\s+2>(?:&1|/dev/null))?\s*$')

# The repo's own test runner. A PR body's test counts are among the most-quoted and
# most-decayed numbers in it, and a reviewer who cannot run the suite can only repeat
# the author's figure — which is how "543 tests" survived two passes while the real
# number was 545. Matched by exact path, never a general shell: `bash`, `sh` and
# `./anything-else.sh` stay refused.
#
# Read-only by inspection: the runner only discovers `tests/` dirs and shells
# `python3 -m unittest`; the suites redirect every write at a temp git repo and mock
# the network (`.claude/hooks/tests/README.md`).
#
# Honest limit: discovery imports whatever `test_*.py` it finds, so inside a review
# worktree this runs the branch's code — which is what reviewing a branch means. A
# suite, a reporter or this runner is therefore only run from the repo or a worktree
# git registered (`in_review_tree`), never from a file the agent wrote elsewhere.
# `2>&1` and `2>/dev/null` are allowed: a failing run is unreadable without them and
# neither names a file. A `>` to a path is taken off by the reader and given the Write rule.
RUNNER_RE = re.compile(
    r'^(?:\./)?\S*aiOS/tools/run-tests\.sh(?:\s+-v|\s+--coverage|\s+--list)?'
    r'(?:\s+2>(?:&1|/dev/null))?\s*$')
REPORTER_RE = re.compile(
    r'^python3?\s+(\S*(?:' +
    '|'.join(re.escape(name) for name in READ_ONLY_FLAGS) +
    r'))\b(.*)$'
)

ENV_ASSIGN = re.compile(r'^\w+=')
#: The only operators a command may join with. `;`, `||`, a lone `&` and subshells are
#: refused rather than interpreted — fewer shapes, fewer places to read wrongly.
ALLOWED_OPERATORS = {'&&', '|'}
OPERATORS = ('&&', '||', '>>', '<<', '>&', '&>', '<&', '>|', '|', '&', ';', '<', '>',
             '(', ')')
#: Characters the shell expands outside single quotes ($ and ` inside "…" too).
EXPANSION_CHARS = set('{}*?[')
#: The unquoted name before the first unquoted `=` (or `+=`) of a word bash reads as an
#: assignment, and so expands a `~` after an unquoted `=` or `:` in — quotes after it or
#: not (`a="x":~/x`). zsh does not. Any non-ASCII character counts as a name character:
#: macOS bash reads a UTF-8 name a byte at a time and takes some bytes for letters, so it
#: expands `ê=~/x` (QA of #40) — and a refusal too many is the safe side.
ASSIGNMENT_NAME = re.compile(r'(?:[A-Za-z_]|[^\x00-\x7f])(?:[A-Za-z0-9_]|[^\x00-\x7f])*\+?')


class _Reject(Exception):
    pass


def _lex(command: str) -> list[tuple[str, str]]:
    """The command as the shell's tokeniser sees it: ('word', text) and ('op', text).

    Hand-written rather than regex-then-shlex, because every review of the earlier
    reader found a new place where stripping or splitting text *before* the quoting was
    read gave the hook a different command than the shell: an escaped quote, a `#`
    hiding a quote, `c16>&1`, `w\\ 2>&1`. Here quoting, escapes and operators are read
    in one pass, left to right, as the shell does.

    A redirection's file descriptor is the word right before it only when that word is
    unquoted digits: `2>&1` is fd 2, `w\\ 2>&1` is the word `w 2` and then `>&1`.

    A `~` is expanded here, where bash and zsh both expand it and nowhere else: a bare
    `~` at the very start of a word, unquoted, before a `/` or the word's end
    (`_expand_tilde`). Every word is then what the program receives, so nothing
    downstream expands a path again — a `'~/x'`, `\\~/x`, `a~/x` or the `~/x` in `-o~/x`
    is a folder named `~` in both shells (#40). Where the two shells disagree the hook
    cannot know which path is meant, so it refuses: a `~` after empty quotes (`''~/x`), a
    tilde-prefix with a quoted part (`~'me'/x`, `~\\/x`), any `~name` (a user in bash; in
    zsh also any variable, `~HOME`), an unquoted `~` after an unquoted `=` or `:` in a word
    whose unquoted `NAME=` or `NAME+=` makes bash read it as an assignment (`a=~/x`,
    `a="x":~/x`, `a+=~/x`: bash expands them), and a word whose first character, empty
    quotes aside, is an unquoted `=` (zsh's `=git`, `''=git`, is git's own path).
    """
    # A newline is read only inside '…', where the shell keeps every character as it is.
    # Anywhere else it ends a command, or a backslash before it is a line continuation
    # the shell deletes (`--upload-pa\\<newline>ck=` runs as `--upload-pack=`), inside
    # "…" too. One command per call; `commands_joins_and_writes` says which command may
    # carry a quoted one.
    if '\r' in command:
        raise _Reject('one command per call — no carriage returns, quoted or escaped')
    tokens: list[tuple[str, str]] = []
    word, plain_digits, started, quote = '', True, False, None
    # The word began with an unquoted `~`; where its first quoted or escaped character
    # is; the last character added unquoted (None after a quoted one).
    # Where its first unquoted `/` is — the tilde-prefix's end. Whether it is shaped like
    # an assignment: None until its first unquoted `=`.
    tilde, quoted_at, last_plain, slash_at, assignment = False, None, None, None, None
    i, n = 0, len(command)

    def end_word():
        nonlocal word, plain_digits, started, tilde, quoted_at, last_plain, slash_at, assignment
        if started:
            tokens.append(('word', _expand_tilde(word, quoted_at, slash_at)
                           if tilde else word))
        word, plain_digits, started = '', True, False
        tilde, quoted_at, last_plain, slash_at, assignment = False, None, None, None, None

    def mark_quoted():
        nonlocal quoted_at, last_plain
        if quoted_at is None:
            quoted_at = len(word)
        last_plain = None

    while i < n:
        char = command[i]
        if char == '\n' and quote != "'":
            raise _Reject("one command per call — a newline only inside '…'")
        if quote == "'":
            if char == "'":
                quote = None
            else:
                mark_quoted()
                word += char
            i += 1
            continue
        if quote == '"':
            if char == '"':
                quote = None
            elif char in '$`':
                raise _Reject(f'`{char}` inside double quotes expands; spell the value out')
            elif char == '\\' and i + 1 < n:
                following = command[i + 1]
                if following == '\n':
                    raise _Reject('a backslash before a newline — the shell deletes both')
                mark_quoted()
                word += following if following in '$`"\\' else '\\' + following
                i += 1
            else:
                mark_quoted()
                word += char
            i += 1
            continue
        if char in ' \t':
            end_word()
        elif char == '\\':
            if i + 1 >= n:
                raise _Reject('a trailing backslash')
            if command[i + 1] == '\n':
                raise _Reject('a backslash before a newline — the shell deletes both')
            mark_quoted()
            word += command[i + 1]
            started, plain_digits = True, False
            i += 1
        elif char in ('"', "'"):
            mark_quoted()
            quote, started, plain_digits = char, True, False
        elif char == '#' and not started:
            raise _Reject('a `#` comment — the shell drops what follows it, so the hook '
                          'would judge text that never runs')
        elif char in '$`':
            raise _Reject(f'an unquoted `{char}` expands into words the hook never saw; '
                          'spell values out')
        elif char in EXPANSION_CHARS:
            raise _Reject(f'an unquoted `{char}` — the shell expands braces and globs into '
                          "words the hook never saw; quote patterns in '…'")
        elif char in '|&;<>()':
            op = next(o for o in OPERATORS if command.startswith(o, i))
            fd = None
            if op[0] in '<>' or op in ('>&', '<&'):
                if started and plain_digits and word:
                    fd = word                       # `2>`: the digits are the fd
                    word, plain_digits, started = '', True, False
            end_word()
            tokens.append(('op', op if fd is None else fd + op))
            i += len(op)
            continue
        else:
            if char == '~' and not started:
                tilde = True
            elif char == '~' and not word:
                raise _Reject('a `~` after empty quotes — zsh expands it and bash does not; '
                              'spell the path out')
            elif char == '~' and last_plain in ('=', ':') and assignment:
                raise _Reject('an unquoted `~` after `=` or `:` in a NAME=value word — bash '
                              'expands it there and zsh does not; spell the path out')
            elif char == '=' and not word and i + 1 < n and command[i + 1] not in ' \t':
                # `not word`: empty quotes before it (`''=git`) still leave zsh's `=`
                # at the word's start.
                raise _Reject('a word starting with `=` — zsh replaces `=name` with the path '
                              'of the command `name`; quote it')
            if char == '=' and assignment is None:
                assignment = quoted_at is None and bool(ASSIGNMENT_NAME.fullmatch(word))
            if char == '/' and slash_at is None:
                slash_at = len(word)
            word += char
            last_plain = char
            started = True
            if not char.isdigit():
                plain_digits = False
        i += 1
    if quote:
        raise _Reject('unbalanced quotes')
    end_word()
    return tokens


def _expand_tilde(word: str, quoted_at: int | None, slash_at: int | None) -> str:
    """[word], which began with an unquoted `~`, as bash and zsh both expand it: a bare
    `~` before the first unquoted `/` (or the word's end) becomes the home directory.

    Refused where they disagree or the hook cannot know: a quoted part in the prefix
    (`~'me'/x`, `~\\/x`, `~''/x` — literal to bash, expanded by zsh), and any `~name`:
    a user's home, or in zsh also a variable's value (`~HOME`), a named directory, or the
    directory stack (`~+`, `~-`, `~1`)."""
    end = len(word) if slash_at is None else slash_at
    if quoted_at is not None and quoted_at <= end:
        raise _Reject('a `~` whose prefix is partly quoted — bash takes it literally and zsh '
                      'expands it; spell the path out')
    if end > 1:
        raise _Reject(f'`{word[:end]}` — a user\'s home, or in zsh a variable or named '
                      'directory, which the hook cannot resolve; spell the path out')
    return os.path.expanduser('~') + word[end:]


def _harmless_redirect(op: str, target: tuple[str, str] | None) -> bool:
    """`[n]>&m`, `[n]>/dev/null` and `&>/dev/null` — the redirections naming no file."""
    if target is None or target[0] != 'word':
        return False
    fd, sign = op.rstrip('>&<|'), op[len(op.rstrip('>&<|')):]
    if fd and not fd.isdigit():
        return False
    if sign == '>&':
        return target[1].isdigit()
    if sign in ('>', '&>') and (sign == '>' or not fd):
        return target[1] == '/dev/null'
    return False


def _file_redirect(op: str, target: tuple[str, str] | None) -> bool:
    """`[n]>file`, `[n]>>file`, `[n]>|file` and `&>file` — a redirection that writes the
    file it names. It is let through only to a target the Write rule allows (#26), judged
    in the directory the command runs in, after symlinks."""
    if target is None or target[0] != 'word' or not target[1]:
        return False
    fd, sign = op.rstrip('>&<|'), op[len(op.rstrip('>&<|')):]
    if fd and not fd.isdigit():
        return False
    return sign in ('>', '>>', '>|') or (sign == '&>' and not fd)


def commands(command: str) -> tuple[list[list[str]] | None, str | None]:
    parsed, reason, _ = commands_and_joins(command)
    return parsed, reason


def commands_and_joins(command: str):
    parsed, reason, joins, _ = commands_joins_and_writes(command)
    return parsed, reason, joins


def commands_joins_and_writes(command: str):
    """The simple commands in [command], each a list of plain words, the operators
    joining them and, per command, the files its redirections write — or why the command
    is not that shape.

    **Strict on purpose.** Plain words joined by `&&` or `|`, with only the
    redirections `[n]>&m`, `[n]>/dev/null`, `&>/dev/null` and a write to a named file
    (`>`, `>>`, `>|`, `&>`), which `refuse_bash` gives the Write rule. No newlines outside '…', no
    comments, no `;`, `||`, lone `&`, subshells, heredocs or input redirections, no
    unquoted `$`, backtick, brace or glob, no leading `NAME=value`.
    """
    try:
        tokens = _lex(command)
    except _Reject as reason:
        return None, str(reason), [], []
    out: list[list[str]] = [[]]
    writes: list[list[str]] = [[]]
    joins: list[str] = []
    i = 0
    while i < len(tokens):
        kind, text = tokens[i]
        if kind == 'word':
            out[-1].append(text)
        elif any(c in text for c in '<>'):
            target = tokens[i + 1] if i + 1 < len(tokens) else None
            if _file_redirect(text, target) and target[1] != '/dev/null':
                writes[-1].append(target[1])
            elif not _harmless_redirect(text, target):
                return None, (f'`{text}` — a redirection reads a file the hook does not '
                              'see, or names none; only `2>&1`, `>/dev/null` and a `>` '
                              'into your scratchpad are allowed'), [], []
            i += 1                                  # skip its target
        elif text in ALLOWED_OPERATORS:
            out.append([])
            writes.append([])
            joins.append(text)
        else:
            return None, (f'`{text}` — join commands with `&&` or `|` only'), [], []
        i += 1
    if any(not words for words in out):
        return None, 'an operator with no command on one side', [], []
    for words, targets in zip(out, writes):
        # A quoted newline is one word to the shell and several lines to the program that
        # gets it: a second `sed` command, a second pattern, a header of its own. Only an
        # argument of a head in MULTILINE_HEADS may hold one, never its first two words.
        if any('\n' in word for word in (*words[:2], *targets)) or (
                words[0] not in MULTILINE_HEADS and any('\n' in word for word in words)):
            return None, ('a newline inside quotes — ' + (
                'only an argument of a named script may span lines' if MULTILINE_HEADS
                else 'one line per command')), [], []
    for words in out:
        if ENV_ASSIGN.match(words[0]):
            return None, (f'`{words[0]}` — a leading NAME=value can turn a read into a '
                          'command (GIT_EXTERNAL_DIFF, GIT_CONFIG_*, PYTHONPATH)'), [], []
    return out, None, joins, writes


def _resolve(path: str, cwd: pathlib.Path) -> pathlib.Path:
    """Where the SHELL's `cd` goes: `..` removed by spelling, as `cd` (logical, the default
    in bash and zsh) does before it changes directory. Only `cd` is judged this way.
    [path] is a word as `_lex` gives it, `~` already expanded where the shell expands it,
    so nothing is expanded here: a `~` left in it is a folder of that name (#40)."""
    target = pathlib.Path(path)
    return pathlib.Path(os.path.normpath(target if target.is_absolute() else cwd / target))


def _land(path: str, cwd: pathlib.Path) -> pathlib.Path:
    """Where a PROGRAM given [path] lands: git's `-C`, a script python opens, a file a
    write creates. The OS walks the path one component at a time and follows a symlink
    before it reads the `..` after it, so `link/..` is the parent of wherever `link`
    points — not the folder `link` sits in, which is what `normpath` would say (#23).
    A path not made yet is resolved as far as it exists. As for `_resolve`, a `~` left in
    [path] is a folder of that name (#40)."""
    return pathlib.Path(os.path.realpath(cwd / path))


def _within(path, root) -> bool:
    """[path] is [root] or inside it, by file identity, not by spelling.

    macOS paths ignore case, so `/USERS/…/repo/x` names the repo while comparing as a
    different string; `samefile` compares the files. A path not yet created is judged
    by its nearest existing ancestor.
    """
    candidate = pathlib.Path(os.path.realpath(path))
    if not os.path.exists(root):
        # Nothing on disk to compare by identity (a root git lists is always there, so
        # this is a test's fixture): fall back to the resolved spelling.
        real = os.path.realpath(root)
        return str(candidate) == real or str(candidate).startswith(real + os.sep)
    for ancestor in (candidate, *candidate.parents):
        if os.path.exists(ancestor):             # Path.exists raises on a long name (3.12)
            try:
                if os.path.samefile(ancestor, root):
                    return True
            except OSError:
                return False
    return False


def _registered_roots() -> set[str]:
    """This repository and the live worktrees git itself registered for it.

    A worktree git lists as `prunable` has lost its directory, and anyone could
    recreate that path as a repository of their own — so it counts only while its
    `.git` is there.
    """
    roots = {os.path.realpath(REPO_ROOT)}
    try:
        listing = subprocess.run(
            ['git', '-C', str(REPO_ROOT), 'worktree', 'list', '--porcelain'],
            capture_output=True, text=True, timeout=5, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return roots
    for block in listing.split('\n\n'):
        lines = block.splitlines()
        path = next((l[len('worktree '):] for l in lines if l.startswith('worktree ')), None)
        if not path or any(l.startswith('prunable') for l in lines):
            continue
        if os.path.exists(os.path.join(path, '.git')):
            roots.add(os.path.realpath(path))
    return roots


def _abbreviates(word: str, refused: tuple[str, ...]) -> str | None:
    """The refused option [word] spells, allowing any unambiguous abbreviation."""
    name = word.split('=', 1)[0]
    for option in refused:
        if option.startswith('--'):
            if name.startswith('--') and len(name) > 2 and option.startswith(name):
                return option
        elif name.startswith(option):                   # `-o` / `-ofile` / `-T…`
            return option
    return None


def _git_globals(words: list[str]) -> list[str]:
    """The words before git's subcommand: its global options and their values."""
    out, skip = [], False
    for word in words[1:]:
        if skip:
            skip = False
        elif word in GIT_VALUE_OPTIONS:
            skip = True
        elif not word.startswith('-'):
            break
        out.append(word)
    return out


def _remote_names() -> set[str]:
    """The remotes this repository's config names, or none when it cannot be read — so a
    failed lookup refuses every named remote rather than passing one."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    try:
        listed = subprocess.run(
            ['git', '-C', str(REPO_ROOT), '-c', 'core.fsmonitor=false', 'config',
             '--get-regexp', r'^remote\..*\.url$'],
            capture_output=True, text=True, env=env, timeout=10, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    return {line.split(' ', 1)[0][len('remote.'):-len('.url')] for line in listed.splitlines()}


def refuse_remote(rest: list[str], every: bool = False) -> str | None:
    """Refuse a fetch, ls-remote or remote show from anything but a remote this
    repository's config names, or a network URL (#67).

    git runs upload-pack in a local remote, and upload-pack reads that remote's config —
    which the inspector wrote, if the remote is a repository under its scratchpad. Probed on
    git 2.54, no command-naming key there ran during fetch or ls-remote; refused anyway,
    since a git release can change that and a review has no use for such a remote.
    """
    operands, skip = [], False
    for word in rest:
        if skip:
            skip = False
        elif word in GIT_REMOTE_VALUE_OPTIONS:
            skip = True
        elif word.startswith('-') and word.split('=', 1)[0] not in (
                GIT_REMOTE_FLAGS | GIT_REMOTE_VALUE_OPTIONS):
            return (f'Spell each option of this git command in full and on its own, not '
                    f'`{word}`: git reads a shortened or clustered option differently from '
                    'this check, and can take the remote it judged as an option value.')
        elif not word.startswith('-'):
            operands.append(word)
    remotes = operands if every or '--multiple' in rest else operands[:1]
    names = _remote_names() if remotes else set()
    for remote in remotes:
        if remote not in names and not NETWORK_REMOTE.match(remote):
            return (f'Fetch from a named remote such as origin, not `{remote}`: a local '
                    'remote runs git in that repository, under config the inspector could '
                    'have written.')
    return None


def refuse_git(words: list[str], cwd: pathlib.Path) -> str | None:
    # The repository git opens must be one git registered — never a directory the
    # agent could have filled with a `config` of its own (a bare repository needs no
    # `.git`), so this checks identity rather than looking for `.git` in a path.
    # git changes into each `-C` in turn the way the OS does, following a symlink before
    # the `..` after it — so `<root>/link/..` is judged where git really opens (#23).
    #
    # Only a `-C` *before* the subcommand moves git. After it, `-C` is the verb's own flag
    # (`diff -C`, `log -C`, `blame -C`: find copies) and the next word is a path or a ref.
    # Reading it as a directory judged a folder git never opened, and skipped that word's
    # option check, so `diff -C --output=<file>` wrote outside the scratchpad (#26 QA).
    where, previous = cwd, None
    for word in _git_globals(words):
        if previous == '-C':
            where = _land(word, where)
        previous = word
    if not any(_within(where, root) and _within(root, where)
               for root in _registered_roots()):
        return ('Run git from the root of this repository or of one of its worktrees '
                '(`git worktree list`) — anywhere else git may open a repository whose '
                'config runs a program.')
    subs, skip = [], False
    for word in words[1:]:
        if skip:
            skip = False
        elif word in GIT_VALUE_OPTIONS and not subs:
            skip = True
        elif _abbreviates(word, GIT_REFUSED_OPTIONS):
            return (f'`{word.split("=", 1)[0]}` makes git run a program or write a file '
                    '(git accepts any unambiguous prefix of an option); git here only reads')
        elif not word.startswith('-'):
            subs.append(word)
        elif not subs and word.split('=', 1)[0] not in GIT_GLOBAL_FLAGS:
            return (f'Run git without `{word}`: before the subcommand only '
                    f'{", ".join(sorted(GIT_VALUE_OPTIONS | GIT_GLOBAL_FLAGS))} are allowed, '
                    'because a config override can name a command for git to run.')
    if not subs:
        return None  # bare `git` / `git --version`
    sub = subs[0]
    flags = {w.split('=', 1)[0] for w in words[1:] if w.startswith('-')} - GIT_GLOBAL_FLAGS
    if sub == 'worktree':
        action = subs[1] if len(subs) > 1 else ''
        if action not in GIT_WORKTREE_OK:
            return f'git worktree {action} — only {", ".join(sorted(GIT_WORKTREE_OK))}'
        if action in ('add', 'remove'):
            target = subs[2] if len(subs) > 2 else ''
            # The Write rule: the path is judged where it lands, symlinks followed.
            if not target or refuse_write(target, where):
                return ('git worktree add and remove only a path under your scratchpad — a '
                        'worktree inside the repo is still the repo')
            allowed = {'--detach'} if action == 'add' else {'--force', '-f'}
            # Without --detach, `worktree add <path> [<ref>]` can create a branch: one
            # named for the path, or one tracking a remote branch whose name matches.
            if not flags - {'-C'} <= allowed or (action == 'add' and '--detach' not in flags):
                return ('git worktree add needs --detach and takes nothing else; remove '
                        'takes only --force — `-b`, `-B`, `--force` on add, or a bare name, '
                        'create or reset a branch')
        if action == 'remove':
            # `--force` deletes a worktree with whatever is uncommitted in it, so remove
            # takes exactly `<scratchpad>/<name>`: one operand, no `..` (a link the hook
            # passes first decides where `x/link/../../name` lands), landing directly
            # inside the scratchpad — never a worktree of the author's or another agent's.
            target = subs[2]
            landed = _land(target, where)
            folder = scratchpad_folder(landed)
            if (len(subs) != 3 or '..' in pathlib.PurePath(target).parts
                    or folder is None or landed.parent != folder):
                return ('git worktree remove takes one path directly inside your scratchpad '
                        '(`<scratchpad>/<name>`), with at most `--force`: a worktree anywhere '
                        'else is the author\'s or another agent\'s, and `--force` deletes it '
                        'with whatever is uncommitted in it.')
        return None
    # Only the first word after `config` that is no modifier decides: git takes a later
    # `--get` or `list` as a value or a file name and writes anyway
    # (`git config core.fsmonitor x --get` writes).
    after = words[words.index('config') + 1:] if sub == 'config' else []
    first = next((word for word in after if word not in GIT_CONFIG_MODIFIERS), '')
    if sub == 'config' and first not in GIT_CONFIG_READ | GIT_CONFIG_READ_VERBS:
        return ('Read config with `git config --get <key>` or `--list`, the read word '
                'first (after `--global`, `--show-origin` and the like); writing it is '
                'refused, since a written `core.fsmonitor` runs on the next `git status`.')
    if sub == 'fetch' and any(':' in w or w.startswith('+') for w in subs[1:]):
        return ('git fetch takes a remote and branch names, no refspec — `+src:dst` '
                'force-moves a branch someone is standing on')
    if sub == 'branch' and (not flags - {'-C'} <= GIT_BRANCH_READ
                            or (len(subs) > 1 and not flags & {'--list', '-l', '--contains',
                                                               '--no-contains', '--merged',
                                                               '--no-merged', '--points-at'})):
        return ('git branch only lists (`-a`, `-r`, `-v`, `--list <pattern>`, '
                '`--contains <rev>`); a bare name creates a branch and `-d`/`-m`/`-f` move one')
    if sub == 'remote' and (len(subs) > 1 and subs[1] not in GIT_REMOTE_READ):
        return '`git remote` only shows (`-v`, `show`, `get-url`); the rest rewrites the remote'
    after = words[words.index(sub) + 1:]
    if sub in ('fetch', 'ls-remote'):
        reason = refuse_remote(after)
        if reason:
            return reason
    if sub == 'remote' and subs[1:2] == ['show']:
        reason = refuse_remote(after[after.index('show') + 1:], every=True)
        if reason:
            return reason
    if sub == 'symbolic-ref' and (len(subs) != 2 or not flags - {'-C'} <= {'--short', '-q'}):
        return '`git symbolic-ref` only reads (`git symbolic-ref [--short] HEAD`)'
    if sub not in GIT_READONLY:
        return (f'Review a PR branch with `git worktree add` under your scratchpad, and read '
                f'with the read-only verbs ({", ".join(sorted(GIT_READONLY))}). `git {sub}` is '
                'not one of them: commit, push, reset, rebase, merge, cherry-pick, stash and '
                '`checkout` change what you review, and `checkout` moves the branch a human '
                'is standing on.')
    return None


# Each risky head's options come from a list of what reads, on top of the refused
# options above (ported from MobileCarrier, #26): a deny list keeps up with neither
# GNU's additions nor the tools that stand in for these names — bfs's `-rm` deletes,
# ugrep's `--filter` and rg's `--hostname-bin` and `--search-zip` start programs.
FIND_VALUES = {'-name', '-iname', '-path', '-ipath', '-wholename', '-iwholename', '-regex',
               '-iregex', '-regextype', '-type', '-maxdepth', '-mindepth', '-newer', '-mtime',
               '-mmin', '-atime', '-amin', '-ctime', '-cmin', '-size', '-perm', '-user',
               '-group', '-links', '-samefile', '-inum'}
FIND_TESTS = FIND_VALUES | {'-empty', '-print', '-print0', '-prune', '-not', '-a', '-and',
                            '-o', '-or', '-depth', '-follow', '-L', '-H', '-P', '-xdev',
                            '-mount', '-true', '-false', '-readable', '-writable',
                            '-executable', '-nouser', '-nogroup', '!'}
SORT_SHORT = set('bdfghiMnRrsuVcCz')
SORT_LONG = {'--unique', '--numeric-sort', '--general-numeric-sort', '--human-numeric-sort',
             '--version-sort', '--month-sort', '--reverse', '--ignore-case', '--stable',
             '--check', '--ignore-leading-blanks', '--dictionary-order', '--key',
             '--field-separator'}
UNIQ_VALUES = {'-f', '-s', '-w', '--skip-fields', '--skip-chars', '--check-chars'}
UNIQ_SHORT = set('cdiuD')
UNIQ_LONG = {'--count', '--repeated', '--all-repeated', '--unique', '--ignore-case',
             '--skip-fields', '--skip-chars', '--check-chars'}
GREP_SHORT = set('rRnicloLvwxFEGPHhqsaZzIUTbuV0123456789')
GREP_VALUES = {'-e', '-A', '-B', '-C', '-m', '-d', '-D', '--regexp', '--context',
               '--after-context', '--before-context', '--max-count'}
GREP_LONG = {'--recursive', '--dereference-recursive', '--line-number', '--ignore-case',
             '--count', '--files-with-matches', '--files-without-match', '--include',
             '--exclude', '--exclude-dir', '--context', '--after-context', '--before-context',
             '--max-count', '--word-regexp', '--line-regexp', '--fixed-strings',
             '--extended-regexp', '--perl-regexp', '--basic-regexp', '--invert-match',
             '--only-matching', '--with-filename', '--no-filename', '--quiet', '--silent',
             '--color', '--colour', '--regexp', '--text', '--null', '--binary-files',
             '--no-messages', '--byte-offset', '--initial-tab', '--null-data', '--version'}
RG_SHORT = set('nilwxFUSsciuvHhNoLp0123456789')
RG_VALUES = {'-g', '-t', '-T', '-e', '-A', '-B', '-C', '-m', '-j', '-M', '--glob', '--iglob',
             '--type', '--type-not', '--regexp', '--context', '--after-context',
             '--before-context', '--max-count', '--max-depth', '--max-columns', '--sort'}
RG_LONG = {'--line-number', '--no-line-number', '--ignore-case', '--smart-case',
           '--case-sensitive', '--count', '--count-matches', '--files-with-matches',
           '--files-without-match', '--files', '--glob', '--iglob', '--type', '--type-not',
           '--type-list', '--context', '--after-context', '--before-context', '--max-count',
           '--word-regexp', '--line-regexp', '--fixed-strings', '--invert-match',
           '--only-matching', '--with-filename', '--no-filename', '--hidden', '--no-ignore',
           '--unrestricted', '--follow', '--multiline', '--color', '--regexp', '--json',
           '--sort', '--max-depth', '--max-columns', '--heading', '--no-heading',
           '--vimgrep', '--column', '--trim', '--stats', '--null', '--pcre2'}
#: head → (short letters, long options, options taking the next word, short options
#: whose value may follow in the same word)
OPTION_LISTS = {
    'sort': (SORT_SHORT, SORT_LONG, {'-k', '-t'}, 'kt'),
    'uniq': (UNIQ_SHORT, UNIQ_LONG, UNIQ_VALUES, 'fsw'),
    'grep': (GREP_SHORT, GREP_LONG, GREP_VALUES, 'eABCmdD'),
    'egrep': (GREP_SHORT, GREP_LONG, GREP_VALUES, 'eABCmdD'),
    'fgrep': (GREP_SHORT, GREP_LONG, GREP_VALUES, 'eABCmdD'),
    'rg': (RG_SHORT, RG_LONG, RG_VALUES, 'gtTeABCmjM'),
}


def _unlisted_option(words: list[str], short: set[str], long: set[str], values: set[str],
                     attached: str) -> str | None:
    """The first option of [words] outside the lists, or None."""
    skip = False
    for word in words[1:]:
        if skip:
            skip = False
        elif word == '--':
            break                                # every word after it is an operand
        elif word in values:
            skip = True
        elif word.startswith('--'):
            if word.split('=')[0] not in long:
                return word
        elif word.startswith('-') and len(word) > 1 and word[1] not in attached:
            if not set(word[1:]) <= short:
                return word
    return None


def _unlisted_find_predicate(words: list[str]) -> str | None:
    skip = False
    for word in words[1:]:
        if skip:
            skip = False
        elif (word.startswith('-') or word == '!') and word not in FIND_TESTS:
            return word
        else:
            skip = word in FIND_VALUES
    return None


def refuse_head(words: list[str]) -> str | None:
    """A read-only head with none of the options that make it run or write."""
    head = words[0]
    if head == 'printf' and len(words) > 1 and words[1].startswith('-') and words[1] != '--':
        # `printf -v NAME` assigns without spelling `NAME=`, and an exported name keeps
        # its export: `printf -v HOME <scratchpad>` hands the next git a config the agent
        # wrote, `printf -v PATH …` a `grep` of its own.
        return '`printf` takes a format and arguments only; `-v` assigns a variable'
    if head == 'find':
        hit = _unlisted_find_predicate(words)
        if hit:
            return (f'find takes only predicates that test or print, and `{hit}` is not one '
                    'of them: the others run, delete or write. Use `-name`, `-path`, '
                    '`-type`, `-newer`, `-maxdepth`, `-not`, `-o` or `-print`.')
    if head in OPTION_LISTS:
        hit = _unlisted_option(words, *OPTION_LISTS[head])
        if hit:
            return (f'`{head}` takes only the options that select, order and print, and '
                    f'`{hit}` is not one of them: others run a program per file, set a temp '
                    'dir or write a file.')
    if head == 'sed':
        files = words[3:]                       # none: it reads a pipe
        if len(words) < 3 or words[1] != '-n' or not SED_PRINT.match(words[2]) \
                or any(w.startswith('-') for w in files):
            return ("sed only as `sed -n '<from>,<to>p' [file]` — `-i` edits in place and "
                    'a `w` command writes a file. An address is a line number, `$` or a '
                    '`/pattern/` with no backslash in it.')
        return None
    if head == 'uniq' and len([w for w in words[1:] if w == '-' or not w.startswith('-')]) > 1:
        return '`uniq` with a second operand writes to it; pipe its output instead'
    if head == 'sort' and any(w.startswith('-') and not w.startswith('--')
                              and ('o' in w[1:] or 'T' in w[1:]) for w in words[1:]):
        # A short-option cluster: `-no` is `-n -o`, and `-o` writes its operand.
        return '`sort -o` (alone or in a cluster like `-no`) writes a file; pipe instead'
    hit = next((option for w in words[1:]
                for option in [_abbreviates(w, HEAD_REFUSED_OPTIONS.get(head, ()))] if option),
               None)
    if hit:
        return f'`{head} {hit}` runs a program, deletes or writes a file'
    return None


def refuse_python(segment: str, cwd: pathlib.Path = REPO_ROOT) -> str | None:
    """None if this is a named script given only flags it is allowed to receive.

    Every `-…` word must be on that script's list. Refusing *unknown* flags rather
    than *known-bad* ones is what makes an abbreviation, a backslash-escaped spelling
    and a `$(…)` substitution all unrecognised here, where a blocklist of exact
    spellings waved each of them through.

    `commands()` has already refused `&`, `$(…)` and every other shape this could not
    read, so the segment is exactly the words the shell will run.
    """
    segment = segment.replace('"', '').replace("'", '')
    words = segment.split()
    # The configured client is the one script that writes to the board, so it must
    # be this repository's own file — not one of that name the agent wrote somewhere.
    # Compared where python will open it, symlinks followed, so `<repo>/link/../pr.py`
    # is not taken for the repo's own file.
    if len(words) >= 2 and any(_land(words[1], cwd) == _land(script, REPO_ROOT)
                               for script in SCRIPTS):
        return None
    suite = UNITTEST_RE.match(segment)
    if suite and not in_review_tree('.', cwd):
        # `-m` puts the working directory first on sys.path, so a `unittest` package
        # the agent wrote there would run instead of the stdlib's.
        return ('Run unittest from the repo or a registered worktree — `-m` imports from '
                'the working directory first.')
    if suite:
        return None if in_review_tree(suite.group(1), cwd) else (
            f'Discover a tests/ directory of this repo or of a worktree git registered '
            f'for it; {suite.group(1)} is neither.')
    found = REPORTER_RE.match(segment)
    if found and not in_review_tree(found.group(1), cwd):
        return (f'Run {found.group(1)} from this repo or a worktree git registered for it — '
                'a reporter anywhere else is a file you could have written.')
    if not found:
        named = ', '.join(SCRIPTS) if SCRIPTS else 'nothing (no pull-request client ' \
                                                   'is configured for this repo)'
        return (f'Launch {named}, one of the read-only reporters '
                '(' + ', '.join(sorted(READ_ONLY_FLAGS)) + '), or '
                '`-m unittest discover -s <a tests/ dir of this repo>`; this command is '
                'none of them. Use jq / wc / sort / uniq for computation.')
    script = next(n for n in READ_ONLY_FLAGS if found.group(1).endswith(n))
    allowed = READ_ONLY_FLAGS[script] + ALWAYS_OK
    words = found.group(2).split()
    required = REQUIRED_FLAGS.get(script)
    if required and required not in words:
        return (f'Run {script} with `{required}`: without it the script writes its report '
                'into the vault. You measure the vault; you do not change it.')
    for word in words:
        if not word.startswith('-') or word == '-':
            continue                                    # a positional: a path or a term
        if word.split('=', 1)[0] in allowed:
            continue
        return (f'Give {script} only {", ".join(allowed) or "positional arguments"} — '
                f'`{word}` is not one of them. The write flags are excluded by being '
                'absent from that list, so an abbreviation or a shell substitution does '
                'not reach them either. You measure the vault; you do not change it.')
    return None


#: Options that point a build tool at a folder other than the one the hook judged
#: (`make -C`, `npm --prefix`, `cargo --manifest-path`, `go -C`). Refused whatever the
#: tool means by them: the hook cannot know every tool's options, so a run elsewhere is
#: spelled `cd <folder> && <command>`, which it follows.
BUILD_ELSEWHERE = ('-C', '--directory', '--prefix', '--cwd', '--manifest-path',
                   '--project-dir', '--chdir')


def _points_elsewhere(word: str, exact: tuple[str, ...] = ()) -> bool:
    """Whether [word] spells an option of BUILD_ELSEWHERE, in a way some tool reads as it.

    npm takes a long name under any number of dashes, gradle under one or two, terraform
    has only `-chdir`, and npm also splits `--yes=--prefix=x` into two options, so every `=`
    part is judged (#220). Long names count in any case (#186). `-C` counts as spelled, since
    `-c` is an ordinary flag, alone or in a cluster of lowercase flags (`-sC`): `-DCMAKE_…` is
    neither. Four letters or more before a `C` inside a word are a name, not flags:
    xcodebuild's `-enableCodeCoverage` (#224).

    Abbreviations count too: npm expands `-prefi`. Under two dashes any length does; anywhere
    else four letters or more, and never `-project`, which is xcodebuild's own flag. A name
    in [exact] is not read as an abbreviation."""
    if not word.startswith('-'):
        return False
    if (re.match(r'-[a-z]*C', word)                      # `-C`, `-Cdir`, `-sC`
            and not re.match(r'-[a-z]{4,}C[A-Za-z]+(=|$)', word)):
        return True
    longs = [o[2:] for o in BUILD_ELSEWHERE if o.startswith('--')]
    for i, part in enumerate(word.split('=')):
        name = part.lstrip('-')
        if part == name or not name:
            continue
        if re.fullmatch(r'[a-z]*C', name) or name.lower() in longs:
            return True
        two_dashes = i == 0 and part == f'--{name}'
        name = name.lower()
        if part not in exact and any(o.startswith(name) for o in longs) and (
                two_dashes or (len(name) >= 4 and not 'project'.startswith(name))):
            return True
    return False


def _path_pieces(word: str, kinds: tuple[str, ...] = ()) -> list[str]:
    """Every piece of [word] that could be a path, `~` expanded. A path hides behind a
    prefix as easily as it stands alone — `-f/abs`, `-o../x`, `KEY=/abs`, `file:/abs`, a
    JSON value — so the word is split on the characters that join such pieces, and an
    option letter glued to a path is dropped (QA on chiron PR 153). A piece is a path when
    it holds a `/`, is `.` or `..`, starts with `~`, or ends in one of [kinds]."""
    pieces = []
    # An address (`https://…`, a deep link `myapp://trip/1`) is judged as a path relative to
    # where the tool runs: a real one lands inside it, while a tool that reads
    # `https://x/../../abs` as a file climbs out and is refused (QA on chiron PR 153).
    # `file://` is left alone: its path is a path.
    word = re.sub(r'(?i)\b(?!file:)([a-z][a-z0-9+.-]*)://', r'\1/', word)
    for piece in re.split(r'[\s"\'{}\[\](),;:=]+', word):
        piece = piece.lstrip('@')                # `@file`: an argument file
        candidates = [piece]
        glued = re.match(r'^-+[A-Za-z0-9_]*([~./].*)$', piece)
        if glued:
            # `-o../x`, `-I/abs`, `-Xfoo/abs`: the path after the option's letters. Judged
            # beside the whole word, so the testbench refuses `-tlib/main.dart` too; write
            # the option and its value as two words (`-t lib/main.dart`).
            candidates.append(glued.group(1))
        for candidate in candidates:
            if ('/' in candidate or candidate in ('.', '..') or candidate.startswith('~')
                    or (kinds and candidate.lower().endswith(kinds))):
                pieces.append(os.path.expanduser(candidate))
    return pieces


def _paths_given(word: str, where: pathlib.Path) -> list[str]:
    """The paths in one [word] of a build command. A tool has more ways to spell "work over
    there" than BUILD_ELSEWHERE can list (`gradle -p`, `pnpm -dir`, `make -BC`), so the path
    itself is judged, whatever option carries it (#222).

    A review names tests, and a name can look like a path. So a word with spaces is one
    piece and not split at them (`redirects to /home`), and an absolute path whose top
    folder this machine lacks is a name, not a place (`/login`), unless it climbs: the split
    makes `/../../x` of `a=/../../x`, which the tool reads from where it runs."""
    # A tool may trim the spaces before a value. The others are hidden from the split and
    # put back, so `/a/with space` stays one path.
    word = re.sub(r'^((?:[^\s=]*=)*)\s+', r'\1', word)
    paths = []
    for piece in _path_pieces(re.sub(r'\s', '\x01', word)):
        piece = piece.replace('\x01', ' ')
        top = re.match(r'/+([^/]+)', piece)
        named = top and '..' not in piece.split('/') and not os.path.lexists(f'/{top.group(1)}')
        if not named and piece != '/dev/null':
            paths.append(piece)
    # A link needs no `/` to lead out: `-p lnk`, `-plnk`, `-BClnk`, `-olnk/new`. An
    # absolute path was judged above, where `http://usr/x` is no path.
    for part in re.split(r'[,;:=]+', word):
        glued = [part[n:] for n in (2, 3, 4)] if re.match(r'-[^-]', part) else []
        paths += [p for p in (part, *glued) if p and p[0] != '/' and os.path.lexists(where / p.split('/')[0])]
    return paths


def refuse_paths(words: list[str], where: pathlib.Path) -> str | None:
    """A path argument that leads outside the repository, its registered worktrees and the
    scratchpad, or to a folder there whose own links lead out."""
    # Read once: each reading is a git call, and a hook that times out lets the call through.
    roots = sorted(_registered_roots(), key=len, reverse=True)
    judged = set()
    for path in dict.fromkeys(p for word in words[1:] for p in _paths_given(word, where)):
        landed = _land(path, where)
        # By spelling first, which is cheap; by file identity when that finds none.
        tree = (next((r for r in roots if f'{landed}{os.sep}'.startswith(r + os.sep)), None)
                or (None if in_scratchpad(landed)
                    else next((r for r in roots if _within(landed, r)), None)))
        if tree is None and not in_scratchpad(landed):
            return (f'`{path}` is outside this repository, its registered worktrees and your '
                    f'scratchpad, so `{words[0]}` would read, run or write something the hook '
                    'never looked at. Keep every path it gets inside them, output in your '
                    'scratchpad; if it is a test name, leave the path out of the name.')
        folder = landed if os.path.isdir(landed) else tree and pathlib.Path(tree)
        if tree and folder not in judged:
            judged.add(folder)
            reason = refuse_linked_output(folder, roots)
            if reason:
                return reason
    return None


# One listing per worktree per command, cleared at the start of each: a line can run the
# toolchain more than once, and every listing is a git call inside the hook's time limit.
LISTINGS: dict[pathlib.Path, list[pathlib.Path] | None] = {}


def refuse_build(words: list[str], where: pathlib.Path) -> str | None:
    """A configured build command, run where its output stays in the scratchpad.

    The toolchain writes as it runs — lockfiles, caches, build and coverage output — in the
    folder it starts in and around it, and a reviewed branch can commit any of those paths
    as a symlink leading out. Ported from MobileCarrier (#26), with its Flutter names
    dropped: a framework cannot list a project's output folders, so EVERY committed link of
    the worktree is judged, plus every link at the top of the folder and of the worktree.
    In place on the author's tree the toolchain was always allowed to write; that holds.
    A path argument may lead to another of these trees, or to the scratchpad for output, and
    nowhere else (`refuse_paths`).
    """
    if not in_review_tree('.', where):
        return (f'Run `{words[0]}` in this repository or a worktree git registered for it '
                '(`git worktree list`) — anywhere else it builds and runs code the hook '
                'never looked at.')
    for word in words[1:]:
        if _points_elsewhere(word):
            return (f'`{word}` points `{words[0]}` at a folder other than the one the hook '
                    f'checked. Run it as `cd <folder> && {words[0]} …`.')
    return refuse_paths(words, where) or refuse_linked_output(where)


#: The project's own rules for its toolchain, beside this hook. `buildCommands` grants a
#: head whole, and a tool with both reading and writing verbs under one head (`dart test`,
#: `dart run`) cannot be listed safely on that alone (#68). `local/` is the project's: the
#: installer never writes there, and the inspector cannot — it is outside the scratchpad.
PROJECT_TOOLCHAIN = pathlib.Path(__file__).resolve().parent / 'local' / 'inspector_toolchain.py'
#: Whether the project relies on that file: `agents.inspector.localRules`, false by default.
#: When it does, a missing file refuses, since every rule in it would lift unseen
#: (chiron#203). Any value but `false` counts as yes: a misspelt one must not lift them.
LOCAL_RULES = _AGENTS.get('localRules', False) is not False


def refuse_project_toolchain(words: list[str], where: pathlib.Path) -> str | None:
    """What the project's `refuse_toolchain(words, where, scope)` says of a build command
    this hook already allowed: None to allow it, or the refusal. `scope` holds this hook's
    names, for its path checks (`in_scratchpad`, `in_review_tree`). No file, no further rule,
    unless the project says it has one (LOCAL_RULES); then, and for a file that cannot be
    loaded or run, it refuses, since the rules are unknown."""
    if not PROJECT_TOOLCHAIN.is_file():
        if not LOCAL_RULES:
            return None
        return (f'local/{PROJECT_TOOLCHAIN.name} beside this hook is missing, and '
                '`agents.inspector.localRules` says this project keeps its toolchain rules '
                f'there, so `{words[0]}` is refused. Report it; the file needs restoring.')
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location('inspector_toolchain', PROJECT_TOOLCHAIN)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        # This hook's names as a namespace: it runs as `__main__` or loaded by path, so
        # there is no module of its own to import.
        import types
        reason = module.refuse_toolchain(words, where, types.SimpleNamespace(**globals()))
    except BaseException as error:               # `sys.exit(0)` there would allow the call
        return (f'{PROJECT_TOOLCHAIN.name} in the hooks\' local/ folder holds this project\'s '
                f'toolchain rules and could not be used ({type(error).__name__}: {error}), so '
                f'`{words[0]}` is refused. Report it; the file needs fixing.')
    if reason is not None and not isinstance(reason, str):
        return (f'{PROJECT_TOOLCHAIN.name} must return None or the refusal as text, so '
                f'`{words[0]}` is refused. Report it; the file needs fixing.')
    return reason


def _links_out(root: pathlib.Path) -> list[pathlib.Path] | None:
    """Committed symlinks of the worktree at [root] that lead out of the scratchpad, or
    None when they cannot be listed. `ls-files -s` lists them at any depth (mode 120000).
    Run on a worktree git registered — so its config is this repository's — with
    fsmonitor off and no `GIT_*` from the environment."""
    if root in LISTINGS:
        return LISTINGS[root]
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    try:
        listed = subprocess.run(
            ['git', '-C', str(root), '-c', 'core.fsmonitor=false', 'ls-files', '-s', '-z'],
            capture_output=True, text=True, env=env, timeout=5, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        LISTINGS[root] = None
        return None
    links = [entry.split('\t', 1)[1] for entry in listed.split('\0')
             if entry.startswith('120000 ') and '\t' in entry]
    LISTINGS[root] = [root / link for link in links if not in_scratchpad(root / link)]
    return LISTINGS[root]


def refuse_linked_output(where: pathlib.Path, roots=None) -> str | None:
    """None unless the toolchain would run in the scratchpad and write out of it. [roots] is
    `_registered_roots()` when the caller has read it already."""
    spelled = pathlib.Path(os.path.normpath(where))
    real = pathlib.Path(os.path.realpath(where))
    if _within(real, REPO_ROOT) or (not _scratchpad_spelling(spelled)
                                    and not in_scratchpad(real)):
        return None                                  # in place, as it always was
    if not in_scratchpad(real):
        return (f'{where} leads out of your scratchpad, and the toolchain writes where it '
                'runs. Review that branch without running it here, and report the link.')
    folder = scratchpad_folder(real)
    root = next((p for p in (real, *real.parents)
                 if (p / '.git').exists() and folder in (p, *p.parents)), None)
    roots = _registered_roots() if roots is None else roots
    if root is None or os.path.realpath(root) not in roots:
        return (f'{where} is not inside a worktree of this repository that you made with '
                '`git worktree add`, so the hook cannot list what its links point at. Run the '
                'toolchain in such a worktree.')
    links = [entry for base in {real, root} for entry in sorted(base.iterdir())
             if entry.is_symlink() and not in_scratchpad(entry)]
    committed = _links_out(root)
    if committed is None:
        return (f'The links of {root} cannot be listed (git did not answer in time), so the '
                'toolchain cannot be judged there. Say so in the report.')
    links += committed
    if links:
        return (f'{links[0]} leads out of your scratchpad, and the toolchain writes through '
                'it. Review that branch without running it here, and report the link.')
    return None


def _worktree_action(words: list[str]) -> str | None:
    """`add` or `remove` (or another action) for a `git worktree …` command, else None."""
    if words[0] != 'git':
        return None
    subs, skip = [], False
    for word in words[1:]:
        if skip:
            skip = False
        elif word in GIT_VALUE_OPTIONS:
            skip = True
        elif not word.startswith('-'):
            subs.append(word)
    return subs[1] if len(subs) > 1 and subs[0] == 'worktree' else None


def refuse_bash(command: str, cwd: pathlib.Path | None = None) -> str | None:
    cwd = cwd or REPO_ROOT
    LISTINGS.clear()
    parsed, reason, joins, writes = commands_joins_and_writes(command)
    if parsed is None:
        return f'{reason}. Run plain commands, one per call, with paths spelled out.'
    # `worktree add` checks a ref's committed symlinks out at a path the hook judged
    # before they existed, so nothing else on its line that writes at a path can be
    # judged: not a redirect, a second worktree, a remove, nor the toolchain. Each runs
    # as its own command (#26).
    actions = [_worktree_action(words) for words in parsed]
    if 'add' in actions and (actions.count('add') > 1 or 'remove' in actions
                             or any(writes) or any(w[0] in BUILD_HEADS for w in parsed)):
        return ('Run `git worktree add` in its own command: when the line also writes a file, '
                'adds or removes a worktree or runs the toolchain, the checkout can put a '
                'symlink where that write lands, and the hook judges the line before either '
                'has run.')
    for index, words in enumerate(parsed):
        head = words[0]
        segment = ' '.join(words)
        for target in writes[index]:
            # A redirect is a write: the Write rule, in the directory this command runs in.
            reason = refuse_write(target, cwd)
            if reason:
                return f'A redirect is a write, so the write rule applies. {reason}'
        if head == 'cd' and '|' in joins[max(index - 1, 0):index + 1]:
            # Each side of a pipe runs in its own subshell, so a `cd` there moves
            # nothing the hook could follow.
            return '`cd` inside a pipeline changes nothing for the rest; join it with `&&`'
        if head == 'cd':
            # Followed, so git is judged in the directory it will really run in —
            # which is only sound when the hook resolves the same place the shell will.
            target = _resolve(words[1], cwd) if len(words) == 2 else None
            if target is None or words[1].startswith('-') or not target.is_dir():
                return ('`cd` takes one existing directory and no options — the hook must '
                        'resolve the same place the shell will')
            cwd = target
            continue
        if head == 'set':
            # The one `set` let through: a pipeline exits with its last command's status,
            # so a checker piped into `tail` reads as 0 after a crash (#69). Every other
            # form stays refused — `set -a` exports each later assignment.
            if words != ['set', '-o', 'pipefail'] or index or joins[:1] != ['&&']:
                return ('`set` only as `set -o pipefail && <command> | …`, first on the line, '
                        'so a piped checker keeps its exit status')
            continue
        if head in ('python', 'python3'):
            reason = refuse_python(segment, cwd)
            if reason:
                return reason
            continue
        if head == 'git':
            reason = refuse_git(words, cwd)
            if reason:
                return reason
            continue
        if head == 'curl':
            return ('Reach a tracker through the configured client '
                    f'({", ".join(SCRIPTS) or "none configured"}), which exposes no verb '
                    'that votes or moves a work item — that is what keeps the sign-off '
                    'with the human. curl could do both.')
        if RUNNER_RE.match(segment):
            if not in_review_tree(words[0], cwd) or not in_review_tree('.', cwd):
                return ('Run aiOS/tools/run-tests.sh from this repo or a worktree git '
                        'registered for it.')
            continue
        if head in BUILD_HEADS:
            reason = refuse_build(words, cwd) or refuse_project_toolchain(words, cwd)
            if reason:
                return reason
            continue
        if head in ALLOWED_HEADS:
            reason = refuse_head(words)
            if reason:
                return reason
            continue
        return (f'Use a command on the Inspector allowlist; `{head}` is not on it. Reach '
                f'a tracker through the configured client ({", ".join(SCRIPTS) or "none configured"}), '
                'and never modify what you review. If the task genuinely needs this, '
                'stop and report it instead of working around it.')
    return None


def in_review_tree(path, cwd: pathlib.Path) -> bool:
    """Inside the repo or a live registered worktree, by file identity — where a
    script is the branch under review, not one the agent wrote."""
    target = _land(str(path), cwd)
    return any(_within(target, root) for root in _registered_roots())


# Claude Code's temp root. The session's scratchpad is `<root>/<project>/<session_id>/
# scratchpad`; a folder of that name anywhere else — in a repository, under
# `.git/worktrees/`, or another session's — is just a folder of that name (#20).
TEMP_ROOT = re.compile(r'^/(?:private/)?tmp/claude-\d+/')
#: The PreToolUse payload's `session_id`, set by `main` for one decision. It names the
#: folder that holds the session's scratchpad, and a subagent's payload carries its
#: parent's (verified in MobileCarrier, 2026-11-18). Empty when the harness gave none —
#: then, and only then, the older rule holds: any `scratchpad` segment outside the repo.
SESSION_ID = ''


def _scratchpad_spelling(path: pathlib.PurePath) -> bool:
    """[path], taken as already resolved, names a place in the scratchpad.

    With a session id: under Claude Code's temp root, in the `scratchpad` folder whose
    parent is named for this session. Without one (a harness that sends no `session_id`,
    or a direct call from a test): any path with a `scratchpad` SEGMENT — matched as a
    segment, not a substring, so `my-scratchpadding/` is not it. That fallback is weaker
    on purpose and only on purpose: it is all the hook can know when the harness says
    nothing, and it still never admits the repository (`in_scratchpad`)."""
    parts = path.parts
    if 'scratchpad' not in parts:
        return False
    if not SESSION_ID:
        return True
    index = parts.index('scratchpad')
    return bool(TEMP_ROOT.match(str(path))) and index > 0 and parts[index - 1] == SESSION_ID


def in_scratchpad(path: pathlib.Path) -> bool:
    """In this session's scratchpad once `..` and symlinks are resolved, and not inside
    the repository by file identity — a folder of that name in the repo is still the
    repo, however its path is spelled."""
    resolved = pathlib.Path(os.path.realpath(path))
    return _scratchpad_spelling(resolved) and not _within(resolved, REPO_ROOT)


def scratchpad_folder(path: pathlib.Path) -> pathlib.Path | None:
    """The scratchpad folder [path] lands in, resolved, or None."""
    resolved = pathlib.Path(os.path.realpath(path))
    if not in_scratchpad(resolved):
        return None
    return pathlib.Path(*resolved.parts[:resolved.parts.index('scratchpad') + 1])


def refuse_write(path: str, cwd: pathlib.Path | None = None) -> str | None:
    """The Write rule, shared by the Write tool, a `>` redirect and `git worktree add`.

    Judged where the operating system lands the path, symlinks followed and `..` read
    after them (`_land`), never by cleaning the spelling first: a reviewed branch can
    commit a link, the worktree checks it out under the scratchpad, and `wt/link/../x`
    then reads as inside it while it lands beside the link's target (#26)."""
    if not path:
        return 'no file_path'
    cwd = cwd or pathlib.Path.cwd()
    spelled = pathlib.Path(path)
    landed = _land(path, cwd)
    # macOS paths ignore case: `.GIT/config` opens as `.git/config`, and a config
    # there makes git run a program of the writer's choosing.
    if any(part.lower() == '.git' for part in (*spelled.parts, *landed.parts)):
        return ('Never write inside a `.git` directory — a config there makes git run a '
                'program of your choosing.')
    if in_scratchpad(landed):
        return None
    return (f'Write to your scratchpad; {path} is outside it, once symlinks are followed. '
            'The Inspector never writes code (you review it, you do not change it), docs/ '
            'or .claude/. Report the finding; someone else makes the change.')


def main() -> int:
    """Fail closed for the inspector: only exit 2 blocks a PreToolUse call, so a crash would
    let its call run. Anyone else's call is not ours to block, crash or no crash."""
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    if not isinstance(payload, dict) or payload.get('agent_type') != AGENT:
        return 0
    try:
        return check(payload)
    except Exception as error:                   # noqa: BLE001 — any crash must refuse
        print(f'Refused by the Inspector scope: the hook failed ({error!r}).',
              file=sys.stderr)
        return 2


def check(payload: dict) -> int:
    global SESSION_ID
    SESSION_ID = str(payload.get('session_id') or '')
    try:
        return decide(payload)
    finally:
        SESSION_ID = ''                          # one decision, never the next caller's


def decide(payload: dict) -> int:
    tool = payload.get('tool_name')
    supplied = payload.get('tool_input') or {}

    if tool in ('Bash', 'Write', 'Edit', 'NotebookEdit') and CONFIG_ERROR:
        reason = CONFIG_ERROR
    elif tool == 'Bash':
        reason = refuse_bash(supplied.get('command', ''),
                             pathlib.Path(payload.get('cwd') or REPO_ROOT))
    elif tool in ('Write', 'Edit', 'NotebookEdit'):
        # A tool's file_path is no shell word: its `~` is expanded, as it always was here.
        # A Bash word arrives from `_lex` already expanded wherever the shell expands it.
        path = supplied.get('file_path', '')
        reason = refuse_write(os.path.expanduser(path) if isinstance(path, str) else path,
                              pathlib.Path(payload.get('cwd') or pathlib.Path.cwd()))
    else:
        return 0

    if reason:
        print(f'Refused by the Inspector scope: {reason}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
