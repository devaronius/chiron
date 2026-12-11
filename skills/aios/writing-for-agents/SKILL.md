---
name: "writing-for-agents"
description: "Writing any document an agent reads — a skill, the project instruction file or briefing note, a map, a runbook or its adapter, a schedule, a template, hook prose. Load before creating or editing one; it also decides which container a new one belongs in."
metadata:
  last_modified: "Fri, 04 Dec 2026 00:00:00 GMT"
  ported_from: "https://github.com/mattpocock/skills/blob/main/skills/productivity/writing-for-agents/SKILL.md"
  license: "MIT — © 2026 the chiron contributors; ported sections © 2026 Matt Pocock (see LICENSE)"
---
# Writing for agents

> **Project notes.** When `local/notes.md` exists beside this file, read it before acting. It holds this project's own names, examples and additions, and where it is more specific it wins.

Reference for writing any document an agent consumes in this repo: a steering file, a map, a skill, a runbook and its adapter, a schedule, a template, the prose a hook emits. The packaging differs; the writing does not: the same levers make each one predictable, since the agent takes the same _process_ every run rather than producing the same output.

**Out of scope: vault notes.** Their shape is owned by the [vault-map](/aiOS/maps/vault-map.md) and enforced by `vault-lint`; nothing here restates it.

When the document you're writing is a skill, read [`SKILL-MECHANICS.md`](SKILL-MECHANICS.md) for frontmatter, the invocation choice, and router skills.

> The levers below are Matt Pocock's `writing-for-agents` (MIT), carried in largely verbatim; only the mechanics that this repo does differently are changed.

## Which container

One row per thing you might be holding. The vault-map's *Which atlas folder* is this table's sibling for knowledge.

| You are holding | Container | Where |
|---|---|---|
| A rule every session needs before its first word | **Steering file** | The project instruction file (`CLAUDE.md`, `AGENTS.md`) and the briefing note it points at; the prose a `SessionStart` hook emits. The most expensive text in the repo per character — a line here earns its place or goes behind a pointer. |
| A route from an intent to the thing that owns it | **Map** | `aiOS/maps/*.md`. A map *routes; it never explains* — a summary that drifts is worse than a pointer. |
| What to do, and in what order, for one kind of task | **Skill** | `.claude/skills/<name>/SKILL.md`. Scripts and sibling files live beside it. A fact of this project's about a skill chiron ships goes in `local/notes.md` beside it, never in the shipped file. |
| A recipe only a human ever triggers | **User-only skill** | Same place, `disable-model-invocation: true`. Never `.claude/commands/`. |
| How an **agent** behaves, harness-neutral | **Runbook** | `aiOS/runbooks/<name>.runbook.md`. The **adapter** at `.claude/agents/<name>.md` carries wiring and guardrails only, never behaviour. A fact of this project's about a runbook chiron ships goes in `local/<name>.md` in the runbooks folder. A guardrail is restated there on purpose (an instruction you might not read is not a constraint), and the two copies drift unless something holds them together: the inspector's adapter tags each guardrail with an `nn:` slug that `test_adapter_parity.py` checks against its runbook. Give a new agent's guardrails the same, or keep its adapter short enough to diff by eye; anything else in an adapter is behaviour and belongs in the runbook. |
| A routine that runs unattended on a cadence | **Schedule** | `aiOS/schedules/*.md`, one per file, declaring `requires:` and a `## Without <cap>` section per capability. |
| The frontmatter and skeleton a note starts from | **Template** | `aiOS/templates/*.md`. |
| Why something is the way it is | **Vault note** | `vault/` — not this standard. |

Two edges this table settles:

- **A skill says what to do; a note says why things are so.** A skill that explains is a note in the wrong container; a note that instructs is a skill in the wrong one. A skill points at its design record in one line and stops.
- **Prefer a user-only skill to a command.** A human-triggered recipe is a user-only skill. A project that has retired `.claude/commands/` says so with `agentDocs.commandsRetired` in `aiOS/aios.config.toml`, and `vault-report` then flags any file left there.

## Context pointers

A **context pointer** is a reference held in the agent's context that names some out-of-context material and encodes the condition for reaching it. A skill's description is one; a line in the instruction file naming a doc is the same object; a `skill-map` row is one. The pointer's _wording_, not its target, decides when the agent reaches the material, and how reliably. A must-have target behind a weakly worded pointer is a variance bug: sharpen the wording first, and inline the material only if sharpening fails.

A pointer does two jobs: state what the material is, and list the **branches** that should trigger reaching it (a branch is a distinct case the document handles, so different runs take different paths through it). Every word of an always-loaded pointer costs on every turn, so it earns even harder pruning than the body:

- **Front-load the leading word**: the pointer is where it does its triggering work.
- **One trigger per branch.** Synonyms that rename a single branch are one branch written twice; collapse them and keep only genuinely distinct branches.
- **Cut identity the body already carries.**

## The two loads

Every document and pointer you add spends one of two budgets:

- **Context load** is the cost of always-loaded material on the agent's window: an instruction-file line, a skill description, anything sitting in context every turn, spending tokens and attention whether or not it fires.
- **Cognitive load** is the cost on the human: which documents exist and when to reach for each. The human is the index. Not a cost to minimise: it is the price of human agency; spend it where human judgement matters, remove it where it does not.

Material reached only through a pointer escapes context load at the price of the pointer's own line; material with no pointer at all rides entirely on cognitive load.

## Information hierarchy

A document is built from two content types: **steps** (the ordered actions the agent performs) and **reference** (definitions, rules, facts consulted on demand). The two mix freely: all steps (a recipe), all reference (a review's rules, this skill), or both. The core decision is where each piece sits on the **information hierarchy**, a ladder ranked by how immediately the agent needs the material:

1. **In-file step** is the primary tier: what the agent does, in order.
2. **In-file reference** is consulted on demand. Often a legitimately flat peer-set (every rule of a review on one rung), which is a fine arrangement, not a smell.
3. **Disclosed reference** is pushed out into a separate file, reached by a context pointer, loaded only when the pointer fires. Spans a sibling file in the same folder through fully external reference that lives anywhere and any document can point at.

Push too little down and the top bloats; push too much and you hide material the agent actually needs. That tension is the whole decision.

**Progressive disclosure** is the move down the ladder (out of the main file and behind a pointer) so the top stays legible. Not primarily a token optimisation: it is how the hierarchy is protected. Branching is the cleanest disclosure test: inline what every branch needs, and push behind a pointer what only some branches reach. When a document has steps, in-file reference that should be disclosed buries them and turns attending to them into a coin-flip: a variance lever, not just a legibility one.

**Co-location** is the within-file companion: where the ladder decides _how far down_ a piece sits, co-location decides _what sits beside it_ once there. Keep a concept's definition, rules, and caveats under one heading rather than scattered, so reading one part brings its neighbours with it. The test: the document should read like documentation written for the agent. Grouped material reads that way; scattered material does not. (Distinct from duplication: that repeats one meaning in two places; scattering fragments one meaning across many.)

**Sprawl** is the failure mode here: a document simply too long, even when every line is live and unique. Attention thins across the excess, and every extra line is one more to keep relevant. The cure is the ladder: disclose reference behind pointers, and split by branch or sequence so each path carries only what it needs.

## Steps and completion criteria

Every step ends on a **completion criterion**, the condition that tells the agent the work is done. Two properties make it a lever:

- **Clarity**: can the agent tell done from not-done? A vague bound ("understanding reached") invites **premature completion**: ending the step before it is genuinely done, attention slipping to _being done_. The visible steps still ahead (the **post-completion steps**) supply the pull; the criterion's clarity is the resistance. Defend in order: **sharpen the bound first** (local and cheap); only if it is irreducibly fuzzy _and_ you observe the rush, hide the later steps by splitting the sequence. Hiding only works across a real context boundary (a hand-off or a subagent dispatch; an inline call leaves the later steps in context and clears nothing).
- **Demand**: how much it requires. "Every modified model accounted for" forces thorough work where "produce a change list" does not. Demand drives **legwork** (the digging the agent does within the work, latent in the wording rather than written as its own step), and it is not step-bound: "every rule applied" binds a body of flat reference just as "every step done" binds a sequence, which is how an all-reference document still carries an exhaustiveness bar.

The strongest criteria are both checkable and exhaustive.

## When to split

Splitting one document into two spends one of the two loads, so split only when the cut earns it:

- **By sequence**: split a run of steps where the post-completion steps tempt the agent to rush the one in front of it. Keeping them out of view drives more legwork on the current task. Beware the reverse: merging sequences exposes each step's later steps to what follows, inviting premature completion.
- **By invocation**, skill-specific: see [`SKILL-MECHANICS.md`](SKILL-MECHANICS.md).

## Leading words

A **leading word** is a compact concept already living in the model's pretraining that the agent thinks with while running the document (_lesson_, _fog of war_, _tracer bullets_). Repeated as a token, never as a sentence, it accumulates a distributed definition and anchors a whole region of behaviour in the fewest tokens, by recruiting priors the model already holds. Coining your own works if you define it clearly, but a made-up word recruits no priors: you pay in definition tokens what a pretrained word gives free; reach for an existing word first.

It anchors twice. In the body, _execution_: the agent reaches for the same behaviour every time the word appears, and inside flat reference it focuses attention on a class of thing to look for. In a pointer, _invocation_: when the same word lives in your prompts, your docs, and your codebase, the agent links that shared language to the material and reaches it more reliably.

Hunt for opportunities to refactor with leading words. A triad spelled out at three sites, a pointer spending a sentence to gesture at one idea. Each is a passage begging to collapse into a single token:

- "fast, deterministic, low-overhead" → _tight_ (a _tight_ loop).
- "a loop you believe in" → _red_, turning a fuzzy gate into a binary observable state (the loop goes _red_ on the bug, or it doesn't).

You win twice: fewer tokens, and a sharper hook for the agent to hang its thinking on. Assume every document is carrying restatements that leading words retire. Go find them.

The words this skill defines are this repo's from here on, in prompts, maps and vault prose alike: _context pointer_, _the two loads_, _the ladder_, _progressive disclosure_, _co-location_, _sprawl_, _sediment_, _cache_, _no-op_, _legwork_, _leading word_, _completion criterion_.

**Negation** is the failure mode beside this lever: steering by prohibition drags the forbidden behaviour into context and makes it _more_ available, not less. _Don't think of an elephant_, and the elephant is all there is; the negation is a weak modifier the strongly-activated concept overruns, so the ban half-reads as an instruction to do the thing. Prompt the **positive**: state the target behaviour ("write one-line comments") so the banned one is never spoken. A prohibition earns its place only as a hard guardrail you cannot phrase positively; even then, pair it with the positive target so attention lands on what to do.

## Pruning

- Keep each meaning in a **single source of truth**: one authoritative place, so changing the behaviour is a one-place edit. **Duplication** (the same meaning in more than one place) costs maintenance and tokens, and inflates a meaning's prominence on the ladder past its real rank. (The accidental inverse of a leading word, which repeats a token on purpose, never the meaning.)
- The **environment** is a source of truth too (the build tool's scripts, `aios.config.toml`, the directory layout, `--help` output), and a document that restates it is a **cache**: a copy of a lookup, earning its load only when the lookup is expensive. Cache what the agent cannot find by looking: the unwritten convention, the reason behind a choice, the gotcha no config confesses. Leave the one-file, one-command lookups to the environment, where they cannot go stale.
- Check every line for **relevance**: does it still bear on what the document does? A line loses relevance by never bearing on the task (mere exposition, or a branch that should be disclosed) or by going stale as the behaviour or world it describes changes. Shorter documents are easier to keep relevant. Without a pruning discipline the default fate is **sediment**: stale layers that settle because adding feels safe and removing feels risky, until you must core down through them to find what is still live.
- Hunt **no-ops** sentence by sentence: an instruction the model already obeys by default pays load to say nothing. The test (does it change behaviour versus the default?) is model-relative, not reader-relative: two people disagreeing about a no-op disagree about the default, and settle it by running the document, not by debate. When a sentence fails, delete the whole sentence rather than trim words from it. The test also grades leading words: a word too weak to beat the default (_be thorough_ when the agent is already thorough-ish) is a no-op, and the fix is a stronger word (_relentless_), not a different technique.

## What a tool checks, and what only reading catches

`vault-report.py` §5 (`python3 aiOS/tools/vault/vault-report.py --stdout`) enforces the mechanical rules:

| Tag | Rule |
|---|---|
| `[PATH]` | In a root `AGENTS.md`, `aiOS/**/*.md` and `.claude/**/*.md`: an absolute home-directory path (`/Users/…`, `/home/…`) that does not exist, and a vault-root link (`](/aiOS/…)`) that resolves from neither the vault nor the repo root. A relative path is not checked. |
| `[MAP]` | Every skill has a `skill-map` row, and its Invoke column matches `disable-model-invocation`. |
| `[DOC]` | A user-only skill's description is human-facing: one line, at most 160 characters. |
| `[DOC]` | No file under `.claude/commands/`, once `agentDocs.commandsRetired` is set. |
| `[INFO] SPRAWL` | A document past 300 lines — a signal to climb the ladder, not a failure. |

Everything else is a judgement call and stays a rule you apply by reading: a model-invoked description's length (branch count is not measurable; a long pointer with genuine branches is correct), a skill that restates a map, a map that explains, a no-op sentence.
