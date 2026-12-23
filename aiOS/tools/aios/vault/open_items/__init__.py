"""
open-items — scan the vault for open items and compile the open-items ledger.

An *open item* (see vault/atlas/concepts/open_item.md) is a Markdown task
line carrying Dataview inline fields, e.g.:

    - [ ] Wire the export endpoint [status:: open] [assignee:: agent] [due:: 2026-07-31]

`assignee::` is *who must act next*, and the only thing that routes an item to a lane
(see the concept note): `agent`, a person's handle, or absent. The `mine` lane is the
person at the keyboard's: their git email, looked up in aios.config.toml
`assignees.people` — or, in a vault that maps nobody there, the owner's
(`assignees.self`). A blocked item goes to its assignee, or to the owner when no person
holds it, because unblocking is a human act.

This script walks vault/, finds every line with a `[status:: …]` field,
computes each item's age from `raised::`, de-duplicates items that appear in more
than one note (preferring a real owner over a time-boxed calendar view), and writes
a single ledger view to open-items.local.md — a static Markdown table, gitignored
because its dates and ages change daily on every row (the live Obsidian view is the
Dataview query in the hand-written open-items.md). It is a *view generator*; the
source of truth stays in the owning effort/project notes.

Kept separate from wiki-sync.py on purpose: that script detects wiki drift, this one
compiles a task view — different jobs, different outputs.

Usage:
  python3 aiOS/tools/vault/open-items.py                 # write open-items.local.md
  python3 aiOS/tools/vault/open-items.py --today 2026-07-08   # pin "today" (aging)
  python3 aiOS/tools/vault/open-items.py --include-done   # also list done items
  python3 aiOS/tools/vault/open-items.py --lane           # ripe items owed a disposition
  python3 aiOS/tools/vault/open-items.py --lane --all     # the whole human lane
  python3 aiOS/tools/vault/open-items.py --lane --json    # the same, for a hook or the queue
  python3 aiOS/tools/vault/open-items.py --lane agent --json   # the agent queue's input
  python3 aiOS/tools/vault/open-items.py --lane --ref origin/main   # as merged, not as checked out

The package, one concern per module:
  items     the parsing and routing core: Item, scan, lanes, ripeness, ids and order
  claims    this machine's same-day claims: read, write, release
  flow      wayfinder's view of one effort: frontier, coverage, task flow, live panel
  graph     the task flow as mermaid, and its splice into the effort note
  layout    where the live panel's skill tree puts each node, wheel by wheel
  skill_tree the live panel's page: the skill tree in plain SVG
  dispatch  where each frontier item goes when it is handed off
  edit      closing an item or adding to its trail without rewording it
  ledger    the ledger table and the lane digests, as Markdown, text and JSON
  cli       main(), the command line
"""
from aios.vault.open_items.claims import (
    claim, claims_dir, read_claims, release, release_claims, write_claim)
from aios.vault.open_items.cli import main
from aios.vault.open_items.flow import (
    BOLD_LEAD_RE, CLAUSE_END_RE, FLOW_PAGE, NEEDS_TO_TYPE, STEP_FIELD_RE,
    IDLE_SECONDS, STEP_LINE_RE, STORY_LINK_RE, Step, WAIVED_RE, backbone_steps, effort_note,
    flow_json, flow_model, frontier, live_port, make_server, panel, redraw_graphs, panel_file, show, render_coverage, render_flow, render_frontier,
    serve_until_idle, short_title)
from aios.vault.open_items.items import (
    AGENT, BACKTICKED, CALLOUT_RE, FENCE_RE, FIELD_RE, GLYPH, GLYPH_RE, Item, NO_DUE, PATHISH,
    SCOPED_OUT_RE, TASK_RE, TICKET_RE, assignee_for, bare_path_re, blockers_done, clean_desc, dangling_after,
    approved, dedupe, is_plan, efforts_done, unapproved_plans, unknown_efforts, untethered_stories, is_ready, is_ripe, is_view,
    item_id, lane_items, lane_of, malformed_due_items, owner_of, path_roots, paths_in, scan,
    scoped_out, sort_key, ticket_of, why_ripe)
from aios.vault.open_items.ledger import lane_json, ledger_path, render, render_lane

__all__ = [
    'AGENT', 'BACKTICKED', 'CALLOUT_RE', 'FENCE_RE', 'FIELD_RE', 'GLYPH', 'GLYPH_RE', 'Item',
    'NO_DUE', 'PATHISH', 'SCOPED_OUT_RE', 'scoped_out', 'TASK_RE', 'TICKET_RE', 'assignee_for', 'bare_path_re',
    'approved', 'is_plan', 'blockers_done', 'clean_desc', 'path_roots', 'efforts_done',
    'unapproved_plans', 'unknown_efforts',
    'redraw_graphs',
    'dangling_after', 'dedupe', 'untethered_stories', 'is_ready', 'is_ripe', 'is_view', 'item_id', 'lane_items',
    'lane_of', 'malformed_due_items', 'owner_of', 'paths_in', 'scan', 'sort_key', 'ticket_of',
    'why_ripe', 'claim', 'claims_dir', 'read_claims', 'release', 'release_claims',
    'write_claim', 'BOLD_LEAD_RE', 'CLAUSE_END_RE', 'FLOW_PAGE', 'NEEDS_TO_TYPE',
    'STEP_FIELD_RE', 'STEP_LINE_RE', 'STORY_LINK_RE', 'Step', 'WAIVED_RE', 'backbone_steps',
    'effort_note', 'flow_json', 'flow_model', 'frontier', 'make_server', 'render_coverage',
    'render_flow', 'render_frontier', 'short_title', 'IDLE_SECONDS', 'serve_until_idle', 'panel', 'panel_file', 'show', 'live_port', 'lane_json', 'ledger_path', 'render',
    'render_lane', 'main',
]
