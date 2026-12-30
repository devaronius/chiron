"""
core — what the inspector's pull-request client does, with no tracker in it.

The agent decides *what* a finding is; this decides *how* a graded report becomes posts,
and nothing here talks to a tracker. An adapter (`github.py`, `ado.py`) fetches what is
already on the PR and carries out the plan this returns, so the one non-obvious
mechanism — idempotency — is written once for every tracker.

Every post ends in a hidden key derived from the *finding*, never from a line number,
which shifts under any edit above it:

    <!-- qa:<ticket>:<path>:<slug> -->             a finding
    <!-- qa:followup:<ticket>:<path>:<slug> -->    a follow-up, where it has its own thread

`plan_sync` reads the keys already on the PR and plans only the difference: post what is
new, rewrite what changed, reply once to what stopped reproducing, edit the summary in
place. A post without our key, or with it but by another account, is never touched.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

SIGNATURE = '— `inspector` (QA agent), run by {login}'
FOLLOW_UP = 'qa:followup:'
# A path may hold a space, so the shape of the ticket before it and the slug after it is
# what tells a key from text that quotes one.
KEY_RE = re.compile(r'<!--\s*(qa:[^\s<>:]+:(?:.+?:)?[a-z0-9-]*)\s*-->')
SLUG_RE = re.compile(r'[^a-z0-9]+')
# The summary's second line of text, always there: what was recommended, for which commit.
REVIEWED = '**Reviewed commit:** `{commit}` — {recommendation}'
REVIEWED_RE = re.compile(r'\*\*Reviewed commit:\*\* `([0-9a-f]{40})` — (.+)')

SEVERITIES = ('critical', 'high', 'medium', 'low', 'note')
POSTED = ('critical', 'high', 'medium', 'low')  # notes fold into the summary

# A finding is read in a narrow pane by someone deciding what to do next, so it is laid
# out in labelled blocks rather than trusting each report to format itself.
SECTIONS = (('failure', 'What happens'), ('evidence', 'Evidence'), ('why', 'Why'),
            ('impact', 'Impact'), ('fix', 'Fix'))

# The headings a ticket's criteria sit under. A project that writes them under another
# (`## Done when`) names its own in `agents.inspector.acHeadings`.
AC_HEADINGS = ('Acceptance', 'Acceptance criteria')
HEADING = re.compile(r'^(#{1,6})\s+(.*?)\s*$')
ITEM = re.compile(r'^\s*(?:[-*]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(.+?)\s*$')
COMMENT = re.compile(r'<!--.*?-->', re.DOTALL)


class InspectorError(RuntimeError):
    pass


# ---------------------------------------------------------------- keys


def finding_key(ticket: str, path: str, slug: str) -> str:
    """The stable identity of a finding. Line numbers are deliberately absent."""
    clean = SLUG_RE.sub('-', slug.lower()).strip('-')
    return f'qa:{ticket or "none"}:{path or "-"}:{clean}'


def follow_up_key(ticket: str, path: str, slug: str) -> str:
    """A follow-up's identity. Its own prefix keeps it out of the sweep that answers a
    finding as gone: closing a follow-up is the developer's acknowledgement."""
    return FOLLOW_UP + finding_key(ticket, path, slug)[len('qa:'):]


def _split(key: str) -> tuple[str, str, str]:
    """A finding's or follow-up's key as (prefix, ticket, path and slug)."""
    prefix = FOLLOW_UP if key.startswith(FOLLOW_UP) else 'qa:'
    ticket, _, rest = key[len(prefix):].partition(':')
    return prefix, ticket, rest


def identity(key: str) -> str:
    """A key without its ticket: what makes two passes' posts the same post.

    A PR can gain a ticket between passes — a docs change that turns into tooling — and
    posts already belong to one PR, so path and slug identify a finding. Matching the
    full key orphaned the old thread: the unfixed finding was answered as fixed and
    posted again beside it.
    """
    if key.startswith('qa:') and not key.startswith('qa:summary:'):
        prefix, _, rest = _split(key)
        return prefix + rest
    return key


def summary_key(pr: int | str) -> str:
    return f'qa:summary:{pr}'


def key_of(body: str) -> str | None:
    """The key a post ends in: the last one, since its text may quote another."""
    found = KEY_RE.findall(body or '')
    return found[-1] if found else None


def same_body(posted: str, rendered: str) -> bool:
    """Whether a post already says what we would say now, whitespace aside."""
    return ' '.join((posted or '').split()) == ' '.join((rendered or '').split())


# ---------------------------------------------------------------- rendering


def signature(login: str) -> str:
    return SIGNATURE.format(login=login)


def render_finding(finding: dict, key: str, login: str, anchored: bool = True) -> str:
    lines = [f'**{finding["severity"].upper()}** · `{finding["rule"]}` — {finding["summary"]}', '']
    lines += _place(finding, anchored)
    if finding.get('ac'):
        lines += [f'Breaks **{finding["ac"]}**.', '']
    for name, label in SECTIONS:
        value = (finding.get(name) or '').strip()
        if value:
            lines += [f'**{label}**', '', value, '']
    lines += [signature(login), '', f'<!-- {key} -->']
    return '\n'.join(lines)


def render_follow_up(follow_up: dict, key: str, login: str, anchored: bool = True) -> str:
    return '\n'.join([
        f'**Follow-up → {follow_up["target"]}** — {follow_up["summary"]}', '',
        *_place(follow_up, anchored),
        'Not a change for this PR. Close this thread to acknowledge it — ideally with a '
        'reply naming the ticket it went to, or why it will not be done.', '',
        signature(login), '', f'<!-- {key} -->'])


def _place(item: dict, anchored: bool) -> list[str]:
    """Where a thread on the PR as a whole points, since no line of the diff shows it."""
    return [] if anchored or not item.get('path') else [f'At {_where(item)}.', '']


def _where(finding: dict) -> str:
    path = finding.get('path') or '-'
    return f'`{path}:{finding["line"]}`' if finding.get('line') else f'`{path}`'


def render_summary(report: dict, key: str, login: str, unanchored: list[dict],
                   open_follow_ups: int | None = None) -> str:
    """The summary post. `open_follow_ups` counts the follow-up threads nobody closed yet;
    None means the tracker gives a follow-up no thread, so the summary lists them itself."""
    counts = {s: sum(f['severity'] == s for f in report['findings']) for s in SEVERITIES}
    lines = [
        f'## QA — {report["recommendation"]}', '',
        REVIEWED.format(**report),
        f'**Verified against:** {report["basis"]}',
        f'**Tests:** {report["tests"]}',
    ]
    if report.get('coverage'):
        lines.append(f'**Coverage:** {report["coverage"]}')
    lines += ['', ' · '.join(f'{n} {s}' for s, n in counts.items())]
    if open_follow_ups:
        lines += ['', f'**{open_follow_ups} follow-up(s) not yet acknowledged** — close each '
                      'thread once it has a home.']
    if (report.get('handoff') or '').strip():
        # Uncollapsed and high up: a review that sends a PR back is half an answer
        # without saying where to pick the work up.
        lines += ['', '### Where to pick this up', '', report['handoff'].strip()]
    if unanchored:
        # GitHub holds a resolvable thread only on a line inside the diff, so a finding
        # whose fix goes elsewhere is carried here rather than dropped.
        lines += ['', '### Findings outside the diff', '']
        for f in unanchored:
            lines.append(f'- **{f["severity"].upper()}** · `{f["rule"]}` {_where(f)} — '
                         f'{f["summary"]} **Fix:** {(f.get("fix") or "").strip()}')
    if open_follow_ups is None and report.get('follow_ups'):
        lines += ['', '### Follow-ups', '']
        lines += [f'- **{u["target"]}** — {u["summary"]}' for u in report['follow_ups']]
    for name, heading in (('checked', 'Checked'), ('unverified', 'Not verified')):
        if report.get(name):
            lines += ['', f'### {heading}', '']
            lines += [f'- {item}' for item in report[name]]
    # The rule list grows only by a human's edit, so a finding no rule covers is put in
    # front of that human here.
    unlisted = [f for f in report['findings'] if f['rule'] == 'unlisted']
    if unlisted:
        lines += ['', '### Proposed rules', '']
        lines += [f'- `{f["slug"]}` ({f["severity"]}) — {f["summary"]}' for f in unlisted]
    notes = [f for f in report['findings'] if f['severity'] == 'note']
    if notes:
        lines += ['', '<details><summary>Notes</summary>', '']
        lines += [f'- {_where(f)} — {f["summary"]}' for f in notes]
        lines += ['', '</details>']
    if (report.get('test_plan') or '').strip():
        lines += ['', '<details><summary>Manual test plan</summary>', '',
                  report['test_plan'].strip(), '', '</details>']
    lines += ['', 'The vote is not mine to cast — a human decides this PR.', '',
              signature(login), '', f'<!-- {key} -->']
    return '\n'.join(lines)


def reviewed(body: str) -> tuple[str, str] | None:
    """(recommendation, full sha) of a posted summary, or None when it names no commit.

    Read off its one place, directly under the heading: the rest of the summary is the
    report's own text, which may quote such a line.
    """
    lines = [line.strip() for line in (body or '').splitlines() if line.strip()]
    found = REVIEWED_RE.fullmatch(lines[1]) if len(lines) > 1 else None
    return (found.group(2), found.group(1)) if found else None


# ---------------------------------------------------------------- the sync plan

# The client's replies. Every action it takes on a thread leaves one, because that is the
# only mark that tells its action from a human's: it posts as a person, so who resolved a
# thread carries the same login either way.
GONE = 'No longer reproduces as of'
NOTED = 'Now a note as of'
BACK = 'Reproduces again as of'
STILL = 'Still reproduces as of'
SUPERSEDED = 'Superseded by the thread for the same finding as of'


def last_action(post: 'Posted', login: str) -> str | None:
    """The client's latest action on the thread: 'closed', 'back', 'still', or None.

    Read from the whole thread, newest first, so a human comment after the client's
    reply hides nothing. Decisions follow from it: a thread the client closed and that is
    open again was reopened by a human, and is theirs.
    """
    for body in reversed(post.comments or []):
        if signature(login) not in body:
            continue
        if body.startswith((GONE, NOTED, SUPERSEDED)):
            return 'closed'
        if body.startswith(BACK):
            return 'back'
        if body.startswith(STILL):
            return 'still'
    return None


@dataclass
class Posted:
    """One of our posts already on the PR. `thread` is set when it can be resolved, and
    `anchored` when it sits on a line of the diff: on Azure DevOps a thread may do the
    first without the second.

    `claimed_fixed` is a resolve that says *fixed*, as the adapter reads its tracker:
    Azure DevOps' `fixed` status, where `wontFix`, `byDesign` and `closed` are the
    author's answer instead; on GitHub, any resolve, since it has no other state.
    """
    key: str
    id: str
    body: str
    anchored: bool
    resolved: bool = False
    thread: str | None = None
    comments: list[str] = field(default_factory=list)  # the whole thread, oldest first
    claimed_fixed: bool = False


@dataclass
class Plan:
    new: list[dict] = field(default_factory=list)       # {key, path, line, body, resolve};
    # path and line are None for a thread on the PR as a whole
    edits: list[tuple[Posted, str]] = field(default_factory=list)
    stale: list[tuple[Posted, str]] = field(default_factory=list)  # (post, reply body)
    reopen: list[tuple[Posted, str]] = field(default_factory=list)  # (post, reply body)
    settle: list[tuple[Posted, str]] = field(default_factory=list)  # (post, reply body)
    summary: tuple[Posted | None, str] | None = None


def plan_sync(report: dict, pr: int | str, login: str, mine: list[Posted],
              can_anchor, rules: dict[str, dict], pr_threads: bool = False) -> Plan:
    """What it takes to bring the PR in line with `report`.

    `mine` is only our own posts — the adapter has already dropped everything without
    our key or not authored by `login`. `can_anchor(path, line)` says whether the tracker
    can anchor a comment there. `rules` supplies each rule's `ceiling`: a report-only
    rule's comment is resolved as it is posted. `pr_threads` says the tracker holds a
    thread on the PR as a whole: a finding with no line in the diff, and every follow-up,
    then gets a thread of its own instead of a line in the summary.
    """
    plan = Plan()
    ticket = str(report.get('ticket') or '')
    # One post per identity. An earlier run may already have left two — one under the
    # old ticket, one under the new — and the one under this run's key is the thread;
    # any other is answered as superseded below, never left open with stale text.
    groups: dict[str, list[Posted]] = {}
    for p in mine:
        groups.setdefault(identity(p.key), []).append(p)
    # With none under this run's key, the open thread wins over one already closed, the
    # superseded one above all — reopening that one would say a live finding had gone.
    existing = {
        ident: next((p for p in group if _split(p.key)[1] == (ticket or 'none')), None)
        or min(group, key=lambda p: (p.resolved or last_action(p, login) == 'closed'))
        for ident, group in groups.items()}
    live, unanchored = set(), []
    commit = report['commit'][:12]
    back = f'{BACK} `{commit}`.\n\n{signature(login)}'
    noted = f'{NOTED} `{commit}` — nothing to change.\n\n{signature(login)}'
    still = f'{STILL} `{commit}`.\n\n{signature(login)}'
    for finding in report['findings']:
        key = finding_key(ticket, finding.get('path', ''), finding['slug'])
        path, line = finding.get('path'), finding.get('line')
        post = existing.get(identity(key))
        anchored = (post.anchored if post and post.thread
                    else bool(path and line and can_anchor(path, line)))
        body = render_finding(finding, key, login, anchored)
        if finding['severity'] not in POSTED:
            # A note folds into the summary. If it was posted at a higher grade, its post
            # is rewritten to say note and its thread closed, since a note asks for
            # nothing — but never answered as fixed: it is still reported.
            if post and post.thread:
                live.add(identity(key))
                if not same_body(post.body, body):
                    plan.edits.append((post, body))
                if not post.resolved and last_action(post, login) != 'closed':
                    plan.settle.append((post, noted))
            continue
        if post and post.thread:
            live.add(identity(key))
            if not same_body(post.body, body):
                plan.edits.append((post, body))
            # A finding we closed is back — fixed or settled as a note: say so, and reopen
            # the thread if it is resolved, or the regression is invisible.
            action = last_action(post, login)
            if action == 'closed':
                plan.reopen.append((post, back))
            # The author marked it fixed and it still reproduces: left resolved, a live
            # finding drops out of view. Reopened once — resolved again after a reply of
            # ours saying it reproduces, it is a decision, and arguing it on every sync is
            # noise. A report-only rule may never block, so resolving its finding is final.
            elif (post.resolved and post.claimed_fixed and action not in ('back', 'still')
                  and not (rules.get(finding['rule']) or {}).get('ceiling')):
                plan.reopen.append((post, still))
            continue
        if anchored or pr_threads:
            live.add(identity(key))
            plan.new.append({'key': key, 'body': body, 'path': path if anchored else None,
                             'line': line if anchored else None,
                             'resolve': bool((rules.get(finding['rule']) or {}).get('ceiling'))})
        else:
            unanchored.append(finding)
    open_follow_ups = None
    if pr_threads:
        # Never answered or closed here: one left out of a later report is still owed the
        # developer's acknowledgement, which is closing it.
        open_follow_ups = sum(p.key.startswith(FOLLOW_UP) and not p.resolved for p in mine)
        for item in report.get('follow_ups') or []:
            path, line = item.get('path'), item.get('line')
            key = follow_up_key(ticket, path or '', item['slug'])
            post = existing.get(identity(key))
            anchored = post.anchored if post else bool(path and line and can_anchor(path, line))
            body = render_follow_up(item, key, login, anchored)
            if post is None:
                open_follow_ups += 1
                plan.new.append({'key': key, 'body': body, 'path': path if anchored else None,
                                 'line': line if anchored else None, 'resolve': False})
            elif not same_body(post.body, body):
                plan.edits.append((post, body))
    gone = f'{GONE} `{commit}`.\n\n{signature(login)}'
    superseded = f'{SUPERSEDED} `{commit}`.\n\n{signature(login)}'
    for post in mine:
        if not post.thread or post.key.startswith((FOLLOW_UP, 'qa:summary:')):
            continue
        if post.resolved or last_action(post, login) == 'closed':
            continue
        if existing[identity(post.key)] is not post:
            plan.stale.append((post, superseded))
        elif identity(post.key) not in live:
            plan.stale.append((post, gone))
    key = summary_key(pr)
    plan.summary = (existing.get(identity(key)), render_summary(report, key, login, unanchored,
                                                                   open_follow_ups))
    return plan


# ---------------------------------------------------------------- the PR's own text


def release_gate(base: str, head: str, targets=(), sources=()) -> str | None:
    """Why this PR is release integration, or None for ordinary feature work.

    Merges into a release branch are already-reviewed work whose QA is the release
    pipeline, so the client refuses them rather than posting forty threads. Which
    branches those are is the project's (`agents.inspector.releaseTargets` and
    `releaseSources`); with none configured, nothing is gated.
    """
    if base in targets:
        return f'targets {base}'
    if head in sources:
        return f'merges {head}'
    return None


def ac_heading(headings=AC_HEADINGS) -> re.Pattern:
    """A level-2 or -3 heading whose text is one of `headings`, case and spacing aside."""
    names = '|'.join(r'\s+'.join(map(re.escape, h.split())) for h in headings)
    return re.compile(rf'^(#{{2,3}})\s+(?:{names})\s*$', re.IGNORECASE)


def acceptance_criteria(body: str, headings=AC_HEADINGS) -> list[str] | None:
    """The top-level items under a ticket's criteria heading, or None when it has none.

    The heading is one of `headings` — by default `Acceptance` or `Acceptance criteria`.
    The section runs to the next heading of the same or a higher level. `-`, `*` and
    numbered (`1.`, `1)`) items all count, and a line wrapped onto the next one stays
    part of its item. A ticked box is returned like any other: it is the author's
    claim, not a verdict.
    """
    pattern, lines = ac_heading(headings), (body or '').splitlines()
    for i, line in enumerate(lines):
        found = pattern.match(line.strip())
        if not found:
            continue
        level, items, indent, open_item = len(found.group(1)), [], None, False
        for rest in lines[i + 1:]:
            heading = HEADING.match(rest.strip())
            if heading and len(heading.group(1)) <= level:
                break
            if heading or not rest.strip():
                open_item = False
                continue
            depth = len(rest) - len(rest.lstrip())
            item = ITEM.match(rest)
            if not item:
                # A wrapped line continues the item above it — directly under it, or
                # indented past its marker after a blank line.
                if items and (open_item or depth > (indent or 0)):
                    items[-1] += ' ' + rest.strip()
                    open_item = True
                continue
            indent = depth if indent is None else indent
            # A nested item is part of the AC above it, so AC numbers keep matching the
            # ticket's own top-level criteria.
            if depth > indent and items:
                items[-1] += ' ' + item.group(1)
            else:
                items.append(item.group(1))
            open_item = True
        return items
    return None


def fingerprint(text: str) -> str:
    return hashlib.sha256(' '.join(text.split()).encode()).hexdigest()[:12]


def _sections(text: str) -> dict[str, tuple[str, str]]:
    """Each `## ` heading as lower-cased title → (title as written, its text)."""
    out, current = {}, None
    for line in text.splitlines():
        found = re.match(r'^##\s+(.+?)\s*$', line)
        if found:
            title = found.group(1).strip()
            current = title.lower()
            out[current] = (title, '')
        elif current is not None:
            out[current] = (out[current][0], out[current][1] + line + '\n')
    return out


def _empty(section: str) -> bool:
    """Nothing but HTML comments, bare bullets and whitespace."""
    left = COMMENT.sub('', section)
    return all(line.strip() in ('', '-', '*') for line in left.splitlines())


def body_problems(template: str, body: str, ci_checks_headings: bool = False) -> list[dict]:
    """Where a PR body breaks the repo's own PR template.

    Driven by the template rather than by rules written here, so it travels to any repo
    that has one. A **missing** heading is `low`, and is not reported at all when
    `ci_checks_headings`: a CI check that fails the PR for it has already said so. An
    **empty** one is `medium`: a heading left with nothing under it reads as answered.
    Whether the PR links its ticket is the tracker's question, so the CLI asks it.
    """
    problems = []
    wanted = _sections(COMMENT.sub('', template))
    have = _sections(body or '')
    for lowered, (title, _) in wanted.items():
        if lowered not in have:
            if ci_checks_headings:
                continue
            problems.append({'rule': 'pr-body', 'severity': 'low',
                             'summary': f'the `## {title}` section of the PR template is missing',
                             'fix': f'Add `## {title}`, or say in the body why it does not apply.'})
        elif _empty(have[lowered][1]):
            problems.append({'rule': 'pr-body', 'severity': 'medium',
                             'summary': f'`## {title}` is empty',
                             'fix': f'Fill in `## {title}` — write "None." where nothing applies.'})
    if 'type' in wanted and 'type' in have:
        ticked = len(re.findall(r'^\s*[-*]\s+\[[xX]\]', have['type'][1], re.MULTILINE))
        if ticked != 1:
            problems.append({'rule': 'pr-body', 'severity': 'low',
                             'summary': f'`## Type` has {ticked} boxes ticked, not one',
                             'fix': 'Tick exactly the one type that matches the commit prefix.'})
    return problems


# ---------------------------------------------------------------- the working tree


def test_affecting(paths, patterns=()) -> list[str]:
    """The subset of `paths` that could change a test result.

    `patterns` is `agents.inspector.testAffecting`: an entry ending in `/` matches a
    directory anywhere in the path, any other entry a path suffix. With none configured
    every dirty path counts — a guess that a file cannot matter is not this tool's.
    """
    dirs = tuple(p for p in patterns if p.endswith('/'))
    suffixes = tuple(p for p in patterns if not p.endswith('/'))
    if not patterns:
        return sorted(paths)
    return sorted(p for p in paths
                  if (suffixes and p.endswith(suffixes))
                  or any(p.startswith(d) or f'/{d}' in p for d in dirs))


def numstat(raw: str) -> list[tuple[str, int]]:
    """(path, changed lines) per file from `git diff --numstat` lines: `added<TAB>deleted<TAB>path`.
    A binary file reports `-`, which counts as no lines: its size is not reading work."""
    out = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        added, deleted, path = line.split('\t', 2)
        out.append((path, sum(int(n) for n in (added, deleted) if n.isdigit())))
    return out


def porcelain_paths(raw: str) -> list[str]:
    """Paths out of `git status --porcelain -uall`, the new side of a rename.

    `-uall` matters: plain `--porcelain` collapses an untracked directory to one entry
    ending in `/`, which matches no suffix, so an untracked package would read as clean.
    """
    paths = []
    for line in raw.splitlines():
        if len(line) < 4:
            continue
        entry = line[3:].strip()
        if ' -> ' in entry:
            entry = entry.split(' -> ', 1)[1]
        paths.append(entry.strip('"'))
    return paths
