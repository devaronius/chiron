"""dispatch — where each frontier item of an effort goes when it is handed off.

After charting, or a resolution that grows the frontier, the wayfinder skill offers to
dispatch it (fog_question.md, *Dispatch*): a `research` item to a `researcher` agent in
the background, an item for a person to an agent session of its own, an `agent` item to the
queue. This module decides the route and prepares what each route needs; starting the
agent or the thread is the skill's, after the human confirms.
"""
from __future__ import annotations

import json
import re

from aios.vault.open_items.items import is_plan, item_id, lane_of
from aios.vault.vault_lib import RESEARCH_DIR

SLUG_WORDS = 5


def plan(items, *, self_handle: str, me: str | None = None, source_rel: str) -> list[dict]:
    """One entry per frontier item: {id, route, ...}. `route` is `researcher`, `thread`,
    `queue` (an `agent` task or untyped item), `misrouted` (any other type assigned to
    `agent`), `skip`
    (a colleague's item) or `untyped` (no `needs::` yet). An item nobody is assigned
    carries `unrouted`, so the listing says so before anyone takes it.

    `items` is the frontier, already filtered (`flow.frontier`): open, blockers done,
    unclaimed. A researcher's note path is declared here so two researchers dispatched
    together cannot collide on one.

    [source_rel] is the notes folder as a repo-relative path (`Vault.rel('vault')`): the
    note path and the thread's prompt are read by an agent starting at the repo root.

    [me] is the person at the keyboard (cli `_me`), as `--lane` and `--claim` read it:
    whoever dispatches takes their own items, so a colleague's typed item is theirs to
    hand off, not "a colleague's".
    """
    out = []
    for it in items:
        ref = item_id(it.desc)
        lane = lane_of(it, self_handle=self_handle, me=me)
        if lane == 'other':
            out.append({'id': ref, 'route': 'skip', 'assignee': it.assignee})
        elif lane == 'agent':
            # Only a task, or an untyped item (most of the queue's work), is the queue's:
            # research needs its review, and an agent never answers a grill item itself.
            out.append({'id': ref, 'route': 'queue' if it.needs in ('', 'task') else 'misrouted',
                        'needs': it.needs})
        elif not it.needs:
            out.append({'id': ref, 'route': 'untyped'})
        elif it.needs == 'research':
            slug = slug_of(it.desc)
            out.append({'id': ref, 'route': 'researcher', 'slug': slug,
                        'note': f'{source_rel}/{RESEARCH_DIR}{slug}-{ref}.md'})
        else:
            out.append({'id': ref, 'route': 'thread', 'needs': it.needs,
                        'prompt': thread_prompt(ref, it, source_rel)})
        if lane == 'unrouted':
            out[-1]['unrouted'] = True
    return out


def slug_of(desc: str) -> str:
    """The description's first words, kebab-case: a branch and note name a person can read.

    The note path adds the item id, so two items alike in their first words cannot
    collide; a description with no latin words still gets a name."""
    words = re.sub(r'[^a-z0-9]+', ' ', desc.lower()).split()
    return '-'.join(words[:SLUG_WORDS]) or 'findings'


def thread_prompt(ref: str, it, source_rel: str) -> str:
    """What a new thread is told: the note, the item, and to claim it before anything.

    A plan session hands the item to its approver as it ends: left open, the plan would
    be back on the frontier once the claim lapses, and a second session could rewrite
    it before anyone approved it. Dated today, the blocked plan is ripe, so it reaches
    the approver's digest; undated, nothing would ask them."""
    prompt = (f'Work open item {ref} ({it.needs}) in {source_rel}/{it.src}. '
              f'Claim it first: python3 aiOS/tools/vault/open-items.py --claim {ref}. '
              f'The item: {it.desc}')
    if not is_plan(it):
        return prompt
    return (prompt.rstrip('.') + '. Write the plan as indented bullet lines directly under the item, with '
            'no blank line, heading or checkbox among them: the approval is read only there. '
            'Then set the item to [status:: blocked] '
            f'[assignee:: {it.assignee or "<the approver>"}] [due:: <today, YYYY-MM-DD>], so it '
            'waits on that person\'s approval and reaches their digest, and release your claim: '
            f'python3 aiOS/tools/vault/open-items.py --release {ref}. Never mark it done or '
            'write its approval line.')


ROUTE_LABEL = {
    'researcher': 'claim it, then a researcher agent in the background',
    'thread': 'a new agent session, which claims it first',
    'queue': "the agent queue's — nothing to do",
    'skip': "a colleague's — not taken",
    'untyped': 'no needs:: yet — type it before it goes anywhere',
    'misrouted': 'assigned to agent, but only a task or an untyped item is the queue\'s — reassign it',
}


def render(items, effort: str, today, as_json: bool, *, self_handle: str,
           me: str | None = None, source_rel: str) -> tuple[int, str]:
    """`--dispatch`: (exit code, text). An effort that owns no item exits 1, as
    `--frontier` does, so a typo is not read as nothing left to hand off."""
    from aios.vault.open_items.claims import read_claims   # noqa: PLC0415
    from aios.vault.open_items.flow import frontier         # noqa: PLC0415

    if not any(i.owner == effort for i in items):
        return 1, f"no item is owned by `{effort}` — check the note's basename"
    entries = plan(frontier(items, effort, read_claims(today), today,
                            self_handle=self_handle),
                   self_handle=self_handle, me=me, source_rel=source_rel)
    if as_json:
        return 0, json.dumps({'effort': effort, 'items': entries}, ensure_ascii=False, indent=2)
    lines = [f'🚚 {effort}: {len(entries)} on the frontier to dispatch']
    for n, entry in enumerate(entries, 1):
        unrouted = ' (unrouted)' if entry.get('unrouted') else ''
        lines.append(f"  {n}. [{entry['id']}] {ROUTE_LABEL[entry['route']]}{unrouted}")
        if entry['route'] == 'researcher':
            lines.append(f"       note {entry['note']} · slug {entry['slug']}")
    return 0, '\n'.join(lines)
