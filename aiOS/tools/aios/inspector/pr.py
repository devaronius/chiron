#!/usr/bin/env python3
"""
pr — the inspector's pull-request client: the verbs its runbook's mode 2 asks for.

The verb list is the agent's capability boundary: there is deliberately **no verb that
votes and none that moves a ticket**, because approving a PR and signing it off are the
human's to keep. `sync` is the only verb that writes, and it posts nothing the grader
refuses.

The tracker is `agents.inspector.tracker` in aios.config.toml — `github` (through `gh`)
or `ado` (Azure DevOps, configured under `ado`). Every adapter ships; the config picks
one, so `agents.inspector.scripts` always names this file whatever the tracker.

Usage:
  python3 aiOS/tools/inspector/pr.py show   --pr 207
  python3 aiOS/tools/inspector/pr.py story  --ticket 206
  python3 aiOS/tools/inspector/pr.py diff   --pr 207 [--name-only]
  python3 aiOS/tools/inspector/pr.py tree   --pr 207
  python3 aiOS/tools/inspector/pr.py body   --pr 207
  python3 aiOS/tools/inspector/pr.py policy --pr 207
  python3 aiOS/tools/inspector/pr.py threads --pr 207 [--full]
  python3 aiOS/tools/inspector/pr.py sync   --pr 207 --report <scratchpad>/findings-207.json
  python3 aiOS/tools/inspector/pr.py verdict --pr 207
  python3 aiOS/tools/inspector/pr.py shard  --pr 207
  python3 aiOS/tools/inspector/pr.py merge  --pr 207 --plan <scratchpad>/shards-207.json <report>…
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys

from aios.core.config import REPO_ROOT, Config
from aios.inspector import grading, shards
from aios.inspector.client import core
from aios.inspector.client.ado import Ado
from aios.inspector.client.github import GitHub

ADAPTERS = {'github': GitHub, 'ado': Ado}
# How a ticket the tracker will not hand over fails.
UNREADABLE = (core.InspectorError, ValueError, OSError, subprocess.CalledProcessError)


class NoReview(RuntimeError):
    """The PR carries no review of ours; `verdict` exits 3, so a script can tell it from an error."""


def load_config(path: pathlib.Path | None = None) -> dict:
    """The config, strictly: a PR client with no readable config has no tracker."""
    return dict(Config.load(path))


def settings(config: dict) -> dict:
    return (config.get('agents') or {}).get('inspector') or {}


def ac_headings(config: dict) -> tuple[str, ...]:
    """The headings a ticket's criteria sit under: `agents.inspector.acHeadings`, or the
    default when it is unset or `[]`.

    The list replaces the default rather than adding to it, so a project that writes both
    names both. A value that is not a list of heading texts is refused by name: read as
    "no headings", it would report every ticket as having no criteria and look like the
    tickets' fault.
    """
    names = settings(config).get('acHeadings')
    if names is None or names == []:
        return core.AC_HEADINGS
    if not (isinstance(names, list)
            and all(isinstance(n, str) and n.strip() for n in names)):
        # repr, not json.dumps: TOML has dates, which JSON cannot print.
        raise core.InspectorError(
            f'agents.inspector.acHeadings in the aiOS config must be a list of heading '
            f'texts, such as ["Done when"]; it is {names!r}')
    return tuple(names)


def adapter_from_config(config: dict):
    tracker = settings(config).get('tracker')
    if tracker not in ADAPTERS:
        raise core.InspectorError(
            f'no adapter for {tracker!r} — set agents.inspector.tracker in aios.config.toml '
            f'to one of {sorted(ADAPTERS)}')
    return ADAPTERS[tracker](config)


def _criteria(issue: dict, headings) -> list[str] | None:
    # A tracker with a criteria field of its own hands them over; otherwise they are the
    # section of the ticket's body under one of `headings`.
    return (issue['criteria'] if 'criteria' in issue
            else core.acceptance_criteria(issue['body'], headings))


def story(client, number: int, headings=core.AC_HEADINGS) -> dict:
    """A ticket's statement of intent, with its ACs numbered so a finding can cite one.

    A ticket with no criteria of its own takes its parent's, where the tracker knows one
    and that parent has some: a task under a story is reviewed against the story. The
    criteria are then numbered under the parent (`#44244 AC1`), `parent` names it, and
    the fingerprint is the parent's criteria — so `basis_warning`, which runs this again
    on the same ticket, notices when the parent's criteria change. One level up only.
    A parent that cannot be read does not fail the ticket: it is reviewed as it stands,
    `parent_error` holds the failure, and `reason` says the parent was not read.
    """
    issue = client.ticket(number)
    criteria = _criteria(issue, headings)
    out = {k: v for k, v in issue.items() if k != 'criteria'}
    cited = number
    unread = None
    if not criteria:
        try:
            above = client.parent_of(number)
            parent = client.ticket(above) if above and above != number else None
        except UNREADABLE as error:
            parent, unread = None, error
        inherited = _criteria(parent, headings) if parent else None
        if inherited:
            out['parent'] = {key: parent.get(key) for key in ('number', 'title', 'state', 'url')}
            out['reason'] = (f'#{number} has no acceptance criteria of its own; these are '
                             f'its parent #{above}\'s')
            criteria, cited = inherited, above
    out['acceptance_criteria'] = {f'#{cited} AC{i}': text
                                  for i, text in enumerate(criteria or [], 1)}
    if criteria is None:
        # Name what was looked for: a ticket whose criteria sit under another heading
        # reads as one with none, and the fix is a config key, not the ticket.
        looked = ('its criteria field' if 'criteria' in issue
                  else 'a heading named ' + ' or '.join(f'"{h}"' for h in headings)
                  + ' (agents.inspector.acHeadings)')
        out['reason'] = f'no acceptance criteria under {looked} — review against the title and body'
    if unread:
        out['parent_error'] = str(unread)
        out['reason'] = '; '.join(filter(None, [
            out.get('reason'), f'its parent could not be read ({unread})']))
    out['basis_fingerprint'] = core.fingerprint(json.dumps(out['acceptance_criteria']))
    return out


def basis_warning(client, report: dict, headings=core.AC_HEADINGS) -> str | None:
    """Why the report's basis line may no longer quote its ticket, or None.

    The basis quotes the ticket's criteria, and `story` fingerprints them for the report
    to carry. Edited between the review and the post, the quote is wrong in a way a reader
    can check, which discredits the whole report. A warning, not a refusal: correcting the
    ticket and then posting is a normal, deliberate sequence, and a human runs `sync`.
    """
    ticket, seen = str(report.get('ticket') or '').lstrip('#'), report.get('basis_fingerprint')
    if not ticket:
        return None
    if not seen:
        return ('warning: the report carries no `basis_fingerprint`, so a stale basis line '
                'cannot be detected — record the one `story` returns')
    try:
        told = story(client, int(ticket), headings)
    except UNREADABLE as e:
        return f'warning: could not re-read #{ticket} to check the basis ({e})'
    now = told['basis_fingerprint']
    if now != seen and 'parent_error' in told:
        return (f'warning: could not re-read the parent of #{ticket} to check the basis '
                f'({told["parent_error"]})')
    if now != seen and seen == core.fingerprint(json.dumps({})):
        # Nothing changed for certain: the parent may have been unread at the review.
        return (f'WARNING: #{ticket} now has acceptance criteria that this review did not have. '
                'Review against them before posting.')
    if now != seen:
        return (f'WARNING: #{ticket} acceptance criteria changed since this review was written '
                f'({seen} -> {now}). The basis line may quote wording that no longer exists — '
                're-read it before posting.')
    return None


def cmd_show(client, config, args) -> dict:
    """The PR's facts and its tickets. A ticket that cannot be read is listed with its
    `error` and named on stderr: it costs the review that basis, not the rest of the PR.
    One whose parent cannot be read carries `parent_error`, and is named the same way."""
    pr = client.pull_request(args.pr)
    gate, headings = settings(config), ac_headings(config)
    tickets = []
    for n in pr['tickets']:
        try:
            ticket = story(client, n, headings)
        except UNREADABLE as e:
            ticket = {'number': n, 'error': str(e)}
        tickets.append(ticket)
        if 'error' in ticket:
            print(f'WARNING: #{n} is linked but could not be read ({ticket["error"]})',
                  file=sys.stderr)
        elif 'parent_error' in ticket:
            print(f'WARNING: #{n} has no acceptance criteria, and its parent could not be read '
                  f'({ticket["parent_error"]})', file=sys.stderr)
    return {
        **{k: pr[k] for k in ('number', 'title', 'state', 'url', 'author', 'base', 'head',
                              'head_sha')},
        'description': pr['body'],
        'release_pr': core.release_gate(pr['base'], pr['head'], gate.get('releaseTargets') or (),
                                        gate.get('releaseSources') or ()),
        'tickets': tickets,
        'basis': (', '.join(f'#{t["number"]}' + (
                                ' (could not be read)' if 'error' in t else
                                ' (its parent could not be read)' if 'parent_error' in t else '')
                            for t in tickets) if tickets
                  else 'no linked ticket — review against the PR description'),
        'existing': sorted(p.key for p in client.mine(args.pr)),
    }


def _git(*args: str) -> str:
    return subprocess.run(['git', *args], capture_output=True, text=True, check=True).stdout


def cmd_tree(client, config, args) -> str:
    """Can the working tree serve as the test bed? Computed, not judged: the inspector is
    the party with an incentive to answer yes."""
    pr = client.pull_request(args.pr)
    patterns = settings(config).get('testAffecting') or []
    head, source = _git('rev-parse', 'HEAD').strip(), pr['head_sha']
    root = _git('rev-parse', '--show-toplevel').strip()
    dirty = core.test_affecting(core.porcelain_paths(_git('status', '--porcelain', '-uall')),
                                patterns)
    reasons = []
    if not source:
        reasons.append('the PR reports no head commit, so there is nothing to match')
    elif head != source:
        reasons.append(f'HEAD {head[:9]} != PR head {source[:9]}')
    if dirty:
        reasons.append(f'{len(dirty)} test-affecting path(s) dirty: {", ".join(dirty[:5])}'
                       + (' …' if len(dirty) > 5 else ''))
    if reasons:
        return '\n'.join(['in-place: NO', f'  measured: {root}', *(f'  - {r}' for r in reasons),
                          '', f'Use a worktree: {client.worktree_hint(pr)}'])
    matched = (', '.join(patterns) if patterns
               else 'any path (no agents.inspector.testAffecting configured)')
    return '\n'.join([
        'in-place: OK', f'  measured: {root}', f'  - HEAD {head[:9]} == PR head',
        f'  - no dirty path matches {matched} (untracked files expanded)', '',
        f'Tests: ran in place at {head[:9]} (matches PR head; tree clean of test-affecting '
        'paths) — <packages>, <result>'])


def body_script(script: str, pr: int) -> list[dict]:
    """The problems the project's own body check found: `agents.inspector.bodyScript`.

    Run from this checkout, never the working directory, so a review worktree's copy cannot
    answer for its own PR. A script that fails or prints anything else is an error: read as
    "no problems", it would pass every body.
    """
    path = (REPO_ROOT / str(script)).resolve()
    if not (path.is_relative_to(REPO_ROOT.resolve()) and path.is_file()):
        raise core.InspectorError(
            f'agents.inspector.bodyScript is {script!r}, which is no file in this repository')
    done = subprocess.run([sys.executable, str(path), '--pr', str(pr)], cwd=REPO_ROOT,
                          capture_output=True, text=True)
    if done.returncode != 0:
        raise core.InspectorError(
            f'{script} exited {done.returncode}: {(done.stderr or done.stdout).strip()}')
    try:
        problems = json.loads(done.stdout)
    except ValueError as e:
        raise core.InspectorError(f'{script} did not print JSON ({e})') from None
    fields = ('rule', 'summary', 'fix')
    if not (isinstance(problems, list) and all(
            isinstance(p, dict) and all(isinstance(p.get(f), str) for f in fields)
            for p in problems)):
        raise core.InspectorError(
            f'{script} must print a JSON list of problems, each with `rule`, `summary` and `fix`')
    return problems


def cmd_body(client, config, args) -> list[dict]:
    if script := settings(config).get('bodyScript'):
        return body_script(script, args.pr)
    template = client.template()
    if template is None:
        return [{'rule': 'pr-body', 'severity': 'note',
                 'summary': 'the repo has no PR template — the body was not checked',
                 'fix': ''}]
    pr = client.pull_request(args.pr)
    problems = core.body_problems(template, pr['body'],
                                  ci_checks_headings=client.body_checked_by_ci(pr))
    if not client.links_ticket(pr):
        problems.append({'rule': 'missing-work-item', 'severity': 'medium',
                         'summary': 'the PR links no ticket', 'fix': client.LINK_FIX})
    return problems


def cmd_policy(client, config, args) -> dict:
    return client.build(client.pull_request(args.pr))


def cmd_threads(client, config, args) -> list[dict]:
    """Every thread on the PR, flagged by whether it is ours. `--full` gives each comment
    whole: a first line does not show whether someone already made a point."""
    found = client.threads(args.pr)
    if args.full:
        return found
    return [{**{k: v for k, v in t.items() if k != 'comments'},
             'author': t['comments'][0]['author'], 'replies': len(t['comments']) - 1,
             'first_line': t['comments'][0]['content'].strip().splitlines()[0]} for t in found]


def cmd_shard(client, config, args) -> dict:
    """The shard plan for a PR (#173). One shard and `sharded: false` under the cap."""
    cfg = shards.settings(config)
    found = client.shard_inputs(args.pr)
    return shards.plan(args.pr, found['changes'],
                       shards.manifest_dirs(found['tree'], cfg['packageMarkers']), cfg,
                       base=found['base'], head=found['head'])


def cmd_merge(client, config, args) -> dict:
    """One report from the shard reports and the seam report, for `grading.py` and `sync`."""
    the_plan = json.loads(pathlib.Path(args.plan).read_text(encoding='utf-8'))
    if str(the_plan.get('pr')) != str(args.pr):
        raise core.InspectorError(f'the plan is for PR {the_plan.get("pr")}, not PR {args.pr}')
    reports = [json.loads(pathlib.Path(p).read_text(encoding='utf-8')) for p in args.reports]
    return shards.merge(the_plan, reports, root=_git('rev-parse', '--show-toplevel').strip())


def check_changed(client, pr: int, report: dict, config: dict | None = None) -> None:
    """A sharded report's `changed` list and exempt patterns are what coverage is measured
    against, so both must be the PR's and the config's: a list or pattern the report wrote
    itself could leave a file out of the count (`**` would exempt everything)."""
    if report.get('sharded') is None:
        return
    patterns = report['sharded'].get('exempt_patterns')
    configured = shards.settings(config or {})['exempt']
    if patterns != configured:
        raise core.InspectorError(
            f'the sharded report exempts {patterns!r}, but agents.inspector.shard.exempt is '
            f'{configured!r}. Only the configured patterns exempt a file; re-run `shard`.')
    actual = {p for p, _ in client.shard_inputs(pr)['changes']}
    claimed = set(report['sharded'].get('changed') or [])
    if actual != claimed:
        extra, gone = sorted(actual - claimed), sorted(claimed - actual)
        raise core.InspectorError(
            'the sharded report does not list the PR\'s changed files'
            + (f'; missing {extra[:5]}' if extra else '') + (f'; not in the PR {gone[:5]}' if gone else '')
            + '. Re-run `shard` and the review at the current head.')


def reviewed_commit(report: dict, head: str) -> str:
    """The full sha the report was written for, which must be the PR's head: posted on a
    later commit, an `Approve` would cover changes nobody read."""
    commit = str(report.get('commit') or '').lower()
    if not head:
        raise core.InspectorError('the PR reports no head commit, so there is nothing to match '
                                  'the review with')
    if not re.fullmatch(r'[0-9a-f]{7,40}', commit):
        raise core.InspectorError('the report names no `commit`: set it to the head you reviewed, '
                                  'as `show` gives it (`head_sha`)')
    if not head.startswith(commit):
        raise core.InspectorError(
            f'this report reviewed {commit[:12]}, but the PR is at {head[:12]}. Review what was '
            f'pushed since (`git diff {commit[:12]} {head[:12]}`), then set `commit` and post.')
    return head


def cmd_verdict(client, config, args) -> dict:
    """What the posted review recommends and for which commit, for a script that decides on
    a merge: `current` is false once the PR has moved on. Raises NoReview when none of ours
    is posted."""
    head = client.pull_request(args.pr)['head_sha']
    summary = next((p for p in client.mine(args.pr) if p.key == core.summary_key(args.pr)), None)
    if summary is None:
        raise NoReview(f'no review is posted on PR {args.pr}')
    found = core.reviewed(summary.body)
    if found is None:
        raise core.InspectorError(f'the review on PR {args.pr} names no reviewed commit: it was '
                                  'posted by an older client. Review the PR again.')
    recommendation, commit = found
    return {'pr': args.pr, 'recommendation': recommendation, 'commit': commit, 'head': head,
            'current': commit == head}


def cmd_sync(client, config, args) -> str:
    pr = client.pull_request(args.pr)
    gate = core.release_gate(pr['base'], pr['head'],
                             settings(config).get('releaseTargets') or (),
                             settings(config).get('releaseSources') or ())
    if gate and not args.force:
        raise core.InspectorError(
            f'PR {args.pr} is release integration ({gate}). Its QA is the release '
            'pipeline, not a per-finding review. Pass --force only if you mean it.')
    report = grading.load_report(args.report, args.pr)
    if report.get('run_sharded'):
        raise core.InspectorError(
            'this review is flagged `run_sharded`: the PR is over the cap, and the sharded '
            'review posts in its place. Run the review orchestrator rather than posting this.')
    if 'shard' in report:
        raise core.InspectorError(
            f'this is the report of shard {report["shard"]!r}, not a review. The orchestrator '
            'merges every shard report with `merge` and posts that one.')
    report['commit'] = reviewed_commit(report, pr['head_sha'])
    check_changed(client, args.pr, report, config)
    if warning := basis_warning(client, report, ac_headings(config)):
        print(warning, file=sys.stderr)
    plan = core.plan_sync(report, args.pr, client.login(), client.mine(args.pr),
                          client.anchors(args.pr), grading.load_rules(), client.PR_THREADS)
    done = client.apply(pr, plan)
    return '\n'.join([*done, f'vote left to the human: {pr["url"]}'])


def main(argv: list[str] | None = None, client=None, config: dict | None = None) -> int:
    ap = argparse.ArgumentParser(allow_abbrev=False, description=__doc__.split('\n\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    for name in ('show', 'tree', 'body', 'policy', 'verdict'):
        sub.add_parser(name).add_argument('--pr', type=int, required=True)
    sub.add_parser('story').add_argument('--ticket', type=int, required=True)
    diff = sub.add_parser('diff')
    diff.add_argument('--pr', type=int, required=True)
    diff.add_argument('--name-only', action='store_true')
    threads = sub.add_parser('threads')
    threads.add_argument('--pr', type=int, required=True)
    threads.add_argument('--full', action='store_true')
    sync = sub.add_parser('sync')
    sync.add_argument('--pr', type=int, required=True)
    sync.add_argument('--report', required=True)
    sync.add_argument('--force', action='store_true')
    sub.add_parser('shard').add_argument('--pr', type=int, required=True)
    merge = sub.add_parser('merge')
    merge.add_argument('--pr', type=int, required=True)
    merge.add_argument('--plan', required=True)
    merge.add_argument('reports', nargs='+')
    args = ap.parse_args(argv)
    try:
        config = load_config() if config is None else config
        client = client or adapter_from_config(config)
        if args.cmd == 'story':
            out = story(client, args.ticket, ac_headings(config))
        elif args.cmd == 'diff':
            out = client.diff(args.pr, args.name_only)
        else:
            out = {'show': cmd_show, 'tree': cmd_tree, 'body': cmd_body,
                   'policy': cmd_policy, 'sync': cmd_sync, 'shard': cmd_shard,
                   'merge': cmd_merge, 'threads': cmd_threads,
                   'verdict': cmd_verdict}[args.cmd](client, config, args)
    except NoReview as e:
        print(f'✗ {e}', file=sys.stderr)
        return 3
    except (core.InspectorError, grading.InspectorError, OSError, ValueError,
            subprocess.CalledProcessError) as e:
        print(f'✗ {e}', file=sys.stderr)
        return 1
    print(out if isinstance(out, str) else json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
