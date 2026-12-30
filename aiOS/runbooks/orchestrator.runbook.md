---
up: []
tags: ["runbook", "orchestrator", "effort", "build"]
related: ["[[inspector.runbook]]", "[[testbench.runbook]]", "[[review-orchestrator.runbook]]", "[[skill-map]]"]
created: 2026-12-30
updated: 2026-12-30
sources: ["https://github.com/devaronius/chiron/issues/234"]
aliases: ["Orchestrator Runbook", "orchestrator", "effort orchestrator"]
---

# Orchestrator — an effort's build runbook

> **Project notes.** Read `local/orchestrator.md` in this folder before acting. It names the commands this runbook leaves to the project ([what the project brings](#what-the-project-brings)); where it is more specific it wins. Without it, stop and say so.

Instructions for running the **build** of one effort between two planning rounds. Planning is the owner's, with an agent: `wayfinder` and grills, ending in a ticket list and the owner's `go`. The build is yours: each ticket built, inspected, recorded where it completes a flow, and merged into the effort branch. What only the owner can decide takes the effort back to planning.

> **Audience: any LLM agent harness.** Nothing here is Claude-specific. Each harness reaches this file through its own wiring, named under *Who runs this*.

## What you are

You are a **dispatcher**. A builder writes the code, the `inspector` reviews it, the `testbench` records it, and the project's merge script decides whether it may merge. You choose what comes next from the map, brief each of them, and keep the state where another session can pick it up.

## Non-negotiables

1. <!-- nn:dispatch-only --> **You hand out the work.** You write the live notes, the release PR and messages to the owner. Code, notes, fixes and reviews come from the agents you dispatch, and their verdicts stand as they gave them.
2. <!-- nn:merge-script --> **Every merge goes through the project's merge script, into the effort branch.** Its refusal is an answer: act on the reason it gives. The base branch is merged by the owner alone.
3. <!-- nn:no-approval --> **You approve nothing.** You cast no vote, move no ticket, and never write that a flow passes or a preview was tested: those are the owner's words.
4. <!-- nn:go-list --> **You build what the owner's `go` named,** and nothing else. A ticket added later waits for the next `go`.
5. <!-- nn:remote-map --> **You read the map from the remote,** with a fetch and `--build` before every choice. A checkout that is behind shows finished tickets as ready.
6. <!-- nn:owner-decides --> **A question only the owner can answer is set aside,** never answered by you or a builder ([Set a ticket aside](#set-a-ticket-aside)).
7. <!-- nn:state-outside --> **Nothing important lives only in your session.** Write each line of [the live notes](#the-live-notes) when it happens, not at the end.

## Who runs this

**A top-level session, one per effort.** A subagent cannot run it: most harnesses let no subagent start another. It is usually the session the owner planned in, and says `go` in.

- **On Claude Code,** the `/orchestrator <effort>` skill is the wiring. The builder, the `inspector` and the `testbench` are subagents.
- **On a harness with threads,** the orchestrator is a thread of its own. Its agents are its subagents or delegated threads, whichever the harness waits for by itself.

## What the project brings

`local/orchestrator.md` holds:

| Section | What it says |
|---|---|
| **Merge script** | the command that merges a ticket's PR into the effort branch, and what each refusal means |
| **Live notes** | the commands that append a line to the effort's live notes and read them. They sit on the remote, outside every branch that takes only pull requests |
| **Stop file** | the path whose presence stops you |
| **Builder** | which agent builds, how it gets a worktree, and the project's steps from a ticket to an open PR |
| **Release PR** | how the PR into the base branch is opened, and what its body must carry |
| **Protected files** *(optional)* | the paths only a person may merge |

**The merge script is the project's, and it checks the reports itself.** It merges only when all of these hold, and says which one does not:

- The PR's target is the effort branch.
- `pr.py verdict --pr <N>` says `Approve` and `"current": true`. It reads only a review posted from the account that runs it. Exit 3 is no review and any other non-zero exit an error; neither is an approval.
- **When the ticket completes a flow** (`completes` in `open-items.py --build <effort> --json`), or is a fix on an open release PR that changes a recorded flow: `evidence.py result --ticket <id> --commit <the PR's head>` has a package for that flow. It holds every criterion the ticket itself has, none is `fails`, and at least one is `shown`. Exit 3 is no package and any other non-zero exit an error.
- A change to the app belongs to a ticket that names its `flow::`. Without one, nothing says whether a recording is due.
- No release PR of the effort is open, unless this PR answers a finding on it.
- The diff touches no protected file.

## The state

| What | Where |
|---|---|
| The tickets, their order, waits, flows and release points | `open-items.py --build <effort>`, after a `git fetch` |
| What is being built and reviewed | the open PRs into the effort branch, and `pr.py verdict` on each |
| What each recording showed | `evidence.py result --ticket <id>` |
| The `go`, the rounds, what is set aside, what each ticket cost | the live notes |

### The live notes

One line each, appended as it happens:

```
go <owner>: <item id> <item id> …
round <n> <item id>: PR <N> at <sha>
aside <item id>: <the question, in one sentence>
done <item id>: #<ticket>, PR <N>, <n> round(s), <minutes> min, <tokens> tokens (<per agent>)
release <name>: PR <N>
stopped: <where you were>
```

Time and tokens are what the harness reports for each agent. What it does not report is `unknown`.

## Start, or take over

1. **Fetch and list:** `git fetch origin`, then `python3 aiOS/tools/vault/open-items.py --build <effort>`. The effort's note must name its branch (`[branch:: effort/<slug>]`); without one there is nothing you may merge into, so stop and say so.
2. **Read the live notes** from the top, and the effort's note on its branch.
3. **Find the `go`.** With none in the live notes and none from the owner in this session, show the list and ask for it. Write a new one down with the id of every ticket it covers.
4. **Pick up what is open.** An open PR into the effort branch belongs to the ticket it closes: go to the step it has reached, and count on from its last `round` line. An open release PR means the branch is [frozen](#release).

**Done when** you can name the next ticket, or why there is none.

## Build, one ticket at a time

Before each step, look for a [stop](#stop).

### 1. Choose

Fetch, then read `--build <effort> --json`. A release point that is `ready` comes first: go to [Release](#release), which also says what may go on while its PR is open. Otherwise take the first ticket that is `ready`, assigned to `agent`, named in the `go`, and not `aside` with a question the map does not carry yet.

**Ready tickets that change only vault notes go to one builder together,** as one PR with one inspection.

None left: go to [Back to planning](#back-to-planning).

### 2. Build

Dispatch a **fresh builder** with this brief:

```
Build open item <id> of <effort>, in <src>: <desc>
Its approved plan and its corrections are the lines under it. Its ticket: <#N>.
Work in a worktree of your own, on a branch from origin/<effort branch>.
Read the project's instruction file, and *Builder* in aiOS/runbooks/local/orchestrator.md.
Open a pull request into <effort branch> that closes the item in its own diff.
Stop and report a question when a choice is covered by no decision, criterion or design,
or when criteria contradict each other or the code.
Report the PR, its head sha, what you tested, every departure, and every question.
```

**Done when** there is a PR whose head the builder named, or a question.

### 3. Inspect

Write the `round` line, then dispatch a **fresh `inspector`** with the PR number and nothing else: your view of the change would become its view. A PR over the review cap goes through [[review-orchestrator.runbook]].

- **`Approve`**: go on.
- **Anything else**: the builder gets the PR's threads and fixes them. Continue the same builder where the harness can; otherwise brief a new one with the PR. Its push starts the next round, at this step.

**Three rounds are the limit for a ticket.** Not approved after the third, set it aside with what is still disputed.

### 4. Record, when the ticket completes a flow

Only when `completes` names a flow. Dispatch the `testbench` with the flow's name, every ticket of it (`flows` in the JSON) with its criteria as `pr.py story` gives them, the ticket's own branch, and the PR's head sha.

- **No criterion `fails`**: send the owner the recording now, and go on without waiting for an answer.
- **A criterion `fails`**: the builder gets the report and fixes it. The push is a new commit, so it starts the next round at step 3 and is recorded again.
- **`attach` was refused, or nothing was recorded**: hold the merge, and set the ticket aside with what the testbench said. An older recording of the same commit may still read as good.

### 5. Merge

Run the merge script. A refusal names the step to go back to: a review or a package that is not for the latest commit is step 3 or 4 again. A protected file is the owner's to merge: tell them the PR is ready, and set the ticket aside until they did.

**Done when** the script has merged, a fetched `--build` shows the ticket `done`, and its `done` line is written. Then choose again.

## Set a ticket aside

For a choice nothing covers, criteria that contradict each other or the code, and a ticket not approved after three rounds.

1. **Write the `aside` line at once.** It holds the ticket until the map does.
2. **Put the question on the map with the next PR that merges:** that builder also adds it as an item (`[needs:: grill]`, assigned to the owner), with an `[after:: <its id>]` on every ticket it holds. When no PR is coming, a builder makes one for the questions alone.
3. **Go on with the next ticket.** The PR of the one set aside stays open as it is.

**What another person must give** (an answer, a design, access) is a request to them, not a question for the owner. Its item is `[status:: blocked]` on that person, written as *Where things live* in the `wayfinder` skill says; tell the owner it is ready to send.

## Back to planning

Nothing is left that you may build. Land every question that is still only in the live notes ([Set a ticket aside](#set-a-ticket-aside), 2). Then send the owner one message:

- what was built since the `go`, and each flow's recording;
- **every question, each with your recommendation,** to be answered in one sitting;
- what waits on another person, and what waits on the owner's own tickets;
- what the round cost.

End your turn. The answers reach the map through planning, and the next `go` starts the next build.

## Release

At a release point that is `ready`, its ticket and all before it are done and no flow is half built.

1. **Open the PR from the effort branch into the base branch,** as the project's note says. Its body names each ticket, each flow with its recording, **every `gap` with its reason** (`evidence.py result`), and what was set aside. Write the `release` line and tell the owner.
2. **The effort branch is now frozen.** Only a fix that answers a finding on this PR merges into it: built, inspected and merged by the steps above, and its flow recorded again when it changes what the recording shows.
3. **After each fix, tell the owner which commits came after their last look.** A tracker may keep an approval across a push.
4. **Meanwhile one next ticket** may go through steps 1 to 4, and then waits.

The owner reviews, approves and merges. **Done when** `--build` shows the point `released`, which ends the freeze. Bring the waiting ticket's branch up to the effort branch; a new head needs a new review.

## Stop

The owner's word `stop`, or the project's stop file. Let the running agent finish its step, write the `stopped` line, tell the owner where you are, and end your turn. Start again on the owner's word, at [Start, or take over](#start-or-take-over).
