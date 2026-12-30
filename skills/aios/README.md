# `skills/aios/`

Skills for working in a repo that runs the aiOS: planning an effort through its open items,
writing the documents an agent reads, and drawing architecture into a vault note. Each one
assumes the installed layout — `aiOS/tools/`, the vault, `aios.config.toml` — so none of
them is published as a plugin.

Like every category, this folder is chiron's filing only: a skill here installs flat, as
`.claude/skills/<name>/`, and is managed payload — upgraded in place while nobody edits it,
CONFLICT from the first local edit.

| Skill | Answers | Leans on |
|---|---|---|
| `wayfinder` | What is still undecided between this effort and its destination, and what can be worked next? | `open-items.py` (`--frontier`, `--flow`, `--coverage`, `--dispatch`, `--claim`), the `researcher` agent |
| `orchestrator` | Who builds this effort's tickets, now that they are planned? Yours to type: `/orchestrator <effort>` | `orchestrator.runbook.md`, `open-items.py --build`, the `inspector` and `testbench` agents, the project's merge script |
| `writing-for-agents` | How do I write a skill, map, runbook, schedule or template so an agent follows it the same way every run — and which of those is it? | `vault-report.py` section 5 (`[PATH]`, `[MAP]`, `[DOC]`, `[INFO] SPRAWL`) |
| `c4-diagrams` | Draw a system context, container or component diagram into a note | `c4svg.py`, `pdf-builder` |

`wayfinder` is the one with a contract outside its own folder: the fog-question fields
(`needs::`, `after::`, `title::`, `step::`, `blocked-by::`, `flow::`, `release::`) are parsed by the `open_items`
package, and the effort-note markers `<!-- wayfinder:graph -->` are where `--flow --write`
splices the task flow. Change either side and the other stops working.

`writing-for-agents` is ported from Matt Pocock's skill of the same name under MIT; its
`LICENSE` travels with it.

Adding a skill here follows [`skills/knowledge/README.md`](../knowledge/README.md) § *Adding a
skill here*.
