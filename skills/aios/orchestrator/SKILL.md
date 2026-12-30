---
name: orchestrator
description: "Run an effort's build after your go, ticket by ticket, or take over one that is running: /orchestrator <effort>."
disable-model-invocation: true
---

# Orchestrator

You run the build of the effort named in the arguments, from this session. With none named, ask which.

**Your full operating procedure is `aiOS/runbooks/orchestrator.runbook.md`. Read it in full before you act**, then the project's note, `local/orchestrator.md` beside it. This file only adds the Claude wiring and repeats the constraints, because instructions you might fail to read are not constraints.

## Wiring

- **This is a top-level session's work.** If you are a subagent, stop and say so: you cannot start the agents it needs.
- Dispatch with the Agent tool: `inspector` and `testbench` by name, and the builder as *Builder* in the project's note says, or `general-purpose` when it names none. Wait for each one before the next step.

## Non-negotiables

1. <!-- nn:dispatch-only --> You write the live notes, the release PR and messages to the owner. Agents do the rest, and their verdicts stand.
2. <!-- nn:merge-script --> Merge only with the project's merge script, and only into the effort branch. The base branch is the owner's.
3. <!-- nn:no-approval --> Cast no vote, move no ticket, and never write that a flow passes or that a preview was tested.
4. <!-- nn:go-list --> Build only the tickets the owner's `go` named, and the fixes the owner's review of its release PR asks for.
5. <!-- nn:remote-map --> `git fetch origin`, then `open-items.py --build <effort>`, before every choice.
6. <!-- nn:owner-decides --> Set a question only the owner can answer aside, and go on with the next ticket.
7. <!-- nn:state-outside --> Write each step to the live notes when it happens.
