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
4. <!-- nn:go-list --> **You build what the owner's `go` named,** and fixes to what it built: a finding on its release PR, or a recording that fails [at the release point](#release). A ticket added later waits for the next `go`.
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
| **Base branch** | how the base branch is brought into the effort branch: a job that does it, or the builder's steps for a PR that does, from a branch of its own |
| **Work item** | the standing ticket for a PR that has none of its own (the base branch brought in, questions for the map), which that PR links. It has an acceptance criterion per kind of PR, worded so that the other kinds meet it too, for example *a PR that brings the base branch in changes nothing else* and *a PR for questions adds each as an item on the map*: the `inspector` approves no PR without a work item, or whose work item has no criteria |
| **Protected files** *(optional)* | the paths only a person may merge |

**The merge script is the project's, and it checks the reports itself.** It merges only when all of these hold, and says which one does not:

- `open-items.py --build <effort> --json`, after a `git fetch`, exits 0, and the PR's target is the `branch` it names. With no `branch`, the effort has none and nothing may merge.
- The PR's head holds the effort branch's latest commit. Behind it, the review and the recording were of a state the branch will never have.
- `pr.py verdict --pr <N>` says `Approve` and `"current": true`. It reads only a review posted from the account that runs it. Exit 3 is no review and any other non-zero exit an error; neither is an approval.
- **When the ticket completes a flow** (`completes` in that JSON; it can name more than one), for **each** flow it completes: `evidence.py result --ticket <id> --commit <the PR's head>` has a package for that flow. It holds every criterion of the ticket and names every other ticket of the flow (`flows`), none is `fails`, and at least one is `shown`. Exit 3 is no package and any other non-zero exit an error. **The last `recorded` or `refused` line in the live notes for that ticket, flow and commit is `recorded`:** a refused `attach` leaves an older package in place that reads as good, and only those lines tell the two apart.
- **A fix to work that is already merged** names the ticket it corrects. That ticket is done, so `completes` no longer lists its flows: the check above holds for each of its `flows` instead, under that ticket. The one way past it is an `unchanged` line for that flow and commit, for a fix that changes nothing a recording shows.
- A change to the app belongs to a ticket that names its `flow::`. Without one, nothing says whether a recording is due.
- No release PR of the effort is open, unless this PR is such a fix.
- **A PR that only brings the base branch in** needs the review, the target, a head that is not behind and no protected file, and nothing else. It is one when every commit of its own is a merge: `git rev-list --no-merges <head> ^<effort branch> ^<base branch>` prints nothing. So a finding on it is fixed in the merge commit itself, by making that merge again. It may merge while a release PR is open, and it is merged **with a merge commit**: squashed, git forgets that the base is in, and the same conflicts come back.
- Any other PR without a ticket of its own changes only vault notes.
- The diff touches no protected file. On a PR that brings the base branch in, only one that differs from the base's own copy counts.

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
build <branch>: <item id>
round <n> <item id>: PR <N> at <sha>
recording <item id>: <flow> at <sha>
recorded <item id>: <flow> at <sha>
refused <item id>: <flow> at <sha>
unchanged <item id>: <flow> at <sha>, <why the fix needs no recording>
aside <item id>: <the question, in one sentence>
resume <item id>: <the answer, or why its rounds start again>
done <item id>: #<ticket>, PR <N>, <n> round(s), <minutes> min, <tokens> tokens (<per agent>)
release <name>: PR <N>
stopped: <where you were>
```

A PR with no item of its own (a fix to merged work, the base branch brought in, questions for the map) has the same lines with `PR <N>` for `<item id>`, and its `build` line says in one word what it is, since there is no number yet: `fix`, `base` or `questions`. A fix is recorded under the ticket it corrects.

Time and tokens are what the harness reports for each agent. What it does not report is `unknown`.

## Start, or take over

1. **Fetch and list:** `git fetch origin`, then `python3 aiOS/tools/vault/open-items.py --build <effort>`. The effort's note must name its branch (`[branch:: effort/<slug>]`); without one there is nothing you may merge into, so stop and say so.
2. **Read the live notes** from the top, and the effort's note on its branch.
3. **Find the `go`.** With none in the live notes and none from the owner in this session, show the list and ask for it. Write a new one down with the id of every ticket it covers.
4. **Pick up what is open,** from the live notes and the open PRs into the effort branch:
   - **A ticket with a PR**: go to the step it has reached. Its rounds count on from the last `round` line after its last `resume`. When `pr.py verdict` has no review of that line's commit, its inspection was cut off: inspect again under the same number.
   - **A `recording` line with no `recorded` or `refused` after it**: wait for a testbench that is still running. Otherwise read `evidence.py result` for that commit. A package there is the one it attached, when no earlier line names that flow and commit: write its `recorded` line. With an earlier line you cannot tell which recording it is, so treat it as refused. With no package there, record again.
   - **A ticket set `aside` and not resumed**: leave its PR alone.
   - **A `build` line with no PR**: its builder may still be running. Wait for it when the harness shows that it is; otherwise dispatch a new one on the same branch.
   - **A release PR**: the branch is [frozen](#release).

**Done when** you can name the next ticket, or why there is none.

## Build, one ticket at a time

Before each step, look for a [stop](#stop).

### 1. Choose

Fetch, then read `--build <effort> --json`. A release point that is `ready` and not held by a ticket set aside comes first: go to [Release](#release), which also says what may go on while its PR is open. Otherwise take the first ticket that is `ready`, assigned to `agent`, named in the `go`, and not `aside`, unless it can be resumed.

**A ticket set aside is resumed** when the map answers its question (it is `ready` again, and the question's item is done), or on the owner's word when there was none for the map. Write its `resume` line; its rounds start again at 1. With a PR still open, a builder brings it up to the effort branch, which moved on meanwhile, and works the answer in when it changes the work. Then go on at step 3.

**Ready tickets that change only vault notes go to one builder together,** as one PR with one inspection.

None left: go to [Back to planning](#back-to-planning).

### 2. Build

Write the `build` line, then dispatch a **fresh builder** with this brief:

```
Build open item <id> of <effort>, in <src>: <desc>
The lines under it are its corrections. Its ticket: <#N>.
Its approved plan is the lines under <each of its `plans`: desc, in src>, or: it has none.
Work in a worktree of your own, on the branch <name>, from origin/<effort branch>.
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

Only when `completes` names a flow; with more than one, each is recorded. **A fix to merged work** is recorded too, before it merges, for each of its ticket's `flows`; when it changes nothing a recording shows, write its `unchanged` line instead. Write the `recording` line, then dispatch the `testbench` with the flow's name, every ticket of it (`flows` in the JSON) with its criteria as `pr.py story` gives them, the PR's branch, and the PR's head sha. Say whose branch it is: this ticket's own, not merged yet, into the effort branch, which holds the flow's other tickets.

- **Attached, and no criterion `fails`**: write the `recorded` line, send the owner the recording, and go on without waiting for an answer.
- **Attached, and a criterion `fails`**: write the `recorded` line. The builder gets the report and fixes it. The push is a new commit, so it starts the next round at step 3 and is recorded again. When this was the third round, set the ticket aside with the report instead.
- **`attach` was refused, or nothing was recorded**: write the `refused` line, hold the merge, and set the ticket aside with what the testbench said. A stored package stays until a person removes it, and until then `attach` refuses every other recording of that flow at that commit.

### 5. Merge

Run the merge script. A refusal names the step to go back to: a review or a package that is not for the latest commit is step 3 or 4 again. A head that is behind the effort branch is brought up to it by the builder; write its `resume` line first, since its rounds start again at 1. A package that lacks a criterion or a ticket, or shows nothing, cannot be replaced at that commit: set the ticket aside and say what it lacks, so that the owner can have it removed and the flow recorded again. A protected file is the owner's to merge: tell them the PR is ready, and set the ticket aside until they did.

**Done when** the script has merged, a fetched `--build` shows the ticket `done`, and its `done` line is written. Then choose again.

## Set a ticket aside

For a choice nothing covers, criteria that contradict each other or the code, a ticket not approved, or with a recording that still `fails`, after three rounds, a recording that was refused or lacks something, and a protected file. For the last two, tell the owner what to do; nothing goes on the map, and you resume the ticket on their word.

1. **Write the `aside` line at once.** It holds the ticket until its `resume` line.
2. **Put the question on the map with the next PR that merges:** that builder also adds it as an item (`[needs:: grill]`, assigned to the owner), with an `[after:: <its id>]` on every ticket it holds. When no PR is coming, a builder makes one for the questions alone.
3. **Go on with the next ticket.** The PR of the one set aside stays open as it is.

**What another person must give** (an answer, a design, access) is a request to them, not a question for the owner. Its item is `[status:: blocked]` on that person, written as *Where things live* in the `wayfinder` skill says; tell the owner it is ready to send.

## Back to planning

Nothing is left that you may build. Land every question that is still only in the live notes ([Set a ticket aside](#set-a-ticket-aside), 2). **While a release PR is open they cannot land:** send them all the same, and land them first when the freeze ends. Then send the owner one message:

- what was built since the `go`, and each flow's recording;
- **every question, each with your recommendation,** to be answered in one sitting;
- what waits on another person, and what waits on the owner's own tickets;
- what the round cost.

End your turn. The answers and new tickets reach the map through planning, in a PR into the **effort branch**, because `--build` reads the map there; while a release PR is open, that PR waits too. The next `go` starts the next build.

## Release

At a release point that is `ready`, its ticket and all before it are done and no flow is half built.

1. **Bring the base branch in first,** as the project's note says, when it has moved. After a release that was merged as one commit it always has.
2. **See that every flow this release brings was recorded as it now is:** its last `recorded` line is of a PR that has merged, or of the effort branch itself, that package has no `fails`, and no other PR of that flow merged after it, except one with an `unchanged` line. A flow whose last ticket was scoped out usually fails this, since nothing completed it (`--build` warns). Record it as in step 4, on the effort branch, under one of its tickets. A criterion that `fails` is a fix to that ticket, built, recorded and merged by the steps above. A refused recording sets that ticket aside, and holds the release until the owner has acted.
3. **Open the PR from the effort branch into the base branch,** as the project's note says. Its body names each ticket, each flow with its recording, **every `gap` with its reason** (`evidence.py result`), and what was set aside. Write the `release` line and tell the owner.
4. **The effort branch is now frozen.** Two things may merge into it, by the steps above: a fix that answers a finding on this PR, with its flow recorded again unless it changes nothing a recording shows; and the base branch, when the PR conflicts with it.
5. **After each merge, tell the owner which commits came after their last look.** A tracker may keep an approval across a push.
6. **Meanwhile one next ticket** may go through the build's steps 1 to 4, and then waits.

The owner reviews, approves and merges. **Done when** `--build` shows the point `released`, which ends the freeze. Bring the waiting ticket's branch up to the effort branch. The new head needs a new review, so write its `resume` line first: its rounds start again at 1.

## Stop

The owner's word `stop`, or the project's stop file. Let the running agent finish its step, write the `stopped` line, tell the owner where you are, and end your turn. Start again on the owner's word, at [Start, or take over](#start-or-take-over).
