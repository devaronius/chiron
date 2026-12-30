---
up: []
kind: behaviour
tags: ["vault", "open-items", "process"]
related: ["[[day-note.runbook]]", "[[day-note.template]]"]
created: {{date}}
updated: {{date}}
sources:
  - aiOS/tools/aios/vault/open_items/ — items, claims, flow, build, dispatch, ledger
  - aiOS/aios.config.toml — assignees.self, assignees.people, baseBranch
  - .claude/hooks/open-items-lane.py
aliases: ["Open Item", "open items", "open-item", "action item", "carried backlog", "standing backlog", "lane", "assignee", "claim", "frontier"]
---

# Open Item

**Open item** — a single actionable unit of work (a to-do or a dated commitment) that is *owned by one note* and merely *viewed* everywhere else. An open item lives in the `[[effort]]`/`[[project]]` note it belongs to (or a standing "ops" effort note if it belongs to none); the day note, the open-items ledger and the live view in `open-items.md` are **views** over those owning notes — they never re-declare the item. This avoids the habit of re-typing a "carried backlog" block into every day note, which drifts and can't be ticked.

An open item is a Markdown task line carrying **Dataview inline fields**, so the same line is queryable live in Obsidian *and* parseable by `open-items.py`:

```
- [ ] <description> [status:: open] [assignee:: agent] [due:: 2026-07-31] [raised:: 2026-07-06]
```

- **`status::`** — `open` · `blocked` · `done`. `blocked` is distinct from `open` so views can surface blockers separately. A checked box (`- [x]`) and `status:: done` mean the same thing; keep them consistent.
- **`assignee::`** — **who must act next**, and the only thing that routes an item to a lane: `agent`, a person's handle, or absent (*unrouted*). See *Decision — `assignee::`, and the lanes*.
- **`due::`** *(optional)* — the ISO date of a dated commitment. It promotes the item into any **Deadline** view, and doubles as the **ask-again date**. Omit for undated to-dos.
- **`raised::`** — the ISO date the item was first added, stamped once and never changed. Aging is `today − raised`.
- **`completed::`** — the ISO date the item was closed, stamped when `status::` flips to `done`.
- **`owner::`** *(optional; inferred)* — the note the item lives in. See "Not to be confused with".

More fields shape the work an item belongs to — the wayfinder skill writes them on fog questions and stories, and any item may carry them:

- **`needs::`** — what kind of work answers it: `grill`, `research`, `review`, `prototype`, `plan` or `task`. Dispatch routes on it (below). A `plan` is written by an agent as indented bullet lines under the item. The agent then sets the item to `[status:: blocked]` on the person who approves it, dated today, and releases its claim. That person approves it by marking it done and writing `→ <date> approved: <person>` among those indented lines; `agent` never approves. A blank line, an unindented heading or a checkbox ends the item, and an approval after it is not read. Only with that line does the plan count as done for whatever names it in `after::`. A plan marked done without that line holds its build, the task flow draws it blocked, and every ledger run prints it as a `⚠️` line.
- **`after::`** — the 8-hex id of an item this one waits on; repeat it for several. An item with an `after::` that is not done is held off the frontier and is not *ready* for the agent lane. An `after::` naming no item is printed as a `⚠️` line by every ledger run.
- **`blocked-by::`** — a **ticket** the item waits on, as `#1234`; repeatable. Write a clean list (`#1234, #1235`): each token `#` plus four or more digits, separated by commas, semicolons or spaces. Anything else — a range, a link, a note beside the number — keeps the whole value as a blocker no board knows, so the item stays held rather than released by a typo. Where `after::` names an item, this names a ticket; the task flow treats it as done when every vault item `Tracked as` that ticket is done. It may also name a whole **effort**, as `[blocked-by:: [[effort_note]]]`: the item is held until that effort's note says `status: shipped`, and both efforts' task flows draw the edge. A name no effort note carries holds the item, and the ledger reports it.
- **An effort on its own branch.** An `efforts/` note that carries `[branch:: effort/<slug>]` (outside backticks) runs on that branch, and the branch's copy is the authoritative one. A checkout that does not build on the branch reads the note's items from `origin/effort/<slug>` (or the local branch), so an item done there is not shown open or ripe anywhere else. A blocker the note carries releases a waiter in the same effort at its merge into the branch, and any other waiter only once the copy on the waiter's own branch reads done — when the effort's work has reached it. Off the branch, the ledger's graph redraw and `--flow --write` leave the note alone. **Start the effort branch with a commit of its own, before its first push** (`git commit --allow-empty -m 'start effort/<slug>'`): a branch that takes only pull requests refuses that push later, and one already pushed gets its own commit with the first ticket pull request merged into it; ticket branches cut before that read their own copy once rebased onto it. Until it has one, git cannot tell its ticket branches from any branch of the base, so they read the note from the effort rather than their own copy, and `open-items.py` says so on stderr. **Once the effort has merged into the base, remove the marker.** After a merge commit or a fast-forward its tip is a base commit again, as a fresh effort's is, and `open-items.py` warns about it the same way. A squash merge leaves the tip outside the base's history, so nothing warns and the note keeps being read from the effort branch until the marker goes.
- **`title::`** — a 3-to-6-word label for the task flow. On an item promoted from the librarian's `Spec vs code:` proposal it is also the key the next sweep knows it by ([[librarian.runbook]], step 5). **`step::`** — the backbone step a question holds up, when surveying a feature.
- **`flow::`** — the recorded flow a ticket that changes the app belongs to, by the name the testbench records it under; repeat it for a ticket that serves two. The ticket of a flow that is built last completes it, and that is when it is recorded. Capitals and spacing aside, one name is one flow, and one effort's map holds all of its tickets.
- **`release::`** — a **release point**, by name: once this ticket and all before it in the build order are done and no flow is half built, the effort branch can go to the base branch. `open-items.py --build <effort>` prints the order, the flows and the points.

**A ticket is prose, not a field.** An item mapped to a tracker ticket says so on the item's line, before the fields: `Tracked as [#1234](<url>)`. On a line of its own the tools never see it. Adding the phrase to an existing item changes its description, and so its id: repoint every `after::` that names it in the same edit. The tools read the ticket from that phrase; a `ticket::` field would buy nothing the description does not already carry.

**Priority** is deliberately **not** a field — keep it informal in the description; order is *derived* (see the lanes Decision).

## An item's id is its description

The tools address an item by an **id**: the first 8 hex of a hash of its description, with every inline field stripped. `open-items.py` prints it beside each item, and `after::`, `--claim` and dispatch all use it. Re-dating, re-routing or closing an item leaves the id alone; **rewording it breaks every `after::` that names it.** So put a correction on a `→ <date> <who>: …` line under the item rather than editing the words. When the question itself has changed, reword it and repoint every `after::` naming the old id in the same edit.

## Starting an item: its framing is a claim

**An item's stated cost, its blockers and its options are claims, not a brief — check each against the code or live data before acting on it.** Whoever wrote the item framed it from what they knew then; the framing is the part most likely to be wrong, and the cheapest to check. When it is wrong, write the correction under the item (`→ <date> <who>: <what the check showed>`) **before** doing the work, so the next reader does not inherit the old framing.

**Write the predicate, not the count.** "Tag 43 tickets" is a claim about a list that moves; "tag every ticket in no active release" is a rule a run can measure. An item that states the rule lets whoever works it list the matches now, report the count found next to the count given, and act only on what the rule covers.

## Closing an item

**Say who verified it.** When a closure rests on something that happened outside the repo, name the verifier and what they checked. A commit, a green suite or a diff proves code was *written*; it never proves a behaviour was *confirmed*.

```
- [x] ✅ <description> [status:: done] [raised:: 2026-07-30] [completed:: 2026-07-31]
      → 2026-07-31 resolved: **<name> confirmed the flow end-to-end on a real device**
```

An unattributed closure is indistinguishable from an inferred one: the next reader, or the next agent, contests a correctly-closed item as unearned because the note records no verifier. Two rules follow, for everyone working in this vault — human or agent:

- **Never flip an item to `done` from repo evidence alone.** If the real status isn't known, ask the person who owns the work.
- **Never re-open or contest a closure just because the evidence isn't visible in the tree.** Off-repo verification is the norm; ask first.

**The PR that finishes an item closes it, in its own diff:** `- [x]`, `[status:: done] [completed:: <date>]`, and `→ <date> done: in this PR` under it. Merging is what makes the work done, and the person who merges is the confirmation the first rule asks for — so this is not a closure from repo evidence alone. A separate closing PR after the merge is paperwork the merge already settled. A PR that finishes only part of an item leaves it open and says what remains on a `→` line.

**An agent may close what it executed itself**, naming itself as verifier — that is attestation, not inference. It may not close anything that needs off-repo proof; that stays `open` and goes to a person, with what was done.

## Not to be confused with

- **A day note's task list** — a *view* of items owned elsewhere, never where an item is born. An item typed only in a day note has no owner, and leaves the ledger when the day note is merged away ([[sprint-note.runbook]]).
- **Deadline** — not a separate entity: a **Deadline is an open item with a `due::` date**. Don't keep deadlines as a parallel list with its own source of truth.
- **`owner::` vs `assignee::`** — `owner::` is the **note** the item lives in, inferred from the file path and used as the scanner's dedupe key. `assignee::` is the **person or agent** who must act next. An item is *owned by* a note and *assigned to* someone; neither defaults from the other.
- **Effort / project** — the *owner* of open items, not an item itself. The item is the tick-able line, the effort is its home.
- **Claim** — ephemeral, machine-local, never committed: *which session is on this item right now*. `assignee::` is durable and routes the item to a lane; a claim only keeps two sessions off the same item today. An item assigned to you and claimed by a sibling session is an ordinary state, not a contradiction.

## Decision — one source of truth per item

- **Context:** open items get re-typed as prose across day notes, so status drifts, items can't be ticked, and there's no single place to update one.
- **Decision:** one source of truth per item — the owning `[[effort]]`/`[[project]]` note (or a standing ops note for strays) — expressed as a task line with inline fields. The day note, the ledger and the live view are **views**.
- **Alternatives:** the day note owning the item (rejected — a long-lived item's status would live in an old, buried day note); a hand-maintained list of items (rejected — relies on discipline and drifts); the ledger owning strays (rejected — part source, part view).
- **Consequences:** every open item must be owned by *some* note. The schema must stay regex-clean, because two readers parse it.

## Decision — `assignee::`, and the lanes

- **Context:** a ledger that says what is open and when it is due, but never **who will move it**, cannot schedule anything once an agent can do real work unattended: an item an agent could have finished sits next to one waiting on a colleague, and both wait on somebody noticing them.
- **Decision:** one inline field, **`assignee::` — who must act next** — and the lanes derived from it.

  **Values.** `agent` is a reserved literal. **Any other name is a real person** — free text, so a wait on a named colleague stops living in prose. Absent means **unrouted**, its own lane: absence is *never* read as `agent`, because an agent must never infer it may start work nobody delegated. A `<…>` placeholder nobody filled in reads as absent too.

  **Whose lane is *yours* follows the person at the keyboard.** `open-items.py --lane` takes their git email and looks it up in `assignees.people` in `aios.config.toml` (`"<email>" = "<handle>"` under `[assignees.people]`); a person who is not mapped sees only the unrouted items. A vault that maps nobody is one person's, and *yours* is the owner's — `assignees.self`. `--claim`, `--dispatch` and the ledger run's claim sweep read it the same way. The ledger table is always computed as the owner, so it reads the same whoever regenerates it.

  | condition | lane | behaviour |
  |---|---|---|
  | `status:: blocked` + a person | that person's | surfaced when `due::` is ripe |
  | `status:: blocked` + `agent` or absent | the owner's (`assignees.self`); unrouted when no owner is set | surfaced when ripe |
  | `open` + `agent` | agent | picked up unattended **once ready** — a future `due::` parks it |
  | `open` + *your handle* | yours | surfaced when ripe |
  | `open` + another name | other | silent unless asked for |
  | `open` + absent | unrouted | surfaced every session until routed |

  `blocked` outranks the lane because unblocking is a human act, and now a named one.

- **A wait you intend to chase stays yours.** `assignee::` is *who acts next in your world*, not who owes the answer. Blocked on a colleague and chasing it → your own handle plus `[status:: blocked]`, with their name in the description. Their name in `assignee::` means genuinely handed over, and silent. The distinction is **delegation, not who is typing**.
- **`due::` is the ask-again date, for every lane.** Two predicates fall out of it, deliberately different. An item is **ripe** — a disposition is owed from a person — when it is overdue, due today, or unrouted, so an *undated* item is never ripe and the session digest stays short. An agent item is **ready** — it may be picked up — when its `after::` items are done and it has no `due::` or the date has arrived, so an *undated* item is ready at once. An **unreadable** `due::` (`[due:: 2026-10-32]`) is ripe *and* not ready: shown to a person so it gets fixed, refused for unattended work so a typo can never authorise it. It is also printed as a `⚠️` line in every lane.
- **Deferring writes back, with a reason.** A surfaced item pushed out gets a new `due::` *and* a `→ <date> deferred: <reason>` line. The reason is mandatory: a silent date-push is how an item rots, and the stack of deferral lines is the only evidence that tells a well-judged wait from avoidance.
- **Order is derived, never declared.** Blocked-and-ripe → overdue → due soonest → oldest `raised::`.
- **Surfacing.** The `SessionStart` hook (`.claude/hooks/open-items-lane.py`) runs `open-items.py --lane` and injects the **ripe** digest only — a prompt that fires on every item every session becomes wallpaper. A **planning-intent opener** ("what should we do today") expands to the *whole* lane: `--lane --all`.
- **Who works the agent lane is the project's choice.** chiron ships the lane (`--lane agent --json`) but no queue that runs it. A project that adds one decides its own gates, such as requiring a ticket before code.
- **Alternatives:** redefining `owner::` as the person (rejected — rewrites the scanner for a naming preference). A strict `agent|me|other` enum (rejected — throws away *who* you are waiting on, which returns as prose). A `waiting-on::` field (rejected — two fields naming people). A `priority::` field (rejected — no reason to exist, unlike `assignee::`). An `ask-again::` field (rejected — `due::` already serves). A `status:: review` for agent-finished work (rejected — ripples into every view for granularity nobody needs). An instruction-file rule with no hook (rejected — advisory, and you never learn which sessions skipped it).
- **Consequences:** an unrouted lane appears in every view and nags until cleared — deliberately, it is the triage signal. `owner::` and `assignee::` sit side by side and both sound like ownership; the "Not to be confused with" entry is what keeps them apart.

## Claims, the frontier and dispatch

- **A claim** marks that a session has taken an item today: `open-items.py --claim <id>`. It is machine-local (under `~/.claude/`, keyed by the main checkout so its worktrees share it), uncommitted, and expires at the end of the day; `--release <id>` hands it back earlier, and every ledger run sweeps claims whose item has closed or left the lane. A claimed item drops out of the digest and the frontier. **A claim is machine-local**: a second claim from another branch on this machine is refused (`--release` first), but another machine cannot see it, so re-read the frontier at claim time, never from a list taken earlier in the session.
- **The frontier** of an effort is what can be taken next: its open items whose `after::` and `blocked-by::` are done and that nobody has claimed (`--frontier <effort>`). `--flow <effort>` draws the effort's items as a task flow, from the `after::` and `blocked-by::` edges.
- **Dispatch** (`--dispatch <effort>`) says where each frontier item goes when handed off: a `research` item to a researcher agent, a person's typed item to an agent session of its own (which claims it first), an `agent` task to the agent lane, a colleague's item nowhere. *Yours* is whoever runs it, read as `--lane` reads it, so each person dispatches their own items. It reads the vault **as merged** on `origin/<baseBranch>` (`--ref` to read another), because that is where a new session starts — an item written in an unmerged branch dispatches once its PR has merged.

## Decision — the ledger table is generated, not committed

- **Context:** a generated table committed to git conflicts between PRs constantly. Its `As of` date and `Age (d)` column change every day on every row, so any regeneration on a new day rewrites it, and its counts conflict on every raise or close. Not every host runs a custom merge driver, so git config cannot resolve it.
- **Decision:** `open-items.py` writes the full table — deduplicated, every lane, owner links, age — to **`open-items.local.md`, gitignored**, at the vault root, so its links resolve in Obsidian; its `As of` line says how stale it is. The committed **`open-items.md` is hand-written**: the Dataview live view and a pointer to the scanner, so it changes only when someone edits it. No tool writes it.
- **Machines read the scanner, not the table.** Anything that wants item data — the session hook, an agent queue, a dashboard — calls `open-items.py --lane --json` (or `--frontier`, `--dispatch` with `--json`). Nothing parses the rendered table.
- **Alternatives:** a committed table with the volatile columns stripped (rejected — rows are due-sorted, so two PRs raising items near the same date still collide); a merge driver (rejected — not every host runs one); stdout only (rejected — loses the clickable owner column); no table (rejected — Dataview does not deduplicate a mirrored item and has no age or assignee column).
- **Consequences:** an item's change is read in its owning note's diff, never in a ledger diff. A runbook or check that greps or commits the table reads `open-items.local.md` after a fresh run instead.

**Sources:** `aiOS/tools/aios/vault/open_items/`, `aiOS/aios.config.toml`, `.claude/hooks/open-items-lane.py`, `aiOS/templates/day-note.template.md`.
