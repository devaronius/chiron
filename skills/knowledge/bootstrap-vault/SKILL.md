---
name: bootstrap-vault
description: Install, adopt, upgrade or verify a chiron vault in a repo — the aiOS (ACE vault + maps + tools + runbooks + schedules + templates), a wired concept wiki, and the framework meta-skills. Use when asked to "set up a vault / aiOS / knowledge base here", to scaffold the docs vault + wiki, to bring an existing vault up to the current framework version, or to check whether one has drifted.
---

# Bootstrap Vault

Put a **complete, working vault** into a repo — the ACE vault (Atlas / Calendar /
Efforts), the `aiOS/` operating layer, a compiled `wiki/` that is *in sync* on the first
run, the framework meta-skills, and the orientation wiring so any agent landing in the repo
finds it. And keep it current afterwards.

**Two roots.** `aiOS/` installs at the **repo root** — it is the operating layer and it runs
over the repo, not only over the notes. The vault (`vault/`, `wiki/`, the briefing, the
ledgers) installs under `docs/` or at the repo root, as the interview decides. The manifest
sits with `aiOS/`, because that is the part that never moves.

The payload is **not** bundled here. It lives in
[chiron](https://github.com/devaronius/chiron) and this skill fetches it, so there is
exactly one copy of the framework and it cannot silently drift from what a repo has
installed. `tools/chiron-install.py` in that checkout does the mechanical work; your job is
the interview, the judgment calls, and the semantic merges a script cannot make.

## Step 1 — Refresh the chiron cache

```bash
if [ -d ~/.chiron/.git ]; then git -C ~/.chiron pull --ff-only
else git clone --depth 50 https://github.com/devaronius/chiron ~/.chiron; fi
cat ~/.chiron/VERSION
```

If the network is unavailable and `~/.chiron` already exists, say so and continue with the
cached copy — naming the version you are working from. If it does not exist and you cannot
clone, **stop**: there is no payload to install, and inventing one is worse than nothing.

**Then check that these instructions are as new as the payload.** This skill reaches you through
the plugin cache, which updates on its own schedule; `~/.chiron` was just pulled. When the
two disagree, you are holding an older interview than the installer you are about to run —
which is how a 3.0.0 skill once installed 3.0.1 without asking where pull requests live.
Compare this file (its base directory is given above these instructions) with the payload's
copy:

```bash
diff -q "<this skill's base directory>/SKILL.md" ~/.chiron/skills/knowledge/bootstrap-vault/SKILL.md
```

If they differ, **read `~/.chiron/skills/knowledge/bootstrap-vault/SKILL.md` now and follow
it instead of this file**, from its Step 2. Tell the user the plugin is behind and suggest
`claude plugin marketplace update chiron` followed by `claude plugin update chiron@chiron`.

## Step 2 — Detect the mode

Run the plan. It tells you which of four situations you are in; do not guess from a
directory listing.

```bash
python3 ~/.chiron/tools/chiron-install.py --target "$REPO" --plan
```

| Mode | Situation | What you do |
|---|---|---|
| **install** | no vault | interview (Step 3), then apply |
| **adopt** | vault, no manifest | classify, apply the safe part, report the rest |
| **upgrade** | manifest older than chiron | migrations + three-way diff |
| **verify** | manifest current | report drift; apply only repairs that lose nothing (CHMOD, a due MOVE, UPDATE of a pristine file, ADD of a file the manifest never recorded, CONVERT of a JSON config) |

Each file lands in one of ten buckets, and a directory a migration renames in one of two more. Understand them before you show a plan:

- **ADD** — missing here; will be written.
- **UPDATE** — provably unmodified since it was shipped, so overwriting loses nothing.
- **CONFLICT** — you changed it. Never overwritten. Yours to reconcile.
- **REVIEW** — a `seeded` file (the briefing, the maps, `aios.config.toml`, the wiki
  baseline). Written once at install, then yours forever; upstream has moved but the
  installer will not touch it. **This is where you come in** — see Step 6.
- **CONVERT** — the vault's config is still `aiOS/aios.config.json` (from before 4.0.0); it is
  rewritten as `aios.config.toml` with every value kept, checked by reading it back, and the
  JSON deleted. Tell the user, and that any script of theirs that reads the config as JSON
  needs to read TOML now.
- **UNCONVERTED** — that JSON config was left as it is; the note says why: a value TOML
  cannot hold (a `null`, named), JSON that does not parse, a symlink, an edited copy of a
  chiron tool that still opens the JSON (reconcile that CONFLICT, or delete that KEEP, first), a write
  elsewhere in the run that failed — or an
  `aios.config.toml` already beside it, which is read instead, so the JSON's values are out
  of effect. Fix what the note names (a `null` key can usually just be removed) and re-run
  `--apply`. **Never create `aios.config.toml` by hand while the JSON is the config**: it
  would be read in its place and every value in the JSON lost. Until the conversion, put
  CONFIG keys in the JSON — the CONFIG section names the file and its syntax.
- **MERGE** — a seed that merges itself: the vault's `.gitignore` gains the lines it lacks,
  and the inspector's `severity-rules.toml` gains each rule new to this vault. Nothing
  already in the file changes, and a rule the user deleted is not added back. Name each
  added rule to the user, since it can send a PR back the next time the inspector runs.
- **CHMOD** — the right bytes, but an executable bit the payload carries is missing (every script an
  older installer wrote landed this way). Only the mode changes.
- **RETIRE** — dropped upstream and pristine here; will be deleted.
- **KEEP** — dropped upstream but you modified it, so it stays.
- **MOVE** — a directory renamed upstream (in 3.0.0, `ideaVerse/` → `vault/`); it moves whole,
  the user's own notes and `local/` scripts inside it untouched.
- **BLOCKED** — the old and the new directory both hold files, so `--apply` refuses outright
  and writes nothing. Merging two trees of notes is the user's call: show both paths, and
  re-run once they have merged.
- **NOT WRITTEN** — after `--apply` only: the filesystem refused a write (a file standing
  where a folder must go, a name too long, a permission). Everything else was applied, and
  the manifest keeps the old record for that path — except a refused migration rename or
  directory move, which stops the apply before anything else is written, so the next run
  retries it. A stopped apply also lists what already landed: renamed files under
  **RENAMED**, directories under **MOVE**. Those are on disk now, so tell the user before
  they clear the path.
  After the apply, name each path and its reason to the user; once they have cleared it,
  re-run `--apply`.

## Step 3 — Interview (install mode only)

Ask one at a time and recommend a default. Skip entirely for adopt/upgrade/verify — those
read their answers from the existing manifest.

1. **Project name & one-line identity** — e.g. "Acme Checkout — the payments service for the Acme storefront."
2. **Domain** — 2–3 sentences on what the project *is* and does. Seeds the briefing's "What this is".
3. **Roles the agent works with** — e.g. "Dev, QA, PO", or "just me (solo)". If solo, the Roles section is omitted entirely.
4. **Where the vault lives** — `docs/` (recommended when the repo also holds code — it keeps the vault clearly separate) or the **repo root** (for a notes-only repo, where the repo *is* the Obsidian vault). Root mode passes `--at-repo-root`, which also writes a single combined `CLAUDE.md` instead of two.
5. **Where pull requests live** — GitHub, Azure DevOps, or neither. It turns on the inspector's PR client: `--tracker github`, or `--tracker ado --ado-org … --ado-project … --ado-repo …` (the organisation, project and repository name from the repo's `dev.azure.com/<org>/<project>/_git/<repo>` URL). Recommend the one the repo's `origin` points at. For neither, pass nothing; the inspector then reviews session code only. Mention that the finer settings (`testAffecting`, `releaseTargets`, …) are in the README table.
6. **The branch work merges into** — `main`, `development`, … The plan's first line names the installer's proposal and where it came from (`origin/HEAD`, else a local `main`/`master`, else the default `main` — never the branch you are on); confirm it or correct it with `--base-branch`. The research and dispatch tools read `origin/<it>` as "merged".
7. **Day notes and briefings** — does the team keep a day note (and a briefing) for every working day? Yes is the default (`calendar.cadence: ["days", "briefings"]`): coverage-gap reports a missing day, and citing a day note is how a note shows where it came from. If day notes are scratch that gets deleted, set `calendar.cadence` to `[]` after install, which also turns on vault-lint's `[DAY-CITE]` check.
8. *(mention only)* The briefing note is `project-brief.md` by default. Offer to name it after the project instead — `--briefing-note acme` gives `acme.md`, which reads better as a `[[wikilink]]` — and the choice is recorded so upgrades follow it.

## Step 4 — Show the plan, then apply

**Never apply without showing the plan first.** Summarise it in prose — counts per bucket,
and every CONFLICT, REVIEW, MOVE and BLOCKED named individually, since those are the ones
with consequences. Then get confirmation.

If the plan ends with **"⚠ no tracker chosen"**, the tracker question was skipped or answered
*neither*. Put it to the user now. What a yes means depends on whether the vault has a config
yet — `aiOS/aios.config.toml`, or a JSON one awaiting conversion — not on the mode: an adopt
of a vault with no `aiOS/` still seeds it fresh. The warning's second line says which
(`--json`: `trackerHintVia`):

- **Config not seeded yet** (`flag`) — add the suggested flags to this `--apply`. Do not
  create the config by hand first: the seed would then never be written.
- **Config already seeded** (`config`) — the flags would only list it under REVIEW and turn
  nothing on. Set the keys the warning names (`trackerHintConfig`) yourself, in the file
  and syntax it names — the JSON one while the vault is still on JSON — then also pass the
  flags on the next `--apply` so the manifest records the choice for later upgrades.

Before applying anything to an existing vault, take a baseline so you can prove you did no
harm:

```bash
# before 3.0.0 the tools sat in aiOS/tools/ideaVerse/ — use whichever is there
LINT="$REPO/aiOS/tools/vault/vault-lint.py"; [ -f "$LINT" ] || LINT="$REPO/aiOS/tools/ideaVerse/vault-lint.py"
python3 "$LINT" --quiet    # keep this output
```

Then apply, passing the interview answers on install:

```bash
python3 ~/.chiron/tools/chiron-install.py --target "$REPO" --apply \
  --project-name "…" --project-domain "…" --roles "Dev,QA" \
  --tracker github --base-branch main                               # install only
```

**Optional modules** extend the folder set for vaults that need more than the IT-shaped
default. Ask during the interview whether the project documents an archive (collections of
objects, photos or documents, and the people named in them); if so, add `--module archive`:
it scaffolds `atlas/collections/` and `atlas/people/`, ships the collection and person
templates, `register-import.py` (merge a delivered spreadsheet into a collection note) and
`archive-lint.py`, and adds the module's section to the vault map. The choice is stored in
the manifest, so upgrades keep it; `--module` can also be passed later to opt in on an
existing install, where the vault map (a seeded file) then shows as a REVIEW: merge the
module's section into it. List what exists with `chiron-install.py --help`.

Use `--map SRC=DEST` when a consumer has renamed something chiron ships — e.g.
`--map skills/knowledge/vault-wiki-sync=.claude/skills/cca-wiki-sync`. SRC is the payload path in
the chiron checkout, category folder included. The rename is recorded in the
manifest so every later upgrade follows it instead of re-adding the original name.

## Step 5 — Verify, and never launder drift

After applying:

```bash
python3 "$REPO/aiOS/tools/vault/vault-lint.py"   # compare against the Step 4 baseline
python3 "$REPO/aiOS/tools/wiki/wiki-sync.py"         # report drift — see the warning below
python3 "$REPO/aiOS/tools/vault/open-items.py"   # safe: a pure function of the notes
```

- If the linter is dirty **and was clean before**, that is the upgrade's fault. Say so
  plainly and fix it rather than reporting success.
- **On a fresh install only**, snapshot the wiki baseline once:
  `python3 "$REPO/aiOS/tools/wiki/wiki-sync.py" --update`, then confirm it reports
  *"Wiki is in sync"*.
- **On upgrade or adopt, never run `--update`.** It re-snapshots *every* source, so running
  it while unreconciled drift exists silently baselines that drift and hides it forever —
  and an upgrade is the worst possible moment, because the tooling underneath just changed.
  Report the drift and hand off to the wiki-sync skill.

## Step 6 — Merge what the script could not

This is the part only you can do. For each **REVIEW**, diff the installed file against the
upstream one and merge *semantically*:

```bash
diff "$REPO/aiOS/maps/skill-map.md" ~/.chiron/seeds/maps/skill-map.md
```

A consumer's `skill-map.md` grows its own rows and precedence rules; upstream adds framework
sections. Fold the new framework material in and **keep every local rule intact** — the
whole reason these files are never overwritten is that the local content is the valuable
half. Show the user what you propose to merge before writing it.

**CONFIG** lists the project values the vault's own config does not set —
the config is seeded, so a key added upstream never reaches it by itself, and until it is set
the tools' own default decides silently (shown as `unset:` where it differs from the
recommendation). For each one, tell the user what it does (the plan says), say what you
recommend for this repo and why, and ask; then add it to the file the CONFIG section names, in
its syntax (`aiOS/aios.config.json` until the conversion has run) — set, even to the default,
it leaves the list.
Recommend from the repo, not from habit: `baseBranch` from `origin/HEAD`, `pathRoots` from
the top-level folders that hold code, `commits` from the convention in the project's
`CLAUDE.md`/`AGENTS.md`, `calendar.cadence` from whether `calendar/days/` is kept. Re-run
`--plan`: the section is gone once every key is set. The same list is `newConfigKeys` in
`--json`.

Also surface any migration `note` from the plan: those describe consequences no file copy
expresses (a changed snapshot format, a new frontmatter field) and usually imply follow-up
work.

## Step 7 — Wire repo-root orientation (install mode, non-destructive)

So an agent landing at the repo root finds the vault:

- If `./CLAUDE.md` **does not exist**, create it with a short `# <PROJECT>` heading and a
  `## Knowledge base` section pointing at the briefing and the two maps.
- If it **exists**, append that `## Knowledge base` section. **Never rewrite or reorder
  existing content** — append only.
- In **root mode** the vault's `CLAUDE.md` *is* the repo's; skip this step.

### The hooks

chiron ships four hooks into `.claude/hooks/` and **wires none of them** — `.claude/settings.json`
is the consumer's file and chiron never writes it. The plan lists each unwired or partly wired
hook under `HOOKS`. **Offer to add the entries, and merge rather than replace** — keep every
entry the file already has, and add to an existing `PreToolUse` or `SessionStart` list rather
than replacing it:

```json
{
  "hooks": {
    "PreToolUse": [
      { "matcher": "Bash|Write|Edit|NotebookEdit",
        "hooks": [
          { "type": "command", "timeout": 30,
            "command": "python3 \"$CLAUDE_PROJECT_DIR/.claude/hooks/researcher-scope.py\"" },
          { "type": "command", "timeout": 30,
            "command": "python3 \"$CLAUDE_PROJECT_DIR/.claude/hooks/inspector-scope.py\"" },
          { "type": "command", "timeout": 30,
            "command": "python3 \"$CLAUDE_PROJECT_DIR/.claude/hooks/testbench-scope.py\"" }
        ] }
    ],
    "SessionStart": [
      { "hooks": [
          { "type": "command", "timeout": 30,
            "command": "python3 \"$CLAUDE_PROJECT_DIR/.claude/hooks/open-items-lane.py\"" }
        ] }
    ]
  }
}
```

- **`researcher-scope.py`, `inspector-scope.py` and `testbench-scope.py`** (`PreToolUse`) are
  the researcher's, inspector's and testbench's boundary: the command allowlist and the
  note-or-scratchpad write scope. **Unwired, those
  agents run with no boundary at all** while their runbooks tell them it is enforced — say
  that plainly if the user declines; never report the agents as bounded. Each hook judges
  only its own agent's calls, so all share one matcher, and it must name all four tools.
- **`open-items-lane.py`** (`SessionStart`) prints the ripe open items at the start of every
  session and exits 0 whatever happens, so a ledger problem can never block a session.
- Write them to `settings.json`, not `settings.local.json`: a local file bounds one machine.
  If the hooks were installed elsewhere with `--map`, point the commands there.

Re-run the plan afterwards: the `HOOKS` block is gone when all four are wired.

### Fill in `aios.config.toml`

Two keys decide whether the lane machinery does anything, and both are empty on a fresh
install: **`assignees.self`** (your handle — with it unset, every item reads as *unrouted*)
and the **`code`** block (the `coverage-gap.py` checks stay off until the repo's package,
app and feature directories are named there). Ask for the first; mention the second.

Then walk the user through the rest of the project-shaped keys, recommending a value from
what the repo shows — each is in the README's table, and each runs on a neutral default
until set: **`assignees.people`** (git email → handle, for a team), **`pathRoots`** (the
folders holding code, e.g. `["apps", "packages"]`), **`commits`** (the commit convention, if
the project has one — `{"types": [...], "scope": "\\d+"}` for a ticket-number scope),
**`clientOnlyMarkers`** and **`agentDocs.commandsRetired`**.

## Step 8 — Report & hand off

State the mode, the version installed, what changed, and — explicitly — what you left alone
and why. **If the plan still lists `HOOKS`, say which hooks are unwired and what that leaves
unbounded** — never report the researcher or inspector as installed and bounded while their
scope hook is not wired. Then suggest the next step rather than taking it:

> Your vault is live at `<vault>/` on chiron `<version>`, with `aiOS/` at the repo root.
> To start capturing domain terms, decisions and API contracts, use the
> **`vault-modeling`** skill; to compile them into the wiki, **`vault-wiki-sync`**.

## Guardrails

- **Show the plan before writing.** Every mode, every time.
- **CONFLICT files are never touched.** If the user wants one reset, they ask for it explicitly.
- **`wiki/` is generated.** Never hand-edit it; never `--update` outside a fresh install.
- **Editing a framework file is allowed and loses nothing** — it becomes CONFLICT and is
  never overwritten. What it costs is *future* upstream updates to that file, which become
  the consumer's to merge. Say it that way when asked; "don't edit the framework" is wrong
  and it strands project knowledge in the wrong place.
  - **Prose** — agent runbooks, templates, the maps — is where a project's own knowledge
    legitimately lands. Editing it is expected.
  - **Behaviour** — anything under `aiOS/tools/` — should stay byte-identical, because an
    edited script forks permanently from upstream bug fixes. Put project-specific behaviour
    in `aiOS/aios.config.toml`, and project-specific scripts in `aiOS/tools/vault/local/`,
    which the installer never manages.
- **This skill is user-level.** It belongs in `~/.claude/skills/`, one copy for every repo.
  Do not commit it into a target repo — a per-repo copy is exactly how the previous version
  of this skill drifted from its own payload.
- **Python 3.11 or newer.** The installer refuses an older one with exit 2 and names the
  interpreter it was given. Retry with a newer `python3` (`python3.12`, Homebrew's) rather
  than reporting chiron as broken; if none is installed, tell the user that is what is needed.
- **Report honestly.** If Python is missing, the clone failed, or a step was skipped, say
  so. A silent omission reads as "nothing was wrong".
