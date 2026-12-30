"""build — an effort's tickets in build order, for the owner's `go`, the orchestrator and a
project's merge script (`orchestrator.runbook.md`).

A ticket here is an item somebody builds: `needs:: task`, or an untyped item with a ticket.
A question (`grill`, `research`, `review`, `prototype`, `plan`) is never listed, but it still
orders the tickets around it and holds the ones that wait on it.
"""
from __future__ import annotations

import datetime as dt
import json

from aios.vault.open_items.claims import read_claims
from aios.vault.open_items.flow import carriers, frontier, short_title, waits_on
from aios.vault.open_items.items import AGENT, item_id, scoped_out, ticket_of


def _ordered(items: list, every: list) -> tuple[list, list]:
    """([items] with each after all it waits on, otherwise as the note has them; and those
    that wait on each other, last)."""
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
    return out + left, left


def _flow_key(name: str) -> str:
    """`Sign  in` and `sign in` are one flow: read as two, each would look complete early."""
    return ' '.join(name.split()).casefold()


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
    `tickets` in build order, `flows`, `releases`, and the `circle` of ids that wait on
    each other.

    A ticket `completes` a flow when every other ticket of it is done. A release point is
    `ready` when nothing is half done: its own ticket and all before it are done, and no
    flow has some tickets done and others not. It is `released` once the base branch's copy
    of the map has its ticket done, so [items] are scanned at the base branch (`Item.home`),
    and as pushed.
    """
    order, circle = _ordered([i for i in items if i.owner == effort], items)
    tickets = [i for i in order if not scoped_out(i)
               and (i.needs == 'task' or not i.needs and ticket_of(i.desc))]
    flows: dict[str, tuple[str, list]] = {}
    for it in tickets:
        for name in it.flows:
            flows.setdefault(_flow_key(name), (name, []))[1].append(it)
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
            'waits_on': holds, 'flows': [flows[_flow_key(name)][0] for name in it.flows],
            'completes': [name for name, members in flows.values()
                          if not done and it in members
                          and all(m.status == 'done' for m in members if m is not it)],
            'release': it.release})
    # A flow with some tickets done and others not is work half done, wherever it stands.
    half = {item_id(m.desc) for _, members in flows.values()
            if any(m.status == 'done' for m in members)
            for m in members if m.status != 'done'}
    last = {it.release: n for n, it in enumerate(tickets) if it.release}
    releases = []
    for name, at in last.items():
        waits = [e['id'] for n, e in enumerate(entries)
                 if e['state'] != 'done' and (n <= at or e['id'] in half)]
        state = 'released' if tickets[at].home == 'done' else 'waits' if waits else 'ready'
        releases.append({'name': name, 'after': entries[at]['id'], 'state': state,
                         'waits_on': [] if state == 'released' else waits})
    return {
        'effort': effort,
        'next': next((e['id'] for e in entries if e['state'] == 'ready'
                      and e['assignee'].strip().lower() == AGENT), None),
        'tickets': entries,
        'flows': [{'flow': name, 'items': [item_id(m.desc) for m in members],
                   'tickets': [t for m in members if (t := ticket_of(m.desc))]}
                  for name, members in flows.values()],
        'releases': releases,
        'circle': [item_id(i.desc) for i in circle]}


def render(items, effort: str, claims: dict[str, str] | None, today: dt.date, as_json: bool, *,
           self_handle: str) -> tuple[int, str]:
    """`--build`: (exit code, text). An effort that owns no item exits 1, as `--frontier`
    does, so a typo is not read as nothing left to build."""
    if not any(i.owner == effort for i in items):
        return 1, f"no item is owned by `{effort}` — check the note's basename"
    out = plan(items, effort, read_claims(today) if claims is None else claims, today,
               self_handle=self_handle)
    if as_json:
        return 0, json.dumps(out, ensure_ascii=False, indent=2)
    todo = [e for e in out['tickets'] if e['state'] != 'done']
    number = {e['id']: n for n, e in enumerate(todo, 1)}
    points = {r['after']: r for r in out['releases'] if r['state'] != 'released'}
    lines = [f"🏗️ {effort}: {len(todo)} to build, {len(out['tickets']) - len(todo)} done"]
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
    titles = {item_id(i.desc): short_title(i) for i in items}
    if out['circle']:
        lines.append('  ⚠️  these wait on each other: ' + ', '.join(titles[c] for c in out['circle']))
    if todo and not out['tickets'][-1]['release']:
        lines.append(f"  ⚠️  the last ticket, `{out['tickets'][-1]['title']}`, has no release "
                     'point: nothing takes it to the base branch')
    return 0, '\n'.join(lines)
