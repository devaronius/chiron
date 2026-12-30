---
name: wayfinder
description: Wayfinding — record the fog between an effort and its destination as typed open items, and work them until the way is clear. Use when a design read, grilling or research surfaces decisions this session cannot answer; when work is too big for one session; or to refine a Feature into User Stories.
---

> **Project notes.** When `local/notes.md` exists beside this file, read it before acting. It holds this project's own names, examples and additions, and where it is more specific it wins.

> **Paths.** `aiOS/` sits at the **repo root**, so a command below runs from there. The notes sit in the **vault** — that same root, or the directory named by `vaultDir` in `aiOS/aios.config.toml` (`docs/` by default); a path like `vault/…` is relative to it.

An effort has a **destination**, and between here and there lies **fog**: decisions you can tell are coming but cannot answer yet. Wayfinding finds the way rather than charging at the destination. Each open decision is a **fog question**, kept as an open item ([[open_item]], `vault/atlas/concepts/open_item.md`) in the effort's own note, and worked one at a time until nothing is left to decide before someone builds.

**Plan, don't do.** The output is decisions, and the effort is done when the way is clear. The pull to start building is the signal you have reached the edge of the fog: hand off.

**Surveying** is the branch where the destination is a set of User Stories for a Feature. Read [backbone.md](backbone.md) when you take it.

## A fog question

An open item in the effort note's `## Open items`, carrying more fields than an ordinary one:

```markdown
- [ ] Which screen does a user with no saved session land on after a cold start? [title:: Landing screen, no session] [needs:: grill] [after:: 3f9a01c2] [status:: open] [assignee:: alex] [raised:: 2026-10-29]
```

- **`needs::`** is the type, and decides how the item is worked:

  | `needs::` | Worked by | How |
  |---|---|---|
  | `grill` | a person, in the room | `/grill-with-docs`, or the `grilling` skill with what settles written down through `vault-modeling`; one question at a time. **The default type.** |
  | `research` | an agent, in its own session | see [Research and review](#research-and-review). Always paired with a `review`, and assigned to the person who will dispatch it, never `agent`: an agent lane would run it without its review |
  | `review` | a person with the agent (attended) | routes a research finding into the effort through [propagation](#propagation). It creates questions and answers none |
  | `prototype` | a person | the cheapest artifact that raises fidelity: a throwaway screen on a scratch route, a data-shape sketch, a paper flow |
  | `plan` | an agent writes it, a person approves it | how a build will go, written into the effort note before it starts. Assigned to the person who approves it, never `agent`: dispatch hands it to a new agent session, which writes the plan as indented bullet lines directly under the item and ends by setting it to `[status:: blocked]` on that person, dated today, and releases its claim, so it reaches their digest and is not dispatched again before they approve. The build names the plan in `after::` and stays off the frontier until the plan is done **and** carries `→ <date> approved: <person>` among those indented lines, written by that person as they mark it done. A blank line, an unindented heading or a checkbox ends the item, and an approval after it is not read. A plan marked done without that line holds its build, the task flow draws it blocked, and the ledger run prints it as a `⚠️` line |
  | `task` | a person or `agent` | manual work that must happen before a decision can be made: provisioning access, moving data so its shape can be seen. An `agent` task that changes code follows the project's rule for agent work (a ticket first, if it has one) |

  A question only someone outside the room can answer has no type: it is `[status:: blocked]` with their handle as `assignee::`.
- **`after::`** names, by its 8-hex id, an item this one waits on; repeat it for several. The id is what `open-items.py` prints beside the item. An item is on the **frontier** when it is open, every `after::` is done, every `blocked-by::` ticket is carried by vault items that are done, every `blocked-by::` effort has shipped, and nobody has claimed it.
- **`blocked-by::`** names a ticket (`#NNNNN`), or a whole effort on another map as `[[effort]]` when its work has no ticket yet. Never leave a blocker on another map as a `→` prose line: the task flow and the queue read only the field. The effort is done once its note says `status: shipped`, and both maps draw the edge.
- **`title::`**: 3 to 6 words, the label the task flow draws. Write it when you type the question.
- **`step::`**: the backbone step the question holds up, when surveying.
- **`flow::`** and **`release::`**: on a story, never on a question. See [Hand off to the build](#hand-off-to-the-build).

**An id is a hash of the description, so rewording an item breaks every `after::` that names it.** Put a correction on a `→ <date> <who>: …` line under the item instead; it leaves the id alone. When the question itself has changed, reword it and repoint every `after::` naming the old id in the same edit. A dangling `after::` holds its item off the frontier, and the ledger run (`python3 aiOS/tools/vault/open-items.py`) prints it as a `⚠️` line.

**`assignee::` follows the project's routing rule** ([[open_item]], and the instruction file where it says more): ask who takes an item **before writing it**, and write it unrouted only on the human's explicit "leave it unrouted". `agent` is a valid assignee only where the project lets an agent take work unattended. **Your own handle must be known to the tools**: `assignees.self` in `aiOS/aios.config.toml` while `assignees.people` maps nobody; once it maps anyone, your git email must be mapped there too — the owner's included. Otherwise an item assigned to you reads as a colleague's: `--claim` refuses it and `--dispatch` skips it.

**Fog question or fog?** The test is whether you can state the question sharply now, not whether you can answer it. What you cannot yet phrase stays prose in `## Not yet specified`. Do not pre-slice it into item-sized pieces: one patch may become several questions, or none.

**Out of scope** is work beyond the destination. It is not fog, and it never becomes a fog question in this effort.

## Chart

Run this when the user brings a loose idea, or when fog surfaces mid-session.

1. **Name the destination** by grilling (`grill` row above). The destination fixes the scope, so settle it first.
2. **Map the fog breadth-first**: grill across the whole space, not deep on one thread, until you have the open decisions and the first steps takeable now. **If no fog surfaces**, the way is already clear: say so and stop.
3. **Open the effort note**: the one in `vault/efforts/works/` that owns this effort, or a new one from [effort-note.template.md](effort-note.template.md). Add the sections it lacks. For a Feature, read [backbone.md](backbone.md) and write the `## Backbone` now.
4. **Write every fog question you can state** under `## Open items`, typed and routed. Pair each `research` with a `review`: the review's `after::` names the research, and whatever the findings feed names the review. Everything you cannot state yet goes to `## Not yet specified`.
5. **Draw the task flow**: `python3 aiOS/tools/vault/open-items.py --flow <effort> --write`, then write your observations below it.
6. **Stop.** Charting resolves nothing. Once the charting has merged, offer to [dispatch](#dispatch) the frontier.

Charting is done when `python3 aiOS/tools/vault/open-items.py` prints no `⚠️` line for this effort and every fog question carries `needs::` and either `assignee::` or the human's explicit "leave it unrouted".

## Work through

Run this when the user names an effort (its note's basename). Given none, ask which: never guess.

1. **Load** the effort note and `open-items.py --frontier <effort>`. To watch the task flow live in an editor's side panel, run `open-items.py --panel <id>` after claiming: it serves the item's task flow and prints the URL only when it started a new server. Do not start a second `--serve` for the same effort; it only stacks a second tab. To see an effort's map on request, `open-items.py --show <effort>` prints its URL, serving it first if nothing does.
2. **Choose the item**: the one the user named, otherwise the first on the frontier in your lane: assigned to you, or unrouted. A colleague's item is theirs to take, and an `agent` item belongs to whatever runs the agent lane. **Claim it before any work** with `open-items.py --claim <id>`. A claim is machine-local: it hides the item from the frontier and the digest until the end of the day, and refuses a second claim from another branch on this machine, but a session on another machine cannot see it. So re-read the frontier at claim time, never from a list taken earlier in the session.
3. **Check its framing** against the code before you act on it. Write a wrong cost, blocker or option as a `→` line under the item first.
4. **Resolve it** as its `needs::` row says.
5. **Record the answer.** Tick the item, set `[status:: done]` and `[completed:: <date>]`, and add `→ <date> resolved (<who decided>): <gist>` under it. An answer longer than its gist goes in the note's `## Decisions` (context, decision, alternatives). A decision about a concept rather than this effort also gets a Decision block in that concept's note (`vault-modeling`).
6. **Propagate**: work the table below.
7. **Redraw**: `open-items.py --flow <effort> --write`, then revisit the observations. A resolution usually changes what the shape shows. Then run `python3 aiOS/tools/vault/open-items.py` to rebuild the ledger. If the frontier grew, offer to [dispatch](#dispatch) it.
8. **When no fog question under `## Open items` is still open or blocked**, the way is clear. An empty frontier is not enough: a claimed item, or one held by a dangling edge, leaves it empty too. Check the destination's done-test: for surveying, `open-items.py --coverage <effort>` exits 0. Then [hand off](#hand-off-to-the-build).

### Hand off to the build

1. **Slice and confirm.** Propose the stories, each with its size and the stories it waits on, and wait for the human's yes. Then create them in the project's tracker, one confirmation for the batch.
2. **One open item per story**, in the effort note: the deliverable, with the paths it touches; `Tracked as [#NNNNN]`; `[title:: …]`; `[needs:: task]`; the assignee the human chose (`agent` where the project lets an agent build it); an `[after:: <id>]` for **every fog question that decided it**; and `[blocked-by:: #NNNNN]` for each story it waits on, on this map or another, or `[blocked-by:: [[effort]]]` for an effort whose story does not exist yet. A story that changes the app also names the recorded flow it belongs to, `[flow:: <name>]`: the same name on every story of that flow, and the field repeated on a story that serves two. A ticket blocker counts as done once the vault items carrying it are done, an effort once its note says `status: shipped`.
   ```markdown
   - [ ] Add the terms reader page to the legal package, exported from its index. Tracked as [#5092](…). [title:: Terms reader page] [needs:: task] [after:: f044de30] [assignee:: agent] [blocked-by:: #5090] [status:: open] [raised:: 2026-11-25]
   ```
   The `after::` edges are what hang the story off its decisions. Without one the task flow draws it as a root, as if no grill came before it. Redraw (`open-items.py --flow <effort> --write`) and run the ledger: it prints a `⚠️` line for a ticketed story with neither `after::` nor `blocked-by::`.
3. **Split every human act into its own item**, assigned to that human and blocked by the story it follows: a console setting, a check on a device or a build, anything the project keeps out of agent work. Route the work to its builder and the human part to the person. Never route a whole story to a person for one step of it.
4. **Mark the release points**, when an orchestrator builds the effort on its own branch ([orchestrator](/aiOS/runbooks/orchestrator.runbook.md)). A PR from the effort branch carries everything on it, so the effort can only go to the base branch at a moment when nothing is half done. Order the stories (`after::`, `blocked-by::`) so that such a moment comes, and put `[release:: <name>]` on the story that completes it. The last story always has one.
5. **Commit the items in the handoff PR.** They reach the agent lane and the digests when it merges into the base branch. For an orchestrator the branch matters, because it reads the map from the effort branch once there is one:
   - **The first handoff** goes into the base branch and marks the note `[branch:: effort/<slug>]`. Once it has merged, start that branch from it with a commit of its own and push it ([[open_item]], *An effort on its own branch*).
   - **Every later one** goes into the effort branch.
6. **Get the owner's `go`**, when an orchestrator builds the effort. Once the handoff PR has merged and the effort branch exists: `git fetch origin`, then `python3 aiOS/tools/vault/open-items.py --build <effort>`. It prints every story in build order, with what it waits on, its flow and the release points. Beside it, name each story you find **risky** (hard to undo, or touching stored data, sign-in or several packages) and propose a `plan` item it waits on, which the owner approves first. One `go` covers the list, and the orchestrator builds only what the list named.

   Done when every `⚠️` line the list prints is put right or accepted by the owner, every story that changes the app shows its flow, and the owner has said `go` or what to change.

### How many items a session resolves

**The limit follows who decides.** When a human decides (`grill`, `prototype`, `review`, a `plan`'s approval), resolve as many as the sitting holds: the agent facilitates and scribes. When the agent reasons to the answer alone, resolve one per session, because a decision made after 80k tokens of unrelated context is worse than one made fresh. An agent never answers a `grill` item itself.

### Propagation

Unordered, and most rows will not apply to one resolution. Each is a place a decision leaves something false behind. A `review` item's answer reports a disposition for every row: *done*, with what changed, or *not applicable*, with why.

| The answer… | Do |
|---|---|
| surfaced a decision you can now state sharply | add the fog question, with `→ <date> carved out of <id>` under it |
| made a patch of fog specifiable | write it as a fog question, and clear that patch from `## Not yet specified` |
| turned up real work past the destination | file it outside this effort (an open item in its own note, or the tracker), and add one line in `## Out of scope` |
| showed an existing item sits past the destination | close it with `→ <date> scoped out: <why>` and add one line in `## Out of scope` |
| invalidated part of an open item | add a `→` correction under it; reword it only if the question itself changed, repointing its `after::` edges |
| proved `## What this is` wrong | rewrite the claim so it is true, and add a dated line saying what it said and what rested on it |
| produced detail too long for a gist | put it in `## Specification` |
| made a slice committable (surveying) | graduate it ([backbone.md](backbone.md)) |

**The carve-out row is the one that gets skipped**: it is the only row that needs something invented rather than edited. Check it first, against the answer rather than against the item list.

## Dispatch

Hand the frontier off so items are worked in parallel, each in a context of its own. Offer it; dispatch only what the human confirms, and that confirmation is their ask for the agents and sessions it starts.

1. **List the routes**: `git fetch origin <baseBranch>`, then `python3 aiOS/tools/vault/open-items.py --dispatch <effort>`. It reads `origin/<baseBranch>` (`baseBranch` in `aios.config.toml`), because that is where a researcher reads its item and where a new session starts: **items charted in this session dispatch only once their PR has merged.** Show the list; an item marked `(unrouted)` gets its assignee before it goes.
2. **`researcher`**: `--claim <id>` yourself, then start the `researcher` agent in the background with the item id and the note path and slug the list gives. You claim it because you are present; an agent that claimed and then died would leave the claim with nobody behind it.
3. **`thread`**: one new agent session per item, with the prompt from `--dispatch --json`. The session claims the item itself. Where the harness cannot start one, give the human the prompts.
4. **`queue`** and **`skip`** need nothing: the agent lane runs its own tasks and untyped items, and a colleague's item is theirs. **`untyped`**: give it `needs::` first; **`misrouted`**: an item assigned to `agent` that only a person or a researcher can work, so reassign it. Then list again.

Dispatch is done when every confirmed `researcher` item is claimed with its agent running, and every confirmed `thread` item has its session. Re-running it is safe: a claimed item is off the frontier.

## Research and review

A `research` item is worked by an agent whose context nobody reads, so its findings arrive **unjudged**. The paired `review` is where judgement first meets them, and it is never worked in the session that produced the findings or the one that charted them.

The researcher writes its findings to one vault note on a `research/` branch and opens a PR: **the PR is the human gate.** It marks its own item done and appends `→ <date> findings: [[note]]` under the review item. It never rewords the review item, because a reword would orphan every `after::` pointing at it. Findings carry quotes and paths, not a précis: whoever reads them cannot go back to the agent.

A `research` item is handed to the `researcher` agent through [Dispatch](#dispatch). It publishes through `aiOS/tools/vault/research.py`, which makes both item edits — once the project has done two things: named `research.py` in `agents.researcher.scripts` (the researcher's hook refuses it otherwise) and joined a tracker by defining `publish` in `local/research_publish.py` beside that script (`publish` exits 1 until then). Until both are done, give the researcher the publish command yourself when you dispatch it, and make the two item edits when you merge its PR.

## Where things live

The effort note is the whole record. **The tracker only receives outputs:**

- **Stories** are created in the tracker, linked from the note's backbone or `## Decisions`.
- **An ask another team must schedule** (a backend contract, a design export, a legal review) is promoted to a work item on their board. The fog question becomes `[status:: blocked]` with that work item's assignee, a `→` line links the work item, and the ledger is rerun. A question someone answers in a sentence is never promoted.
- **A referral** (`efforts/referrals/`) carrying a promoted ask travels as a PDF built with `pdf-builder`. With no work item, it goes by hand, and the item gains `→ <date> sent as PDF`.

**Reconcile the wiki before the PR** with `vault-wiki-sync`: a note this session changed reads as drift to `wiki-sync.py` and `vault-lint.py` until its wiki note is compiled.
