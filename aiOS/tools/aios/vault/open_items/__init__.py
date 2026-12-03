"""open-items — scan the vault for open items and compile the open-items ledger.

An *open item* (see vault/atlas/concepts/open_item.md) is a Markdown task
line carrying Dataview inline fields, e.g.:

    - [ ] Wire the export endpoint [status:: open] [assignee:: agent] [due:: 2026-07-31]

`assignee::` is *who must act next*, and the only thing that routes an item to a lane
(see the concept note): `agent`, the handle in aios.config.json `assignees.self`, any
other name, or absent. `blocked` outranks the lane, because unblocking is a human act.

This script walks vault/, finds every line with a `[status:: …]` field,
computes each item's age from `raised::`, de-duplicates items that appear in more
than one note (preferring a real owner over a time-boxed calendar view), and writes
a single ledger view to open-items.md — a static Markdown table (durable
everywhere) plus a Dataview block (live in Obsidian). It is a *view generator*;
the source of truth stays in the owning effort/project notes.

Kept separate from wiki-sync.py on purpose: that script detects wiki drift, this one
compiles a task view — different jobs, different outputs.

Usage:
  python3 aiOS/tools/vault/open-items.py                 # write open-items.md
  python3 aiOS/tools/vault/open-items.py --today 2026-07-08   # pin "today" (aging)
  python3 aiOS/tools/vault/open-items.py --check         # print, don't write (exit 1 if changed)
  python3 aiOS/tools/vault/open-items.py --include-done   # also list done items
  python3 aiOS/tools/vault/open-items.py --lane           # ripe items owed a disposition
  python3 aiOS/tools/vault/open-items.py --lane --all     # the whole human lane
  python3 aiOS/tools/vault/open-items.py --lane --json    # the same, for a hook or the queue
  python3 aiOS/tools/vault/open-items.py --lane agent --json   # the agent queue's input

The package, one concern per module:
  items   the parsing and routing core: Item, scan, lanes, ripeness and order
  ledger  the ledger table and the lane digests, as Markdown, text and JSON
  cli     main(), the command line
"""
from aios.vault.open_items.cli import main
from aios.vault.open_items.items import (
    AGENT, BACKTICKED, CALLOUT_RE, FENCE_RE, FIELD_RE, GLYPH, GLYPH_RE, NO_DUE, PATHISH, SELF,
    SOURCE_DIR, TASK_RE, TICKET_RE, VAULT_DIR, Item, clean_desc, dedupe, is_ready, is_ripe,
    is_view, lane_items, lane_of, malformed_due_items, owner_of, paths_in, scan, sort_key,
    ticket_of, why_ripe)
from aios.vault.open_items.ledger import (
    DATAVIEW_SOURCE, LEDGER, lane_json, render, render_lane)

__all__ = [
    'AGENT', 'BACKTICKED', 'CALLOUT_RE', 'FENCE_RE', 'FIELD_RE', 'GLYPH', 'GLYPH_RE', 'NO_DUE',
    'PATHISH', 'SELF', 'SOURCE_DIR', 'TASK_RE', 'TICKET_RE', 'VAULT_DIR', 'Item', 'clean_desc',
    'dedupe', 'is_ready', 'is_ripe', 'is_view', 'lane_items', 'lane_of', 'malformed_due_items',
    'owner_of', 'paths_in', 'scan', 'sort_key', 'ticket_of', 'why_ripe', 'DATAVIEW_SOURCE',
    'LEDGER', 'lane_json', 'render', 'render_lane', 'main',
]
