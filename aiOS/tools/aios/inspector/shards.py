"""
shards — the deterministic half of a sharded review (#173): the plan `pr.py shard` prints,
and the one report `pr.py merge` builds from the shard inspectors' reports.

A single inspector reads at most the review cap (40 files or ~2,000 changed lines), and
above it may not recommend `Approve`. A sharded review splits a PR over the cap into
shards that each fit, has one inspector read each in full and a seam inspector read the
joins, and merges their reports. Splitting and merging are computed here, never judged:
the orchestrator that runs them is the one agent a human cannot check, so it is left
nothing to decide but dispatch and retry.

- **Package** — the deepest directory above a file holding one of `packageMarkers`
  (pubspec.yaml, package.json, …), else its top-level directory. A package is never split
  while it fits the cap; over it, it is split by directory, and a directory still over it
  is cut in path order. A file over the line cap is a shard of its own.
- **Exempt** — changed files matching `exempt` (generated code, lockfiles, binary assets).
  They count toward no shard and need no read; the report names them.
- **Seams** — changed files matching `seams` (barrels, DI, schemas, migrations). They stay
  in their shard, and are listed for the seam inspector too.

Coverage is a superset check, not equality: a shard may read beyond the diff (a
generator's input), so `coverage_gaps` asks only that every changed, non-exempt file was
read by some shard that reported.

Patterns are globs over the repo-relative path: `*` and `?` stay inside one directory,
`**/` crosses any number of them (or none), and every other character is literal.
"""
from __future__ import annotations

import os
import re

from aios.inspector.client import core

DEFAULTS = {
    'capFiles': 40,
    'capLines': 2000,
    'packageMarkers': ['pubspec.yaml', 'package.json', 'pyproject.toml', 'setup.py',
                       'go.mod', 'Cargo.toml', 'pom.xml', 'build.gradle', 'build.gradle.kts',
                       'Package.swift', '*.csproj'],
    'exempt': ['**/*.g.dart', '**/*.freezed.dart', '**/*.lock', '**/package-lock.json',
               '**/pnpm-lock.yaml', '**/*.png', '**/*.jpg', '**/*.jpeg', '**/*.gif',
               '**/*.webp', '**/*.ico', '**/*.ttf', '**/*.otf', '**/*.woff', '**/*.woff2',
               '**/*.pdf'],
    'seams': ['**/__init__.py', '**/index.ts', '**/index.js', '**/migrations/**',
              '**/*.proto', '**/openapi*.yaml', '**/openapi*.json'],
}
SEAM = 'seam'  # the seam inspector's shard id
IN_PART = 'Reviewed in part — nothing at medium or above in what I read'
SEVERITIES = ('critical', 'high', 'medium', 'low', 'note')


def settings(config: dict) -> dict:
    """`agents.inspector.shard`, over the defaults. A list replaces its default."""
    section = (((config.get('agents') or {}).get('inspector') or {}).get('shard')) or {}
    out = dict(DEFAULTS)
    for key, value in section.items():
        if key not in DEFAULTS:
            raise core.InspectorError(
                f'agents.inspector.shard.{key} is not a setting; one of {sorted(DEFAULTS)}')
        if (type(DEFAULTS[key]) is int) != (type(value) is int) or (
                isinstance(DEFAULTS[key], list) and not (
                    isinstance(value, list) and all(isinstance(v, str) for v in value))):
            raise core.InspectorError(
                f'agents.inspector.shard.{key} must be like its default {DEFAULTS[key]!r}; '
                f'it is {value!r}')
        out[key] = value
    return out


def _regex(pattern: str) -> str:
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith('**/', i):
            out.append('(?:.*/)?')
            i += 3
        elif pattern.startswith('**', i):
            out.append('.*')
            i += 2
        elif pattern[i] == '*':
            out.append('[^/]*')
            i += 1
        elif pattern[i] == '?':
            out.append('[^/]')
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return ''.join(out)


def matches(path: str, patterns) -> bool:
    return any(re.fullmatch(_regex(p), path) for p in patterns)


def manifest_dirs(tree_paths, markers) -> set[str]:
    """The directories holding a package manifest, from every path in the head tree."""
    return {os.path.dirname(p) for p in tree_paths if matches(os.path.basename(p), markers)}


def package_of(path: str, dirs: set[str]) -> str:
    parent = os.path.dirname(path)
    while parent:
        if parent in dirs:
            return parent
        parent = os.path.dirname(parent)
    return path.split('/', 1)[0] if '/' in path else '.'


def _fits(files, cap) -> bool:
    return len(files) <= cap['capFiles'] and sum(n for _, n in files) <= cap['capLines']


def _chunks(files, cap):
    out, current = [], []
    for item in files:
        if current and not _fits(current + [item], cap):
            out.append(current)
            current = []
        current.append(item)
    return out + ([current] if current else [])


def _units(files, prefix: str, cap):
    """A package's files, split by directory until each piece fits."""
    if _fits(files, cap):
        return [files]
    groups, direct = {}, []
    for path, lines in files:
        rest = path[len(prefix) + 1:] if prefix not in ('', '.') else path
        if '/' in rest:
            groups.setdefault(rest.split('/', 1)[0], []).append((path, lines))
        else:
            direct.append((path, lines))
    out = []
    for sub in sorted(groups):
        out += _units(groups[sub], sub if prefix in ('', '.') else f'{prefix}/{sub}', cap)
    return out + _chunks(direct, cap)


def plan(pr, changes, dirs: set[str], cfg: dict, base: str = '', head: str = '') -> dict:
    """The shard plan for a PR: `changes` is (path, changed lines) per changed file."""
    changes = sorted(set(changes))
    exempt = [p for p, _ in changes if matches(p, cfg['exempt'])]
    review = [(p, n) for p, n in changes if p not in set(exempt)]
    by_package = {}
    for path, lines in review:
        by_package.setdefault(package_of(path, dirs), []).append((path, lines))
    units = [(pkg, unit) for pkg in sorted(by_package)
             for unit in _units(by_package[pkg], pkg, cfg)]
    # First fit, largest first: a package that fits stays whole, small ones share a shard.
    units.sort(key=lambda u: (-sum(n for _, n in u[1]), -len(u[1]), u[1][0][0]))
    bins: list[dict] = []
    for pkg, unit in units:
        for b in bins:
            if _fits(b['items'] + unit, cfg):
                b['items'] += unit
                b['packages'].add(pkg)
                break
        else:
            bins.append({'items': list(unit), 'packages': {pkg}})
    bins.sort(key=lambda b: min(p for p, _ in b['items']))
    out_shards = [{'id': f's{i}', 'packages': sorted(b['packages']),
                   'files': sorted(p for p, _ in b['items']),
                   'lines': sum(n for _, n in b['items'])}
                  for i, b in enumerate(bins, 1)]
    return {
        'pr': pr, 'base': base, 'head': head,
        'cap': {'files': cfg['capFiles'], 'lines': cfg['capLines']},
        'sharded': len(out_shards) > 1,
        'shards': out_shards,
        'seams': [p for p, _ in review if matches(p, cfg['seams'])],
        'changed': [p for p, _ in changes],
        'exempt': exempt,
        'exempt_patterns': list(cfg['exempt']),
    }


def normalise(path: str, changed, root: str) -> str:
    """A path as a shard reported it, made repo-relative: a shard may run in a worktree
    elsewhere and name files absolutely, and the coverage check compares strings."""
    p = path.replace('\\', '/')
    while p.startswith('./'):
        p = p[2:]
    if p in changed or not p.startswith('/'):
        return p
    root = root.rstrip('/')
    if p.startswith(root + '/'):
        return p[len(root) + 1:]
    hits = [c for c in changed if p.endswith('/' + c)]
    return max(hits, key=len) if hits else p


def _one(reports, field: str):
    values = {r.get(field) for r in reports if r.get(field) is not None}
    if len(values) > 1:
        raise core.InspectorError(
            f'the shard reports disagree on `{field}`: {sorted(map(str, values))}. Every '
            'shard reviews the same head against the same basis; re-run the odd one.')
    return values.pop() if values else None


def merge(the_plan: dict, reports: list[dict], root: str) -> dict:
    """One report from the shard reports and the seam report. A shard with no report
    leaves its files unread, so the review is capped and names what was not read."""
    ids = [s['id'] for s in the_plan['shards']]
    changed = set(the_plan['changed'])
    seen = {}
    for r in reports:
        if str(r.get('pr')) != str(the_plan['pr']):
            raise core.InspectorError(
                f'a report for PR {r.get("pr")} was handed to the merge of PR {the_plan["pr"]}')
        sid = r.get('shard')
        if sid not in ids and sid != SEAM:
            raise core.InspectorError(f'report names shard {sid!r}; the plan has {ids + [SEAM]}')
        if sid in seen:
            raise core.InspectorError(f'two reports for shard {sid!r}')
        if not isinstance(r.get('read'), list):
            raise core.InspectorError(
                f'the report for shard {sid!r} has no `read` list: a sharded review proves '
                'its coverage by what each shard says it read')
        seen[sid] = r
        if the_plan.get('head') and not r.get('commit'):
            raise core.InspectorError(
                f'the report for shard {sid!r} names no `commit`: each shard says which head '
                'it reviewed, so a stale one cannot merge unseen')
        if not isinstance(r.get('findings', []), list):
            raise core.InspectorError(f'the report for shard {sid!r} has no `findings` list')
        for f in r.get('findings', []):
            if not isinstance(f, dict) or f.get('severity') not in SEVERITIES or not f.get('slug'):
                raise core.InspectorError(
                    f'the report for shard {sid!r} has a finding without a known `severity` '
                    f'and a `slug`: {f!r}. Grade each shard report before merging it.')
    # Each shard names its head; a short and a full SHA of the same commit agree. With a
    # plan head, each must be that head; without one, they must agree with each other.
    head = (the_plan.get('head') or '').lower()
    if head:
        for r in reports:
            c = str(r['commit']).lower()
            if not (re.fullmatch(r'[0-9a-f]{7,64}', c) and head.startswith(c)):
                raise core.InspectorError(
                    f'shard {r["shard"]!r} reviewed {c}, but the plan is for head {head[:12]}. '
                    'Re-run that shard at the plan\'s head.')
        commit = head
    else:
        commit = _one(reports, 'commit')
    # The basis line is prose each inspector writes; distinct ones are kept, not refused.
    basis = ' | '.join(dict.fromkeys(str(r['basis']) for r in reports if r.get('basis')))
    fingerprint = _one(reports, 'basis_fingerprint')  # criteria that changed mid-review

    findings: dict[tuple, dict] = {}
    for sid in [*ids, SEAM]:
        for f in (seen.get(sid) or {}).get('findings', []):
            f = dict(f)
            if f.get('path'):
                f['path'] = normalise(f['path'], changed, root)
            key = core.finding_key('', f.get('path') or '', str(f['slug']))
            kept = findings.get(key)
            if kept is None:
                findings[key] = dict(f, shards=[sid])
            else:
                if SEVERITIES.index(f['severity']) < SEVERITIES.index(kept['severity']):
                    findings[key] = dict(f, shards=kept['shards'])
                findings[key]['shards'] = kept['shards'] + [sid]
    follow_ups = {}
    for sid in [*ids, SEAM]:
        for fu in (seen.get(sid) or {}).get('follow_ups', []):
            if fu.get('path'):
                fu = dict(fu, path=normalise(fu['path'], changed, root))
            # Keyed as the grader and `sync` match them, so a merge never fails on a duplicate.
            key = core.follow_up_key('', fu.get('path') or '', str(fu.get('slug') or ''))
            follow_ups.setdefault(key, fu)

    shard_rows = [{'id': s['id'], 'packages': s['packages'], 'files': s['files'],
                   'status': 'reported' if s['id'] in seen else 'missing',
                   'capped': bool((seen.get(s['id']) or {}).get('capped')),
                   'coverage': (seen.get(s['id']) or {}).get('coverage') or '',
                   'read': sorted({normalise(p, changed, root)
                                   for p in (seen.get(s['id']) or {}).get('read', [])})}
                  for s in the_plan['shards']]
    seam = {'files': the_plan['seams'], 'status': 'reported' if SEAM in seen else 'missing',
            'capped': bool((seen.get(SEAM) or {}).get('capped')),
            'coverage': (seen.get(SEAM) or {}).get('coverage') or '',
            'read': sorted({normalise(p, changed, root)
                            for p in (seen.get(SEAM) or {}).get('read', [])})}
    sharded = {'shards': shard_rows, 'seam': seam, 'changed': the_plan['changed'],
               'exempt': list(the_plan['exempt']),
               'exempt_patterns': the_plan['exempt_patterns']}
    unread, seam_missing, partial = coverage_gaps(sharded)
    sharded['unread'] = unread
    capped = bool(unread) or seam_missing or bool(partial)
    missing = [s for s in shard_rows if s['status'] == 'missing']
    parts = [f'sharded: {len(ids)} shard(s) + seam; read {len(changed) - len(sharded["exempt"]) - len(unread)} '
             f'of {len(changed) - len(sharded["exempt"])} non-exempt files; '
             f'{len(sharded["exempt"])} exempt']
    if missing:
        parts.append('no report from ' + ', '.join(
            f'{s["id"]} ({", ".join(s["packages"])})' for s in missing))
    if seam_missing:
        parts.append('no report from the seam inspector')
    for row in [*shard_rows, seam]:
        if row['status'] == 'reported' and row['capped']:
            parts.append(f'{row.get("id", SEAM)} read in part: {row["coverage"] or "no coverage given"}')
    if unread:
        parts.append('not read: ' + ', '.join(unread[:10]) + (' …' if len(unread) > 10 else ''))

    out_findings = sorted(findings.values(),
                          key=lambda f: (SEVERITIES.index(f['severity']), f.get('path') or '',
                                         f['slug']))
    sends_back = any(SEVERITIES.index(f['severity']) <= SEVERITIES.index('medium')
                     for f in out_findings)
    report = {
        'pr': the_plan['pr'],
        'recommendation': ('Waiting for author' if sends_back
                           else IN_PART if capped else 'Approve'),
        'basis': basis or '',
        'tests': '; '.join(f'{sid}: {seen[sid].get("tests", "")}'
                           for sid in [*ids, SEAM] if sid in seen),
        'coverage': '; '.join(parts),
        'capped': capped,
        'findings': out_findings,
        'follow_ups': list(follow_ups.values()),
        'checked': [f'{sid}: {c}' for sid in [*ids, SEAM]
                    for c in (seen.get(sid) or {}).get('checked', [])],
        'unverified': [f'{sid}: {u}' for sid in [*ids, SEAM]
                       for u in (seen.get(sid) or {}).get('unverified', [])],
        'sharded': sharded,
    }
    for field in ('handoff', 'test_plan'):
        texts = [f'**{sid}**\n\n{seen[sid][field]}' for sid in [*ids, SEAM]
                 if sid in seen and seen[sid].get(field)]
        if texts:
            report[field] = '\n\n'.join(texts)
    if commit:
        report['commit'] = commit
    if fingerprint:
        report['basis_fingerprint'] = fingerprint
    tickets = {str(r['ticket']) for r in reports if r.get('ticket') is not None}
    if len(tickets) > 1:
        raise core.InspectorError(f'the shard reports name different tickets: {sorted(tickets)}')
    if tickets:
        report['ticket'] = tickets.pop()
    return report


def coverage_gaps(sharded: dict) -> tuple[list[str], bool, list[str]]:
    """(changed, non-exempt files no reporting shard read; whether the seam report is
    missing; the reporting shards that were themselves capped — a file over the line cap
    cannot be read within it, so its shard reads it in part). Recomputes the exemption from the patterns, so a file listed as exempt
    that no pattern matches is refused rather than excused."""
    changed = list(sharded['changed'])
    patterns = sharded.get('exempt_patterns') or []
    claimed = set(sharded.get('exempt') or [])
    if bad := sorted(p for p in claimed if p not in changed or not matches(p, patterns)):
        raise core.InspectorError(
            f'the report lists {bad[:5]} as exempt, but no exempt pattern matches them '
            '(or they are not changed). Only a pattern exempts a file.')
    exempt = {p for p in changed if matches(p, patterns)}
    read = set()
    for s in sharded.get('shards', []):
        if s.get('status') == 'reported':
            read |= set(s.get('read') or [])
    seam = sharded.get('seam') or {}
    if seam.get('status') == 'reported':
        read |= set(seam.get('read') or [])
    unread = sorted(p for p in changed if p not in exempt and p not in read)
    partial = [s.get('id', '?') for s in sharded.get('shards', [])
               if s.get('status') == 'reported' and s.get('capped')]
    if seam.get('status') == 'reported' and seam.get('capped'):
        partial.append(SEAM)
    return unread, seam.get('status') != 'reported', partial
