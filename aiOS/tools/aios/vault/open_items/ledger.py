"""The ledger table and the lane digests, as Markdown, text and JSON."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from aios.vault.open_items.items import (
    GLYPH, Item, dangling_after, is_ready, is_ripe, item_id, lane_items, lane_of,
    malformed_due_items, paths_in, sort_key, ticket_of, untethered_stories, why_ripe)
from aios.vault.vault_lib import Vault


def render(items: list[Item], today: dt.date, include_done: bool, *, self_handle: str,
           dataview_source: str) -> str:
    """[dataview_source] is the vault path as Dataview resolves FROM: against the
    Obsidian vault root, which is the repo root — so it carries the vault directory
    unless the vault IS the repo root."""
    shown = [i for i in items if include_done or i.status != "done"]
    shown.sort(key=lambda i: sort_key(i, today, self_handle=self_handle))
    counts = {s: sum(1 for i in items if i.status == s) for s in ("blocked", "open", "done")}
    unrouted = sum(1 for i in items if lane_of(i, self_handle=self_handle) == "unrouted")

    out: list[str] = []
    out.append("---")
    out.append("generated: true")
    out.append(f"generated_on: {today.isoformat()}")
    out.append("tags: [open-items, ledger, generated]")
    out.append("---")
    out.append("")
    out.append("> [!warning] Generated file — do not edit by hand.")
    out.append("> Compiled by `aiOS/tools/vault/open-items.py` from the "
               f"[[open_item]] lines in `{dataview_source}/`. "
               "Edit items in their owning note, then re-run.")
    out.append("")
    out.append("# Open items ledger")
    out.append("")
    out.append(f"_As of **{today.isoformat()}** — "
               f"🔴 {counts['blocked']} blocked · ⏳ {counts['open']} open"
               + (f" · 🧭 {unrouted} unrouted" if unrouted else "")
               + (f" · ✅ {counts['done']} done" if include_done else "") + "._")
    out.append("")
    out.append("| | Item | Owner | Assignee | Due | Age (d) |")
    out.append("|---|---|---|---|---|---|")
    for it in shown:
        age = it.age(today)
        age_s = "—" if age is None else (f"**{age}** ⚠️" if age >= 7 else str(age))
        due_s = it.due or "—"
        owner_link = f"[[{it.owner}]]" if not it.owner.startswith("day:") else it.owner
        who = it.assignee or "—"
        out.append(f"| {GLYPH.get(it.status, '?')} | {it.desc} | {owner_link} | {who} | {due_s} | {age_s} |")
    out.append("")
    return "\n".join(out)


def render_lane(items, lane: str, today: dt.date, show_all: bool,
                claims: dict[str, str] | None = None, *, self_handle: str,
                me: str | None = None) -> str:
    """The session-start digest. Ripe items only by default — a prompt that fires on
    every item every session becomes wallpaper, and then nobody answers it.

    `claims` maps an item id to the branch of the session holding it."""
    who = {"self_handle": self_handle, "me": me}
    if lane == "mine":
        shown = lane_items(items, "mine", today, show_all, **who) + \
                lane_items(items, "unrouted", today, show_all, **who)
        shown.sort(key=lambda i: sort_key(i, today, **who))
        parked = sum(1 for i in items
                     if lane_of(i, **who) in ("mine", "unrouted")
                     and not is_ripe(i, today, **who))
    elif lane == "agent":
        shown = lane_items(items, "agent", today, show_all, **who)
        parked = sum(1 for i in items
                     if lane_of(i, **who) == "agent" and not is_ready(i, today, items))
    else:
        shown = lane_items(items, lane, today, show_all, **who)
        parked = 0

    # Only the human's digest carries the lint, and only for items it is not already
    # listing. Emitting it everywhere printed a ripe `mine` item twice — once numbered,
    # once as a warning — and made `--lane other` speak at all, which the lane rules say
    # it must never do: that lane is silent unless the item is asked for by name. An agent
    # item's repair falls to the owner, so it warns only the owner's digest.
    # Human lanes only. The queue's race is a colliding-writes problem and wants a real
    # mutex; letting an advisory marker cover it would make it look like a guarantee.
    held = (claims or {}) if lane == "mine" else {}
    # Claimed is a subset of *ripe*: the questions withheld because a sibling session
    # already has them. A parked item stays parked whoever claimed it, so the two
    # counts never double-count and each one keeps meaning something.
    claimed = [] if show_all else [i for i in shown if item_id(i.desc) in held]
    if claimed:
        shown = [i for i in shown if i not in claimed]

    owner_here = (self_handle if me is None else me) == self_handle
    # `claimed` as well as `shown`: the demotion above has already emptied `shown`
    # of claimed items, so filtering on `shown` alone would print one here in full —
    # the suppression handing the item straight back. A claim covers the typo too.
    broken = [i for i in malformed_due_items(items)
              if lane == "mine" and i not in shown and i not in claimed
              and (lane_of(i, **who) in ("mine", "unrouted")
                   or (lane_of(i, **who) == "agent" and owner_here))]
    # Same audience as the bad date, but warned even when the item is listed: its line
    # says nothing about the edge, and the edge is what is holding it.
    orphaned = [(i, ref) for i, ref in dangling_after(items)
                if lane == "mine" and i.status != "done" and i not in claimed
                and (lane_of(i, **who) in ("mine", "unrouted")
                     or (lane_of(i, **who) == "agent" and owner_here))]
    # Same audience again: a handed-off story is the queue's to build, but its note is
    # the owner's to repair.
    untethered = [(i, missing) for i, missing in untethered_stories(items)
                  if lane == "mine" and i not in claimed
                  and (lane_of(i, **who) in ("mine", "unrouted")
                       or (lane_of(i, **who) == "agent" and owner_here))]

    if (not shown and not parked and not broken and not claimed and not orphaned
            and not untethered):
        return ""

    if show_all:
        head = f"🧭 {len(shown)} item(s)"
    else:
        head = f"🧭 {len(shown)} " + ("ready" if lane == "agent" else "ripe")
        if claimed:
            head += f" · {len(claimed)} claimed"
        if parked:
            head += f" · {parked} parked"
    out = [head]
    for n, it in enumerate(shown, 1):
        reason = why_ripe(it, today, **who)
        branch = held.get(item_id(it.desc)) if show_all else None
        out.append(f"  {n}. [{item_id(it.desc)}] {it.desc}"
                   + (f" — {reason}" if reason else "")
                   + (f" · claimed on {branch}" if branch else ""))
    if lane == "mine" and (parked or claimed) and not show_all:
        out.append('  → "what should we do today" for the full lane')
    for it in broken:
        out.append(f"  ⚠️  unreadable due date (`{it.due}`) — {it.desc} [{it.src}]")
    for it, ref in orphaned:
        out.append(f"  ⚠️  `after:: {ref}` names no item — {it.desc} [{it.src}]")
    for it, missing in untethered:
        out.append(f"  ⚠️  ticketed item lacks {', '.join(missing)}: the task flow cannot "
                   f"place it — {it.desc} [{it.src}]")
    return "\n".join(out)


def lane_json(items, lane: str, today: dt.date, show_all: bool, *, self_handle: str,
              me: str | None = None, roots: tuple[str, ...] = ()) -> str:
    """The machine surface. Nothing ever regex-parses the rendered ledger — a consumer
    that wants item data adds a flag here instead.

    [roots] are the folders a bare path in a description is read under (`path_roots`)."""
    who = {"self_handle": self_handle, "me": me}
    if lane == "mine":
        picked = lane_items(items, "mine", today, show_all, **who) + \
                 lane_items(items, "unrouted", today, show_all, **who)
        picked.sort(key=lambda i: sort_key(i, today, **who))
    else:
        picked = lane_items(items, lane, today, show_all, **who)
    return json.dumps({
        "today": today.isoformat(),
        "lane": lane,
        "items": [{
            "desc": i.desc, "status": i.status, "assignee": i.assignee,
            "owner": i.owner, "due": i.due, "raised": i.raised,
            "age": i.age(today), "ripe": is_ripe(i, today, **who),
            "ready": is_ready(i, today, items),
            "why": why_ripe(i, today, **who), "src": i.src,
            "ticket": ticket_of(i.desc), "paths": paths_in(i.desc, roots),
            "blocked_by": i.blocked_by,
            # The effort branch the owning note is marked with, "" when unmarked: a
            # consumer that leaves effort work alone reads only this JSON (#165).
            "branch": i.branch,
        } for i in picked],
    }, ensure_ascii=False, indent=2)


def ledger_path(vault: Vault) -> Path:
    """Where the ledger is written: open-items.local.md at the vault root."""
    return vault.root / "open-items.local.md"
