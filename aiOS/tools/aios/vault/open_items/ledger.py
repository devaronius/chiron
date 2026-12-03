"""Ledger — the ledger table and the lane digests, as Markdown, text and JSON."""
from __future__ import annotations

import datetime as dt
import json

from aios.vault import vault_lib as V
from aios.vault.open_items.items import (
    GLYPH, Item, is_ready, is_ripe, lane_items, lane_of, malformed_due_items, paths_in,
    sort_key, ticket_of, why_ripe)

LEDGER = V.VAULT_DIR / "open-items.md"

# Dataview resolves FROM against the Obsidian vault root, which is the repo root — so the
# source path carries the vault directory unless the vault IS the repo root.
DATAVIEW_SOURCE = V.vault_rel("vault")


def render(items: list[Item], today: dt.date, include_done: bool) -> str:
    shown = [i for i in items if include_done or i.status != "done"]
    shown.sort(key=lambda i: sort_key(i, today))
    counts = {s: sum(1 for i in items if i.status == s) for s in ("blocked", "open", "done")}
    unrouted = sum(1 for i in items if lane_of(i) == "unrouted")

    out: list[str] = []
    out.append("---")
    out.append("generated: true")
    out.append(f"generated_on: {today.isoformat()}")
    out.append("tags: [open-items, ledger, generated]")
    out.append("---")
    out.append("")
    out.append("> [!warning] Generated file — do not edit by hand.")
    out.append("> Compiled by `aiOS/tools/vault/open-items.py` from the "
               f"[[open_item]] lines in `{DATAVIEW_SOURCE}/`. "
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
    out.append("## Live view (Obsidian / Dataview)")
    out.append("")
    out.append("```dataview")
    out.append("TASK")
    out.append(f'FROM "{DATAVIEW_SOURCE}"')
    out.append("WHERE status = \"open\" OR status = \"blocked\"")
    out.append("SORT due ASC")
    out.append("GROUP BY status")
    out.append("```")
    out.append("")
    return "\n".join(out)


def render_lane(items, lane: str, today: dt.date, show_all: bool) -> str:
    """The session-start digest. Ripe items only by default — a prompt that fires on
    every item every session becomes wallpaper, and then nobody answers it."""
    if lane == "mine":
        shown = lane_items(items, "mine", today, show_all) + \
                lane_items(items, "unrouted", today, show_all)
        shown.sort(key=lambda i: sort_key(i, today))
        parked = sum(1 for i in items
                     if lane_of(i) in ("mine", "unrouted") and not is_ripe(i, today))
    elif lane == "agent":
        shown = lane_items(items, "agent", today, show_all)
        parked = sum(1 for i in items
                     if lane_of(i) == "agent" and not is_ready(i, today))
    else:
        shown = lane_items(items, lane, today, show_all)
        parked = 0

    # Only the human's digest carries the lint, and only for items it is not already
    # listing. Emitting it everywhere printed a ripe `mine` item twice — once numbered,
    # once as a warning — and made `--lane other` speak at all, which the lane rules say
    # it must never do: that lane is silent unless the item is asked for by name.
    broken = [i for i in malformed_due_items(items)
              if lane == "mine" and i not in shown]

    if not shown and not parked and not broken:
        return ""

    if show_all:
        head = f"🧭 {len(shown)} item(s)"
    else:
        head = f"🧭 {len(shown)} " + ("ready" if lane == "agent" else "ripe")
    if parked and not show_all:
        head += f" · {parked} parked"
    out = [head]
    for n, it in enumerate(shown, 1):
        reason = why_ripe(it, today)
        out.append(f"  {n}. {it.desc}" + (f" — {reason}" if reason else ""))
    if lane == "mine" and parked and not show_all:
        out.append('  → "what should we do today" for the full lane')
    for it in broken:
        out.append(f"  ⚠️  unreadable due date (`{it.due}`) — {it.desc} [{it.src}]")
    return "\n".join(out)


def lane_json(items, lane: str, today: dt.date, show_all: bool) -> str:
    """The machine surface. Nothing ever regex-parses the rendered ledger — a consumer
    that wants item data adds a flag here instead."""
    if lane == "mine":
        picked = lane_items(items, "mine", today, show_all) + \
                 lane_items(items, "unrouted", today, show_all)
        picked.sort(key=lambda i: sort_key(i, today))
    else:
        picked = lane_items(items, lane, today, show_all)
    return json.dumps({
        "today": today.isoformat(),
        "lane": lane,
        "items": [{
            "desc": i.desc, "status": i.status, "assignee": i.assignee,
            "owner": i.owner, "due": i.due, "raised": i.raised,
            "age": i.age(today), "ripe": is_ripe(i, today),
            "ready": is_ready(i, today),
            "why": why_ripe(i, today), "src": i.src,
            "ticket": ticket_of(i.desc), "paths": paths_in(i.desc),
        } for i in picked],
    }, ensure_ascii=False, indent=2)
