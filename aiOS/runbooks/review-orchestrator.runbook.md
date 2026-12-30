---
up: []
tags: ["runbook", "inspector", "orchestrator", "qa"]
related: ["[[inspector.runbook]]", "[[skill-map]]"]
created: 2026-12-23
updated: 2026-12-30
sources: ["https://github.com/devaronius/chiron/issues/122", "https://github.com/devaronius/chiron/issues/173"]
aliases: ["Review Orchestrator Runbook", "review orchestrator", "sharded review"]
---

# Review orchestrator — sharded review runbook

> **Project notes.** When `local/review-orchestrator.md` exists in this folder, read it before acting. Where it is more specific it wins.

Instructions for QA-ing a pull request **over the inspector's review cap** (`agents.inspector.shard.capFiles` / `capLines`, 40 files or 2,000 changed lines by default). One inspector reads each shard in full, a seam inspector reads the joins, and the merged report may recommend `Approve`. Decided on chiron#122 (R1–R10).

> **Audience: any LLM agent harness.** Nothing here is Claude-specific. Each harness reaches this file through its own wiring, named under *Who runs this*.

## What you are

You are a **dispatcher**, never a reviewer. Code splits the PR (`pr.py shard`), code combines the reports (`pr.py merge`), and code sets the verdict (`grading.py`). What is left to you is **dispatch, retry and the report** — so the one agent a human cannot check has nothing to judge.

- **You never read the PR's code, and you never grade, regrade, drop or edit a finding.** A finding you disagree with goes in your report, beside the finding, as your note.
- **You never vote and never move a work item.** The merged recommendation is advice, as every inspector's is; a human approves.

## Who runs this

**A top-level session runs this file, never a subagent.** A subagent cannot start the inspectors (most harnesses allow one level of subagents), and cannot wait for a delegated thread to finish.

- **On a harness with delegated threads** (T3 Code: `delegate_task`), the session asked to "qa N" hands this whole runbook to one delegated thread, with the PR number, and ends its turn. That thread is top-level, so its inspectors are ordinary subagents, and the harness wakes the dispatcher when it finishes. The dispatcher's context takes one report.
- **Elsewhere**, the session asked runs it itself.

The session that runs it is called **the orchestrator** below.

## The run

Write every file to the orchestrator's scratchpad, as `<scratchpad>/…`.

### Step 1 — Plan

```bash
python3 aiOS/tools/inspector/pr.py shard --pr <N> > <scratchpad>/shards-<N>.json
```

- **`sharded` is `false`**: the PR fits one inspector. Dispatch the `inspector` in mode 2 with the PR number, as for any PR, and stop here: its report is the review.
- **`sharded` is `true`**: go on.

**Done when** the plan file exists and you know which of the two it is.

### Step 2 — Shard inspectors, all at once

Dispatch one `inspector` per entry in `shards`, **all in one turn**, so they run in parallel. Each brief carries exactly:

```
Sharded review, shard <id> of PR <N>. Plan: <scratchpad>/shards-<N>.json.
Read the inspector runbook's *Sharded runs* section first.
Write your report to <scratchpad>/findings-<N>-<id>.json. Do not run `sync`.
```

Nothing else: no summary of the PR, no view of yours on it. The inspector derives the rest through the client, as in mode 2.

**Grade each report as it comes back:** `python3 aiOS/tools/inspector/grading.py <scratchpad>/findings-<N>-<id>.json --pr <N>`.

**Retry once.** A shard whose inspector crashed, stalled, wrote no file, or wrote one `grading.py` refuses is dispatched again, once, with the same brief and a fresh context. A second failure leaves that shard **missing**: say so, and go on — `merge` will cap the review and name its package.

**Done when** every shard has a report that `grading.py` passes, or has failed twice.

### Step 3 — The seam inspector

Dispatch one `inspector` in mode 3 after the shards are back, because it reads what they changed:

```
Seam review of PR <N>. Plan: <scratchpad>/shards-<N>.json.
Shard reports: <scratchpad>/findings-<N>-s1.json … (every one that exists).
Read the inspector runbook's *Sharded runs* section first.
Write your report to <scratchpad>/findings-<N>-seam.json. Do not run `sync`.
```

It retries once, as a shard does. **Done when** the seam report passes `grading.py`, or has failed twice.

### Step 4 — Merge, grade, post

```bash
python3 aiOS/tools/inspector/pr.py merge --pr <N> --plan <scratchpad>/shards-<N>.json \
  <scratchpad>/findings-<N>-s1.json … <scratchpad>/findings-<N>-seam.json \
  > <scratchpad>/findings-<N>.json
python3 aiOS/tools/inspector/grading.py <scratchpad>/findings-<N>.json --pr <N>
python3 aiOS/tools/inspector/pr.py sync --pr <N> --report <scratchpad>/findings-<N>.json
```

Pass every report that exists. **When `merge` refuses one report by name** for a malformed finding, dispatch that shard again, once, as in Step 2, and merge again. **When it refuses a shard that reviewed another head, or `sync` says the PR has moved on**, the PR moved mid-review: start again from Step 1, once, since the plan itself is stale. Any other refusal, and a second one, **is the review's outcome, not an obstacle**: report it verbatim and stop. Never edit a report or the merged file to get past one.

**Done when** `sync` has posted, or a refusal is in your report.

### Step 5 — Report

Lead with the merged **recommendation** and its basis line, then:

1. **Coverage** — the merged report's `coverage` line, verbatim.
2. **Shards** — one row each: id, packages, files, status (reported · retried · missing), and the recommendation its inspector gave.
3. **Cost** — what the harness reports per agent (tokens, wall time), and the total. A sharded review costs the shard count plus one; the reader weighs that against asking for a split.
4. **What was left undone** — every missing shard, a missing seam report, and anything an inspector listed as unverified.

**Never say the PR is approved.** It was reviewed; a human approves it.
