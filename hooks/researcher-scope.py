#!/usr/bin/env python3
"""
PreToolUse hook — enforce the researcher agent's write scope in the harness, not in prose.

The Researcher runs unattended, so its constitution is documentation, not a boundary:
the first live run of this pattern reached the remote through its publish command because
it was told to, while raw `git push` sat one Bash call away the whole time. This closes that.

Scoped by `agent_type`, which PreToolUse carries for subagent calls and omits for the
main session — so nothing here constrains a human at the keyboard.

Two rules:
  Bash  — an ALLOWLIST of command heads, each read-only head held to the options that
          only read. Arbitrary interpreters are refused, because `python3 -c "import
          subprocess..."` reopens everything the list closes.
  Write — paths under the vault or the session's scratchpad only, and never a protected
          note or a committed note that holds open items. A `>`
          redirect, and a file `curl -o` or `-D` writes, get the same rule.
          `publish` refuses to *commit* the same set; this stops it being written at all.

**The command reader is the inspector's** (#19). `inspector-scope.py` reads a command
the way the shell does, in one pass — quoting, escapes, operators, a redirection's file
descriptor — and accepts only plain words joined by `&&` or `|`. Four review rounds of it
(#15, #16) found commands the older regex splitter read differently from the shell, and
this hook used that splitter. The reader, the read-only heads' option lists and their
helpers are copied below between the `shared with inspector-scope.py` markers, unchanged;
`hooks/tests/test_researcher_scope.py` fails when the two copies differ. A copy rather than
an import, because a hook that cannot import its sibling crashes, and a crash must still
refuse: each hook stands alone.

Exit codes (PreToolUse contract):
  0 — allowed, or not our business
  2 — denied, or the hook crashed (fail closed); stderr goes back to the agent
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys
from urllib.parse import unquote, urlsplit

AGENT = 'researcher'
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
    """`agents.researcher`, or {} when any level of it is not an object — read at import,
    where a malformed config must not crash the hook into letting the call run."""
    agents = config.get('agents') if isinstance(config, dict) else None
    section = agents.get(AGENT) if isinstance(agents, dict) else None
    return section if isinstance(section, dict) else {}


def _names(value) -> tuple[str, ...]:
    return tuple(v for v in value if isinstance(v, str)) if isinstance(value, list) else ()


_RAW = _config()
CONFIG = _RAW if isinstance(_RAW, dict) else {}
_AGENTS = _section(CONFIG)

#: Where the notes live, from config rather than assumed: a hook that guards the wrong
#: directory is worse than none, because it reads as protection.
VAULT = ('vault/' if CONFIG.get('vaultAtRepoRoot')
         else f"{CONFIG.get('vaultDir', 'docs')}/vault/")

#: Vault paths this agent may not write even though they are inside the vault — the
#: notes some other session owns exclusively. Repo-relative prefixes, from
#: `agents.researcher.protectedPaths`. Empty by default: a project declares its own.
PROTECTED = _names(_AGENTS.get('protectedPaths'))

# Command heads the Researcher may run. Everything else is refused by default. Each is
# read-only only with the right options, so `refuse_head` (shared with the inspector)
# holds `find`, `sort`, `uniq`, `grep` and `rg` to the options that read, and `gzip` is
# held to stdout below. `file` is gone, as from the inspector: `file -C` writes.
ALLOWED_HEADS = {
    'grep', 'egrep', 'fgrep', 'rg', 'find', 'ls', 'cat', 'head', 'tail', 'wc',
    'sort', 'uniq', 'cut', 'tr', 'jq', 'shasum', 'sha256sum', 'stat',
    'basename', 'dirname', 'echo', 'printf', 'true', 'gzip', 'date', 'pwd',
}

# `python3` is allowed ONLY as a launcher for a named script — never `-c`, never a
# heredoc, never a module. `research-capture.py` always, because validating the note
# before publishing it is the job; anything else the project binds in
# `agents.researcher.scripts` (its tracker client, typically), which is how an
# unattended run reaches a board at all without a general interpreter. Each must be this
# repository's own file, judged where python opens it: the Researcher may write in its
# scratchpad, so a script of the same name there is one it could have written.
SCRIPTS = ('aiOS/tools/vault/research-capture.py', *_names(_AGENTS.get('scripts')))
#: The heads whose arguments may hold a quoted newline (`commands_joins_and_writes`).
#: Each hook names its own: a multi-line value is safe only where the hook knows the
#: program takes it as one value.
MULTILINE_HEADS = ('python', 'python3')

#: Where a read-only `curl` may reach, from `agents.researcher.curlHosts`: URL prefixes
#: (`https://dev.example.test/`) or bare host names. Empty by default, which refuses
#: `curl` outright — a probe is a capability a project grants deliberately, never one an
#: agent inherits from the framework.
CURL_HOSTS = _names(_AGENTS.get('curlHosts'))
#: The options a probe reads with (runbook step 2: headers, bytes, a conditional
#: request). Every other option is refused — `-X`, `-d`, `-T`, `-F` send, `-K` reads a
#: config of options, `--next` starts a second request the host check never saw, and
#: `-L` follows a redirect to whatever host the response names.
CURL_FLAGS_SHORT = set('sSIifv')
CURL_FLAGS_LONG = {'--silent', '--show-error', '--head', '--include',
                   '--fail', '--verbose', '--compressed', '--http1.1', '--http2'}
#: Options that take a value: the next word, or (short ones) the rest of the word.
CURL_VALUES_SHORT = set('HmAwDoer')
CURL_VALUES_LONG = {'--header', '--max-time', '--connect-timeout', '--user-agent',
                    '--write-out', '--dump-header', '--output', '--referer', '--range'}
#: The value options that name a file curl writes; the Write rule judges it.
CURL_WRITES = {'-D', '-o', '--dump-header', '--output'}
#: `-w` prints transfer variables (`%{size_download}`), and nothing else is let through:
#: since curl 8.3 its `%output{file}` writes any file, and `-w @file` reads the format
#: from a file the hook never sees.
WRITE_OUT_VARIABLE = re.compile(r'%\{[a-z_.]+\}|%%')

#: `gzip` measures what compression saves (`gzip -c f | wc -c`). Bare, it replaces the
#: file with `f.gz`, so it must write to stdout: `-c`, a listing, or a pipe in.
GZIP_SHORT = set('cdlntqv123456789')
GZIP_LONG = {'--stdout', '--to-stdout', '--decompress', '--uncompress', '--list',
             '--test', '--quiet', '--verbose', '--no-name', '--fast', '--best'}


# ── shared with inspector-scope.py: begin ─────────────────────────────────────────────
# Copied unchanged; `test_researcher_scope.TestTheReaderIsTheInspectors` fails when the
# two copies differ. Change both, or neither.

HEAD_REFUSED_OPTIONS = {
    'sort': ('--output', '--compress-program', '--batch-size', '--temporary-directory',
             '-o', '-T'),
    'rg': ('--pre',),
    'find': ('-exec', '-execdir', '-ok', '-okdir', '-delete', '-fprint', '-fprintf',
             '-fls'),
}


SED_PRINT = re.compile(r'^(?:\d+|\$|/[^/\\]*/)(?:,(?:\d+|\$|/[^/\\]*/))?p$')


ENV_ASSIGN = re.compile(r'^\w+=')


ALLOWED_OPERATORS = {'&&', '|'}


OPERATORS = ('&&', '||', '>>', '<<', '>&', '&>', '<&', '>|', '|', '&', ';', '<', '>',
             '(', ')')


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



# ── shared with inspector-scope.py: end ───────────────────────────────────────────────


def refuse_python(words: list[str], cwd: pathlib.Path) -> str | None:
    """None if [words] launch one of the named scripts, this repository's own copy."""
    if len(words) >= 2 and any(_land(words[1], cwd) == _land(script, REPO_ROOT)
                               for script in SCRIPTS):
        return None
    shown = ' '.join(words[:2])
    return (f'`{shown}` — python3 may only launch: {", ".join(SCRIPTS)}, this '
            "repository's own copy. Use jq / wc / shasum / sort / uniq for computation.")


DEFAULT_PORTS = {'http': 80, 'https': 443}


def _curl_target(url: str) -> bool:
    """[url] is on a configured host: same scheme, host and port, under its path."""
    def parts(text: str):
        split = urlsplit(text if '://' in text else 'http://' + text)
        try:
            port = split.port
        except ValueError:
            return None
        return split.scheme.lower(), (split.hostname or ''), port, split.path or '/'
    if set(url) & set('{}[]'):
        # curl expands `{a,b}` and `[1-3]` in a URL after the hook has read it, so a glob can
        # build a `..` segment (`/v1/{x,..}/admin`) the dot check never saw (#39 QA).
        return False
    if '://' not in url:
        # Without a scheme curl guesses one from the host's first label — `ftp.` is FTP on
        # port 21, `dict.`, `ldap.`, `imap.` likewise — so the hook cannot know the port.
        return False
    got = parts(url)
    if got is None or not got[1]:
        return False
    # curl removes dot segments before it sends the path (`/v1/../admin` is `/admin`), and
    # a percent-encoded dot may be decoded on the way. Neither is ever a probe's path.
    if any(segment in ('.', '..') for segment in unquote(got[3]).split('/')):
        return False
    for allowed in CURL_HOSTS:
        want = parts(allowed)
        if want is None:
            continue
        if got[1] != want[1]:
            continue
        if '://' in allowed:
            if (got[0], got[2]) != (want[0], want[2]):
                continue
        elif got[0] not in ('http', 'https') or got[2] not in (
                (want[2],) if want[2] is not None else (None, DEFAULT_PORTS[got[0]])):
            # A bare host name allows either scheme, on its default port or the one named.
            continue
        base = want[3].rstrip('/')
        if not base or got[3] == base or got[3].startswith(base + '/'):
            return True
    return False


def refuse_curl(words: list[str], cwd: pathlib.Path) -> str | None:
    """A read of a configured host, writing at most into the Write rule's places."""
    if not CURL_HOSTS:
        return ('curl is refused — no `agents.researcher.curlHosts` is configured, so this '
                'vault grants no probe target')
    readonly = ('curl is read-only here: the reading options are -sS, -I, -i, -f, -v, '
                '-H, -m, -A, -w, -D, -o, -e, -r and their long names, and `{}` is not one '
                'of them — -X, -d, -T, -F, -K and --next send or reach further.')
    urls, files, values, pending = [], [], [], None
    for word in words[1:]:
        if pending:
            if pending in CURL_WRITES:
                files.append(word)
            values.append((pending, word))
            pending = None
        elif word.startswith('--'):
            name, _, value = word.partition('=')
            if name in CURL_VALUES_LONG:
                if '=' not in word:
                    pending = name
                else:
                    values.append((name, value))
                    if name in CURL_WRITES:
                        files.append(value)
            elif name not in CURL_FLAGS_LONG or '=' in word:
                return readonly.format(name)
        elif word.startswith('-') and len(word) > 1:
            for index, letter in enumerate(word[1:], start=1):
                if letter in CURL_FLAGS_SHORT:
                    continue
                if letter in CURL_VALUES_SHORT:
                    rest = word[index + 1:]
                    if not rest:
                        pending = '-' + letter
                    else:
                        values.append(('-' + letter, rest))
                        if '-' + letter in CURL_WRITES:
                            files.append(rest)
                    break
                return readonly.format('-' + letter)
        else:
            urls.append(word)
    if pending:
        return f'`{pending}` needs a value'
    for option, value in values:
        if option in ('-w', '--write-out') and (
                value.startswith('@') or '%' in WRITE_OUT_VARIABLE.sub('', value)):
            return ('`-w` prints transfer variables only (`%{size_download}`, '
                    "`%{http_code}`): `%output{…}` writes a file and `@file` reads the format "
                    'from one the hook never sees')
        if option in ('-H', '--header') and value.startswith('@'):
            return '`-H @file` sends a local file to the host; spell the header out'
        if option in ('-H', '--header') and value.split(':', 1)[0].strip().lower() in (
                'host', 'x-forwarded-host', ''):
            # A virtual host behind the configured address is another site.
            return '`-H` may not set the host (`Host:`, `X-Forwarded-Host:`, `:authority`)'
    if not urls:
        return 'curl needs a URL'
    for url in urls:
        if not _curl_target(url):
            return (f'curl is limited to {", ".join(CURL_HOSTS)}, each URL spelled with its '
                    f'scheme (`https://…`); `{url}` is not under one')
    for target in files:
        if target in ('-', '/dev/null'):
            continue
        reason = refuse_write(str(_land(target, cwd)))
        if reason:
            return f'`curl` writes that file, so the write rule applies. {reason}'
    return None


def refuse_gzip(words: list[str]) -> str | None:
    """`gzip` that writes to stdout — never one that replaces a file in place."""
    stdout, operands = False, []
    for word in words[1:]:
        if word.startswith('--'):
            if word not in GZIP_LONG:
                return f'gzip takes only {", ".join(sorted(GZIP_LONG))} and short -c, -d, -l, -t, -1…-9; not `{word}`'
            stdout = stdout or word in ('--stdout', '--to-stdout', '--list', '--test')
        elif word.startswith('-') and len(word) > 1:
            if not set(word[1:]) <= GZIP_SHORT:
                return f'gzip takes only -c, -d, -l, -t, -n, -q, -v and -1…-9; not `{word}`'
            stdout = stdout or bool(set(word[1:]) & set('clt'))
        else:
            operands.append(word)
    if operands and not stdout:
        return ('gzip without -c replaces the file it compresses; measure with '
                '`gzip -c <file> | wc -c`')
    return None


def refuse_bash(command: str, cwd: pathlib.Path | None = None) -> str | None:
    cwd = cwd or REPO_ROOT
    parsed, reason, joins, writes = commands_joins_and_writes(command)
    if parsed is None:
        return f'{reason}. Run plain commands, one per call, with paths spelled out.'
    for index, words in enumerate(parsed):
        head = words[0]
        for target in writes[index]:
            # A redirect is a write: the Write rule, in the directory this command runs in.
            reason = refuse_write(str(_land(target, cwd)))
            if reason:
                return f'A redirect is a write, so the write rule applies. {reason}'
        if head == 'cd' and '|' in joins[max(index - 1, 0):index + 1]:
            return '`cd` inside a pipeline changes nothing for the rest; join it with `&&`'
        if head == 'cd':
            # Followed, so a redirect or a script path is judged in the directory it will
            # really run in — sound only while the hook resolves what the shell will.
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
            reason = refuse_python(words, cwd)
        elif head == 'curl':
            reason = refuse_curl(words, cwd)
        elif head == 'gzip':
            reason = refuse_gzip(words)
        elif head in ALLOWED_HEADS:
            reason = refuse_head(words)
        else:
            reason = (f'`{head}` is not on the Researcher allowlist. You reach the remote and '
                      'the tracker only through the scripts named above — never raw git, gh '
                      'or a vendor CLI. If the task genuinely needs this, stop and report it '
                      'instead of working around it.')
        if reason:
            return reason
    return None


def is_protected(rel: pathlib.Path) -> bool:
    """A vault path some other session owns exclusively.

    Configured per project (`agents.researcher.protectedPaths`), because which notes are
    single-writer is a project's convention, not the framework's: typically the note a
    long-running effort's own session edits every turn, where two writers collide.
    Prefix match on the repo-relative path — a directory prefix covers its tree.
    """
    return any(str(rel).startswith(prefix) for prefix in PROTECTED)


# Claude Code's temp root. The session's scratchpad is `<root>/<project>/<session_id>/
# scratchpad`; a folder of that name anywhere else is another session's, or just a folder.
# Stricter than `inspector-scope.py`, which takes the folder at any depth under the root.
TEMP_ROOT = re.compile(r'^/(?:private/)?tmp/claude-\d+/')
#: The PreToolUse payload's `session_id`, set by `main` for one decision. Empty when the
#: harness gave none — then any `scratchpad` segment outside the repo is taken, which is
#: all the hook can know.
SESSION_ID = ''


def _scratchpad_spelling(path: pathlib.PurePath) -> bool:
    parts = path.parts
    if 'scratchpad' not in parts:
        return False
    if not SESSION_ID:
        return True
    # Exactly `<root>/<project>/<session_id>/scratchpad/…`: a folder named for this
    # session inside another session's is not this session's.
    root = TEMP_ROOT.match(str(path))
    return bool(root) and str(path)[root.end():].split('/')[1:3] == [SESSION_ID, 'scratchpad']


# What the ledger counts as an open item, done or not: a line carrying a `status::`
# field, whatever its bullet or checkbox.
ITEM_MARK = '[status::'


def holds_items(target: pathlib.Path) -> bool:
    """Whether [target] is a committed note that carries an open item.

    An item's id is the hash of its words, and `after::` edges point at it, so a
    researcher that could rewrite the note could orphan them. Its own findings note
    carries items too (the research template's **Open** section), so what tells the two
    apart is git: the draft is untracked until `publish` commits it, and every note
    another session drives is tracked. A note that does not exist yet holds nothing.
    """
    try:
        if ITEM_MARK not in target.read_text(errors='replace'):
            return False
    except OSError:
        return False
    return _tracked(target)


def _tracked(target: pathlib.Path) -> bool:
    """Whether git tracks the file [target] names. Anything but a clean "no" counts as
    yes: a hook that cannot ask must refuse, not guess.

    Compared by identity, not spelling. On a case-insensitive filesystem `EFFORT.md`,
    `CAFÉ.md` and `strasse.md` open the tracked `effort.md`, `café.md` and `straße.md`,
    and no pathspec folds names the way every filesystem does; a hard link is a second
    name too. So git lists what it tracks under the vault and the hook looks for the
    target's own file among them. The environment's `GIT_*` are dropped, so an inherited
    `GIT_INDEX_FILE` cannot answer for another index.
    """
    env = {name: value for name, value in os.environ.items() if not name.startswith('GIT_')}
    try:
        mine = target.stat()
        listed = subprocess.run(
            ['git', '-C', str(REPO_ROOT), 'ls-files', '-z', '--', VAULT.rstrip('/') or '.'],
            capture_output=True, timeout=10, check=False, env=env)
    except (OSError, subprocess.SubprocessError):
        return True
    if listed.returncode:
        return True
    for name in listed.stdout.split(b'\0'):
        try:
            theirs = os.stat(os.path.join(os.fsencode(REPO_ROOT), name))
        except OSError:
            continue                                # tracked, and gone from the checkout
        if (theirs.st_dev, theirs.st_ino) == (mine.st_dev, mine.st_ino):
            return True
    return False


def refuse_write(path: str) -> str | None:
    if not path:
        return 'no file_path'
    text = str(path)
    # Resolved against the repo root, not the cwd: a hook is invoked from the project
    # directory today, but a relative path must not mean different things by caller.
    given = pathlib.Path(text)
    target = (given if given.is_absolute() else REPO_ROOT / given).resolve()
    try:
        rel = target.relative_to(REPO_ROOT)
    except ValueError:
        # Outside the repo the session scratchpad is the only sanctioned target. Matched
        # as a path SEGMENT rather than a substring, so a checkout that happens to live
        # under a directory of that name does not switch the whole scope off.
        if _scratchpad_spelling(target):
            return None
        return f'{text} is outside the repository and not in your scratchpad'
    if not str(rel).startswith(VAULT):
        return (f'{rel} — you may write your one note under {VAULT}, and nothing else: '
                'not a protected note, not the compiled wiki, not code, not the '
                'harness config directory.')
    if is_protected(rel):
        return (f'{rel} is owned exclusively by another session (it matches '
                '`agents.researcher.protectedPaths`). Write your findings in your own '
                'note; handing them on is the dispatcher\'s step, not a write of yours.')
    if holds_items(target):
        return (f'{rel} is a committed note that holds open items, so it belongs to the '
                'session driving it. An item '
                'changes only through the publish script, which makes its edits itself; '
                'write your findings in your own note.')
    return None


def main() -> int:
    """Fail closed for the researcher: only exit 2 blocks a PreToolUse call, so a crash
    would let its call run. Anyone else's call is not ours to block, crash or no crash."""
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    if not isinstance(payload, dict) or payload.get('agent_type') != AGENT:
        return 0
    global SESSION_ID
    SESSION_ID = str(payload.get('session_id') or '')
    try:
        return decide(payload)
    except Exception as error:                   # noqa: BLE001 — any crash must refuse
        print(f'Refused by the Researcher scope: the hook failed ({error!r}).',
              file=sys.stderr)
        return 2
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
        reason = refuse_write(supplied.get('file_path', ''))
    else:
        return 0

    if reason:
        print(f'Refused by the Researcher scope: {reason}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
