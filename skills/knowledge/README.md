# `skills/knowledge/`

The vault skills: everything that builds, checks or compiles an **vault**, plus the
installer that puts one in a repo.

The folder is a chiron-side filing convention only. Skills install **flat** — a skill filed at
`skills/knowledge/vault-wiki-sync/` lands in a consumer repo as
`.claude/skills/vault-wiki-sync/`, because that is where Claude Code discovers skills. The
category never reaches the target. The `vault-` prefix is part of each skill's name: a repo
has skills of its own, and an unprefixed `note-review` or `wiki-sync` reads as if it belongs to
the project rather than to the vault.

| Skill | Answers | Owns |
|---|---|---|
| `bootstrap-vault` | Put a complete vault in this repo, or bring an existing one up to the current framework | `tools/chiron-install.py` |
| `vault-health` | Is the vault well-formed? Broken links, orphans, duplicate basenames, frontmatter gaps | `vault-lint.py` |
| `vault-contradiction-check` | Where does the vault disagree with itself, or with the code? | `contradiction-check.py` |
| `vault-coverage-gap` | What does the vault not document at all — code, or its own cadence? | `coverage-gap.py` |
| `vault-note-review` | Is *this one note* good — frontmatter, links, structure, sources? | `note-review.py` |
| `vault-research-capture` | Does this new note pass, and where in the taxonomy does it belong? | `research-capture.py` |
| `vault-modeling` | What *is* this thing, what should it be called, and what decision did we make? | — |
| `vault-wiki-sync` | Is the compiled wiki stale, and how does it get reconciled? | `wiki-sync.py` |
| `pdf-builder` | Turn a note into a PDF someone outside the team can read | `md2pdf.py` + `pdf.css` |

`vault-research-capture` is mechanical (does it pass? where does it go?);
`vault-modeling` is conceptual (what is this, and what do we call it?). A new concept
usually wants `vault-modeling` first, then `vault-research-capture` to place the
result.

## Two things that are not like the others

**`bootstrap-vault` is never installed into a repo.** It is listed in
`SKILLS_NOT_INSTALLED` in `chiron-install.py` and lives at user level instead — one copy for
every repo, either from the `chiron` plugin or copied by hand into `~/.claude/skills/`. A
per-repo copy is exactly how the previous version of it drifted from the payload it installs.
It is also the only skill here published as a plugin; see
[`.claude-plugin/marketplace.json`](../../.claude-plugin/marketplace.json).

**The other eight are payload, and payload is managed.** They ship with no project tokens, so
the installer's three-way diff upgrades them in place for as long as nobody edits them. Edit
one in a consumer repo and it becomes a permanent CONFLICT: the installer will report it on
every run and never overwrite it. Project-specific behaviour belongs in
`aiOS/aios.config.toml`, and project-specific scripts in `aiOS/tools/vault/local/`, which
the installer never manages.

That is also why these eight are deliberately *not* in the plugin marketplace. A global plugin
copy would sit alongside the managed per-repo copy under a different namespace, and the one
you invoked would be a coin toss.

## Adding a skill here

1. `skills/knowledge/<name>/SKILL.md` — the frontmatter `description` is what routes an agent
   to it, so write it as a trigger, not a summary. A skill that carries a script should carry
   a `tests/` directory beside it; it installs with the skill, so a consumer can verify their
   own copy after an upgrade (`pdf-builder` is the worked example).
   It also carries a `.gitignore` holding `__pycache__/`, so running it leaves the consumer's
   `git status` clean; the selftest fails without one.
2. Add a row to the intent table in [`seeds/maps/skill-map.md`](../../seeds/maps/skill-map.md),
   including the Invoke column, which must match the skill's `disable-model-invocation`.
3. Write the CHANGELOG entry under `## [Unreleased]` — a new skill is a **minor** release.
   Leave `VERSION` and the hashes alone: the Release workflow records them (`CLAUDE.md`).
4. `bash tools/selftest.sh` before committing.

Nothing needs editing for the skill to be found: the installer discovers a skill by the
presence of its `SKILL.md` at any depth under `skills/`.
