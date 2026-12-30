"""evidence — the testbench's client: check a flow's evidence package, then attach it.

    python3 aiOS/tools/testbench/evidence.py collect --package <scratchpad>/tb-evidence-<flow>
    python3 aiOS/tools/testbench/evidence.py frames  --package <scratchpad>/tb-evidence-<flow>
    python3 aiOS/tools/testbench/evidence.py check   --package <scratchpad>/tb-evidence-<flow>
    python3 aiOS/tools/testbench/evidence.py attach  --package <scratchpad>/tb-evidence-<flow>
    python3 aiOS/tools/testbench/evidence.py result  --ticket <id> [--commit <full sha>]

A package is a folder the testbench fills while it records one flow:

    manifest.json        what the package claims; the schema is `problems()` below
    report.md            the testbench's report, read by the owner
    video/<name>.mp4     the flow end to end
    screenshots/<ticket>-<ac>.png   one per acceptance criterion
    logs/<name>.txt      log and network excerpts, tokens redacted; `logs/<ticket>-<ac>.txt`
                         shows a criterion the screen cannot
    timings.json         frame timings, when measured

`collect` makes the package's three folders, and moves a recording, screenshot or log
excerpt out of place into the folder of its kind, such as a recording the device CLI left at
the package's root: a
remote `record stop` writes where its own request names, else into the folder it runs in
(agent-device#4518). `frames` cuts every video into sheets of one frame a second, in
`<package>-frames/` beside the package and never in it, for the testbench to read.

`check` names everything the package fails to show: a ticket's criterion with neither a
screenshot, a log excerpt nor a stated gap, or without its verdict in `criteria` (`shown`,
`fails` or `gap`; a failing criterion is a finding, never a reason to refuse), no `video/*.mp4`, timings without the build and
device they were taken on, anything outside the package's layout (at its root, a folder
holding another kind than its own, a symlink), and a token: a bearer
token, a JWT or a refresh token with a value (redact it as `<redacted>`). `attach` runs the
same check, refuses on any problem, then zips the folder once and puts it on every ticket
in the flow with one comment each.

`result` is for a script that decides on a merge, not for the testbench. It downloads the
packages attached to a ticket, only those of `--commit` when given, and prints JSON:

    {"ticket": "50822", "packages": [{"flow": …, "commit": …, "branch": …,
      "criteria": {"50822-AC1": "shown", "50823-AC1": "fails"}, "gaps": ["<one per line>"]}]}

It exits 0 with at least one package and 3 with none. Any other code is an error and prints
no JSON: 2 when the tracker cannot be reached, or when a package cannot be read or was made
without `criteria`. None of these is the same as nothing failing.

**No code path moves a ticket.** The testbench records; the effort's owner gives the
verdict. Nothing here changes a work item's state or an issue's labels: on Azure DevOps it
adds an attachment relation and a comment, on GitHub a comment.

Trackers (`agents.testbench.tracker`):
  * `ado` — the zip is uploaded once as a work-item attachment, linked to each work item
    as an `AttachedFile` relation, and each gets a comment. Board identity from `[ado]`
    (`org`, `project`); the token from `SYSTEM_ACCESSTOKEN`, `AZURE_DEVOPS_EXT_PAT` or the
    macOS Keychain (service `ado-pat`, account `$USER`), never printed.
  * `github` — GitHub has no API to attach a file to an issue, so the zip is the asset of
    a **draft release** tagged `testbench/<flow>-<sha7>` (a draft creates no tag and is
    visible only to the repository's writers), and each issue gets a comment linking it.
    Through `gh`, as whoever `gh` is signed in as.

Re-running `attach` for the same flow and commit adds nothing a ticket already carries:
each comment ends in a key line (on ADO the attachment relation carries it too), and a
ticket that holds it is skipped; a run cut off halfway is finished, not doubled. It refuses
when another recording of the same flow and commit is stored: `result` reads the stored one,
so saying `attached` over it would hide what the new one shows.
"""
from __future__ import annotations

import argparse
import base64
import html
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from http.client import HTTPException

from aios.core.config import Config

API = '7.1'
API_COMMENTS = '7.1-preview.4'  # work-item comments have no 7.1 route
SHA = re.compile(r'[0-9a-f]{40}')
# A ticket's id, and a criterion's: what a screenshot's file name is built from.
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')
# A flow's name: one line of text. It goes into the comment verbatim, so nothing that could
# make the comment pass for another agent's: no HTML comment (the inspector's `<!-- qa:… -->`
# key), no code span (its signature), no second line, Unicode breaks included (QA on chiron
# PR 153). The timings' `build` and `device` go in too, and are held to the same.
FLOW = re.compile(r'(?!.*<!--)(?!.*-->)[^\x00-\x1f\x7f-\x9f\u2028\u2029`]+')
BRANCH = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/-]*')
#: What the manifest's `criteria` may say of a criterion.
VERDICTS = ('shown', 'fails', 'gap')
#: The line `key()` writes on a ticket for each package it carries.
KEY = re.compile(r'testbench-key: (?P<flow>.+)@(?P<commit>[0-9a-f]{40})')
#: What may sit at a package's root: the manifest, the report, the timings, and the three
#: folders. Anything else is something the device CLI or the agent left there, and it would
#: be uploaded with the rest (a recording's gesture telemetry, a working note).
ROOT_FILES = ('manifest.json', 'report.md', 'timings.json')
ROOT_DIRS = ('video', 'screenshots', 'logs')
#: What each folder may hold, by name ending. The token scan reads text and skips media, so
#: a zip, a `.mov` or a note in a folder would be uploaded unread (QA on chiron PR 155).
FOLDER_KINDS = {'video': ('.mp4', '.gesture-telemetry.json'), 'screenshots': ('.png',),
                'logs': ('.txt',)}
#: Secrets a log excerpt carries, the value redacted to `<redacted>`. A session token in a
#: package goes to every ticket in the flow. A development account's typed access code or PIN
#: is not one of these: it signs in nothing outside development.
SECRETS = (
    # A value, not a word: sixteen characters or more, a digit among them, so prose that
    # names "a Bearer authorization header" passes (QA on chiron PR 155).
    ('a bearer token', re.compile(
        r'(?i)(?<![A-Za-z])bearer(?::?\s+|%(?:25)*20|\+)(?=[A-Za-z0-9._~+/=-]*\d)'
        r'[A-Za-z0-9._~+/=-]{16,}')),
    # Not `\b`: a percent escape at any depth (`%22eyJ…`, `%25253DeyJ…`) or a JSON escape
    # (`\neyJ…`, Gson's `\u003deyJ…`, `\x3deyJ…`) ends in a letter or digit, so neither
    # leaves a word boundary. The prefix is matched, not looked behind, since a lookbehind
    # cannot take any depth.
    ('a JWT', re.compile(
        r'(?:^|[^A-Za-z_]|%(?:25)*[0-9A-Fa-f]{2}|\\[bfnrt]|\\u[0-9A-Fa-f]{4}|\\x[0-9A-Fa-f]{2})'
        r'eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+')),
    # As a JSON key (escaped once or more inside a log line, or URL-encoded), a header
    # (`X-Refresh-Token:`) or a form or query value (`refresh_token=`, `%3D`).
    ('a refresh token', re.compile(
        r'(?i)refresh[-_]?token(?:\\*["\']|(?:%(?:25)*5C)*%(?:25)*22)?\s*'
        r'(?::|=|%(?:25)*3D|%(?:25)*3A)\s*(?:\\*["\']|%(?:25)*22)?'
        r'[A-Za-z0-9._~+/=%-]{8,}')),
)
#: A frame sheet's grid: one frame a second, so a sheet covers this many seconds.
SHEET_COLUMNS, SHEET_ROWS = 4, 3
#: What the testbench does with what `check` names and `collect` cannot move: it has no
#: `mv` or `rm`, so it starts over in a new folder rather than leave a package it cannot fix.
FRESH = 'start a fresh package (`tb-evidence-<flow>-2`)'


class EvidenceError(Exception):
    """A refusal or a tracker failure, printed as one line."""


# ---------------------------------------------------------------- the package


def _parse(text: str | bytes) -> dict:
    """A manifest's JSON. A key written twice is refused: JSON keeps the last, and a verdict
    must not depend on which that is."""
    def once(pairs):
        for name in (names := [k for k, _ in pairs]):
            if names.count(name) > 1:
                raise ValueError(f'it writes {name!r} twice')
        return dict(pairs)
    return json.loads(text, object_pairs_hook=once)


def load(package: pathlib.Path) -> dict:
    path = package / 'manifest.json'
    try:
        return _parse(path.read_text(encoding='utf-8'))
    except OSError:
        raise EvidenceError(f'no manifest.json in {package}') from None
    except ValueError as error:
        raise EvidenceError(f'{path} is not usable JSON: {error}') from None


def shot(ticket: str, ac: str) -> str:
    return f'screenshots/{ticket}-{ac}.png'


def excerpt(ticket: str, ac: str) -> str:
    return f'logs/{ticket}-{ac}.txt'


def _gap_reasons(gaps: list, name: str) -> list[str]:
    """What each gap line for the criterion [name] gives as its reason, `''` when it gives none."""
    return [g[len(name) + 1:].strip() for g in gaps
            if isinstance(g, str) and g.startswith(f'{name}:')]


def _claims(manifest: dict) -> tuple[list[str], list[tuple[str, str]]]:
    """What is wrong with the manifest on its own, without the package's files, and every
    criterion it lists as (ticket, criterion). `check` and `result` both hold it to this."""
    found, criteria = [], []
    flow = manifest.get('flow')
    if not isinstance(flow, str) or not flow.strip() or not FLOW.fullmatch(flow):
        found.append('`flow` must name the flow on one line, without backticks or `<!--`')
    if not SHA.fullmatch(str(manifest.get('commit', ''))):
        found.append('`commit` must be the full 40-character sha the flow was recorded at')
    if not isinstance(manifest.get('branch'), str) or not BRANCH.fullmatch(manifest['branch']):
        found.append('`branch` must name the branch the commit is on')
    gaps = manifest.get('gaps')
    if not isinstance(gaps, list) or not all(isinstance(g, str) for g in gaps):
        found.append('`gaps` must be a list of lines, `[]` when the package shows everything')
        gaps = []
    tickets = manifest.get('tickets')
    if not isinstance(tickets, list) or not tickets:
        found.append('`tickets` must list every ticket in the flow')
        tickets = []
    for ticket in tickets:
        tid = str((ticket or {}).get('id', '')) if isinstance(ticket, dict) else ''
        acs = ticket.get('acs') if isinstance(ticket, dict) else None
        if not NAME.fullmatch(tid):
            found.append(f'a ticket has no usable `id`: {ticket!r}')
            continue
        if not isinstance(acs, list) or not acs:
            found.append(f'ticket {tid} lists no acceptance criteria in `acs`')
            continue
        for ac in acs:
            if not isinstance(ac, str) or not NAME.fullmatch(ac):
                found.append(f'ticket {tid} has a criterion id that cannot name a file: {ac!r}')
            else:
                criteria.append((tid, ac))
    return found + _verdict_problems(manifest, criteria, gaps), criteria


def _verdict_problems(manifest: dict, criteria: list[tuple[str, str]], gaps: list) -> list[str]:
    verdicts = manifest.get('criteria')
    if not isinstance(verdicts, dict):
        return ['`criteria` must map every `<ticket>-<ac>` to shown, fails or gap']
    found = []
    names = [f'{tid}-{ac}' for tid, ac in criteria]
    for name in names:
        reasons = _gap_reasons(gaps, name)
        if name not in verdicts:
            found.append(f'`criteria` has no entry for {name}')
        elif verdicts[name] not in VERDICTS:
            found.append(f'`criteria` says {verdicts[name]!r} for {name}; it is shown, fails or gap')
        elif verdicts[name] == 'gap' and not any(reasons):
            found.append(f'`criteria` says gap for {name}, and no line in `gaps` reads '
                         f'`{name}: <why>`')
        elif verdicts[name] != 'gap' and reasons:
            found.append(f'`criteria` says {verdicts[name]} for {name}, and `gaps` holds a '
                         f'line for it')
    return found + [f'`criteria` names {name!r}, which no ticket in `tickets` lists'
                    for name in verdicts if name not in names]


def problems(package: pathlib.Path, manifest: dict) -> list[str]:
    """Everything the package claims and does not show. Empty means it may be attached.

    manifest.json:
      flow     — the flow's name, as the effort note names it
      commit   — the full 40-character sha every ticket was recorded at
      branch   — the branch that commit is on: the effort's, or a ticket's own
      tickets  — [{"id": "50822", "acs": ["AC1", "AC2"]}, …]; at least one
      criteria — {"50822-AC1": "shown" | "fails" | "gap", …}, one entry per criterion in
                 `tickets` and no other
      videos   — package-relative paths; at least one, each a file in the package
      timings  — null when none were taken, else {"file": …, "build": …, "device": …}
      gaps     — what could not be shown, one line each; a criterion with neither a
                 screenshot nor a log excerpt `logs/<ticket>-<ac>.txt` needs a line
                 starting `<ticket>-<ac>:` that says why; exactly the criteria that
                 `criteria` calls a gap have one
    """
    found, criteria = _claims(manifest)
    verdicts = manifest['criteria'] if isinstance(manifest.get('criteria'), dict) else {}
    for tid, ac in criteria:
        name = f'{tid}-{ac}'
        if (not (package / shot(tid, ac)).is_file()
                and not (package / excerpt(tid, ac)).is_file()
                and verdicts.get(name) != 'gap'):
            found.append(f'{shot(tid, ac)} is missing, so is {excerpt(tid, ac)}, and '
                         f'`criteria` does not call {name} a gap')
    videos = manifest.get('videos')
    if not isinstance(videos, list) or not videos:
        found.append('`videos` must name at least one recording of the flow')
        videos = []
    for video in videos:
        if not isinstance(video, str) or not _inside(package, video):
            found.append(f'video {video!r} is not a file inside the package')
    listed = {(package / v).resolve() for v in videos if isinstance(v, str)}
    for part in _mp4s(package / 'video'):
        if part.resolve() not in listed:
            found.append(f'video/{part.name} is not in `videos`: a recording cut into parts '
                         f'lists every part')
    if not _mp4s(package / 'video'):
        found.append('video/ holds no .mp4: a recording left at the package\'s root is moved '
                     'there by `collect`')
    timings = manifest.get('timings')
    if timings is not None:
        if not isinstance(timings, dict):
            found.append('`timings` must be null or {"file", "build", "device"}')
        else:
            if not isinstance(timings.get('file'), str) or not _inside(package, timings['file']):
                found.append('`timings.file` is not a file inside the package')
            for key in ('build', 'device'):
                if not isinstance(timings.get(key), str) or not FLOW.fullmatch(timings[key]) \
                        or not timings[key].strip():
                    found.append(f'`timings.{key}` must say what the timings were taken on, '
                                 f'such as "profile" and the phone\'s model, or "debug" and "simulator"')
    if not (package / 'report.md').is_file():
        found.append('report.md is missing')
    if any(True for _ in package.rglob('.git')):
        found.append('the package holds a `.git` (a checkout or worktree); it is uploaded '
                     'whole, so it holds only what was recorded')
    found += _strays(package)
    found += _secrets(package)
    return found


def _mp4s(folder: pathlib.Path) -> list[pathlib.Path]:
    """The recordings in [folder], `.mp4` in any case, sorted by name."""
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == '.mp4')


def _own_dir(folder: pathlib.Path, what: str) -> None:
    """[folder] is a real directory, or absent: a symlink or a file in its place would send
    a move or a delete somewhere else (QA on chiron PR 155)."""
    if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        raise EvidenceError(f'{folder} is not a plain folder; remove it, so {what} writes '
                            f'only where it should')


def _strays(package: pathlib.Path) -> list[str]:
    """Every entry at the package's root outside its layout, named so it can be moved."""
    out = []
    for entry in sorted(package.iterdir()):
        if entry.is_dir() and not entry.is_symlink() and entry.name in ROOT_DIRS:
            continue
        if entry.is_file() and not entry.is_symlink() and entry.name in ROOT_FILES:
            continue
        if entry.is_symlink():
            real = ('folder' if entry.name in ROOT_DIRS else
                    'file' if entry.name in ROOT_FILES else None)
            out.append(f'{entry.name} is a symlink, which the upload leaves out; '
                       + (f'put the real {real} there' if real else 'remove it')
                       + f', or {FRESH}')
            continue
        out.append(f'{entry.name} is outside the package\'s layout (manifest.json, report.md, '
                   f'timings.json, video/, screenshots/, logs/): {_hint(package, entry)}')
    for folder, kinds in FOLDER_KINDS.items():
        if not (package / folder).is_dir() or (package / folder).is_symlink():
            continue
        for path in sorted((package / folder).rglob('*')):
            if path.is_dir() and not path.is_symlink():
                continue
            if path.is_symlink():
                # `archive` skips a link, so the ticket would get a package without what
                # `check` counted as shown (QA on chiron PR 155).
                out.append(f'{path.relative_to(package).as_posix()} is a symlink, which the '
                           f'upload leaves out: put the file itself there, or {FRESH}')
            elif path.parent != package / folder or not path.name.lower().endswith(kinds):
                out.append(f'{path.relative_to(package).as_posix()} is not what {folder}/ holds '
                           f'({", ".join(kinds)}, directly in it): {_hint(package, path)}')
    return out


def _secrets(package: pathlib.Path) -> list[str]:
    """Each file and line holding a token, never the token: this output is read back."""
    out = []
    for path in sorted(package.rglob('*')):
        if not path.is_file() or path.is_symlink() or path.suffix.lower() in (
                '.png', '.jpg', '.jpeg', '.mp4', '.mov', '.webm', '.zip'):
            continue
        try:
            text = path.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            for kind, pattern in SECRETS:
                if pattern.search(line):
                    out.append(f'{path.relative_to(package).as_posix()}:{number} holds {kind}; '
                               f'write it as `<redacted>`')
    return out


def _inside(package: pathlib.Path, path: str) -> bool:
    target = (package / path).resolve()
    return target.is_file() and package.resolve() in target.parents


def timings_line(manifest: dict) -> str:
    """How the comment states the timings. Profile timings from a phone are that phone's
    real performance; any other build, or a device named a simulator or emulator, gets the
    line that says they are not: read bare, a number passes for it. The client takes the
    `device` label as written."""
    timings = manifest.get('timings')
    if not timings:
        return 'Frame timings: none taken.'
    device = timings['device'].lower()
    if timings['build'].lower() == 'profile' and not any(
            word in device for word in ('simulator', 'emulator')):
        return f'Frame timings: profile build, on {timings["device"]}, for that device.'
    return (f'Frame timings: {timings["build"]} build, on {timings["device"]}. Not the '
            f'app\'s real performance: that is measured on a device in profile mode.')


def key(manifest: dict) -> str:
    return f'testbench-key: {manifest["flow"]}@{manifest["commit"]}'


def comment(manifest: dict, link: str) -> str:
    gaps = manifest['gaps']
    lines = [
        f'Testbench evidence — flow {manifest["flow"]}, commit {manifest["commit"][:12]} '
        f'on {manifest["branch"]}, evidence {link}',
        '',
        timings_line(manifest),
        f'Gaps: {len(gaps)} — listed in the package.' if gaps else 'Gaps: none stated.',
        '',
        'The testbench records and never approves: the verdict on this flow is the '
        'owner\'s (Prev test pass, or every ticket in it back to Active).',
        '',
        key(manifest),
    ]
    return '\n'.join(lines)


def slug(manifest: dict) -> str:
    flow = re.sub(r'[^a-z0-9]+', '-', manifest['flow'].lower()).strip('-') or 'flow'
    return f'{flow}-{manifest["commit"][:7]}'


def archive(package: pathlib.Path, into: pathlib.Path, name: str) -> pathlib.Path:
    """The package as one zip, every file under one top folder named `name`."""
    target = into / f'{name}.zip'
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(package.rglob('*')):
            if path.is_file() and not path.is_symlink():
                zf.write(path, f'{name}/{path.relative_to(package).as_posix()}')
    return target


# ---------------------------------------------------------------- Azure DevOps


def _keychain_pat() -> str:
    try:
        done = subprocess.run(['security', 'find-generic-password', '-s', 'ado-pat',
                               '-a', os.environ.get('USER', ''), '-w'],
                              capture_output=True, text=True, check=True)
    except (FileNotFoundError, subprocess.CalledProcessError):
        raise EvidenceError(
            'no Azure DevOps token: set AZURE_DEVOPS_EXT_PAT, or on macOS store a PAT in the '
            'Keychain under service `ado-pat`, account $USER.') from None
    return done.stdout.strip()


def authorization() -> str:
    """The Authorization header value. Never logged: a header that cannot be sent is
    refused here, because the error Python raises for one quotes it whole."""
    if token := os.environ.get('SYSTEM_ACCESSTOKEN', '').strip():
        if not (token.isascii() and token.isprintable()):
            raise EvidenceError(
                'SYSTEM_ACCESSTOKEN holds a character an HTTP header cannot carry, such as a '
                'line break')
        return f'Bearer {token}'
    pat = os.environ.get('AZURE_DEVOPS_EXT_PAT', '').strip() or _keychain_pat()
    return 'Basic ' + base64.b64encode(f':{pat}'.encode()).decode()


def http(method: str, url: str, data: bytes | None = None,
         content_type: str = 'application/json') -> dict:
    raw = _send(method, url, data, content_type, 'application/json')
    try:
        return json.loads(raw.decode()) if raw else {}
    except ValueError as error:
        raise EvidenceError(f'{method} {url} answered no JSON: {error}') from None


def download(url: str) -> bytes:
    return _send('GET', url, None, '', 'application/octet-stream')


def _send(method: str, url: str, data: bytes | None, content_type: str, accept: str) -> bytes:
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header('Authorization', authorization())
    req.add_header('Accept', accept)
    if data is not None:
        req.add_header('Content-Type', content_type)
    try:
        with urllib.request.urlopen(req) as resp:
            raw = resp.read()
            # A bad or under-scoped PAT is answered with 203 and a sign-in page, never 401.
            if resp.status == 203 or raw.lstrip().startswith(b'<'):
                raise EvidenceError(
                    'Azure DevOps answered with a sign-in page, not the data: the token is '
                    'expired, revoked, or lacks the Work Items (read & write) scope.')
            return raw
    except urllib.error.HTTPError as e:
        raise EvidenceError(f'HTTP {e.code} on {method} {url}: {e.read().decode(errors="replace")[:300]}') from None
    except HTTPException as e:
        raise EvidenceError(f'{method} {url} broke off: {e!r}') from None


class Ado:
    def __init__(self, config: dict, request=http, download=download):
        section = config.get('ado') or {}
        missing = [k for k in ('org', 'project') if not section.get(k)]
        if missing:
            raise EvidenceError('the ado tracker needs ' + ', '.join(f'`ado.{k}`' for k in missing)
                                + ' in aios.config.toml')
        self.base = (f'https://dev.azure.com/{section["org"]}/'
                     f'{urllib.parse.quote(section["project"])}/_apis/wit')
        self.request = request
        self._download = download

    def _commented(self, ticket: str, needle: str) -> bool:
        """A comment holds the key. Comments are stored as HTML, so each is unescaped
        first: a flow named `Trips & stops` is stored as `Trips &amp; stops`."""
        url = f'{self.base}/workItems/{ticket}/comments?api-version={API_COMMENTS}'
        while url:
            data = self.request('GET', url)
            if any(needle in html.unescape(c.get('text') or '') for c in data.get('comments') or []):
                return True
            url = data.get('nextPage')
        return False

    def packages(self, ticket: str) -> list[tuple[str, str]]:
        """Each package on the ticket, oldest first: its key line and where `download` gets
        it. An attachment relation carries the key as its comment."""
        data = self.request('GET', f'{self.base}/workitems/{ticket}?$expand=relations'
                                   f'&api-version={API}')
        files = [((r.get('attributes') or {}).get('comment') or '', r['url'])
                 for r in data.get('relations') or [] if r.get('rel') == 'AttachedFile']
        return [(line, url) for line, url in files if KEY.fullmatch(line)]

    def download(self, where: str) -> bytes:
        # By the attachment's id on this board, so the token goes nowhere a relation points.
        name = where.split('?')[0].rsplit('/', 1)[-1]
        return self._download(f'{self.base}/attachments/{name}?api-version={API}')

    def _related(self, ticket: str, needle: str) -> bool:
        return any(line == needle for line, _ in self.packages(ticket))

    def carries(self, ticket: str, needle: str) -> bool:
        return self._related(ticket, needle) and self._commented(ticket, needle)

    def upload(self, zip_path: pathlib.Path, manifest: dict) -> str:
        name = urllib.parse.quote(zip_path.name)
        data = self.request('POST', f'{self.base}/attachments?fileName={name}&api-version={API}',
                            zip_path.read_bytes(), 'application/octet-stream')
        return data['url']

    def attach(self, ticket: str, link: str, body: str) -> None:
        """Adds what the ticket lacks — the relation, the comment, or both — so a run cut
        off between the two is finished by the next, not doubled."""
        needle = body.splitlines()[-1]
        if not self._related(ticket, needle):
            patch = [{'op': 'add', 'path': '/relations/-',
                      'value': {'rel': 'AttachedFile', 'url': link,
                                'attributes': {'comment': needle}}}]
            self.request('PATCH', f'{self.base}/workitems/{ticket}?api-version={API}',
                         json.dumps(patch).encode(), 'application/json-patch+json')
        if not self._commented(ticket, needle):
            # The comment is HTML; each line becomes its own paragraph, the key line included.
            text = ''.join(f'<p>{html.escape(line, quote=False)}</p>'
                           for line in body.splitlines() if line)
            self.request('POST', f'{self.base}/workItems/{ticket}/comments'
                                 f'?api-version={API_COMMENTS}', json.dumps({'text': text}).encode())


# ---------------------------------------------------------------- GitHub


def _gh(args: list[str], stdin: str | None = None) -> str:
    done = subprocess.run(['gh', *args], input=stdin, capture_output=True, text=True)
    if done.returncode != 0:
        raise EvidenceError(f'gh {args[0]} failed: {done.stderr.strip()}')
    return done.stdout


class GitHub:
    def __init__(self, config: dict | None = None, run=_gh):
        self.run = run

    def _json(self, args: list[str]):
        try:
            return json.loads(self.run(args))
        except ValueError as error:
            raise EvidenceError(f'gh {args[0]} answered no JSON: {error}') from None

    def _comments(self, ticket: str) -> list[str]:
        # gh takes a pull request's number as an issue's: evidence goes on issues only, never
        # into a PR's conversation, where agents read comments as reviews (QA on chiron PR 153).
        issue = self._json(['api', f'repos/{{owner}}/{{repo}}/issues/{ticket}'])
        if 'pull_request' in issue:
            raise EvidenceError(f'#{ticket} is a pull request, not an issue; name the issue')
        bodies = self._json(['api', '--paginate', '--slurp',
                             f'repos/{{owner}}/{{repo}}/issues/{ticket}/comments'])
        return [c.get('body') or '' for page in bodies for c in page]

    def carries(self, ticket: str, needle: str) -> bool:
        return any(line == needle for line, _ in self.packages(ticket))

    def packages(self, ticket: str) -> list[tuple[str, str]]:
        """Each package a comment names on a line of its own, as `attach` writes it: the key
        and its draft release's tag. The release is what counts, since only the repository's
        writers can make one and anyone may comment on a public issue."""
        lines = [line.strip() for body in self._comments(ticket) for line in body.splitlines()]
        named = [(line, KEY.fullmatch(line)) for line in dict.fromkeys(lines)]
        return [(line, f'testbench/{slug(key.groupdict())}') for line, key in named if key]

    def download(self, where: str) -> bytes:
        name = f'{where.removeprefix("testbench/")}.zip'
        with tempfile.TemporaryDirectory() as tmp:
            self.run(['release', 'download', where, '--pattern', name, '--dir', tmp])
            try:
                return (pathlib.Path(tmp) / name).read_bytes()
            except OSError:
                raise EvidenceError(f'release {where} holds no {name}') from None

    def upload(self, zip_path: pathlib.Path, manifest: dict) -> str:
        tag = f'testbench/{slug(manifest)}'
        stored = True
        try:
            data = json.loads(self.run(['release', 'view', tag, '--json', 'assets']))
        except EvidenceError:
            # No release yet. A draft creates no tag, so nothing lands in the repository's
            # history; only writers see it.
            self.run(['release', 'create', tag, str(zip_path), '--draft',
                      '--target', manifest['commit'],
                      '--title', f'Testbench evidence — flow {manifest["flow"]}',
                      '--notes', f'Evidence for flow {manifest["flow"]} at {manifest["commit"]}. '
                                 f'Recorded by the testbench, which never approves.'])
            data = json.loads(self.run(['release', 'view', tag, '--json', 'assets']))
            stored = False
        for asset in data.get('assets') or []:
            if asset.get('name') == zip_path.name:
                if stored:   # by an earlier run, perhaps one that never got to its comments
                    _refuse_other(manifest, self.download(tag), f'release {tag}')
                return asset['url']
        raise EvidenceError(f'release {tag} exists without {zip_path.name}; '
                            f'remove the draft and attach again')

    def attach(self, ticket: str, link: str, body: str) -> None:
        self.run(['issue', 'comment', ticket, '--body-file', '-'], body)


ADAPTERS = {'ado': Ado, 'github': GitHub}


def adapter_from_config(config: dict):
    tracker = ((config.get('agents') or {}).get('testbench') or {}).get('tracker')
    if tracker not in ADAPTERS:
        raise EvidenceError(f'no tracker {tracker!r} — set agents.testbench.tracker in '
                            f'aios.config.toml to one of {sorted(ADAPTERS)}')
    return ADAPTERS[tracker](config)


# ---------------------------------------------------------------- verbs


def _home(path: pathlib.Path) -> str | None:
    """The layout folder a file of [path]'s kind belongs in, by FOLDER_KINDS, else None."""
    name = path.name.lower()
    return next((folder for folder, kinds in FOLDER_KINDS.items() if name.endswith(kinds)),
                None)


def _misplaced(package: pathlib.Path, entry: pathlib.Path) -> str | None:
    """The folder [entry] belongs in when it is a file of a layout kind, at the package's
    root or directly in another of its folders, else None."""
    home = _home(entry)
    if (not home or not entry.is_file() or entry.is_symlink() or entry.parent == package / home
            or entry.parent not in (package, *(package / f for f in ROOT_DIRS))):
        return None
    return home


def _hint(package: pathlib.Path, entry: pathlib.Path) -> str:
    """What puts [entry] right: `collect` exactly when `collect` would move it, else a
    fresh package, since the testbench cannot move or remove a file itself."""
    home = _misplaced(package, entry)
    plain = not any(f.is_symlink() or (f.exists() and not f.is_dir())
                    for f in (package / d for d in ROOT_DIRS))
    if home and plain and not os.path.lexists(package / home / entry.name):
        return f'`collect` moves it into {home}/'
    return f'move it out of the package, or {FRESH}'


def collect(package: pathlib.Path) -> list[str]:
    """Move each file of a layout kind that is out of place, at the package's root or in
    the wrong folder, into the folder of its kind: a recording and its gesture telemetry into
    `video/`, a screenshot into `screenshots/`, a log excerpt into `logs/`. The testbench
    cannot move or remove a file itself, so this is how it puts a slip right. Never
    overwrites: a name already taken there is reported, not replaced."""
    package = package.resolve()   # `<pkg>/video/..` names the package, not a folder in it
    if not package.is_dir():
        raise EvidenceError(f'no package folder {package}')
    moved = []
    # The folders the run fills, made here since the testbench has no `mkdir`.
    for folder in ROOT_DIRS:
        _own_dir(package / folder, '`collect`')
        (package / folder).mkdir(exist_ok=True)
    places = [package, *(package / folder for folder in ROOT_DIRS)]
    for entry in sorted(p for place in places for p in place.iterdir()):
        home = _misplaced(package, entry)
        if not home:
            continue
        where = entry.relative_to(package).as_posix()
        target = package / home / entry.name
        if os.path.lexists(target):   # a dangling link too: never replaced
            moved.append(f'{where}: left where it is, {home}/{entry.name} already exists')
            continue
        entry.rename(target)
        moved.append(f'{where} → {home}/{entry.name}')
    return moved or ['nothing to collect: every recording, screenshot and log excerpt is in '
                     'its folder']


def _run(args: list[str]) -> str:
    try:
        done = subprocess.run(args, capture_output=True, text=True)
    except FileNotFoundError:
        raise EvidenceError(f'`frames` needs `{args[0]}` on PATH (it comes with ffmpeg)') from None
    if done.returncode != 0:
        raise EvidenceError(f'{args[0]} failed: {done.stderr.strip()[:300]}')
    return done.stdout


def frames(package: pathlib.Path, run=_run) -> list[str]:
    """Cut every `video/*.mp4` into sheets of one frame a second, SHEET_COLUMNS ×
    SHEET_ROWS each, in `<package>-frames/`: beside the package, so nothing here is
    uploaded. Returns one line per video: its frames, its sheets and the seconds each
    sheet covers. Reading every sheet is the testbench's; this only cuts them."""
    package = package.resolve()   # else `<pkg>/video/..` puts the sheets inside the package
    videos = _mp4s(package / 'video')
    if not videos:
        raise EvidenceError(f'no video/*.mp4 in {package}; run `collect` first')
    into = package.parent / f'{package.name}-frames'
    _own_dir(into, '`frames`')
    into.mkdir(exist_ok=True)
    per_sheet = SHEET_COLUMNS * SHEET_ROWS
    lines = []
    for video in videos:
        # This video's sheets only: `flow-*` would match `flow-2`'s too (QA on chiron PR 155).
        mine = re.compile(rf'{re.escape(video.stem)}-\d{{3}}\.png')
        for old in into.iterdir():
            if mine.fullmatch(old.name) and old.is_file():
                old.unlink()
        probed = run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                      '-of', 'csv=p=0', str(video)]).strip()
        try:
            seconds = float(probed)
        except ValueError:
            raise EvidenceError(f'ffprobe gave no duration for {video.name} ({probed!r}); '
                                f'the recording may be broken: record the flow again') from None
        count = int(seconds) + 1
        run(['ffmpeg', '-v', 'error', '-y', '-i', str(video), '-vf',
             f'fps=1,scale=360:-2,tile={SHEET_COLUMNS}x{SHEET_ROWS}',
             str(into / f'{video.stem.replace("%", "%%")}-%03d.png')])
        sheets = sorted(p for p in into.iterdir() if mine.fullmatch(p.name))
        if not sheets:
            raise EvidenceError(f'ffmpeg cut no sheet from {video.name}; nothing to read, so '
                                f'the video is unseen: record the flow again')
        lines.append(f'{video.name}: {count} frames over {seconds:.0f} s, {len(sheets)} '
                     f'sheet(s) in {into}, each {per_sheet} s left to right, top to bottom, '
                     f'in seconds from the start of {video.name}')
        lines += [f'  {sheet.name}: {i * per_sheet}–{(i + 1) * per_sheet - 1} s'
                  for i, sheet in enumerate(sheets)]
    return lines


def check(package: pathlib.Path) -> tuple[dict, list[str]]:
    manifest = load(package)
    return manifest, problems(package, manifest)


def attach(package: pathlib.Path, client) -> list[str]:
    """Attach the package to every ticket that does not carry it yet. Returns one line per
    ticket saying what happened. Refuses, before any upload, on any problem."""
    manifest, found = check(package)
    if found:
        raise EvidenceError('the package is not ready to attach; run `check` and fix: '
                            + '; '.join(found))
    needle = key(manifest)
    tickets = [str(t['id']) for t in manifest['tickets']]
    for ticket in tickets:
        for line, where in client.packages(ticket):
            if line == needle:
                _refuse_other(manifest, client.download(where), f'{ticket}, {where}')
    todo = [t for t in tickets if not client.carries(t, needle)]
    done = [f'{t}: already carries this flow at this commit' for t in tickets if t not in todo]
    if not todo:
        return done
    with tempfile.TemporaryDirectory() as tmp:
        link = client.upload(archive(package, pathlib.Path(tmp), slug(manifest)), manifest)
    body = comment(manifest, link)
    for ticket in todo:
        client.attach(ticket, link, body)
        done.append(f'{ticket}: attached, {link}')
    return done


def _stored(line: str, data: bytes, where: str) -> dict:
    """The manifest in the uploaded package [data], stored at [where] under key [line]."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            manifest = _parse(zf.read(f'{slug(KEY.fullmatch(line).groupdict())}/manifest.json'))
        if not isinstance(manifest, dict):
            raise ValueError('its manifest is not an object')
    except (zipfile.BadZipFile, zlib.error, EOFError, KeyError, ValueError, RuntimeError) as error:
        raise EvidenceError(f'the package `{line}` on {where} cannot be read: {error}') from None
    return manifest


def _refuse_other(manifest: dict, data: bytes, where: str) -> None:
    if _stored(key(manifest), data, where) != manifest:
        raise EvidenceError(f'another recording of this flow at this commit is stored on {where}, '
                            f'and `result` reads that one. A person first removes it and its '
                            f'testbench comment on every ticket, or the flow is recorded at a '
                            f'new commit')


def _result(ticket: str, line: str, data: bytes) -> dict:
    """What the package under key [line] says, held to the same rules as `check`."""
    manifest = _stored(line, data, ticket)
    found, criteria = _claims(manifest)
    if not found and key(manifest) != line:
        found = ['its manifest names another flow or commit']
    if not found and ticket not in {tid for tid, _ in criteria}:
        found = [f'its manifest does not list ticket {ticket}']
    if found:
        raise EvidenceError(f'the package `{line}` on {ticket} gives no result: '
                            + '; '.join(found))
    return {field: manifest[field] for field in ('flow', 'commit', 'branch', 'criteria', 'gaps')}


def result(ticket: str, client, commit: str | None = None) -> dict:
    """The verdicts of every package on [ticket], or of those recorded at [commit]. Raises
    when one of them gives none, so a caller never takes that for nothing failing."""
    if not NAME.fullmatch(ticket):
        raise EvidenceError(f'{ticket!r} is no ticket id')
    if commit is not None and not SHA.fullmatch(commit):
        raise EvidenceError('`--commit` takes the full 40-character sha')
    return {'ticket': ticket,
            'packages': [_result(ticket, line, client.download(where))
                         for line, where in client.packages(ticket)
                         if commit in (None, KEY.fullmatch(line)['commit'])]}


def main(argv: list[str] | None = None, client=None, config: dict | None = None) -> int:
    parser = argparse.ArgumentParser(prog='evidence.py', description=__doc__.split('\n')[0])
    sub = parser.add_subparsers(dest='verb', required=True)
    for verb in ('collect', 'frames', 'check', 'attach'):
        sub.add_parser(verb).add_argument('--package', required=True, type=pathlib.Path)
    reader = sub.add_parser('result')
    reader.add_argument('--ticket', required=True)
    reader.add_argument('--commit')
    args = parser.parse_args(argv)
    try:
        if args.verb in ('collect', 'frames'):
            for line in (collect if args.verb == 'collect' else frames)(args.package):
                print(line)
            return 0
        if args.verb == 'check':
            _, found = check(args.package)
            for line in found:
                print(f'✗ {line}')
            print('ready to attach' if not found else f'{len(found)} problem(s)')
            return 1 if found else 0
        if client is None:
            client = adapter_from_config(dict(Config.load()) if config is None else config)
        if args.verb == 'result':
            data = result(args.ticket, client, args.commit)
            print(json.dumps(data, indent=2, ensure_ascii=False))
            return 0 if data['packages'] else 3   # not 1, an uncaught error's code
        for line in attach(args.package, client):
            print(line)
        return 0
    except (EvidenceError, OSError) as error:   # OSError: no network, no `gh`
        print(f'evidence: {error}', file=sys.stderr)
        return 2
