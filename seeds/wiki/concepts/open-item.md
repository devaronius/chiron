---
up: []
related: []
created: {{date}}
---

# Open Item

An actionable unit of work (a to-do or a dated commitment) **owned by exactly one note** and merely *viewed* everywhere else — written as a Markdown task line with Dataview inline fields so it is both live-queryable in Obsidian and parseable by `open-items.py`.

- Schema: `- [ ] <desc> [status:: open|blocked|done] [assignee:: <who>?] [due:: <YYYY-MM-DD>?] [raised:: <YYYY-MM-DD>]`, plus `completed::` on close and, for work with a shape, `needs::`, `after::` (an item id), `blocked-by::` (a ticket), `title::`, `step::`, `flow::` (the recorded flow a ticket belongs to) and `release::` (a release point). A ticket is prose: `Tracked as [#1234](<url>)`.
- An item's **id** is a hash of its description: re-dating or closing keeps it, rewording breaks every `after::` that names it — correct on a `→ <date>` line instead.
- `assignee::` — **who must act next**, and the only thing that routes the item to a lane: `agent`, a person's handle, or absent (*unrouted*). *Yours* is the person at the keyboard, by git email through `assignees.people`; with nobody mapped, the owner (`assignees.self`). `status:: blocked` goes to its assignee, or the owner when the agent or nobody holds it.
- **Ripe ≠ ready.** An undated item is never ripe for the human digest, but is ready for the agent lane at once; an unparseable `due::` is ripe *and* not ready, so a typo cannot authorise unattended work.
- **Closing:** name who verified anything off-repo; the PR that finishes an item ticks it in its own diff (`→ <date> done: in this PR`).
- **Claims** (`--claim`, same day, machine-local) keep two sessions off one item; the **frontier** is what can be taken next; **dispatch** routes it, reading the base branch as merged.
- The day note, the gitignored table `open-items.local.md` and the hand-written live view `open-items.md` are **views**; the owning effort/project note is the single source of truth.

**Sources:** [open_item.md](../../vault/atlas/concepts/open_item.md)
