#!/usr/bin/env python3
"""
grading — check an inspector report before anyone reads it as a review.

A report is the agent's judgement; this is what keeps it honest. Every check refuses
rather than corrects, so a malformed or overreaching report never reaches a pull request
under a human's name. It knows no tracker: the inspector runs it on its own findings file
in either mode, and a project's pull-request client calls `load_report()` before `sync`
posts anything.

The ladder is critical · high · medium · low · note. Each level says what it can prove:
critical names a failure and the evidence that reproduced it, high names a failure it did
not run, medium and low name a fix, a note names nothing. The floors per rule come from
`aiOS/runbooks/inspector/severity-rules.toml`, which is the human's and never written here.

Usage:
  python3 aiOS/tools/inspector/grading.py <findings.json>
  python3 aiOS/tools/inspector/grading.py <findings.json> --pr 812
  python3 aiOS/tools/inspector/grading.py - < findings.json

Exit codes: 0 — the report passes; 1 — refused, with the reason on stderr.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import tomllib

from aios.core.config import REPO_ROOT
from aios.inspector import shards
from aios.inspector.client import core

# The ladder, highest first. Medium and up send a PR back.
SEVERITIES = ('critical', 'high', 'medium', 'low', 'note')
POSTED = ('critical', 'high', 'medium', 'low')  # notes fold into the summary

# Everything a review may recommend. The capped form is the runbook's Step 3.
RECOMMENDATIONS = (
    'Approve',
    'Waiting for author',
    'Reviewed in part — nothing at medium or above in what I read',
)

# The human's floors per rule. The inspector reads it and never writes it.
RULES_PATH = REPO_ROOT / 'aiOS' / 'runbooks' / 'inspector' / 'severity-rules.toml'


class InspectorError(RuntimeError):
    pass


def load_rules(path: pathlib.Path | None = None) -> dict[str, dict]:
    """Every rule in the floor list, by name."""
    path = path or RULES_PATH
    try:
        return tomllib.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise InspectorError(
            f'no rule list at {path}. It is seeded by the chiron install; restore it '
            'rather than grading without floors.') from None


def rank(severity: str) -> int:
    """Position on the ladder; 0 is the most severe."""
    return SEVERITIES.index(severity)


def load_report(path: str, expected_pr: int | None = None) -> dict:
    """Read a findings file and refuse it unless every check passes."""
    raw = sys.stdin.read() if path == '-' else pathlib.Path(path).read_text(encoding='utf-8')
    return check_report(json.loads(raw), expected_pr)


def check_report(report: dict, expected_pr: int | None = None) -> dict:
    for field in ('recommendation', 'basis', 'tests', 'findings'):
        if field not in report:
            raise InspectorError(f'report is missing `{field}`')
    # The report names the PR it was written for, and it must be the one being posted
    # to. Without this, piping one review's findings at another PR succeeds silently —
    # a colleague receives someone else's review. Two agents defaulting to the same
    # scratchpad filename is all it takes, and that has happened.
    if expected_pr is not None:
        if 'pr' not in report:
            raise InspectorError('report is missing `pr`, so it cannot be posted to a PR')
        if str(report['pr']) != str(expected_pr):
            raise InspectorError(
                f'this report was written for PR {report["pr"]}, not PR {expected_pr}. '
                'Refusing to post one PR\'s findings to another. Check the report path.')
    rules = load_rules()
    for finding in report['findings']:
        check_finding(finding, rules)
    check_own_threads('findings', report['findings'])
    for field in ('handoff', 'test_plan'):
        if not isinstance(report.get(field) or '', str):
            raise InspectorError(f'`{field}` must be one Markdown text, not {report[field]!r}')
    for follow_up in report.get('follow_ups', []):
        for field in ('slug', 'summary'):
            if field not in follow_up:
                raise InspectorError(f'follow-up is missing `{field}`: {follow_up}')
        if not follow_up.get('target'):
            raise InspectorError(
                f'follow-up without a `target`: {follow_up["slug"]}. Name the ticket it '
                'belongs to, or "new task: <proposed title>". The inspector proposes; it '
                'never creates the task.')
    check_own_threads('follow-ups', report.get('follow_ups', []))
    check_sharded(report)
    check_verdict(report)
    return report


def check_own_threads(kind: str, items: list[dict]) -> None:
    """Refuse two items `sync` would match to one thread, which it finds by path and slug:
    the second would overwrite the first, or be answered as superseded while still true."""
    seen = {}
    for item in items:
        slug = item['slug']
        if not isinstance(slug, str):
            raise InspectorError(f'`slug` must be text, not {slug!r}')
        key = core.finding_key('', item.get('path') or '', slug)
        # Notes only fold into the summary, so two of them may share one.
        note = item.get('severity') == 'note'
        if key in seen and not (note and seen[key]):
            raise InspectorError(
                f'two {kind} share the slug {slug!r} on the same path. Each may become its '
                'own thread, matched by path and slug: give one another slug.')
        seen[key] = note and seen.get(key, True)


def check_sharded(report: dict) -> None:
    """A sharded review earns full coverage only by what its shards say they read (#173).

    The merge computes `capped`; this recomputes it, because the merge is the step the
    grader exists to distrust. Every changed file outside the exempt patterns must be in
    some reporting shard's read-list, and the seam inspector must have reported. A gap
    with `capped` false is refused; `check_verdict` then keeps `Approve` off a capped one.
    """
    if 'sharded' not in report:
        return
    sharded = report['sharded']
    if not isinstance(sharded, dict):
        raise InspectorError(f'`sharded` is {sharded!r}; it is the block `pr.py merge` writes')
    try:
        unread, seam_missing, partial = shards.coverage_gaps(sharded)
    except (core.InspectorError, KeyError, TypeError) as e:
        raise InspectorError(f'the `sharded` block cannot be checked: {e}') from None
    if (unread or seam_missing or partial) and not report.get('capped'):
        gaps = ([f'not read: {", ".join(unread[:10])}' + (' …' if len(unread) > 10 else '')]
                if unread else []) + (['no seam report'] if seam_missing else []) + (
                [f'read in part by {", ".join(partial)}'] if partial else [])
        raise InspectorError(
            'the sharded review is not complete (' + '; '.join(gaps) + '), so it is '
            '`capped`. Set `capped` and say what was not read in `coverage`.')


def check_finding(finding: dict, rules: dict[str, dict]) -> None:
    for field in ('severity', 'rule', 'summary', 'slug'):
        if field not in finding:
            raise InspectorError(f'finding is missing `{field}`: {finding}')
    severity, rule, slug = finding['severity'], finding['rule'], finding['slug']
    if severity not in SEVERITIES:
        raise InspectorError(f'unknown severity {severity!r}; one of {SEVERITIES}')
    if rule != 'unlisted' and rule not in rules:
        raise InspectorError(
            f'unknown rule {rule!r} on {slug}. Name a rule from {RULES_PATH.name}, or '
            '`unlisted` to propose one.')
    # A floor is the human's override. Grading under it would let the agent quietly
    # undo the decision the list exists to record.
    if rule in rules and rank(severity) > rank(rules[rule]['level']):
        raise InspectorError(
            f'{slug} is graded {severity}, below the floor of rule {rule!r} '
            f'({rules[rule]["level"]}). Raise it, or change the rule list.')
    # A ceiling marks a rule that reports before it may block: graded above it, a
    # finding would gate a merge the human has not yet decided it may gate.
    ceiling = (rules.get(rule) or {}).get('ceiling')
    if ceiling and rank(severity) < rank(ceiling):
        raise InspectorError(
            f'{slug} is graded {severity}, above the ceiling of rule {rule!r} '
            f'({ceiling}). It reports only; grade it {ceiling}.')
    # Each level says what it can prove. Critical means reproduced, so it names what was
    # run; high names a concrete failure that was not run.
    if severity in ('critical', 'high') and not finding.get('failure'):
        raise InspectorError(
            f'{severity} finding without a `failure`: {slug}. Name the concrete failure — '
            'these inputs, this wrong output — or grade it medium.')
    if severity == 'critical' and not finding.get('evidence'):
        raise InspectorError(
            f'critical finding without `evidence`: {slug}. Critical means reproduced — '
            'name the command or test that showed it and its output, or grade it high.')
    # A thread that only states a problem sends the author back to ask what to do about
    # it. Notes are exempt: they fold into the summary and are observations, not asks.
    if severity in POSTED and not finding.get('fix'):
        raise InspectorError(
            f'{severity} finding without a `fix`: {slug}. A posted finding names what to '
            'do about it. Write the remedy, or demote it to a note.')


def check_verdict(report: dict) -> None:
    """The recommendation follows from the grades, in both directions.

    Medium and up is a request for changes; below it is not. Left to the agent, the
    verdict drifts back to "nothing blocks, so Approve" with should-fixes open.
    """
    recommended = report['recommendation']
    if recommended not in RECOMMENDATIONS:
        raise InspectorError(
            f'unknown recommendation {recommended!r}; one of {RECOMMENDATIONS}. '
            '`Reject` is never the inspector\'s to make.')
    sends_back = any(rank(f['severity']) <= rank('medium') for f in report['findings'])
    in_part = RECOMMENDATIONS[2]
    # `coverage` says what was read, full or not; `capped` says a cap applied, so a full
    # read can record its coverage ("all 12 files", the runbook's own example) and still
    # be approved. A report with `coverage` states `capped` either way: left out, a cap
    # would read as a full read, the one way the inspector can mislead.
    if report.get('coverage') and 'capped' not in report:
        raise InspectorError(
            'the report carries `coverage` but no `capped`. Set `capped` to true when '
            'a cap applied, false on a full read.')
    capped = report.get('capped', False)
    if not isinstance(capped, bool):
        raise InspectorError(f'`capped` is {capped!r}; it is true or false.')
    # Over the cap the inspector flags the PR for a sharded review (#173). The flag means
    # "this review read in part", so it rides only on a capped one.
    if report.get('run_sharded') and not capped:
        raise InspectorError(
            '`run_sharded` is set on a review that is not `capped`. Only a review over the '
            'cap is flagged for sharding.')
    if capped and not report.get('coverage'):
        raise InspectorError(
            'the review is `capped`, but the report carries no `coverage`. Name what '
            'was not read.')
    if recommended == in_part and not capped:
        raise InspectorError(
            f'recommendation is {in_part!r}, but the review is not `capped`. Set '
            '`capped` and name what was not read in `coverage`, or recommend on the '
            'full review.')
    if capped and not sends_back and recommended != in_part:
        raise InspectorError(
            f'recommendation is {recommended!r} on a capped review (`capped` is set). '
            f'You cannot approve what you did not read: recommend {in_part!r}.')
    if sends_back and recommended != 'Waiting for author':
        raise InspectorError(
            f'recommendation is {recommended!r}, but a finding is graded medium or above, '
            'which makes it `Waiting for author`.')
    if not sends_back and recommended == 'Waiting for author':
        raise InspectorError(
            'recommendation is `Waiting for author` with nothing at medium or above. '
            'Raise the finding that justifies it, or recommend Approve.')


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        allow_abbrev=False, description='Check an inspector findings file.')
    ap.add_argument('report', help='the findings file, or - for stdin')
    ap.add_argument('--pr', help='the PR this report will be posted to')
    args = ap.parse_args(argv)
    try:
        report = load_report(args.report, args.pr)
    except (InspectorError, OSError, json.JSONDecodeError) as e:
        print(f'✗ {e}', file=sys.stderr)
        return 1
    counts = {s: sum(f['severity'] == s for f in report['findings']) for s in SEVERITIES}
    graded = ', '.join(f'{n} {s}' for s, n in counts.items() if n) or 'no findings'
    print(f'✓ report passes — {graded}; recommendation: {report["recommendation"]}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
