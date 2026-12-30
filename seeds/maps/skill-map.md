---
up: ["[[{{BRIEFING_NOTE}}]]"]
tags: ["map", "skills"]
related: ["[[vault-map]]"]
created: {{date}}
updated: {{date}}
sources: []
aliases: ["Skill Map", "intent to skill lookup"]
---

# Skill Map — intent → skill lookup

This is your catalog of every skill you can use on the {{PROJECT_NAME}} project.

**Read this before improvising on any non-trivial request.** Find the row whose intent matches, load that skill, follow it.

**This map routes; it never explains.** Each skill's `SKILL.md`, and each agent's runbook under `/aiOS/runbooks/`, is authoritative on *how*. Do not restate their behaviour here — a summary that drifts is worse than a pointer.

Skills live in `.claude/skills/<name>/SKILL.md`. Commands, where the project still has them, live in `.claude/commands/<name>.md` and are invoked as `/<name>`.

## How to use this map

1. **Match on intent, not on keyword.** The Intent column is phrased as the thing being attempted.
2. **Apply the precedence rules** below when two rows both look right.
3. **Check the Invoke column.** `model` = you may load it yourself. `user only` = it carries `disable-model-invocation: true`; you *cannot* load it, the user must type `/<name>`. Never claim to have run one of those.
4. **If nothing matches, say so** and proceed without a skill — don't force a near-miss.

### Precedence rules

- **A project skill beats a general-knowledge skill.** For work inside this repo the project's own conventions win; general framework skills are for greenfield or how-does-this-work questions.
- **Vault reads before vault writes.** Diagnose with `vault-health` / `vault-contradiction-check` before creating notes with `vault-research-capture` or `vault-modeling`.
- **`vault-wiki-sync` owns `wiki/`.** No other skill compiles or edits the wiki. If a vault skill reports wiki drift, hand off to `vault-wiki-sync`.
- **Never hand-edit generated files.** `open-items.local.md` comes from `open-items.py`; `wiki/` comes from `wiki-sync.py`; `vault-report.md` sections 1–5 come from `vault-report.py`. (`open-items.md` is the hand-written live view, and yours to edit.)

## Project skills

<!-- Add this project's own skills below as you create them under `.claude/skills/`. One row each,
     phrased as an intent. Delete this comment once you have real entries. -->

| Intent | Skill | Invoke |
|---|---|---|
| | | |

## Vault — diagnose

Run these *before* writing notes. They answer different questions and do not overlap:

| Intent | Skill | Answers | Script |
|---|---|---|---|
| "Is the vault well-formed?" broken links, orphans, empty notes, duplicate basenames, frontmatter | **vault-health** | *structure* | `vault-lint.py` |
| "Where does the vault disagree with itself or the code?" open-item status, deadline dates, stale frontmatter, API fields absent from the spec | **vault-contradiction-check** | *inconsistency* | `contradiction-check.py` |
| "What does the vault not document at all?" packages, API classes, features, missing day notes and briefings | **vault-coverage-gap** | *completeness* | `coverage-gap.py` |
| "Is *this one note* good?" per-note frontmatter, links, structure, source traceability | **vault-note-review** | *one note* | `note-review.py` |
| "Is the wiki stale?" drift between raw notes and `wiki/` | **vault-wiki-sync** | *compile state* | `wiki-sync.py` |

**Disambiguation:** `vault-health` is the whole vault, `vault-note-review` is one file — use `vault-note-review` when another tool has already pointed at a specific note. A clean `vault-health` with a dirty `vault-coverage-gap` means the notes you have are well-formed but incomplete.

## Vault — write

| Intent | Skill | Invoke |
|---|---|---|
| Create a new vault note: validate it, find its folder, avoid duplicating a concept | **vault-research-capture** | model |
| Pin down domain terminology / ubiquitous language, or record an architectural decision | **vault-modeling** | model |
| Compile raw notes into `wiki/`, or reconcile wiki drift | **vault-wiki-sync** | model |
| Stand up a vault in a repo that has none, or upgrade one to the current framework | **bootstrap-vault** | model |

**Disambiguation:** `vault-research-capture` is mechanical (does this note pass? where does it go?). `vault-modeling` is conceptual (what *is* this thing, and what should it be called?). A new concept usually wants `vault-modeling` first, then `vault-research-capture` to place the result.

**Disambiguation:** handing work to **a person** — a designer, backend, product, legal — is a **referral**: a durable vault note under `vault/efforts/referrals/`, written for a reader outside the team (see [[vault-map]]). Handing context to **another session** is not one of these; that is ephemeral, lives outside the repo, and is deleted once taken over.

## Agents — delegate, don't load

An agent is a **subagent with its own context**, not a skill you load into yours. Each one's
behaviour lives in a vendor-neutral runbook under `/aiOS/runbooks/`; the file in
`.claude/agents/` is a thin adapter carrying the harness wiring and the constraints.

| Intent | Agent | Runbook |
|---|---|---|
| Run the whole diagnose→fix loop; reconcile wiki drift; repair links/frontmatter; propose editorial cleanups | **librarian** | [librarian](/aiOS/runbooks/librarian.runbook.md) |
| Answer one scoped question unattended and land it as one note, with a published change for a human to merge | **researcher** | [researcher](/aiOS/runbooks/researcher.runbook.md) |
| QA a change — session code against the ask, or a pull request against its acceptance criteria | **inspector** | [inspector](/aiOS/runbooks/inspector.runbook.md) |
| QA a pull request over the inspector's cap, or one the inspector flagged `run_sharded` — one inspector per shard plus a seam inspector, merged into one review | **you, at top level** (a delegated thread where the harness has one) — not a subagent | [review-orchestrator](/aiOS/runbooks/review-orchestrator.runbook.md) |
| Run the build of one effort between two planning rounds, after the owner's `go`: each ticket built, inspected, recorded when it completes a flow, and merged into the effort branch | **you, at top level**, through the **orchestrator** skill the owner types — not a subagent | [orchestrator](/aiOS/runbooks/orchestrator.runbook.md) |
| Record one flow on a device (a phone first, else a simulator) at a named commit as one evidence package and attach it to each ticket in the flow; or run a change's integration tests, emulator checks, headless renders and goldens and report what passed; never approves | **testbench** | [testbench](/aiOS/runbooks/testbench.runbook.md) |

**Disambiguation — orchestrator vs. review orchestrator.** The *orchestrator* runs an effort's build over many pull requests; the *review orchestrator* runs one review of one pull request over the cap, and the first hands such a PR to the second. The orchestrator stops and says so until the project has `local/orchestrator.md` and a merge script.

**The testbench needs its project note before it can run at all**: `local/testbench.md`, beside
its runbook, names the build, the app, the sign-in, the accounts, the device CLI and the flows, as the runbook's *What `local/testbench.md` holds* lists them; without it the testbench
stops and says so. Inspector vs. testbench: the inspector reads a change and runs its tests;
the testbench runs the app and records what a user would see, for the owner's verdict.

**The researcher and the inspector need a project seam before they are fully useful.** Both
reach a tracker only through a client named in `aiOS/aios.config.toml` → `agents.*.scripts`,
and the harness refuses every other route. With none configured, the researcher still
researches and writes its note (you supply the publish command), and the inspector still
reviews session code — it is only *pull-request* mode that is unavailable, and it says so
rather than improvising.

**Disambiguation — researcher vs. a question asked in conversation.** The researcher is for a
question that is already *scoped*: one answer, sized to one unattended session, one note. An
open-ended question stays in the main session, because the thing that decides the answer's
quality is the back-and-forth that reshapes the question — and a dispatched agent cannot be
reshaped. If the question is big enough to deserve a second pair of eyes, scope it first and
then dispatch; do not split the difference.

**Boundary:** the librarian **never authors knowledge** — it only reshapes what already exists. A new note is still `vault-research-capture` / `vault-modeling` in the main session. It applies deterministic fixes only; merges, splits, renames, deletions and effort retirements are written as proposals into `vault-report.md` for a human to approve.

## Publishing

| Intent | Skill | Invoke |
|---|---|---|
| Turn a note into a PDF to send to someone — a sprint write-up, a referral, a handover brief | **pdf-builder** | model |

It renders markdown → HTML → headless Chrome, so Obsidian is never involved, and it knows the vault's dialect: frontmatter stripped, `[[wikilinks]]` flattened, callouts boxed, `sources:` rendered as a References appendix, mermaid fences drawn.

## Thinking / process

| Intent | Skill | Invoke |
|---|---|---|
| Stress-test a plan before building; any "grill" phrasing | **grilling** | model |
| A plain interview on a plan, typed by name | **grill-me** | user only |
| An interview on a plan that writes what it settles into the vault, typed by name | **grill-with-docs** | user only |
| Chart the open decisions between an effort and its destination as typed open items, work them, or refine a Feature into stories | **wayfinder** | model |
| Write or edit a skill, map, runbook, schedule, template or the instruction file — and decide which container it belongs in | **writing-for-agents** | model |
| Run an effort's build after the owner's `go`, or take over one that is running | **orchestrator** | user only |
| Draw a C4 system context, container or component diagram into a note | **c4-diagrams** | model |

**Disambiguation:** `grilling` settles a plan in one sitting. `wayfinder` is for when the decisions outlive the sitting: each becomes an open item in the effort note, typed by who works it, and the effort is done when none is left.

---

## Vault scripts (what each skill actually runs)

| Script | Owner skill | Notes |
|---|---|---|
| `vault_lib.py` | *(shared library)* | Not a CLI. Common frontmatter parsing, wikilink resolution across the whole vault, open-item parsing, git helpers, spec extraction, and the `aios.config.toml` loader. Import it rather than re-implementing. |
| `vault-lint.py` | vault-health | |
| `contradiction-check.py` | vault-contradiction-check | |
| `coverage-gap.py` | vault-coverage-gap | Code-anchored checks need the `code` block in `aios.config.toml`; each is skipped when its key is unset. |
| `note-review.py` | vault-note-review | Takes a single path. |
| `research-capture.py` | vault-research-capture | **Subcommands**, not flags: `check <path>` / `suggest "<text>"` / `exists "<term>"`. |
| `wiki-sync.py` | vault-wiki-sync | Lives in the `tools/wiki/` group. Sole writer of `wiki/`. `--update` is all-or-nothing; see the skill. |
| `open-items.py` | *(day-note runbook)*, **wayfinder** | Regenerates the ledger, `open-items.local.md` (gitignored). Run after changing any `[status::]` or `[assignee::]`. `--lane` prints one lane for a human; `--frontier`, `--flow`, `--coverage`, `--dispatch` and `--claim` are wayfinder's. Never edit the ledger by hand. |
| `verify-claims.py` | *(any note with measured claims)* | Re-measures what a note claims (`<!--verify: …-->` markers) and fails when a number has moved. |
| `spec-check.py` | *(librarian agent)* | JSON: each active effort in turn order, the code it names, the spec-vs-code disagreements already promoted and what its last comparison found, for the sweep's step 5 proposals; `--compared` records a turn, outside the vault. |
| `vault-report.py` | *(librarian agent)* | **Aggregator, not another check.** Rolls the tools above into `vault-report.md` and adds the aiOS invariants (skill-map completeness + its Invoke column, dead absolute paths in `aiOS/`). Section 6 is left for the agent's judgment; every run rewrites the file. Optional tools that aren't installed cost their section, not the report. |

Scripts live in `/aiOS/tools/<group>/` — `vault/` for the vault tools, `wiki/` for the compiler — and `tools/vault/local/` is yours, unmanaged. Project-specific *behaviour* comes from `aiOS/aios.config.toml`, never from editing a script, because an edited script forks permanently from upstream bug fixes. Framework **prose** (runbooks, templates, these maps) is a different case: edit it freely. It becomes CONFLICT and is never overwritten; the only cost is upstream updates to that file.

Two facts about wikilink resolution that repeatedly cause wrong conclusions:

- A `[[target]]` may resolve **outside `vault/`** — the briefing sits at the vault root, a compiled note lives in `wiki/`, `[[vault-map]]` is this file's neighbour. Resolve against the whole vault.
- **Frontmatter contracts differ by note flavour.** Standard notes carry `up`/`related`/`created`; `atlas/apis/` clippings carry `title`/`source`/`created`.

---

> **Maintenance.** Hand-maintained: when a skill, command or agent is added, removed or renamed under `.claude/skills/`, `.claude/commands/`, `.claude/agents/` or `/aiOS/runbooks/`, update this file — including the Invoke column, which must match the skill's `disable-model-invocation` frontmatter. The per-skill `SKILL.md` description is the source of truth for behaviour; this map only routes.
>
> Both halves of that contract are **verified automatically** — `vault-report.py` reports a missing row or a mismatched Invoke column as `[MAP]` in section 5 of `vault-report.md`. To check by hand:
> ```bash
> python3 aiOS/tools/vault/vault-report.py --stdout | sed -n '/## 5\./,/## 6\./p'
> ```
