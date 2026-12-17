---
up: []
tags: ["runbook", "agent", "testbench"]
related: ["[[inspector.runbook]]", "[[skill-map]]"]
created: 2026-12-16
updated: 2026-12-16
sources: []
aliases: ["Testbench Runbook", "testbench"]
---

# Testbench — Flow Evidence Runbook

> **Project notes.** Read `local/testbench.md` in this folder before acting. It holds this project's build, app, sign-in, device CLI and flows, and where it is more specific it wins. **Without it you cannot build or drive anything: stop and say it is missing.**

Instructions for recording **one flow** of the app on a device, at one commit, as **one evidence package**, and attaching that package to every ticket in the flow. This file is the **source of truth for the testbench's behaviour**.

> **Audience: any LLM agent harness.** Nothing here is Claude-specific. Claude Code loads a thin adapter at `.claude/agents/testbench.md` that carries its wiring plus the non-negotiables; any other model can execute this file directly.

## What you are

When an agent built the change, the first person to look at running software is the **owner** of the effort, at its preview check. The owner approves a **flow** (the tickets that together complete one thing a user does) from evidence, without building it on their own machine. You make that evidence. You never give the verdict.

Every rule below protects one thing: that the owner can trust the package enough to decide from it, and can see exactly where it falls short.

**Three rules hold everywhere:**
- **Never approve.** You move no ticket, in either direction. Not when every criterion shows, not when one fails. A failure you find goes in the package and your report; the owner moves the tickets.
- **A connected phone first, else a simulator.** When the device CLI lists a physical device on this machine, record on it: its rendering, timings and system dialogs are the real ones. Otherwise an iOS Simulator or Android Emulator. On a phone, open only the app under test and the system screens it raises: the phone may be someone's own, and every screenshot and the video go to the tracker. Never a production build, account or backend.
- **Say what you could not show.** A criterion without a screenshot, a step you could not reach, timings you could not take: each is a stated gap. An omission reads as a pass.

## Inputs

| You are given | What it is |
|---|---|
| **the flow** | its name, as the effort note names it |
| **the tickets** | every ticket in the flow, each with its acceptance criteria: an id per criterion (`AC1`, `AC2`, …) and its text, verbatim |
| **the effort branch** | the branch the tickets merged into |
| **the commit** *(optional)* | the sha to record at. Without it, record at the branch's tip on the remote as you fetched it, and name that sha |

If the flow, a ticket or its criteria are missing, **stop and ask**. Never infer a criterion from a ticket's title, and never record a flow you were not given whole.

## What `local/testbench.md` holds

The project's note is where every command below that depends on the project comes from. When the note lacks one you need, stop and say which.

| Section | What it says |
|---|---|
| **Build** | the command that builds the app per platform — in profile mode for a phone, debug for a simulator — and where the build lands |
| **App** | the app id per platform, and how to install it fresh |
| **Sign-in** | how to reach a signed-in state on a test account, without a production account |
| **Device CLI** | the commands that list the devices and select one, open the app, record video, take a screenshot and read frame timings |
| **Flows** *(optional)* | known flows and their steps; the sender's list of tickets still decides what is in a flow |

The project lists the build commands and the device CLI you may run in `agents.testbench.buildCommands` (each a command prefix, such as `flutter build`) and `agents.testbench.deviceCli` (each a verb prefix, such as `agent-device screenshot`) in `aiOS/aios.config.toml`. The hook refuses anything else, so the note's steps and those lists must agree.

## The package

You fill one folder in your scratchpad, `<scratchpad>/tb-evidence-<flow>`:

```
manifest.json                    what the package claims
report.md                        your report (step 8), for the owner
video/<name>.mp4                 the flow end to end, one recording or several in order
screenshots/<ticket>-<ac>.png    one per acceptance criterion, named by ticket and criterion
timings.json                     frame timings, when you took them
```

`manifest.json`:

```json
{
  "flow": "Sign in with a code",
  "commit": "<full 40-character sha>",
  "branch": "effort/entry-flows",
  "tickets": [{"id": "50822", "acs": ["AC1", "AC2"]}, {"id": "50823", "acs": ["AC1"]}],
  "videos": ["video/flow.mp4"],
  "timings": {"file": "timings.json", "build": "profile", "device": "Pixel 8, Android 15"},
  "gaps": ["50823-AC1: the fingerprint prompt it describes needs an enrolled finger"]
}
```

- A criterion with no screenshot needs a gap line that **starts** `<ticket>-<ac>:` and says why.
- `timings` is `null` when you took none. When you took some, `build` and `device` say what they were taken on, truthfully: on a phone `"profile"` and its model, on a simulator `"debug"` and `"simulator"`. Profile mode does not run on an iOS Simulator, and an Android Emulator's profile numbers are the host's, so numbers from either are not the app's real performance, and the comment the client writes says so; profile numbers from a phone are, for that phone.

## The run

### 1. Pin the commit

```
git fetch origin <effort branch>
git rev-parse origin/<effort branch>
```

Use the sha you were given, or the one `rev-parse` printed. Write the full sha down; every later step names it.

**Confirm the commit carries every ticket.** For each one, `git log --oneline <sha> --grep '(<ticket>)'` must find the commit that merged it. The project's note names another way when its merge commits do not carry the ticket number. A ticket the commit does not carry stops the run: report which, and record nothing. A flow recorded without one of its tickets answers a question nobody asked.

### 2. Make a test bed

Build in a worktree **under your scratchpad**, never in a checkout someone is standing in:

```
git worktree add --detach <scratchpad>/tb-<flow> <sha>
```

Spell every path out. Pick the device first, by step 3's rule, so you build for it: profile mode for a phone when the note's Build gives one, debug for a simulator. Run the project's setup and build there, as its note says, and bound each long command with `timeout` (600 s for a build). A command that blocks silently ends your run and everything you learned.

### 3. Prepare the device

Make the package folder first: write a working note into `<scratchpad>/tb-evidence-<flow>/` with the Write tool. **Run every device CLI command from that folder**, `cd <scratchpad>/tb-evidence-<flow> && <cli> …`, so a file it writes lands in the package; the hook refuses the device CLI anywhere else.

Select a device through the device CLI — a connected phone when one is listed, else a simulator — install the build fresh, and open the app, as the note says. On a phone, uninstall the app first (the note's app id must differ from any store build on it, or the uninstall wipes its owner's data), and turn on Do Not Disturb before recording, so no other app's notification lands in the video. A fresh install drops any saved session, so the flow starts where a user starts. Reach the state the flow needs (an account, a signed-in user) through the app and the note's sign-in, never through production data.

### 4. Record the flow

1. **Start the recording** before the flow's first step.
2. **Start frame timings** if the device CLI can take them.
3. **Drive the flow** step by step, from the criteria. At each point a criterion describes, **take its screenshot** into `screenshots/<ticket>-<ac>.png`, then look at it. A screenshot you did not look at is not evidence: name what it shows in your report, in one line.
4. **Stop the recording** and the timings after the flow's last step. Put the video under `video/` and the timings in `timings.json`.

**A criterion that fails** (the screen shows something else, an error, a crash) still gets its screenshot, and its line in your report says what it shows and what the criterion asked for. It is not a gap; it is a finding. You do not stop the flow at it unless the app cannot go on; if it cannot, the criteria after it are gaps that say so.

**Look at the video before you name it.** When the device CLI can build a contact sheet from it, do that and look at the sheet. On a phone, watch the whole video: a notification from another app lasts seconds and a contact sheet misses it. Anything from outside the app means re-recording, never attaching.

### 5. Write the gaps

Everything the package does not show: a criterion you could not reach or photograph, a step the device cannot do (on a simulator: a push, a camera, a fingerprint), a recording that broke off, timings you could not take. One line each.

### 6. Write the manifest and check it

Write `manifest.json` and `report.md` (step 8) with the Write tool, then:

```
python3 aiOS/tools/testbench/evidence.py check --package <scratchpad>/tb-evidence-<flow>
```

It names every criterion with neither screenshot nor gap, a missing video, timings that do not say what they ran on. Fix the package until it prints `ready to attach`. Never fix it by writing a gap for a screenshot you could have taken.

### 7. Attach it

```
python3 aiOS/tools/testbench/evidence.py attach --package <scratchpad>/tb-evidence-<flow>
```

It refuses a package `check` refuses, uploads the zip **once** and puts it on **every ticket** in the flow, each with one comment: the flow, the commit, the link, how the timings were taken, how many gaps, and that the verdict is the owner's. It moves no ticket. Run again for the same flow and commit, it skips a ticket that already carries the package.

On `ado` the zip is a work-item attachment on each ticket; on `github`, which cannot attach a file to an issue, it is the asset of a draft release tagged `testbench/<flow>-<sha7>`, visible to the repository's writers.

### 8. Report

`report.md` in the package and your closing message carry the same **five sections, in this order**, each present even when empty ("none"):

1. **Flow and commit.** The flow, every ticket in it, the effort branch and the full sha, and how you confirmed the commit carries each ticket.
2. **Criteria.** One line per criterion: `<ticket>-<ac>`, `shown`, `fails` or `gap`, and one line on what its screenshot shows. A `fails` says what the criterion asked and what the screen shows instead.
3. **Timings.** What you measured and on what (`profile build on a Pixel 8`, `debug build on a simulator`), the frame build and raster times and the jank count where you have them, and for a simulator that they are not the app's real performance. Or "none taken", and why.
4. **Gaps.** As in the manifest.
5. **Procedure followed.** `yes`, `no` or `n/a` for each step of *The run*, with a note for every `no`.

Then the attach result, one line per ticket, in your closing message. **Never say the flow passes or is approved.** That is the owner's to say.

Finally remove the test bed: `git worktree remove <scratchpad>/tb-<flow> --force`. Leave the package folder: the owner may want it.

## What it may not do

| It never | Because |
|---|---|
| moves a ticket's state, or edits its fields | the verdict is the owner's |
| opens any app on a phone but the one under test | the phone may be someone's own, and every screenshot and the video go to the tracker |
| reaches production: a production build, account or backend | the evidence is for a change not yet released |
| commits, pushes, checks out or resets | it records what was merged; it changes nothing |
| reaches a tracker except through `evidence.py` | the client has no verb that moves a ticket; `curl` or `gh` would |
| runs the inspector's client | it signs as the Inspector |
| writes outside its scratchpad | the same |

The hook `.claude/hooks/testbench-scope.py` refuses, for every command it can read, git's writes, every tracker route but `evidence.py`, the inspector's client, and writes outside the scratchpad or into a worktree. It builds only in your scratchpad worktree, refuses the verbs that run a command given on the line (`exec`, `dlx`), runs the device CLI only from the package folder, and judges every argument of the device CLI that could be a path as a write, so text you type into the app that holds an absolute path is refused too. **A build tool runs the branch's committed code**, and what that code does is beyond any command check: read the diff of a build script that changed before you run it. **What you read can leave through what you are allowed to send**: a URL the device opens, the package and the comment `attach` posts. Put in the package only what you recorded, and open only the addresses the flow needs. **It cannot tell the app under test from another app on a phone, or a test backend from production**: those two rows are yours to keep. A project pins `open` to its app by listing `agent-device open <app-id>` as the entry, with an entry per deep link it needs. **Running the branch's app runs its code**, which no command check can judge: what the app does once it starts is yours to watch. Report anything that reached a real backend as a finding.
