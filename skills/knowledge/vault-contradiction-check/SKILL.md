---
name: vault-contradiction-check
description: Find where the vault disagrees with itself or with the code — conflicting open-item statuses, deadline dates, stale frontmatter, API fields claimed but absent from the spec, and wiki endpoint methods that disagree with their clipping. Use after editing several notes, before relying on the vault, or on a 'check for contradictions' trigger.
---

# Contradiction Check

> **Project notes.** When `local/notes.md` exists beside this file, read it before acting. It holds this project's own names, examples and additions, and where it is more specific it wins.

> **Paths.** `aiOS/` sits at the **repo root**, so a command below runs from there. The notes sit in the **vault** — that same root, or the directory named by `vaultDir` in `aiOS/aios.config.toml` (`docs/` by default); a path like `vault/…` is relative to it. The scripts resolve their own locations, so any working directory works.

Where the vault contradicts **itself** or the **code**. Complements `vault-health` (structure): this one is about notes that are all well-formed and present, but disagree.

## The script

```bash
python3 aiOS/tools/vault/contradiction-check.py
python3 aiOS/tools/vault/contradiction-check.py --json
python3 aiOS/tools/vault/contradiction-check.py --only status,deadline
python3 aiOS/tools/vault/contradiction-check.py --only stale --changed-since [REF]
```

The last form is a PR gate: the `stale` detector over only the vault and compiled wiki notes the branch changed, so it starts green over a backlog the full run still owes. `REF` defaults to `origin/<baseBranch>` (`aios.config.toml`). Exit codes: `0` clean, `1` contradictions found, `2` `--changed-since` could not diff against `REF` (a shallow clone has no base ref).

## The five detectors

| Detector | Severity | What it finds |
|---|---|---|
| `status` | critical | The same `[[open_item]]` carrying different `[status::]` in different notes, or a checkbox disagreeing with its own `[status::]` |
| `deadline` | critical | A prose date that disagrees with the `[due::]` for the same commitment, or one commitment with two different `[due::]` values |
| `stale` | warning | Frontmatter `updated:` ≥2 days behind the last commit that **modified** the file (a commit that only bumps `updated:` is not a modification) |
| `contract` | warning | A field attributed to a swagger schema that the schema doesn't declare — **heuristic** |
| `method` | critical | A `` `METHOD /path` `` in `wiki/` whose path an `atlas/apis/` clipping lists under other methods only |

Each detector exists because this vault has actually suffered that failure:

- **`status`** — on 2026-07-28 the *"Finish the docking status UI"* item stayed `open` in the 07-23 day note after the work shipped in `a7318e203`. Two such conflicts had to be reconciled by hand.
- **`deadline`** — `2026-07-31` is restated as prose in 16 notes. One copy drifting is the realistic failure, not a `due::` typo.
- **`contract`** — the 07-28 note records correcting exactly this: the entity note claimed `dockCodes` and `externalOrderId`, neither of which exists in the spec.
- **`method`** — a compiled API note said `GET` for a paginated list endpoint the clipping lists as `POST`, from its first compile until a live lookup answered wrong.

## Tuning you must not undo

Three deliberate constraints keep this from becoming noise. Loosening any of them re-introduces a specific, measured failure:

1. **`stale` counts modifications only** (`git log --diff-filter=M`). This repo squash-merges — `a7318e203` *added* ~40 vault notes in one commit. Counting an add as "last touched" made 28 notes look stale when nothing had been edited; 94 of 123 notes have no modify-commit at all.
2. **`deadline` skips any line that already states the correct date.** Deadline summary lines legitimately name several dates ("security review 07-30 and the release 07-31"); flagging the other one produced 25 false positives, every single finding.
3. **`contract` skips tokens near negation markers** ("no such field", "Corrected", "absent from"). A note that *documents* a correction mentions the bad field name by necessity — that's the vault being right, not wrong. It also skips an enum member the same clause calls the client's own name ("client-only", "client name", plus any phrase in `clientOnlyMarkers`), and any word in `codeVocabulary`.

## Explicitly not detected

Generic "do X" vs "don't do X" conflicting advice. A regex can't judge it. That's the analytical pass below.

## The analytical pass

After the script, check what it structurally cannot:

- **Decision reversals** — a decision recorded one way in a day note and another in a concept note. `wiki-sync` mines day notes into concepts, so a reversal leaves both versions alive.
- **Code vs note** — does an `efforts/works/` note still describe reality? The code is the final authority.
- **Superseded scope** — an item narrowed in practice but still worded broadly (the kind of thing that ages in the ledger looking bigger than it is).

## Resolving findings

1. Fix it in the **owning note** — flip `[status::]`, correct the date. Keep the original text and append `→ superseded/resolved <date>: …` so the history survives.
2. Re-run `python3 aiOS/tools/vault/open-items.py --today <today>` so the ledger clears.
3. **Fix an item in its owning note, never in the ledger** — `open-items.local.md` is generated from the owning notes and rewritten on every run.

## When to use

- After editing several notes, especially day notes that carry items forward
- Before trusting the vault for a decision
- After a squash-merge brings a branch's notes in
- On "check for contradictions" or `/contradiction-check`

## Limitations

- `contract` is heuristic — the claim side is prose, so treat hits as "go look", not proof.
- `stale` can't see edits that were never committed.
- `method` compares only paths a clipping's endpoint table lists, ignoring case and a query string. A claim naming its service (`/orders/api/...`) is held to that service's clipping (`orders_api`) alone; an unprefixed claim accepts a method any clipping lists for the path. An endpoint no table carries is never checked.
- A `CLEAN` result means *these five detectors* found nothing, not that the vault is consistent. The detectors are verified to fire on synthetic conflicts, so clean is meaningful — but it is not the same as correct.
