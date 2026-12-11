---
name: vault-research-capture
description: Validate and place a new note before it enters the vault — frontmatter, resolvable links, unique basename, and the right folder in the vault taxonomy. Use when creating any new vault note, or when unsure where content belongs.
---

# Research Capture

> **Project notes.** When `local/notes.md` exists beside this file, read it before acting. It holds this project's own names, examples and additions, and where it is more specific it wins.

> **Paths.** `aiOS/` sits at the **repo root**, so a command below runs from there. The notes sit in the **vault** — that same root, or the directory named by `vaultDir` in `aiOS/aios.config.toml` (`docs/` by default); a path like `vault/…` is relative to it. The scripts resolve their own locations, so any working directory works.

Get a new note into the vault correctly the first time: valid frontmatter, links that resolve, a unique basename, and the right folder.

## The script

Three subcommands (note: these are **subcommands**, not flags):

```bash
python3 aiOS/tools/vault/research-capture.py check   <path-to-note.md>
python3 aiOS/tools/vault/research-capture.py suggest "<content to place>"
python3 aiOS/tools/vault/research-capture.py exists  "<term>"
```

### 1. `exists` — before you write anything

```bash
python3 aiOS/tools/vault/research-capture.py exists "retry budget"
```

Matches basename, first heading and `aliases:` across the vault. The vault's rule is one concept per note with a unique basename — wikilinks resolve *by basename*, so a duplicate silently breaks link resolution. If something already covers the term, **extend that note** instead.

### 2. `suggest` — where does it belong?

```bash
python3 aiOS/tools/vault/research-capture.py suggest "the order response gained a required deliveryWindow field"
```

Scores the vault's taxonomy and prints the ranked folders. The vocabulary is the `TAXONOMY` table in `aios/vault/research_capture.py`, extended (never replaced) by the project's own terms in `captureKeywords` in `aios.config.toml`; the human version is the [vault-map](../../../aiOS/maps/vault-map.md)'s *Which atlas folder does this go in?*

Treat the score as a hint. If content spans two folders, that usually means it should be **two single-purpose notes** — `wiki-sync` mines by heading, so a mixed note compiles badly.

### 3. `check` — is the note ready?

```bash
python3 aiOS/tools/vault/research-capture.py check vault/atlas/concepts/foo.md
```

Verifies:
- **Frontmatter for the note's flavour** — standard notes need `up`/`related`/`created`; `atlas/apis/` clippings need `title`/`source`/`created`
- **A `kind:` the folder allows** — `domain` or `behaviour` in `atlas/concepts/`; `external`, `process`, `stakeholder-reference` or `backend-request` in `atlas/documents/`
- **An `author:`** on a `calendar/research/` note
- **Wikilinks resolve** anywhere in the vault (so the briefing note and compiled `wiki/` notes count as valid targets)
- **Basename is unique** against every other vault note
- **Body has substance** (≥50 chars)

Exit `1` while any of these fails, `0` once the note is ready.

## Note structure

Start from `aiOS/templates/concept.template.md` (or `api-note.template.md` for a clipping). The template carries the frontmatter and skeleton, including `kind:` (`domain` or `behaviour`), which `check` requires on a concept note.

Two conventions worth stating because they are easy to get wrong:

- **`sources:` is mandatory in spirit** — every figure, decision and deadline traces to a source. `vault-note-review` flags a note that asserts versions, tickets, commits or dates while `sources:` is empty.
- **A source is a pointer, not a sentence.** One entry = one locator (a URL, `commit <sha> — <subject>`, `[[note]]`, a work-item id, a chat id + date, a command). Keep just enough label to know which thing it is. Do **not** narrate *how* you obtained it, *when you re-checked it*, *what it proved*, or *what was wrong before* — that belongs in the note body, not in `sources:`. A reader scans this list to go look something up; prose makes it unscannable and quietly turns the frontmatter into a changelog.

  ```yaml
  # good
  sources:
    - "commit 0c306c28 — feat(45428): autocomplete carrier ui added"
    - "[[open_item]]"
  # bad — narration, not a locator
  sources:
    - "commit 0c306c28 (16:12) — feat(45428) (87 files: 17 code + the atlas push); confirmed 2026-07-30 via git log after the local branch was found to be behind"
  ```
- **A "Not to be confused with" section earns its place** whenever a name collides. When a vault ends up with three different things called some variant of *order type*, that section is what stops a later reader conflating them.

## After capture

1. Wire `up:`/`related:` so the note isn't an orphan (`vault-health` will flag it if it is).
2. Run the **`vault-wiki-sync`** skill to compile it into `wiki/`.
3. If the note resolves an open item, flip that item in its **owning** note and re-run `open-items.py`.

## When to use

- Creating any new vault note
- Unsure which folder content belongs in
- Before writing a concept, to avoid duplicating an existing one
