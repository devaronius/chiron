#!/usr/bin/env python3
"""
PreToolUse hook — enforce the testbench's scope in the harness, not in prose.

The testbench records a user flow of an app on a device as one evidence package —
the video, a screenshot per acceptance criterion, frame timings, the gaps — and attaches
that package to tracker tickets. It never approves. Three things must be true of it
mechanically rather than by good intentions:

  * **It cannot change what it records.** No `Edit` or `NotebookEdit` at all, and no git
    verb that commits, pushes or moves a branch: `commit`, `push`, `checkout`, `switch`,
    `reset`, `rebase`, `merge`, `cherry-pick`, `tag`, `branch -d` are all refused. It
    builds the app in a worktree of its own under the scratchpad (`git worktree add
    --detach <scratchpad>/tb-<name> <commit>`), never in the checkout a human stands on.
  * **It reaches a tracker only through the configured client** (`agents.testbench.
    scripts`, chiron's `aiOS/tools/testbench/evidence.py`), whose verbs are `check` and
    `attach`. Neither moves a ticket's state. `curl`, `wget`, `gh` and `az` are refused —
    the client calls the tracker's CLI itself; the agent must not — and so is every other
    interpreter, since `python3 -c` reopens every endpoint the client's verbs close.
  * **It never posts as the Inspector.** The inspector's pull-request client (`pr.py`)
    signs what it posts as the Inspector, so it is refused by name, whatever the config.

Scoped by `agent_type`, which PreToolUse carries for subagent calls and omits for the
main session — so nothing here constrains a human at the keyboard.

Two rules:
  Bash  — an ALLOWLIST: the inspector's read-only heads, held to the same options;
          `cd`; `set -o pipefail` first on a line; `timeout <duration> <allowed command>`;
          git's read-only verbs and `git worktree add|list|remove` under the inspector's
          rules; the configured client; the project's setup scripts (`setupScripts`); the
          project's toolchain (`buildCommands`); the device CLI (`deviceCli`); and adb in
          three fixed forms.
  Write — the session scratchpad only, never inside a `.git` directory, and never inside
          a worktree, where the toolchain would run what was written — but for a file
          `scratchFiles` lists, through the Write tool alone. A `>` redirect and
          every path the device CLI writes get the same rule; `git worktree add` and
          `remove` the scratchpad rule; all judged where the OS lands them, symlinks
          followed.

The command reader, the read-only heads' option lists, the git rules, the build rules and
the scratchpad rules are copied from `inspector-scope.py`, unchanged but for wording: a
hook that cannot import its sibling crashes, and each hook stands alone. Read that file's
docstring for why each rule is shaped as it is (#20, #23, #26, #40, #66, #67).

The client (`agents.testbench.scripts`). Run as `python3 <script> <verb> --package <dir>`,
the verb `collect`, `frames`, `check` or `attach`, or with `-h`/`--help`, and nothing else:
the script must be this repository's own file (not a copy in a worktree or the
scratchpad), and `<dir>` must land in the session scratchpad, since `attach` uploads it.
`attach` is the one sanctioned route to the tracker; it adds files to a ticket and moves
nothing. With no script configured, the testbench can record but not attach.

The setup scripts (`agents.testbench.setupScripts`). Each entry is a whole command line
after `python3` — a script of this repository and its exact words, such as a tool that
creates a sign-in code for a named test account — and runs only as written: another option,
value or script is refused (chiron#154).

adb, in three fixed forms and no others, each `adb -s <serial> …` so no option points it at
another host: `shell settings get global zen_mode` and `shell cmd notification set_dnd
<state>` (Do Not Disturb, which no device CLI verb sets yet), and `uninstall <app id>` on a
serial listed in `agents.testbench.wipeSerials` for an app id in `agents.testbench.appIds`:
an uninstall wipes the app's data, so only the app under test, on a phone a person named as
a test device, is wiped (chiron#154). adb is never a build command or device CLI, whatever
the config lists: listed, it would bring back every other adb verb.

The toolchain (`agents.testbench.buildCommands`). Each entry is a command prefix
(`flutter build`, `flutter pub get`): only a command starting with a listed prefix runs.
A one-word entry grants the whole tool, and every verb it has that runs a command of
the caller's choosing (`npm pkg set` + `npm run`, `fastlane run sh`). Every piece of an
argument that could be a path must land in the worktree, and an option that hands the tool
code or a program, or chooses where it fetches from (`--node-options`, `--script-shell`,
`--git`, `--registry`, a `data:` URL — `CODE_OPTIONS`), is refused; every other option of
a listed prefix is granted. A web address is judged as a path relative to where the tool
runs, so `https://x/../../abs` cannot hide a path. A build tool runs the branch's
committed code, so listing one grants the testbench that execution. Unlike the inspector's, it starts
only in a worktree git registered under the scratchpad whose links stay there — never in
this repository in place, where `flutter pub add` or `flutter create .` would write the
checkout a human stands in — and the options that point a tool elsewhere (`-C`,
`--directory`, `--prefix`, …) are refused. A guard on the obvious routes, not a sandbox.

A head that runs another program by name (`xcrun`, `env`, `sudo`, `npx`, a shell, an
interpreter such as `node`, …) is refused in `buildCommands` and `deviceCli` whatever the config says: `xcrun git push` or
`xcrun curl` would walk around every rule here (QA on chiron PR 153).
A project narrows its toolchain and device CLI further in `local/testbench_toolchain.py`,
the inspector's seam under its own name: `refuse_toolchain(words, where, scope)` returns
None or the refusal, for a command this hook already allowed. `scope.line` holds every
command of the call, `scope.index` this one's place and `scope.joins` the operators between
them, so a rule can tie a step to the one before it; a wrapper's own steps (a script runner's body) are judged by handing each to
`scope.refuse_bash` (chiron#174). The inspector's `local/inspector_toolchain.py` is not
read here.

The checks (chiron#174). The same toolchain runs a project's tests, analysers and emulator
checks for the runbook's *Checks* procedure: they are `buildCommands` prefixes like any
other (`flutter test`, `melos run check:`), under every rule above. A throwaway test that
renders a screen headlessly is the one file the testbench may write inside its worktree,
with the Write tool, when the project lists its glob in `agents.testbench.scratchFiles`
and the branch does not track that file in any spelling. **Listing one turns every Bash
rule here into a promise for whatever that test does**: a test runner runs it as though
the branch held it, so code the testbench wrote can reach the network or run a program.
A project lists one only when it accepts that, and the runbook keeps the test off any
backend.

The device CLI (`agents.testbench.deviceCli`). Each entry is a command head, matched
exactly as spelled — an absolute path, or a bare name the shell finds on PATH. A leading
`~/` is the home directory (`~name/` that user's, as in the shell), and an absolute head
may hold `*` within a path segment, for a harness that gives the CLI a new path per device
session (`~/.t3/userdata/device/targets/*/agent-device`, #160). It may run
with any arguments, but every argument that could be a path is judged as a write — the
session scratchpad only — because a device CLI writes where its positional arguments say
(`screenshot <path>`, `record start <path>`, `trace start <path>`):

  * the word after `--out` or `--output`;
  * any word, or value after `=`, that holds a `/`;
  * any word, or value after `=`, ending in a file kind a device CLI writes (`.png`,
    `.mp4`, `.mov`, `.json`, `.log`, `.trace`, `.zip`, … — `FILE_KINDS`).

It runs only from a folder of the scratchpad outside every worktree, so a bare name it
writes lands there too. So a recording or a screenshot lands in the evidence package,
never in the repository.
A path inside a larger argument (a JSON step, `key=/path`) is judged too. The cost, on
purpose: text typed into the app that holds an absolute path, and a file the CLI should
*read* outside the scratchpad, are refused too. An app id
(`com.example.app`) is not a path and passes. A connected phone may be driven, so the
hook does not know which app on it the CLI opens: "only the app under test" stays the agent's to keep.

Exit codes (PreToolUse contract):
  0 — allowed, or not our business
  2 — denied, or the hook crashed (fail closed); stderr goes back to the agent
"""
from __future__ import annotations

import fnmatch
import json
import pathlib
import os
import re
import subprocess
import sys

AGENT = 'testbench'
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
    """`agents.testbench`, or {} when any level of it is not an object. Read at import,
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
# from inspector-scope.py. `test_testbench_scope.TestTheReaderIsTheInspectors` fails when
# the copies differ. Change both, or neither.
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

#: The toolchain the testbench builds the app with — `agents.testbench.buildCommands` in
#: aios.config.toml, e.g. ["flutter"]. Empty by default: a framework cannot know
#: a project's build tool, and guessing one grants a shell head nobody asked for.
#: Each entry is a command PREFIX, its words split on spaces: `flutter build` allows every
#: command starting `flutter build`, and nothing else of `flutter`. An allowlist, because a
#: list of refused verbs never closes (`npm pkg set` + `npm run`, `npm explore`, `fastlane
#: run sh`, `npm version` — QA on chiron PR 153). A one-word entry grants the whole tool.
BUILD_PREFIXES = [tuple(entry.split()) for entry in _names(_AGENTS.get('buildCommands'))
                  if entry.split()]
BUILD_HEADS = {prefix[0] for prefix in BUILD_PREFIXES}
#: Heads that run another program named in their arguments. Refused as a build command or
#: device CLI whatever the config lists: `xcrun git push`, `env curl …`.
#: Words that make a build tool run a command given on the line, not the branch's code.
RUN_ANYTHING = {'exec', 'x', 'dlx', 'exe', 'explore'}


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


#: Options whose value is code a tool runs, refused on any build command: `npm ci
#: --node-options=--import=data:…` loads a module of the caller's choosing into every
#: script npm runs (QA on chiron PR 153).
CODE_OPTIONS = ('node-options', 'script-shell', 'require', 'import', 'loader',
                'experimental-loader', 'eval', 'init-script', 'shell', 'git', 'node-gyp',
                # Where the build fetches from: a host of the caller's choosing is a channel
                # out for anything the testbench can read (`--registry=http://host/<data>/`).
                'registry', 'proxy', 'https-proxy', 'noproxy')


def _carries_code(word: str) -> bool:
    """An option of `CODE_OPTIONS`, under any number of leading dashes (npm reads
    `-node-options` as `--node-options`) or as an abbreviation npm expands — two letters or
    more, after one dash or two — a scoped registry (`--@scope:registry`), or a `data:`/`javascript:` URL."""
    if not word.startswith('-'):
        return re.search(r'(?i)\b(?:data|javascript):', word) is not None
    name = word.split('=', 1)[0].lstrip('-').lower()
    # npm expands an abbreviation after one dash too, from two letters (`-ht=` is
    # `--https-proxy`). A cluster of short flags that happens to start a refused name is
    # refused with it, which costs a project nothing it needs (QA on chiron PR 153).
    shortest = 2
    return (any(name == o or (len(name) >= shortest and o.startswith(name)) for o in CODE_OPTIONS)
            or name.endswith(':registry')
            or re.search(r'(?i)\b(?:data|javascript):', word) is not None)
TRAMPOLINES = {'node', 'deno', 'bun', 'ruby', 'perl', 'php', 'lua', 'osascript', 'python',
               'python3', 'xcrun', 'env', 'sudo', 'doas', 'nice', 'nohup', 'exec', 'command', 'xargs',
               'time', 'arch', 'caffeinate', 'script', 'sh', 'bash', 'zsh', 'dash', 'fish',
               'npx', 'pnpx', 'bunx', 'uv', 'uvx', 'pipx', 'poetry', 'pipenv', 'open'}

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
# a human's and any other agent's included — and a recording has no use for it (#26).
GIT_WORKTREE_OK = {'add', 'list', 'remove'}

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
    which the testbench wrote, if the remote is a repository under its scratchpad. Probed on
    git 2.54, no command-naming key there ran during fetch or ls-remote; refused anyway,
    since a git release can change that and a recording has no use for such a remote.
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
                    'remote runs git in that repository, under config the testbench could '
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
            # inside the scratchpad — never a worktree of a human's or another agent's.
            target = subs[2]
            landed = _land(target, where)
            folder = scratchpad_folder(landed)
            if (len(subs) != 3 or '..' in pathlib.PurePath(target).parts
                    or folder is None or landed.parent != folder):
                return ('git worktree remove takes one path directly inside your scratchpad '
                        '(`<scratchpad>/<name>`), with at most `--force`: a worktree anywhere '
                        'else is a human\'s or another agent\'s, and `--force` deletes it '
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
        return (f'Build the commit you record in a worktree of your own '
                f'(`git worktree add --detach <scratchpad>/tb-<name> <commit>`), and read '
                f'with the read-only verbs ({", ".join(sorted(GIT_READONLY))}). `git {sub}` is '
                'not one of them: commit, push, reset, rebase, merge, cherry-pick, tag and '
                'stash change what you record, and `checkout` and `switch` move the branch a '
                'human is standing on. The testbench records; it never changes the code.')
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


#: Long options the project's tools take as spelled, never as an abbreviation of one of
#: BUILD_ELSEWHERE: `firebase --project demo-x` names a project, not `--project-dir`
#: (chiron#174). `agents.testbench.exactOptions`, empty by default. The list holds for every
#: head in buildCommands, so list an option only when no build tool reads it as an
#: abbreviation (firebase's CLI, for one, does not). A listed option that IS one of
#: BUILD_ELSEWHERE stays refused (refuse_build checks BUILD_ELSEWHERE first; the filter
#: below drops it as well), and the value of a listed one still gets the path rule.
EXACT_OPTIONS = tuple(o for o in _names(_AGENTS.get('exactOptions'))
                      if o.startswith('--') and o not in BUILD_ELSEWHERE)
# One listing per worktree per command, cleared at the start of each: a line can run the
# toolchain more than once, and every listing is a git call inside the hook's time limit.
LISTINGS: dict[pathlib.Path, list[pathlib.Path] | None] = {}


def _possible_verbs(words: list[str]) -> list[str]:
    """The words of [words] the tool could read as its verb: its first word that is not an
    option, and, since the hook cannot know which options take a value (`npm --loglevel
    silent exec`), the word after one that may be an option's value. An `=value` counts
    too: npm splits it off, and after a flag that takes none it is the verb
    (`npm --yes=exec`) or one more option (`npm --yes=--silent=exec`) (chiron#185)."""
    verbs, after_option = [], False
    for word in words[1:]:
        if word.startswith('-'):
            values = word.split('=')[1:]
            after_option = word != '--' and (not values or values[-1].startswith('-'))
            verbs += values
            continue
        verbs.append(word)
        if not after_option:
            break
        after_option = False
    return verbs


def refuse_build(words: list[str], where: pathlib.Path) -> str | None:
    """A configured build command, run where its output stays in the scratchpad.

    The toolchain writes as it runs — lockfiles, caches, build and coverage output — in the
    folder it starts in and around it, and a reviewed branch can commit any of those paths
    as a symlink leading out. Ported from MobileCarrier (#26), with its Flutter names
    dropped: a framework cannot list a project's output folders, so EVERY committed link of
    the worktree is judged, plus every link at the top of the folder and of the worktree.
    Unlike the inspector's, it never runs in this repository in place.

    It runs the branch's committed code, which is what testing a branch means. What it must
    not run is code the testbench chose: the verbs that run a command given on the line
    (`npm exec -c …`, `pnpm dlx`, `bundle exec git …`) are refused, and so is a path
    argument that lands outside the worktree (`dart run <scratchpad file>`, `gradle -I
    <file>`). Writes into the worktree are refused too (`refuse_file_write`), so the
    committed code is what runs (QA on chiron PR 153) — and, when the project lists one,
    a `scratchFiles` test the testbench wrote.
    """
    if not in_review_tree('.', where) or not in_scratchpad(where):
        return (f'Run `{words[0]}` in the worktree you made under your scratchpad (`cd '
                '<scratchpad>/tb-<flow> && …`) — never in this repository in place, where it '
                'writes the checkout a human stands in, and never in a folder git did not '
                'register, whose code the hook never looked at.')
    if not any(words[:len(prefix)] == list(prefix) for prefix in BUILD_PREFIXES):
        listed = ', '.join(f'`{" ".join(p)}`' for p in BUILD_PREFIXES if p[0] == words[0])
        return (f'`{" ".join(words[:3])}` is not one of the build commands this project lists '
                f'({listed}). Each entry in `agents.testbench.buildCommands` is a command '
                'prefix; run only what the project\'s note names, and report a step it lacks.')
    root = next(r for r in sorted(_registered_roots(), key=len, reverse=True)
                if _within(_land('.', where), r))
    for word in words[1:]:
        if _carries_code(word):
            return (f'`{word}` hands `{words[0]}` code or a program to run, or a host to fetch '
                    'from, so it is refused: the build runs only what the branch holds, from '
                    'where the branch says. A project that needs such an option names it in '
                    '`local/testbench_toolchain.py`.')
        for piece in _path_pieces(word):
            if not _within(_land(piece, where), root):
                return (f'`{word}` points `{words[0]}` at a path outside the worktree it runs '
                        f'in ({root}), so it would run or write something the branch does not '
                        'hold. Keep every path the toolchain gets inside that worktree.')
    for word in words[1:]:
        if _points_elsewhere(word, EXACT_OPTIONS):
            return (f'`{word}` points `{words[0]}` at a folder other than the one the hook '
                    f'checked. Run it as `cd <folder> && {words[0]} …`.')
    for verb in _possible_verbs(words):
        if verb.lower() in RUN_ANYTHING:
            return (f'`{words[0]} {verb}` runs a command given on the line rather than the '
                    'branch\'s own code, so it is refused here: build and set up with the '
                    'commands the project\'s note names. If it is only an argument, put the '
                    'options after the verb.')
    return refuse_linked_output(where)


PROJECT_TOOLCHAIN = pathlib.Path(__file__).resolve().parent / 'local' / 'testbench_toolchain.py'
#: Whether the project relies on that file: `agents.testbench.localRules`, false by default.
#: When it does, a missing file refuses, since every rule in it would lift unseen
#: (chiron#198). Any value but `false` counts as yes: a misspelt one must not lift them.
LOCAL_RULES = _AGENTS.get('localRules', False) is not False


def refuse_project_toolchain(words: list[str], where: pathlib.Path,
                             line: tuple = (), index: int = 0,
                             joins: tuple = ()) -> str | None:
    """What the project's `refuse_toolchain(words, where, scope)` says of a build command or
    device CLI command this hook already allowed: None to allow it, or the refusal. The
    inspector's seam, under its own file name: `scope` holds this hook's names
    (`in_scratchpad`, `in_review_tree`, `refuse_bash`), plus `line`, every command of the
    call as words (`timeout` taken off), `index`, this command's place in it, and `joins`,
    the operator after each command but the last (`&&` or `|`), so a rule can tie one step
    to the one finished before it (an install only after its build): a step joined by `|`
    runs at the same time as the one before, and a `cd` between two steps is a command of
    the line too, so a rule looks past it.

    A wrapper that runs steps of its own (a script runner's body, an emulator's `exec`
    script) is judged by handing each step to `scope.refuse_bash(step, where)`, as though
    the testbench had typed it; a rule that does so bounds its own depth. No file, no
    further rule, unless the project says it has one (LOCAL_RULES); then, and for a file
    that cannot be loaded or run, it refuses, since the rules are unknown."""
    if not PROJECT_TOOLCHAIN.is_file():
        if not LOCAL_RULES:
            return None
        return (f'local/{PROJECT_TOOLCHAIN.name} beside this hook is missing, and '
                '`agents.testbench.localRules` says this project keeps its toolchain rules '
                f'there, so `{words[0]}` is refused. Report it; the file needs restoring.')
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location('testbench_toolchain', PROJECT_TOOLCHAIN)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        import types
        reason = module.refuse_toolchain(words, where, types.SimpleNamespace(
            **globals(), line=tuple(tuple(w) for w in line), index=index,
            joins=tuple(joins)))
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


def refuse_linked_output(where: pathlib.Path) -> str | None:
    """None unless the toolchain would run in the scratchpad and write out of it."""
    spelled = pathlib.Path(os.path.normpath(where))
    real = pathlib.Path(os.path.realpath(where))
    if _within(real, REPO_ROOT) or (not _scratchpad_spelling(spelled)
                                    and not in_scratchpad(real)):
        return None                                  # in place, as it always was
    if not in_scratchpad(real):
        return (f'{where} leads out of your scratchpad, and the toolchain writes where it '
                'runs. Do not build that commit here; report the link as a gap.')
    folder = scratchpad_folder(real)
    root = next((p for p in (real, *real.parents)
                 if (p / '.git').exists() and folder in (p, *p.parents)), None)
    roots = _registered_roots()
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
                'it. Do not build that commit here; report the link as a gap.')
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


# `python3` is allowed ONLY as a launcher for the evidence client, `agents.testbench.
# scripts` — chiron's own `aiOS/tools/testbench/evidence.py`, or one the project wrote.
# Never `-c`, never a heredoc, never a module. With none configured, nothing attaches.
SCRIPTS = _names(_AGENTS.get('scripts'))
# The client's whole interface: the verb, then `--package <dir>`. `-h`/`--help` alone or
# after the verb. Every other word is refused, so an abbreviation or a flag the client
# gains later stays out until it is named here.
CLIENT_VERBS = {'collect', 'frames', 'check', 'attach'}
HELP = ('-h', '--help')


def _package_dir(words: list[str]) -> str | None:
    """The `<dir>` of `--package <dir>` or `--package=<dir>` when [words] are exactly
    that one option, else None."""
    if len(words) == 2 and words[0] == '--package':
        return words[1]
    if len(words) == 1 and words[0].startswith('--package='):
        return words[0].split('=', 1)[1]
    return None


#: The project's setup scripts, `agents.testbench.setupScripts`: each entry a whole command
#: line after `python3`, the script this repository's own file, run with exactly the words
#: written there and no others (chiron#154). A sign-in code tool is listed with its driver
#: and output options, so its `--setup`, which writes the Keychain, stays out.
SETUP_SCRIPTS = tuple(' '.join(entry.split()) for entry in _names(_AGENTS.get('setupScripts'))
                      if entry.split())


def _setup_script(words: list[str], cwd: pathlib.Path) -> bool:
    """[words] are `python3` and one listed setup script's line, word for word."""
    for entry in SETUP_SCRIPTS:
        listed = entry.split()
        script = _land(listed[0], REPO_ROOT)
        # A script of this repository, never one an entry names elsewhere, nor an
        # interpreter flag such as `-m` (QA on chiron PR 155).
        if (len(words) == len(listed) + 1 and words[2:] == listed[1:]
                and _land(words[1], cwd) == script and _within(script, REPO_ROOT)
                and script.is_file()):
            return True
    return False


def refuse_python(words: list[str], cwd: pathlib.Path) -> str | None:
    """None if this is the configured client, given a verb and a package in the scratchpad.

    The words are what the shell will pass: `commands()` has already refused `$(…)`,
    globs and every shape it could not read as plain words."""
    named = ', '.join(SCRIPTS) or 'nothing (no evidence client is configured for this repo)'
    # By the name typed and the file it lands on, in any case: `PR.py` is `pr.py` on a
    # case-blind disk, and a link named otherwise can point at it (QA on chiron PR 155).
    if any('pr.py' in (pathlib.PurePath(word.split('=', 1)[-1]).name.lower(),
                       pathlib.Path(os.path.realpath(_land(word.split('=', 1)[-1], cwd))).name.lower())
           for word in words[1:]):
        return ('`pr.py` is the inspector\'s pull-request client, and what it posts is signed '
                'as the Inspector. The testbench never posts as the Inspector and never '
                f'approves: attach the evidence package with {named}, and leave the verdict '
                'to the Inspector and the human.')
    if _setup_script(words, cwd):
        return None
    if len(words) < 2 or not any(_land(words[1], cwd) == _land(script, REPO_ROOT)
                                 for script in SCRIPTS):
        setups = '; '.join(f'`python3 {entry}`' for entry in SETUP_SCRIPTS)
        return (f'python3 runs only the evidence client ({named}), as `python3 <client> '
                'collect|frames|check|attach --package <dir in your scratchpad>`, and the '
                f'project\'s setup scripts exactly as listed ({setups or "none listed"}). `-c`, '
                '`-m`, a heredoc and every other script or option are refused: an interpreter '
                'reopens every route this scope closes. Use jq / wc / sort / uniq for '
                'computation.')
    script, rest = words[1], words[2:]
    if rest in ([h] for h in HELP) or (len(rest) == 2 and rest[0] in CLIENT_VERBS
                                       and rest[1] in HELP):
        return None
    if not rest or rest[0] not in CLIENT_VERBS:
        return (f'Give {script} a verb, `collect`, `frames`, `check` or `attach`, then '
                f'`--package <dir>`; `{rest[0] if rest else ""}` is not one of them.')
    package = _package_dir(rest[1:])
    if package is None:
        return (f'Run `{script} {rest[0]} --package <dir>` and nothing more — '
                f'`{" ".join(rest[1:])}` is not that shape.')
    landed = pathlib.Path(os.path.realpath(_land(package, cwd)))
    if (any(part.lower() == '.git' for part in landed.parts) or not in_scratchpad(landed)
            or landed.parent != scratchpad_folder(landed)
            or not landed.name.startswith('tb-evidence-')
            or any(True for _ in landed.rglob('.git'))):
        return (f'The evidence package is a folder `tb-evidence-<flow>` directly in your '
                f'scratchpad, and {package} is not, once symlinks are followed. `attach` '
                'uploads that whole folder to the tracker, so it must hold only what you '
                'recorded — never the scratchpad itself, a worktree, or a folder holding one.')
    return None


#: The device CLI's heads, `agents.testbench.deviceCli` — an absolute path or a bare name,
#: matched as spelled. Empty by default: a framework cannot know which CLI drives a
#: project's devices.
#: Each entry is a command prefix, as for `buildCommands`: `agent-device screenshot` allows
#: that verb and nothing else of the CLI. A device CLI has verbs that install and load
#: code (`agent-device plugins add <pkg>`) or reach hosted devices (`connect cloud`), so a
#: one-word entry grants all of them (QA on chiron PR 153). A path with a space cannot be
#: listed.
#: An absolute head may hold `*`, for a harness that hands out the CLI at a new path per
#: device session (`~/.t3/userdata/device/targets/*/agent-device`, #160): see
#: `_head_matches`.
DEVICE_PREFIXES = [tuple(entry.split()) for entry in _names(_AGENTS.get('deviceCli'))
                   if entry.split()]
DEVICE_HEADS = {prefix[0] for prefix in DEVICE_PREFIXES}


def _head_matches(pattern: str, head: str) -> bool:
    """Whether a command's head is the device CLI head [pattern] lists.

    A leading `~/` in the pattern is the home directory (`~name/` that user's, as in the
    shell), so a committed config holds no personal path. The head is compared as the
    tokenizer gave it, which already expanded an unquoted `~`: a quoted or escaped `~`
    stays literal, as the shell leaves it, and runs a relative path (#160, QA pass 1).
    Without a `*` the two must then be equal.
    With one, the pattern must be absolute and the head must have as many path segments:
    each `*` matches within its segment, never across `/`, and a segment it matches is
    never empty, `.` or `..`. A relative pattern with a `*` matches nothing,
    since the scratchpad the CLI runs from is a folder the testbench writes into (#160)."""
    pattern = os.path.expanduser(pattern)
    if '*' not in pattern:
        return head == pattern
    if not pattern.startswith('/'):
        return False
    wanted, given = pattern.split('/'), head.split('/')
    if len(wanted) != len(given):
        return False
    for want, got in zip(wanted, given):
        if '*' not in want:
            if want != got:
                return False
        elif got in ('', '.', '..') or not re.fullmatch(
                '[^/]*'.join(re.escape(part) for part in want.split('*')), got):
            return False
    return True


def _is_device_head(head: str) -> bool:
    """Whether [head] is the device CLI: a head `agents.testbench.deviceCli` lists."""
    return any(_head_matches(prefix[0], head) for prefix in DEVICE_PREFIXES)


#: The options whose value the device CLI writes, and the file kinds it writes.
DEVICE_OUT_OPTIONS = ('--out', '--output')
#: Device CLI options that point it away from this machine's devices or load code: a
#: connection or provider config (`--config c.json` the testbench wrote), a remote daemon,
#: a hosted lease, a JS bundle or Metro host of its choosing (QA on
#: chiron PR 153). Matched as a name prefix under any number of dashes. A project's own
#: CLI adds its options in `local/testbench_toolchain.py`.
#: A phone on this machine is allowed (`--serial`, `--udid`): a recording on one is better
#: evidence than a simulator's.
DEVICE_REFUSED_OPTIONS = ('config', 'remote', 'daemon', 'provider', 'lease', 'bundle-url',
                          'metro', 'cloud', 'tenant', 'host')
#: The platforms a phone or simulator runs; any other (`--platform macos`) drives the host itself.
DEVICE_PLATFORMS = ('ios', 'android')
#: Project config files a device CLI reads from the folder it runs in, with no option
#: naming them: agent-device reads `./agent-device.json`, whose `platform`, `surface`,
#: `udid` and `serial` bring back every option refused above (QA on chiron PR 153). The
#: testbench never writes one, and the device CLI never runs where one is.
DEVICE_CONFIG_FILES = ('agent-device.json',)
#: What a device CLI installs: an app the worktree built, read from it, never written.
APP_BUILDS = ('.app', '.apk', '.aab', '.ipa')
FILE_KINDS = ('.png', '.jpg', '.jpeg', '.gif', '.mp4', '.mov', '.webm', '.mkv', '.json',
              '.log', '.txt', '.md', '.trace', '.zip', '.hprof', '.memgraph', '.perf',
              '.data', '.xml', '.html')


def _device_writes(words: list[str]) -> list[tuple[str, bool]]:
    """The paths a device CLI command may write, by the rule in the module docstring —
    erring toward a path, since a word wrongly judged a path is refused, not lost — each
    with whether it stood alone as a plain argument (not an option or an option's value)."""
    paths, take_next = [], False
    for word in words[1:]:
        value = word.split('=', 1)[1] if word.startswith('-') and '=' in word else word
        if take_next:
            paths.append((word, False))
            take_next = False
        elif word in DEVICE_OUT_OPTIONS:
            take_next = True
        elif word.split('=', 1)[0] in DEVICE_OUT_OPTIONS:
            paths.append((value, False))
        else:
            plain = not word.startswith('-')
            paths += [(p, plain and p == os.path.expanduser(word))
                      for p in _path_pieces(word, FILE_KINDS)]
    if take_next:
        paths.append(('', False))                # `--out` with nothing after it
    # The shell expands a leading `~` in a word, not one inside an argument's value.
    return [(os.path.expanduser(p), plain) for p, plain in paths]


def refuse_device(words: list[str], cwd: pathlib.Path) -> str | None:
    """A device CLI command run from the scratchpad, whose every path lands there.

    It runs only from a folder of the scratchpad outside any worktree, so a bare name it
    writes (`-o shot`, `--out=evil`) lands there too (QA on chiron PR 153)."""
    if not any(_head_matches(prefix[0], words[0])
               and words[1:len(prefix)] == list(prefix[1:]) for prefix in DEVICE_PREFIXES):
        listed = ', '.join(f'`{" ".join(p[1:]) or "(any)"}`' for p in DEVICE_PREFIXES
                           if _head_matches(p[0], words[0]))
        return (f'`{" ".join(words[:2])}` is not a device CLI verb this project lists '
                f'({listed}). Each entry in `agents.testbench.deviceCli` is a command prefix; '
                'use the verbs the project\'s note names, and report a step it lacks.')
    for index, word in enumerate(words[1:], 1):
        if not word.startswith('-'):
            continue
        name, _, value = word.lstrip('-').lower().partition('=')
        if any(name.startswith(o) for o in DEVICE_REFUSED_OPTIONS):
            return (f'`{word}` points `{words[0]}` away from this machine\'s devices, or at code '
                    'to load, so it is refused: the testbench drives a phone or simulator on '
                    'this machine with the app the worktree built.')
        if name == 'platform':
            value = value or (words[index + 1].lower() if index + 1 < len(words) else '')
            if value not in DEVICE_PLATFORMS:
                return (f'`--platform {value}` is not a phone or simulator; the testbench drives '
                        f'{" or ".join(DEVICE_PLATFORMS)} only.')
    if not in_scratchpad(cwd) or _in_worktree(cwd):
        return (f'Run `{words[0]}` from your scratchpad, outside any worktree: `cd '
                '<scratchpad>/tb-evidence-<flow> && …`. It writes a bare file name where it '
                'runs, and the hook cannot tell a file name from an app id.')
    try:
        present = [f.name for f in cwd.iterdir() if f.name.lower() in DEVICE_CONFIG_FILES]
    except OSError:
        present = []
    if present:
        return (f'{cwd / present[0]} is a config file `{words[0]}` reads by itself, and it '
                'can point the CLI at another device; run it from a folder without one.')
    for path, plain in _device_writes(words):
        landed = _land(path, cwd)
        if (plain and words[1:2] in (['install'], ['reinstall']) and _in_worktree(landed)
                and in_scratchpad(landed) and landed.exists()
                and landed.name.lower().endswith(APP_BUILDS)):
            continue    # `install` or `reinstall` of an app a worktree built: a read
        reason = refuse_file_write(path, cwd)
        if reason:
            return (f'`{words[0]}` writes its recordings and screenshots where you point it, '
                    f'so its output path gets the write rule. {reason}')
    return None


#: The phones whose app the testbench may uninstall, by adb serial:
#: `agents.testbench.wipeSerials`. An uninstall wipes the app's data, so it runs only on a
#: phone a person listed as a test device (chiron#154); on any other phone holding the app,
#: the run stops and reports.
WIPE_SERIALS = _names(_AGENTS.get('wipeSerials'))
#: The app ids an uninstall may name, `agents.testbench.appIds`: the app under test, so a
#: listed phone loses only that app, never another one installed on it (QA on chiron PR 155).
APP_IDS = _names(_AGENTS.get('appIds'))
ADB_SERIAL = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._:-]*$')
ADB_PACKAGE = re.compile(r'^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+$')
#: Do Not Disturb, which no device CLI verb sets yet (agent-device#5661): read the state,
#: set it, put it back. `set_dnd` takes every state `zen_mode` reads back, so the run can
#: restore whatever it found.
ADB_DND_READ = ['shell', 'settings', 'get', 'global', 'zen_mode']
ADB_DND_SET = ['shell', 'cmd', 'notification', 'set_dnd']
ADB_DND_STATES = ('on', 'priority', 'alarms', 'none', 'off')


def adb_form(words: list[str]) -> str | None:
    """Which fixed adb form [words] are — `dnd` or `uninstall` — else None. Each starts
    `adb -s <serial>`, so no adb option can point it at another host or device."""
    if len(words) < 4 or words[:2] != ['adb', '-s'] or not ADB_SERIAL.match(words[2]):
        return None
    rest = words[3:]
    if rest == ADB_DND_READ or (len(rest) == 5 and rest[:4] == ADB_DND_SET
                                and rest[4] in ADB_DND_STATES):
        return 'dnd'
    if len(rest) == 2 and rest[0] == 'uninstall' and ADB_PACKAGE.match(rest[1]):
        return 'uninstall'
    return None


def refuse_adb(words: list[str]) -> str | None:
    form = adb_form(words)
    if form == 'dnd':
        return None
    if form == 'uninstall':
        if words[2] not in WIPE_SERIALS:
            return (f'{words[2]} is not a phone listed in `agents.testbench.wipeSerials`, and an '
                    'uninstall wipes the app\'s data on it. Leave the app as it is, stop, and '
                    'report that the phone holds it.')
        if words[4] not in APP_IDS:
            return (f'{words[4]} is not an app id listed in `agents.testbench.appIds`: an '
                    'uninstall removes only the app under test.')
        return None
    return ('adb runs here only in fixed forms: `adb -s <serial> shell settings get global '
            'zen_mode`, `adb -s <serial> shell cmd notification set_dnd '
            f'{"|".join(ADB_DND_STATES)}`, and `adb -s <serial> uninstall <app id>` on a '
            'serial listed in `agents.testbench.wipeSerials`, for an app id in '
            '`agents.testbench.appIds`. adb is never a build command or device CLI here, '
            'whatever the config lists. Drive the device with the device CLI.')


#: `timeout <duration> <command>`: a number of seconds, or with GNU's s/m/h/d suffix.
TIMEOUT_DURATION = re.compile(r'^\d+(?:\.\d+)?[smhd]?$')


def _unwrap_timeout(words: list[str]) -> tuple[list[str] | None, str | None]:
    """The command a `timeout` runs, judged as if it stood alone — or why not. Options to
    `timeout` itself (`-s`, `-k`, `--foreground`) are refused: one form, nothing to read
    wrongly."""
    while words and words[0] == 'timeout':
        if len(words) < 3 or not TIMEOUT_DURATION.match(words[1]):
            return None, ('`timeout` only as `timeout <seconds> <command>`, with no options '
                          'of its own')
        words = words[2:]
        if words[0] in ('cd', 'set'):
            return None, f'`timeout {words[0]}` changes nothing; run `{words[0]}` on its own'
    return words, None


#: Heads refused with a reason of their own, because each is the obvious way around a rule.
TRACKER_HEADS = ('curl', 'wget', 'gh', 'az')


def refuse_bash(command: str, cwd: pathlib.Path | None = None) -> str | None:
    cwd = cwd or REPO_ROOT
    LISTINGS.clear()
    parsed, reason, joins, writes = commands_joins_and_writes(command)
    if parsed is None:
        return f'{reason}. Run plain commands, one per call, with paths spelled out.'
    unwrapped = []
    for words in parsed:
        inner, reason = _unwrap_timeout(words)
        if inner is None:
            return reason
        unwrapped.append(inner)
    parsed = unwrapped
    # `worktree add` checks a commit's symlinks out at a path the hook judged before they
    # existed, so nothing else on its line that writes at a path can be judged: not a
    # redirect, a second worktree, a remove, the toolchain nor the device CLI (#26).
    actions = [_worktree_action(words) for words in parsed]
    if 'add' in actions and (actions.count('add') > 1 or 'remove' in actions
                             or any(writes)
                             or any(w[0] in BUILD_HEADS or _is_device_head(w[0]) for w in parsed)):
        return ('Run `git worktree add` in its own command: when the line also writes a file, '
                'adds or removes a worktree, builds or drives the device, the checkout can put '
                'a symlink where that write lands, and the hook judges the line before either '
                'has run.')
    for index, words in enumerate(parsed):
        head = words[0]
        for target in writes[index]:
            # A redirect is a write: the Write rule, in the directory this command runs in.
            reason = refuse_file_write(target, cwd)
            if reason:
                return f'A redirect is a write, so the write rule applies. {reason}'
        if head == 'cd' and '|' in joins[max(index - 1, 0):index + 1]:
            # Each side of a pipe runs in its own subshell, so a `cd` there moves
            # nothing the hook could follow.
            return '`cd` inside a pipeline changes nothing for the rest; join it with `&&`'
        if head == 'cd':
            # Followed, so git and the toolchain are judged in the directory they will
            # really run in — sound only when the hook resolves the place the shell will.
            target = _resolve(words[1], cwd) if len(words) == 2 else None
            if target is None or words[1].startswith('-') or not target.is_dir():
                return ('`cd` takes one existing directory and no options — the hook must '
                        'resolve the same place the shell will')
            cwd = target
            continue
        if head == 'set':
            # A pipeline exits with its last command's status, so a checker piped into
            # `tail` reads as 0 after a crash (#69). Every other form stays refused.
            if words != ['set', '-o', 'pipefail'] or index or joins[:1] != ['&&']:
                return ('`set` only as `set -o pipefail && <command> | …`, first on the line, '
                        'so a piped checker keeps its exit status')
            continue
        if head in ('python', 'python3'):
            reason = refuse_python(words, cwd)
            if reason:
                return reason
            continue
        if head == 'git':
            reason = refuse_git(words, cwd)
            if reason:
                return reason
            continue
        if head in TRACKER_HEADS:
            return (f'`{head}` reaches a tracker or the network directly. The testbench '
                    'reaches a tracker only through its evidence client '
                    f'({", ".join(SCRIPTS) or "none configured"}): `attach --package <dir>` '
                    'uploads the package, and nothing moves a ticket\'s state — that stays '
                    'with the human.')
        # Only the fixed forms, whatever `deviceCli` or `buildCommands` lists: a listed adb
        # would allow `uninstall -k` or `shell pm clear` on any phone (QA on chiron PR 155).
        if pathlib.PurePath(head).name == 'adb':
            reason = refuse_adb(words)
            if reason:
                return reason
            continue
        if head == 'rm':
            return ('`rm` is refused. Remove a worktree you made with `git worktree remove '
                    '<scratchpad>/<name>`; leave the rest of the scratchpad as it is.')
        device = _is_device_head(head)
        if (head in BUILD_HEADS or device) and (
                pathlib.PurePath(head).name.lower() in TRAMPOLINES):
            return (f'`{head}` runs whatever program its arguments name, so it cannot be a '
                    'build command or the device CLI here, whatever the config lists: '
                    f'`{head} git push` or `{head} curl` would walk around every rule of this '
                    'scope. List the tool it would run instead (`flutter`, not `xcrun`).')
        if head in BUILD_HEADS or device:
            reason = ((refuse_build(words, cwd) if head in BUILD_HEADS else None)
                      or (refuse_device(words, cwd) if device else None)
                      or refuse_project_toolchain(words, cwd, parsed, index, joins))
            if reason:
                return reason
            continue
        if head in ALLOWED_HEADS:
            reason = refuse_head(words)
            if reason:
                return reason
            continue
        return (f'Use a command on the testbench allowlist; `{head}` is not on it. Read with '
                'the read-only commands, build with the configured toolchain '
                f'({", ".join(sorted(BUILD_HEADS)) or "none configured"}), drive the '
                f'device with the device CLI ({", ".join(sorted(DEVICE_HEADS)) or "none configured"}) '
                'and attach with the evidence client. If the flow genuinely needs this, stop '
                'and report it instead of working around it.')
    return None


def in_review_tree(path, cwd: pathlib.Path) -> bool:
    """Inside the repo or a live registered worktree, by file identity — where a
    build runs committed code, not code the agent wrote."""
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
            'The testbench writes only its evidence package and working notes there — never '
            'code, docs/ or .claude/. Report a gap; someone else makes the change.')



def _in_worktree(path) -> bool:
    """Inside a worktree git registered, other than this repository itself."""
    landed = pathlib.Path(os.path.realpath(path))
    repo = os.path.realpath(REPO_ROOT)
    return any(root != repo and _within(landed, root) for root in _registered_roots())


#: The files the testbench may write into its own worktree with the Write tool, as globs
#: relative to the worktree's root, `*` within one path segment: a throwaway test that
#: renders a screen headlessly (`apps/*/test/zz_*_test.dart`). `agents.testbench.scratchFiles`,
#: empty by default. Such a file runs as though the branch held it, which is the point and
#: the cost: what it does is the testbench's to keep (no backend, no network). Never a file
#: the branch tracks, never through a redirect or the device CLI.
SCRATCH_FILES = _names(_AGENTS.get('scratchFiles'))


def _scratch_file(landed: pathlib.Path) -> str | None:
    """None when [landed], inside a worktree, matches a `scratchFiles` glob and is not a
    file the branch tracks; otherwise why not."""
    root = next((r for r in sorted(_registered_roots(), key=len, reverse=True)
                 if _within(landed, r)), None)
    if root is None or not SCRATCH_FILES:
        return 'no scratch file is listed'
    rel = os.path.relpath(landed, root)
    parts = pathlib.PurePath(rel).parts
    # A glob whose file name is all wildcards and dots (`*`, `test/*`, `*.*`) would grant
    # any file of a folder, a build file included, so it matches nothing; so does one with a
    # bracket expression (`[!_]*`), which can say the same (QA on chiron PR 175).
    if not any(len(segs) == len(parts) and re.sub(r'[*?.]', '', segs[-1])
               and not any(c in glob for c in '[]')
               and all(fnmatch.fnmatchcase(part, seg) for part, seg in zip(parts, segs))
               for glob, segs in ((g, g.split('/')) for g in SCRATCH_FILES)):
        return f'it matches none of `agents.testbench.scratchFiles` ({", ".join(SCRATCH_FILES)})'
    # Tracked, in any case: macOS opens `zz_KEPT_test.dart` as the tracked `zz_kept_test.dart`,
    # and a plain `ls-files` compares case-sensitively. Only a clean, empty answer allows the
    # write; git failing for any reason refuses it. No `GIT_*` from the environment and
    # fsmonitor off, as `_links_out` runs it (QA on chiron PR 175).
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    try:
        listed = subprocess.run(['git', '-C', root, '-c', 'core.fsmonitor=false', 'ls-files',
                                 '-z', '--', f':(icase,literal){rel}'],
                                capture_output=True, env=env, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return 'git could not say whether the branch tracks it'
    if listed.returncode != 0:
        return 'git could not say whether the branch tracks it'
    if listed.stdout:
        return 'the branch tracks it, in some spelling, and the build would then run your copy'
    return None


def refuse_file_write(path: str, cwd: pathlib.Path | None = None,
                      scratch: bool = False) -> str | None:
    """The Write rule, and never into a worktree: the toolchain runs the code there, so a
    file the testbench wrote into one would run as if the branch held it (QA on chiron PR
    153). Used for the Write tool, redirects and the device CLI's paths — not for `git
    worktree add`, whose target is a worktree by design. [scratch] is the Write tool's
    call alone: it may place a `scratchFiles` file in a worktree under the scratchpad."""
    cwd = cwd or pathlib.Path.cwd()
    reason = refuse_write(path, cwd)
    if reason is None and path and _land(path, cwd).name.lower() in DEVICE_CONFIG_FILES:
        reason = (f'{path} is a config file the device CLI reads by itself, and it can point '
                  'the CLI at another device; the testbench never writes one.')
    if reason is None and path and _in_worktree(_land(path, cwd)):
        why = _scratch_file(_land(path, cwd)) if scratch else 'it is not the Write tool'
        if why is not None:
            reason = (f'{path} is inside a worktree, where the toolchain runs what it finds. '
                      'Write only into the evidence package or your working notes, outside '
                      'every worktree; the build runs what the branch holds. Only a file the '
                      'project lists in `agents.testbench.scratchFiles` may be written there, '
                      f'with the Write tool ({why}).')
    return reason


def main() -> int:
    """Fail closed for the testbench: only exit 2 blocks a PreToolUse call, so a crash would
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
        print(f'Refused by the testbench scope: the hook failed ({error!r}).',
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
    elif tool in ('Edit', 'NotebookEdit'):
        reason = (f'the testbench has no {tool} tool — it records evidence and never changes '
                  'a file that exists. Write each new file of the evidence package into your '
                  'scratchpad with Write.')
    elif tool == 'Bash':
        reason = refuse_bash(supplied.get('command', ''),
                             pathlib.Path(payload.get('cwd') or REPO_ROOT))
    elif tool == 'Write':
        # A tool's file_path is no shell word: its `~` is expanded here. A Bash word
        # arrives from `_lex` already expanded wherever the shell expands it.
        path = supplied.get('file_path', '')
        reason = refuse_file_write(os.path.expanduser(path) if isinstance(path, str) else path,
                                   pathlib.Path(payload.get('cwd') or pathlib.Path.cwd()),
                                   scratch=True)
    else:
        return 0

    if reason:
        print(f'Refused by the testbench scope: {reason}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
