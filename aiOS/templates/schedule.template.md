---
name: <schedule-slug>
description: <one line — what runs, and against what>
schedule: "<human reading, e.g. At 6:00 PM, every weekday>"
cron: "<0 18 * * 1-5>"
enabled: true
requires: []          # harness capabilities this routine needs; [] = any harness
---

**Stop first when this schedule is switched off:** if `schedules.off` in `aiOS/aios.config.toml` lists `<schedule-slug>`, report "<schedule-slug> is off in aiOS/aios.config.toml" and stop before any step.

<Opening sentence: what the run does, then the repo root, resolved as `$REPO` — copy that part from `daily-librarian`, which works in the checkout the job started in and never `cd`s to another. Never write an absolute path: the job runs on any machine, under any username.>

The goal: <one sentence — the outcome, and what the run must not touch.>

Steps:

1. <Load the runbook or skill that owns this work — by name **and** path, so a harness without skill support can just read the markdown. Write the neutral instruction first and the harness note in parentheses: *"… (Claude Code users: the `librarian` subagent wraps the same runbook — delegate to it.)"*>
2. <The work itself.>
3. <What to write, and where.>

Guardrails: <what the routine must never do unattended — the destructive or all-or-nothing operations. An unattended run has no human to catch a wrong call. Last, so it is the final thing read.>

End with a short summary of <what the run found, changed and left alone>.

## Without <capability>

<One section per entry in `requires:`. What the run does instead — report the missing source, never silently skip it; a quiet omission reads as "nothing was wrong". Omit this section when `requires: []`.>

---

The notes below are for the author of a schedule. Delete them from the new file.

**The file is the prompt.** Everything above the rule is handed to the agent as written, so write it as if the agent has no memory of this file: the opening sentence, the goal, the steps, the guardrails, the summary.

**Capabilities.** A schedule is the one thing in `aiOS/` allowed to name a concrete harness; declare it in `requires:` rather than burying it in a step. The vocabulary is closed, and `vault-report.py` reports `[SCHED]` for an unknown value or a missing `## Without <capability>` section:

| Capability | Means |
|---|---|
| `browser-control` | drive a logged-in browser session; no API path exists for the source |
| `mcp:<server>` | a named MCP connector must be installed **and** authorized |

**Spec versus job.** This file is the spec; the scheduler that fires it lives outside the repo. Machine-specific facts belong in the scheduler entry, not here: each machine either sets the job's working directory to its checkout or exports `VAULT_REPO=<path to the checkout>`. If the two disagree, say so in the file.

**Switching off.** A schedule chiron ships is switched off in `aiOS/aios.config.toml`, never by editing its file, which an upgrade owns: add its name to `schedules.off`. The first line above reads it. `vault-report.py` reports `[SCHED]` for a name with no schedule file, and for a schedule that is listed but never reads the switch. Also disable the job in the scheduler.

**Retiring** a schedule of your own that will not come back: set `enabled: false`, add `superseded_by: <other-schedule>`, and leave the file as history with a `> [!warning] Retired <date> — superseded by <other>` note saying why. That is only a spec change: also disable the job in the scheduler, or the retired routine keeps firing.
