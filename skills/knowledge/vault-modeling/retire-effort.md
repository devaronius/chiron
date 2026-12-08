# Retiring a shipped effort — distill, then demote

Loaded from the **vault-modeling** skill. The rule and the `[INFO] RETIRE` trigger are in [vault-map.md](../../../aiOS/maps/vault-map.md) § *Retiring a shipped effort*.

When a `works/` note reaches `status: shipped`, its knowledge is in the wrong place: a reader asking *"how does this work now?"* looks in `atlas/`, not in an effort's journey. Retiring it is a **distillation**, not a cleanup.

**Never delete the file; shrink it to a stub.** An effort note is cited as a wiki source, sometimes the only one, so deleting it orphans the compiled note and breaks every link. But the full journey is too expensive to keep reading — soon after shipping, most of it has drifted from the code or is more detail than anyone needs. The durable knowledge moves to atlas; the note becomes a stub that keeps its links resolving, and the full text stays one `git show` away.

**When:** set `shipped: <date>` when `status:` becomes `shipped`. The note stays whole for the number of workdays in `efforts.stubAfterWorkdays` (`aios.config.toml`, 14 by default) — long enough to cover the rest of its sprint and the next. After that `vault-lint` reports `[INFO] RETIRE` and the librarian lists it. **The stub is written in a session with a human present, never unattended.**

Five steps, in order:

1. **Split the content.** Steady state ("it works like this", "this constant means that") goes to atlas. The journey's **lessons** ("we considered X, rejected it because Y", "this reversed mid-build") become **Decision blocks** in the atlas note that owns the subject, each naming the rejected alternative and why. Everything else — session logs, step-by-step progress, superseded plans — is not carried over.
2. **Verify every claim against code before moving it.** Not optional. A shipped note records what was *decided*, which is not always what was *built*. Promoting a stale claim into atlas is worse than leaving it in a note marked shipped, because atlas is where people look for current truth.
3. **Write into the atlas note that already owns the subject.** Only create a new note when no owner exists — a second note on an owned subject drifts, and the duplicate is the copy nobody re-verifies.
4. **Replace the effort note's body with a stub.** Keep the frontmatter (add `stub: <commit>`, the hash of the last full version) and write only:
   - one paragraph of **outcome**: what shipped, and explicitly **what did not survive the build** (often the most valuable sentence the retired note carries);
   - a **pointer to each atlas note** the knowledge moved to;
   - the line `Full history: git show <commit>:<path>`.
   Aim for about 100 tokens. Open items it still owns must be re-homed first (see [[open_item]]).
5. **Recompile** with **vault-wiki-sync**, and correct the wiki note too — it usually repeats whatever the source got wrong.

> [!warning] Step 2b — re-measure forecasts, never copy them
> Step 2 catches a claim that was wrong when made. It misses one that was **right when made and has since expired** — the class a retirement pass actually promotes, because the work ships after the sentence is written and nobody edits it.
>
> **Detect.** Treat every sentence carrying one of these as a forecast, not a finding:
> `## Out of scope` · `known consequence to watch` · `until this is addressed` · `for now` · `leave it in place` · `retire it later` · `still references` · `surface this when picking up the follow-up`
>
> **Why it slips through:** atlas is present-tense, so distilling strips the hedge. *"Until addressed, X renders the wrong colour"* becomes *"X renders the wrong colour"* — same words, now a finding.
>
> **Act — two outcomes, never a third.** Re-measure against code: came true → write it past-tense with today's counts. Did not come true → **do not promote it**; record "this risk did not materialise" in the effort note. Copying it across unchanged is the failure. If you cannot re-measure it, leave it behind.
>
> Keep the original sentence in the effort note under a correction callout — a reader arriving at the retired note needs the correction attached to what misled them.

Some efforts turn out to be **already distilled** — their durable half went to atlas as it was built. Those need only the pointer. Say so, rather than leaving a reader wondering whether the move was missed.
