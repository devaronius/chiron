---
name: daily-librarian
description: Evening vault maintenance sweep — diagnose, apply tier-1 fixes, reconcile the wiki, regenerate vault-report.md
schedule: "At 6:00 PM, every day"
cron: "0 18 * * *"
enabled: true
requires: []
---

**Stop first when this schedule is switched off:** if `schedules.off` in `aiOS/aios.config.toml` lists `daily-librarian`, report "daily-librarian is off in aiOS/aios.config.toml" and stop before any step.

Run the **librarian** maintenance sweep for this vault. Work in the checkout the job started in, which may be the main checkout or a linked worktree, and which a scheduler may reuse from run to run: resolve it as `$REPO`, from `$VAULT_REPO` when the scheduler sets it, otherwise with `git rev-parse --show-toplevel` from the working directory, and run every step from there. Never `cd` to another checkout: a worktree harness forbids leaving its own directory, and the main checkout may hold someone's uncommitted edits. If neither resolves to a checkout holding `aiOS/`, report that and stop; never guess a path. Leave real changes uncommitted for a human to review (a sweep with none ends at step 6; the next run moves unreviewed ones to a local branch), and name the checkout you worked in at the top of the summary.

The goal: keep the vault and the compiled wiki healthy without a human in the loop — repair what is deterministic, and write everything else up as proposals rather than acting on it.

This runs in the **evening, after the day note lands**, so the day's note is compiled the same day instead of waiting for the next morning. Wiki sync is step 3 of this sweep rather than a routine of its own: as a separate morning job it compiled the wiki hours *before* the day note it was meant to pick up.

Steps:

0. **Sync the checkout.** A scheduler that keeps one checkout between runs hands this run whatever the last sweep left. Run this block from the working directory (it resolves `$REPO` itself when the shell lost it; `BASE` is `baseBranch` in `aiOS/aios.config.toml`):

   ```bash
   REPO="${REPO:-${VAULT_REPO:-$(git rev-parse --show-toplevel)}}" || exit 1
   BASE="$(sed -n 's/^baseBranch *= *"\([^"]*\)".*/\1/p' "$REPO/aiOS/aios.config.toml" 2>/dev/null | head -n 1)"
   BASE="${BASE:-main}"
   g() { git -C "$REPO" "$@"; }
   pause() { echo paused; exit 0; }
   clean() { [ -z "$(g status --porcelain)" ]; }
   g fetch --quiet origin "$BASE" || exit 1
   if [ "$(g rev-parse --path-format=absolute --git-dir)" = "$(g rev-parse --path-format=absolute --git-common-dir)" ]; then
     clean && [ "$(g branch --show-current)" = "$BASE" ] || pause
     g merge-base --is-ancestor HEAD "origin/$BASE" && g merge --quiet --ff-only "origin/$BASE" || pause
   else
     if g symbolic-ref -q HEAD >/dev/null; then
       clean || pause
     else
       [ "$(g rev-list --count "origin/$BASE..HEAD")" -eq 0 ] || pause
       if ! clean; then
         for f in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD rebase-merge rebase-apply; do
           [ ! -e "$(g rev-parse --path-format=absolute --git-path "$f")" ] || pause
         done
         KEPT="librarian/unreviewed-$(date +%Y%m%d-%H%M%S)"
         g add -A && TREE="$(g write-tree)" || exit 1
         COMMIT="$(g commit-tree "$TREE" -p HEAD -m "librarian: unreviewed sweep, kept by the next run")" || exit 1
         g branch "$KEPT" "$COMMIT" && g switch --quiet "$KEPT" || exit 1
         echo "kept $KEPT"
       fi
     fi
     g switch --quiet --detach "origin/$BASE" || exit 1
   fi
   echo synced
   ```

   - **`synced`:** the checkout now holds the latest base branch, so the sweep reads what was merged last, never an older vault. A linked worktree is detached, so a branch a reviewer committed on and merged never blocks the next sweep; a main checkout moves forward only when it is clean on the base branch.
   - **`kept <branch>`, before `synced`:** the last sweep's work was still uncommitted, so the block committed it to that local branch and moved on; otherwise one unreviewed sweep would stop every later one. Name the branch in the summary. This sweep finds again whatever still applies, so the branch only matters to someone who wants that older work. Never merge, push or delete it.
   - **`paused`:** the sweep would read stale or someone's work: uncommitted changes in a main checkout, on a named branch or in the middle of a merge or rebase, a main checkout off the base branch or ahead of it, or commits on a detached HEAD that the base branch lacks. Change nothing, send **one** push notification where the harness has one (Claude Code: `PushNotification`) saying `daily-librarian paused: <$REPO> holds unreviewed work or is not on the latest <BASE>; push the work from a new branch or discard it, and put a main checkout back on <BASE>, to resume`, report the same line and stop. A report into an unattended thread is read by nobody until someone opens it, which is why the stop is pushed.
   - **A non-zero exit** (no remote, or the fetch or the switch failed): stop with that error.
1. Read the runbook `aiOS/runbooks/librarian.runbook.md` and follow it exactly. It is the source of truth for the sweep, the tier-1 fix table, and the proposal format. (Claude Code users: the `librarian` subagent at `.claude/agents/librarian.md` wraps the same runbook — delegate to it rather than doing this inline.)
2. Diagnose with `python3 aiOS/tools/vault/vault-report.py`, then read the `vault-report.md` it writes.
3. Reconcile any wiki drift per the wiki-sync skill named in [[skill-map]]. Re-snapshot with `python3 aiOS/tools/wiki/wiki-sync.py --update` **only if you reconciled everything** — it is all-or-nothing and will silently baseline drift you skipped. It also appends code identifiers to catalog rows' `aliases`; commit those rows with the notes.
   Then finish each open research branch per the runbook's step 3b (`python3 aiOS/tools/vault/finish-research.py list`).
4. Apply tier-1 fixes only (broken wikilinks, missing frontmatter, missing `sources:`, stale `updated:`, dead aiOS paths, skill-map drift). Re-run `python3 aiOS/tools/vault/open-items.py` if any `[status::]` changed.
5. Re-run `vault-report.py`, then write your proposals under the `<!-- LIBRARIAN:PROPOSALS -->` marker in section 6, including the spec-vs-code disagreements of the five efforts whose turn it is and those carried from earlier turns (`python3 aiOS/tools/vault/spec-check.py`, runbook step 5). Raise them as proposals only; never edit the note or the code to settle one.
6. **Leave a no-op sweep clean.** The sweep is a no-op when `git status --porcelain` lists only `vault-report.md` (at the vault root) and `git diff -U0` on it changes only its `generated_on:` line and its `_As of` line, so nothing was fixed, compiled or proposed. Then restore it with `git checkout --`, confirm `git status --porcelain` prints nothing, and open the summary with "no-op sweep, checkout left clean". Otherwise the next run's step 0 keeps a branch with nothing in it to review. Any other change means the sweep did work: keep it all uncommitted for review.

Guardrails: **never author new knowledge** — a coverage gap is reported, never filled. **Never rename or delete a note unattended**; those are proposals. Write only `vault/**`, `wiki/**`, `vault-report.md` and `aiOS/{maps,schedules,templates}/` — never `aiOS/tools/`, `aiOS/runbooks/`, `.claude/**`, or any code. The code is the final authority when a note disagrees with it.

End with a short summary of what was found, what was fixed, what is proposed, and anything deliberately left alone.
