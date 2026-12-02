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
          the repository, in any checkout of it.

On worktrees: the Inspector reviews a PR branch in a worktree it creates under the
scratchpad (`git worktree add`), never by checking out in place.

Note precisely what that means for writes, because it is easy to read the rule as
stronger than it is. `refuse_write` allows any path with a `scratchpad` segment, so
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
  2 — denied; stderr goes back to the agent so it can correct or report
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


def _config() -> dict:
    """`aios.config.json`, or an empty config if the aiOS is not installed here."""
    try:
        return json.loads(
            (REPO_ROOT / 'aiOS' / 'aios.config.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


_AGENTS = (_config().get('agents') or {}).get(AGENT) or {}

# Read-only shell. Nothing here writes to the repo, the remote, or the board — and
# the heads that *can* run a program or write a file through some flag (`sort`, `uniq`,
# `rg`, `sed`, `find`) are judged by `refuse_head`, not waved through. Gone entirely:
# `awk` (`system()`), `file` (`-C` writes), `mktemp`.
ALLOWED_HEADS = {
    'grep', 'egrep', 'fgrep', 'rg', 'find', 'ls', 'cat', 'head', 'tail', 'wc',
    'sort', 'uniq', 'cut', 'tr', 'jq', 'shasum', 'sha256sum', 'stat',
    'basename', 'dirname', 'echo', 'printf', 'true', 'diff', 'date', 'pwd', 'sed',
}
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
# writes, so only `sed -n '<range>p' <file>` is let through.
SED_PRINT = re.compile(r'^(?:\d+|\$|/[^/]*/)(?:,(?:\d+|\$|/[^/]*/))?p$')

#: The toolchain the Inspector runs to turn opinions into facts — `agents.inspector.
#: buildCommands` in aios.config.json, e.g. ["flutter", "dart", "go", "npm"]. Empty by
#: default: a framework cannot know a project's build tool, and guessing one grants a
#: shell head nobody asked for. With none configured the Inspector can still read the
#: diff and run the aiOS suites; it reports that it could not run the project's own.
BUILD_HEADS = set(_AGENTS.get('buildCommands') or ())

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
GIT_WORKTREE_OK = {'add', 'list', 'remove', 'prune'}

# `python3` is allowed ONLY as a launcher for a named script — never `-c`, never a
# heredoc, never a module. Two kinds are named.
#
# The project's pull-request client, from `agents.inspector.scripts` — chiron's own
# `aiOS/tools/inspector/pr.py`, or one the project wrote. Its verb list is what keeps the
# sign-off with the human. With none configured, mode 2 (review a pull request) is
# simply unavailable and the runbook says so.
SCRIPTS = tuple(_AGENTS.get('scripts') or ())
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
# harmless; `-t` would move the import root and is refused by not being matched.
UNITTEST_RE = re.compile(
    r'^python3?\s+(?:-I\s+)?-m\s+unittest\s+discover\s+-s\s+'
    r'(\S*(?:\.claude/hooks/tests|\.claude/skills/[\w-]+/tests|aiOS/tools/[\w-]+/tests))/?'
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
# neither names a file. A `>` redirection to a path is deliberately not matched.
RUNNER_RE = re.compile(
    r'^(?:\./)?\S*aiOS/tools/run-tests\.sh(?:\s+-v|\s+--coverage)?'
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
    """
    # Anywhere, quoted or not: a backslash before a newline is a line continuation the
    # shell deletes (`--upload-pa\\<newline>ck=` runs as `--upload-pack=`), and a
    # newline inside quotes is a word the shell keeps whole. One command per call.
    if '\n' in command or '\r' in command:
        raise _Reject('one command per call — no newlines, quoted or escaped')
    tokens: list[tuple[str, str]] = []
    word, plain_digits, started, quote = '', True, False, None
    i, n = 0, len(command)

    def end_word():
        nonlocal word, plain_digits, started
        if started:
            tokens.append(('word', word))
        word, plain_digits, started = '', True, False

    while i < n:
        char = command[i]
        if quote == "'":
            if char == "'":
                quote = None
            else:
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
                word += following if following in '$`"\\' else '\\' + following
                i += 1
            else:
                word += char
            i += 1
            continue
        if char in ' \t':
            end_word()
        elif char == '\\':
            if i + 1 >= n:
                raise _Reject('a trailing backslash')
            word += command[i + 1]
            started, plain_digits = True, False
            i += 1
        elif char in ('"', "'"):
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
            word += char
            started = True
            if not char.isdigit():
                plain_digits = False
        i += 1
    if quote:
        raise _Reject('unbalanced quotes')
    end_word()
    return tokens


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


def commands(command: str) -> tuple[list[list[str]] | None, str | None]:
    parsed, reason, _ = commands_and_joins(command)
    return parsed, reason


def commands_and_joins(command: str):
    """The simple commands in [command], each a list of plain words, and the operators
    joining them — or why the command is not that shape.

    **Strict on purpose.** Plain words joined by `&&` or `|`, with only the
    redirections `[n]>&m`, `[n]>/dev/null` and `&>/dev/null`. No newlines, no comments,
    no `;`, `||`, lone `&`, subshells or heredocs, no unquoted `$`, backtick, brace or
    glob, no leading `NAME=value`.
    """
    try:
        tokens = _lex(command)
    except _Reject as reason:
        return None, str(reason), []
    out: list[list[str]] = [[]]
    joins: list[str] = []
    i = 0
    while i < len(tokens):
        kind, text = tokens[i]
        if kind == 'word':
            out[-1].append(text)
        elif any(c in text for c in '<>'):
            target = tokens[i + 1] if i + 1 < len(tokens) else None
            if not _harmless_redirect(text, target):
                return None, (f'`{text}` — a redirection writes or reads a file the hook '
                              'does not see; only `2>&1` and `>/dev/null` forms are '
                              'allowed'), []
            i += 1                                  # skip its target
        elif text in ALLOWED_OPERATORS:
            out.append([])
            joins.append(text)
        else:
            return None, (f'`{text}` — join commands with `&&` or `|` only'), []
        i += 1
    if any(not words for words in out):
        return None, 'an operator with no command on one side', []
    for words in out:
        if ENV_ASSIGN.match(words[0]):
            return None, (f'`{words[0]}` — a leading NAME=value can turn a read into a '
                          'command (GIT_EXTERNAL_DIFF, GIT_CONFIG_*, PYTHONPATH)'), []
    return out, None, joins


def _resolve(path: str, cwd: pathlib.Path) -> pathlib.Path:
    target = pathlib.Path(os.path.expanduser(path))
    return pathlib.Path(os.path.normpath(target if target.is_absolute() else cwd / target))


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
        if ancestor.exists():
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


def refuse_git(words: list[str], cwd: pathlib.Path) -> str | None:
    # The repository git opens must be one git registered — never a directory the
    # agent could have filled with a `config` of its own (a bare repository needs no
    # `.git`), so this checks identity rather than looking for `.git` in a path.
    where, previous = cwd, None
    for word in words[1:]:
        if previous == '-C':
            where = _resolve(word, where)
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
        elif word in GIT_VALUE_OPTIONS:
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
            if not target or not in_scratchpad(_resolve(target, where)):
                return ('git worktree add and remove only a path under your scratchpad — a '
                        'worktree inside the repo is still the repo')
            allowed = {'--detach'} if action == 'add' else {'--force', '-f'}
            # Without --detach, `worktree add <path> [<ref>]` can create a branch: one
            # named for the path, or one tracking a remote branch whose name matches.
            if not flags - {'-C'} <= allowed or (action == 'add' and '--detach' not in flags):
                return ('git worktree add needs --detach and takes nothing else; remove '
                        'takes only --force — `-b`, `-B`, `--force` on add, or a bare name, '
                        'create or reset a branch')
        return None
    if sub == 'config' and not GIT_CONFIG_READ & set(words):
        return ('Read config with `git config --get <key>` or `--list`; writing it is '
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
    if sub == 'symbolic-ref' and (len(subs) != 2 or not flags - {'-C'} <= {'--short', '-q'}):
        return '`git symbolic-ref` only reads (`git symbolic-ref [--short] HEAD`)'
    if sub not in GIT_READONLY:
        return (f'Review a PR branch with `git worktree add` under your scratchpad, and read '
                f'with the read-only verbs ({", ".join(sorted(GIT_READONLY))}). `git {sub}` is '
                'not one of them: commit, push, reset, rebase, merge, cherry-pick, stash and '
                '`checkout` change what you review, and `checkout` moves the branch a human '
                'is standing on.')
    return None


def refuse_head(words: list[str]) -> str | None:
    """A read-only head with none of the options that make it run or write."""
    head = words[0]
    if head == 'sed':
        files = words[3:]                       # none: it reads a pipe
        if len(words) < 3 or words[1] != '-n' or not SED_PRINT.match(words[2]) \
                or any(w.startswith('-') for w in files):
            return ("sed only as `sed -n '<from>,<to>p' [file]` — `-i` edits in place and "
                    'a `w` command writes a file')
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
    if len(words) >= 2 and any(_resolve(words[1], cwd) == REPO_ROOT / script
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


def refuse_bash(command: str, cwd: pathlib.Path | None = None) -> str | None:
    cwd = cwd or REPO_ROOT
    parsed, reason, joins = commands_and_joins(command)
    if parsed is None:
        return f'{reason}. Run plain commands, one per call, with paths spelled out.'
    for index, words in enumerate(parsed):
        head = words[0]
        segment = ' '.join(words)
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
    target = _resolve(str(path), cwd)
    return any(_within(target, root) for root in _registered_roots())


def in_scratchpad(path: pathlib.Path) -> bool:
    """Under a `scratchpad` directory once `..` and symlinks are resolved, and not inside
    the repository by file identity — a folder of that name in the repo is still the
    repo, however its path is spelled."""
    resolved = pathlib.Path(os.path.realpath(path))
    if 'scratchpad' not in resolved.parts:
        return False
    return not _within(resolved, REPO_ROOT)


def refuse_write(path: str) -> str | None:
    if not path:
        return 'no file_path'
    target = _resolve(path, pathlib.Path.cwd())
    # macOS paths ignore case: `.GIT/config` opens as `.git/config`, and a config
    # there makes git run a program of the writer's choosing.
    if any(part.lower() == '.git'
           for part in (*target.parts, *pathlib.Path(os.path.realpath(target)).parts)):
        return ('Never write inside a `.git` directory — a config there makes git run a '
                'program of your choosing.')
    # Matched as a path SEGMENT rather than a substring, so a checkout that happens
    # to live under a directory of that name does not switch the whole scope off.
    if in_scratchpad(target):
        return None
    return (f'Write to your scratchpad; {path} is outside it. The Inspector never writes '
            'code (you review it, you do not change it), docs/ or .claude/. Report the '
            'finding; someone else makes the change.')


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0

    if payload.get('agent_type') != AGENT:
        return 0

    tool = payload.get('tool_name')
    supplied = payload.get('tool_input') or {}

    if tool == 'Bash':
        reason = refuse_bash(supplied.get('command', ''),
                             pathlib.Path(payload.get('cwd') or REPO_ROOT))
    elif tool in ('Write', 'Edit', 'NotebookEdit'):
        reason = refuse_write(supplied.get('file_path', ''))
    else:
        return 0

    if reason:
        print(f'Refused by the Inspector scope: {reason}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
