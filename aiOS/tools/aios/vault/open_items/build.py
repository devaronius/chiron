"""build — an effort's tickets in build order, for the owner's `go`, the orchestrator and a
project's merge script (`orchestrator.runbook.md`).

A ticket here is an item somebody builds: `needs:: task`, an untyped item with a ticket or
assigned to `agent`, or any item with a flow, a release point or a type nobody knows, since
leaving one of those out would let the flow read as complete and the point as reached. A
question (`QUESTIONS`) with none of these is not listed, but it still orders the tickets around
it and holds the ones that wait on it.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib

from aios.vault.open_items.claims import read_claims
from aios.vault.open_items.flow import carriers, frontier, short_title, waits_on
from aios.vault.open_items.items import AGENT, is_plan, item_id, scoped_out, ticket_of

# The types of `needs::` that are answered, not built (`open_item.md`).
QUESTIONS = ('grill', 'research', 'review', 'prototype', 'plan')


def _type(it) -> str:
    return it.needs.strip().lower()


def _ordered(items: list, every: list) -> tuple[list, list]:
    """([items] with each after all it waits on, otherwise as the note has them, a circle and
    what waits on it last; and those that wait on each other)."""
    by_ticket = carriers(every)
    ids = {item_id(i.desc) for i in items}
    before = {item_id(i.desc): (set(i.after) | {item_id(c.desc) for t in i.blocked_by
                                               for c in by_ticket.get(t, []) if c is not i}) & ids
              for i in items}
    out, left, placed = [], list(items), set()
    while left:
        free = next((i for i in left if before[item_id(i.desc)] <= placed), None)
        if free is None:
            break
        left.remove(free)
        out.append(free)
        placed.add(item_id(free.desc))
    circle = left
    while loose := [i for i in circle     # nothing in the circle waits on it: it only follows
                    if not any(item_id(i.desc) in before[item_id(o.desc)] for o in circle)]:
        circle = [i for i in circle if i not in loose]
    return out + left, circle


def _key(name: str) -> str:
    """`Sign  in` and `sign in` are one flow: read as two, each would look complete early. The
    same goes for a release point."""
    return ' '.join(name.split()).casefold()


def _own(it, effort: str) -> bool:
    """In the effort's own note. Another note can lend it an item (`owner::`), but not its
    branch."""
    return pathlib.PurePath(it.src).stem == effort


def _holds(it, items, claims: dict[str, str], today: dt.date) -> list[str]:
    """What keeps an open ticket from being taken now, each by name."""
    out = waits_on(it, items)
    if it.due_malformed():
        out.append(f'a readable due date (`{it.due}`)')
    elif it.due_date() and it.due_date() > today:
        out.append(f'its date, {it.due}')
    if item_id(it.desc) in claims:
        out.append(f'the claim of {claims[item_id(it.desc)]}')
    return out


def plan(items, effort: str, claims: dict[str, str], today: dt.date, *, self_handle: str) -> dict:
    """The effort's build: `next` (the id of the first ticket the agent can take, or None),
    `tickets` in build order, `flows`, `releases`, and `warnings`, each a way the map does not
    say what its author meant.

    A ticket `completes` a flow when every other ticket of it is done. A release point is
    `ready` when nothing is half done: its own ticket and all before it are done, and no
    flow has a finished ticket the base branch lacks while another is still open. It is
    `released` once the base branch's copy of the map has its ticket done, so [items] are
    scanned at the base branch (`Item.home`), and as pushed.
    """
    order, circle = _ordered([i for i in items if i.owner == effort], items)
    tickets = [i for i in order if not scoped_out(i)
               and (i.flows or i.release or _type(i) not in QUESTIONS
                    and (_type(i) or ticket_of(i.desc)
                         or i.assignee.strip().lower() == AGENT))]
    flows: dict[str, tuple[str, list]] = {}
    for it in tickets:
        for name in it.flows:
            flows.setdefault(_key(name), (name, []))[1].append(it)
    takeable = {item_id(i.desc) for i in frontier(items, effort, claims, today,
                                                  self_handle=self_handle)}
    entries = []
    for it in tickets:
        ref, done = item_id(it.desc), it.status == 'done'
        holds = [] if done else _holds(it, items, claims, today)
        entries.append({
            'id': ref, 'ticket': ticket_of(it.desc), 'title': short_title(it), 'desc': it.desc,
            'assignee': it.assignee, 'src': it.src,
            'state': 'done' if done else 'ready' if ref in takeable and not holds else 'waits',
            'waits_on': holds, 'flows': [flows[_key(name)][0] for name in it.flows],
            'completes': [name for name, members in flows.values()
                          if not done and it in members
                          and all(m.status == 'done' for m in members if m is not it)],
            'release': it.release,
            'plans': [{'desc': p.desc, 'src': p.src} for p in items
                      if is_plan(p) and item_id(p.desc) in it.after]})
    # A flow half built on the effort branch is work half done, wherever it stands. What the
    # base branch has already went out, so a new ticket on that flow leaves nothing half done.
    half = {item_id(m.desc) for _, members in flows.values()
            if any(m.status == 'done' and m.home != 'done' for m in members)
            for m in members if m.status != 'done'}
    points: dict[str, tuple[str, int]] = {}
    for n, it in enumerate(tickets):
        if it.release:
            points[_key(it.release)] = (points.get(_key(it.release), (it.release,))[0], n)
    releases = []
    for name, at in points.values():
        waits = [e['id'] for n, e in enumerate(entries)
                 if e['state'] != 'done' and (n <= at or e['id'] in half)]
        state = 'released' if tickets[at].home == 'done' else 'waits' if waits else 'ready'
        releases.append({'name': name, 'after': entries[at]['id'], 'state': state,
                         'waits_on': [] if state == 'released' else waits})
    warnings = []
    if circle:
        warnings.append('these wait on each other: ' + ', '.join(map(short_title, circle)))
    warnings += [f'`{short_title(it)}` has an unknown type, `needs:: {it.needs}`, and is read as '
                 'work to build: correct it' for it in tickets
                 if it.status != 'done' and _type(it) not in ('', 'task', *QUESTIONS)]
    for it in order:
        if it.release and scoped_out(it) and _key(it.release) not in points:
            warnings.append(f'release point {it.release} is on `{short_title(it)}`, which was '
                            'scoped out: move it')
    if any(i.branch and _own(i, effort) for i in order):
        warnings += [f"`{short_title(it)}` is in {it.src}, which is not read from the effort's "
                     f'branch: move it to {effort}' for it in tickets if not _own(it, effort)]
    warnings += [f'`{short_title(it)}` is in a flow but names no ticket, so its criteria cannot '
                 'be recorded' for it in tickets
                 if it.flows and it.home != 'done' and not ticket_of(it.desc)]
    for it in order:
        for name in it.flows if scoped_out(it) else ():
            said, members = flows.get(_key(name), (name, []))
            if (all(m.status == 'done' for m in members)
                    and any(m.home != 'done' for m in members)):
                warnings.append(f'`{short_title(it)}` of flow {said} was scoped out and no ticket '
                                'is left to complete it: check that it was recorded')
    for other in items:
        for name in other.flows:
            if other.owner != effort and other.status != 'done' and _key(name) in flows:
                warnings.append(f'flow {flows[_key(name)][0]} is also on `{other.owner}` '
                                f'(`{short_title(other)}`): one map must hold all of it')
    covered = max((at for (_, at), r in zip(points.values(), releases)
                   if r['state'] != 'released'), default=-1)
    # A person's item with no flow and no ticket is an act outside the code, such as a setting.
    late = next((it for it in tickets[covered + 1:] if (it.home, it.status) != ('done', 'done')
                 and (it.flows or ticket_of(it.desc)
                      or it.assignee.strip().lower() in ('', AGENT))), None)
    if late:
        warnings.append(f'no release point from `{short_title(late)}` on: nothing takes it to '
                        'the base branch')
    return {
        'effort': effort,
        'next': next((e['id'] for e in entries if e['state'] == 'ready'
                      and e['assignee'].strip().lower() == AGENT), None),
        'tickets': entries,
        'flows': [{'flow': name, 'items': [item_id(m.desc) for m in members],
                   'tickets': [t for m in members if (t := ticket_of(m.desc))]}
                  for name, members in flows.values()],
        'releases': releases,
        'warnings': warnings}


def render(items, effort: str, claims: dict[str, str] | None, today: dt.date, as_json: bool, *,
           self_handle: str, base: str = '') -> tuple[int, str]:
    """`--build`: (exit code, text). An effort that owns no item exits 1, as `--frontier`
    does, so a typo is not read as nothing left to build. So does one whose branch this clone
    lacks: [base]'s copy of its map is an old one, and would pass for the real one."""
    one = next(iter(sorted((i for i in items if i.owner == effort),
                           key=lambda i: not _own(i, effort))), None)
    if one is None:
        return 1, f"no item is owned by `{effort}` — check the note's basename"
    if base and one.branch and not one.read_from:
        return 1, (f'{effort} runs on {one.branch}, which origin does not have here, or without '
                   'the note: git fetch origin, then run this again')
    out = plan(items, effort, read_claims(today) if claims is None else claims, today,
               self_handle=self_handle)
    out = {'effort': effort, 'branch': one.branch, 'read_from': one.read_from or base, **out}
    if as_json:
        return 0, json.dumps(out, ensure_ascii=False, indent=2)
    todo = [e for e in out['tickets'] if e['state'] != 'done']
    number = {e['id']: n for n, e in enumerate(todo, 1)}
    points = {r['after']: r for r in out['releases'] if r['state'] != 'released'}
    lines = [f"🏗️ {effort}: {len(todo)} to build, {len(out['tickets']) - len(todo)} done"
             + (f", read from {out['read_from']}" if base else '')]
    for e in out['tickets']:
        state = 'waits on ' + '; '.join(e['waits_on']) if e['waits_on'] else e['state']
        flow = ', '.join(name + (' (completes it)' if name in e['completes'] else '')
                         for name in e['flows'])
        ticket = f"#{e['ticket']} " if e['ticket'] else ''
        if e['id'] in number:
            lines.append(f"  {number[e['id']]}. [{e['id']}] {ticket}{e['title']} — "
                         f"{e['assignee'] or 'unrouted'} · {state} · "
                         + (f'flow: {flow}' if flow else 'no flow'))
        if r := points.get(e['id']):
            waits = ('waits on ' + ', '.join(str(number[w]) for w in r['waits_on'])
                     if r['waits_on'] else r['state'])
            lines.append(f"     ⬆ release point {r['name']}: {waits}")
    return 0, '\n'.join(lines + [f'  ⚠️  {said}' for said in out['warnings']])
