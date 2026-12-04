# Surveying: the backbone

Reference for [wayfinder](SKILL.md), for the branch where the destination is a set of User Stories for a Feature. Surveying divides the Feature into **slices**: it charts the **backbone**, the journey a user walks through the Feature, and works the fog until every step is a story someone can commit to.

## Two kinds of fog

| | The fog is | Done when |
|---|---|---|
| **Surveying** | "I can't tell what the slices are" | every step of the backbone has a story or a waiver |
| **Wayfinding** | "I know the slice, but not how to build it" | nothing is left to decide before someone builds it |

A story can be a sharp boundary and a fogbank inside. That story is **finished here**: it graduates, and its inner fog becomes the fog questions of its own effort. Treating "we don't know how to build it" as unrefined is how a survey never closes.

## The backbone section

An ordered list in the effort note, one step per line: what the *user* does, not what the system does. Then a `[step:: <slug>]`, then an em dash (` — `), then either the step's story links or `waived: <reason>`. `--coverage` reads what follows the dash, so a step without one reads as uncovered.

```markdown
## Backbone

1. Customer enters an invite code [step:: enter-code] — [#4796](…), [#4802](…)
2. Customer confirms their details [step:: confirm] — waived: covered by enter-code
3. Customer sets a password [step:: password]
```

Charting a Feature that already has child stories: link each one to its step, or waive the step, before working any fog. Otherwise coverage passes over a hole from its first run.

A fog question that holds a step up carries `[step:: <slug>]`, and coverage lists it beside its step.

## Coverage is the done-test

Refinement's characteristic failure is a **missing slice**: five stories written, the sprint starts, a sixth surfaces on day three. `python3 aiOS/tools/vault/open-items.py --coverage <effort>` reports every step with neither a story nor a waiver, and every repeated slug, and exits 1. It reads the note alone. A story deleted on the board still counts until someone removes its link.

## Revising the backbone

Rewrite the section whole. A renamed or removed step takes its story links and its `step::` fog questions with it: move each one to the step it now belongs to, or waive it, before the edit is done. Then rerun `--coverage`.

## Graduating a slice

A slice graduates when it is **committable**, not when it is buildable: clear, independent, valuable, with a testable intent. Create the story in the tracker, under the Feature, and link it on its step.

Its acceptance criteria are tests. Each is one line a QA can execute without having read the effort: present tense, a concrete trigger, an observable result, no ticket numbers, no rationale.

> **Fresh install, offline, cold start: the app reaches its normal first screen in the device's language.**

Detail too long to stay checkable goes in the effort note's `## Specification`, with one checkable line left on the story.

## Where a survey ends

When `--coverage` exits 0 and no fog question is open, move the Feature to the tracker's ready-for-development state. Refinement ending is not the Feature's life ending, and the states after it are consequences of work wayfinding cannot observe.
