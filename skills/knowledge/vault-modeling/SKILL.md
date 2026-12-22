---
name: vault-modeling
description: Build and sharpen a project's vault. Use when the user wants to pin down domain terminology or a ubiquitous language, record an architectural decision, or when another skill needs to maintain the vault.
---

# Vault Modeling

> **Project notes.** When `local/notes.md` exists beside this file, read it before acting. It holds this project's own names, examples and additions, and where it is more specific it wins.

> **Paths.** `aiOS/` sits at the **repo root**, so a command below runs from there. The notes sit in the **vault** — that same root, or the directory named by `vaultDir` in `aiOS/aios.config.toml` (`docs/` by default); a path like `vault/…` is relative to it. The scripts resolve their own locations, so any working directory works.

Actively build and sharpen the project wiki as you design. This is the *active* discipline — challenging terms, inventing edge-case scenarios, and writing the glossary and decisions down the moment they crystallise. (Merely *reading* the wiki for vocabulary is not this skill — that's a one-line habit any skill can do. This skill is for when you're changing the vault, not just consuming it.)

**Where things land** (the source of truth is `vault/`, never `wiki/` — that's compiled output):

- **A domain term / ubiquitous-language concept** → a concept note at `vault/atlas/concepts/<concept>.md`, one note per concept, built from the [concept template](../../../aiOS/templates/concept.template.md) (set `kind:` to `domain` or `behaviour`; `vault-health` reports a concept note without one). A concept note may define several tightly-related sub-terms via `**bold lead-ins**` and its `aliases:` frontmatter (don't shatter a cohesive concept into one-note-per-tiny-term).
- **A decision** → *no separate ADR folder.* If it's durable and about a concept, put a **Decision block** in that concept note. If it's point-in-time and project-scoped, put it in the driving effort note (`vault/efforts/works/<work>.md`). Ask yourself: "is this about a concept, or about an effort?"
- **A backend API contract** → two paired artifacts: a raw Swagger clipping at `vault/atlas/apis/<name>_api.md` and a compiled entity note at `wiki/entities/<name>-api.md` that indexes it. Follow the [API note runbook](../../../aiOS/runbooks/api-note.runbook.md).

> Concept-shaped docs may still live in `atlas/documents/` (mid-migration) or fan out into a hub doc there. So **search both `atlas/concepts/` and `atlas/documents/`** before deciding a term is undocumented.

## Before you write or challenge: look it up

`wiki-sync` keys sources by basename, so a concept note's basename must be **unique across the whole vault**. And you can only challenge or extend the glossary if you've actually loaded it. So, before creating a concept note or contradicting a term:

1. Search the catalog: `python3 aiOS/tools/wiki/wiki-find.py '<term>'` matches the term (a case-insensitive regex) against each row's `id` / `title` / `aliases` / `desc` in `wiki/wiki.catalog.jsonl`; an alias that is a code identifier matches only whole, so search `DashboardPaneModel`, not part of it.
2. Grep the source `aliases:` frontmatter (the catalog's aliases may be backfilled lazily, so go to source too):
   ```bash
   grep -rin "aliasyouareabout" vault/atlas/concepts vault/atlas/documents
   ```
3. **If it already exists, update or challenge that note — never create a duplicate.** If it doesn't, create a new concept note from the template.

## During the session

### Challenge against the glossary
When the user uses a term that conflicts with the existing language in the wiki, call it out immediately. "Your glossary defines 'cancellation' as X, but you seem to mean Y — which is it?"

### Sharpen fuzzy language
When the user uses vague or overloaded terms, propose a precise canonical term. "You're saying 'account' — do you mean the Customer or the User? Those are different things." Capture the winner as the concept's title; capture the rejected/alternate spellings as `aliases:` so the next lookup finds it.

### Discuss concrete scenarios
When domain relationships are being discussed, stress-test them with specific scenarios. Invent scenarios that probe edge cases and force the user to be precise about the boundaries between concepts. What survives becomes the **"Not to be confused with"** section.

### Cross-reference with code
When the user states how something works, check whether the code agrees. If you find a contradiction, surface it: "Your code cancels entire Orders, but you just said partial cancellation is possible — which is right?" If it can't be resolved on the spot, record it in the concept note's **open-questions `>` callout** — the code is the final authority.

### Update the vault inline
When a term or decision resolves, write it into the right note **right there** — don't batch. Use the [concept template](../../../aiOS/templates/concept.template.md); its required-when-applicable sections ("Not to be confused with", open-questions callout) are the sharpening — don't drop them when they apply. Fill `sources:` (code paths, chat links, URLs) so the compiled wiki stays traceable.

## Closing a completed effort

When an `efforts/works/<work>.md` finishes, redistribute its knowledge so the durable facts live where readers look and the log becomes history:

1. **Migrate the end-state into the concept/entity notes.** The durable "how it works now" belongs in the `concept`/`entity` note (rewrite the stale parts to the shipped reality); the effort note keeps the *journey* — including the dead-ends and reversals, which are the lessons. Add a durable **Decision block** to the concept for any architectural choice that outlives the effort.
2. **Mark the effort's status** (e.g. `✅ COMPLETE & verified (<date>)`) at the top and point to the concept/entity note as the source of truth. Keep the superseded sections below, clearly tagged as history — don't delete the reasoning.
3. **Promote surviving follow-ups to real trackers.** Genuine forward work (deferred phases, pending verification, rollout) belongs in an owning note that outlives the effort — a `project` note for standing items, or the concept. Don't leave live work buried in a note you're marking Done. When this means creating or closing open items, follow the [[open_item]] conventions — that note owns the schema; don't reinvent it here.

Once `vault-health` reports `[INFO] RETIRE` for a shipped effort, distil it into atlas and stub it: [retire-effort.md](retire-effort.md).

## At the end of the session
Call the `vault-wiki-sync` skill to compile your new/changed `vault/` sources into `wiki/` and update the catalog.
