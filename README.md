# chiron

> Achilles, Jason, and Asclepius walked in with nothing. They walked out with skills. So will your agents.

A library of agent skills, distributed as Claude Code plugins.

The one it's named for installs a portable **vault** into any repo — Obsidian-style
knowledge notes, the tooling that keeps them honest, and the skills that use it — and
**upgrades it in place** without clobbering what you've written. The rest stand on their own
and need no vault at all.

## Install for Claude

**Needs Python 3.11 or newer.** The installer and the vault's tools read TOML with the
standard library's parser, which arrived in 3.11 (3.10 and older are end-of-life). The
installer checks first and says which interpreter it was given: macOS's own
`/usr/bin/python3` is 3.9, so use the one Homebrew or python.org installs.

Add the marketplace once, then install whichever plugins you want:

```
/plugin marketplace add devaronius/chiron
/plugin install chiron@chiron                  # the vault installer
/plugin install chiron-productivity@chiron     # grilling — useful with or without a vault
```

Or from a shell, without an interactive step:

```bash
claude plugin marketplace add devaronius/chiron
claude plugin install chiron@chiron
```

| Plugin | Gives you | Needs a vault? |
|---|---|---|
| `chiron` | `/chiron:bootstrap-vault` — installs, adopts, upgrades or verifies a vault in any repo | no, it creates one |
| `chiron-productivity` | `/chiron-productivity:grill-me` and `/chiron-productivity:grill-with-docs` | no |

Plugin skills are **namespaced by plugin name**, which is why they read
`/chiron:bootstrap-vault` rather than `/bootstrap-vault`. The vault skills
(`vault-wiki-sync`, `vault-modeling`, `vault-research-capture`, …) are deliberately *not* in a plugin:
the installer writes them into each repo as managed files so they upgrade in place under the
three-way diff below, and a global plugin copy would shadow that with a second, unmanaged one.

<details>
<summary>Without plugins</summary>

The installer skill works standalone — it fetches its own payload, so a plain copy is enough:

```bash
git clone https://github.com/devaronius/chiron ~/.chiron
mkdir -p ~/.claude/skills
cp -r ~/.chiron/skills/knowledge/bootstrap-vault ~/.claude/skills/
```

Skills are discovered when a session starts, so open a fresh one — then
`/bootstrap-vault` (no namespace, this way) is available in every repo. Note that
`~/.chiron` **stays**: the skill reads the framework from that checkout and refreshes it with
`git -C ~/.chiron pull --ff-only` on every run, so there is exactly one copy and it cannot
drift from what your repos have installed. Delete it and the skill has nothing to install.

Either way the skill belongs at user level, never committed into a target repo — a per-repo
copy is precisely how the previous version of it drifted from its own payload.

</details>

## Using it in a Claude session

Open Claude Code in the repo that should have a vault and ask for it in plain language:

> set up a vault here

Nothing to memorise, and nothing to tell it about the current state: the skill runs
`chiron-install.py --plan` before it writes anything and detects which of four situations it
is in, rather than guessing from a directory listing.

| You ask | It finds | What happens |
|---|---|---|
| "set up a vault here" | no vault | interviews you, shows a plan, applies it |
| "set up a vault here" | a vault, but no chiron manifest | *adopts* it: classifies every file by hash, applies the safe part, reports the rest |
| "upgrade the vault" | a manifest older than chiron | migrations, then the three-way diff below |
| "has the vault drifted?" | a current manifest | reports drift; `--apply` makes only repairs that lose nothing (a missing executable bit, a due directory move, a pristine file upstream changed, a file new upstream) |

You always see the plan — ADD / UPDATE / CONFLICT / REVIEW / RETIRE / KEEP per file — before
anything is written, and `--apply` never touches a CONFLICT or a REVIEW. Those are the two
buckets that need you: ask the agent to merge them and it does it semantically, file by file.

Once the vault exists, the install has wired the repo so later sessions find it on their own:
the vault's `CLAUDE.md` points at `aiOS/maps/`, and the skill-map routes an intent to a skill,
so you keep asking for outcomes rather than naming tools.

| Ask for | Skill |
|---|---|
| "is the vault healthy?" | `vault-health` |
| "what isn't documented at all?" | `vault-coverage-gap` |
| "capture this as a note" | `vault-research-capture` |
| "what do we actually mean by *shipment*?" | `vault-modeling` |
| "is this note any good?" | `vault-note-review` |
| "does the vault contradict the code?" | `vault-contradiction-check` |
| "the wiki is stale" | `vault-wiki-sync` |
| "turn this note into a PDF I can send" | `pdf-builder` |
| "QA this change" / "review PR 812" | the `inspector` agent |
| "record this flow for the preview check" | the `testbench` agent |
| "go find this out while I'm away" | the `researcher` agent |
| "grill me on this plan" | `grilling` |
| "grill me, and write down what we settle" | `grill-with-docs` — type it, see below |
| "chart what we still have to decide before building this" / "refine this Feature into stories" | `wayfinder` |
| "build this effort, now that it is planned" | `orchestrator` — type it, see below |
| "write a skill / runbook / map for this" | `writing-for-agents` |
| "draw the architecture of this as C4" | `c4-diagrams` |

Three skills are yours to invoke by name rather than the model's to pick: **`grill-me`** for a
plain grilling session, **`grill-with-docs`** to also capture what the interview settles as
vault notes, and **`orchestrator`** to run an effort's build (§ *The orchestrator*). From the
plugin the first is `/chiron-productivity:grill-me`; installed into a repo by the vault
installer, plain `/grill-me`. For the whole diagnose-and-fix sweep, delegate
to the **librarian** subagent instead — it reshapes what exists and never authors knowledge.

Prefer to drive it yourself, no agent involved?

```bash
python3 ~/.chiron/tools/chiron-install.py --target . --plan
python3 ~/.chiron/tools/chiron-install.py --target . --apply --project-name "Acme"
```

## What gets installed

```
<repo>/
├── aiOS/                        # the operating layer — repo root, beside the vault
│   ├── aios.config.toml         # ← all project-specific behaviour lives here
│   ├── maps/                    # vault-map (taxonomy) · skill-map (intent → skill)
│   ├── runbooks/                # vendor-neutral agent runbooks (librarian, day note, …)
│   ├── schedules/               # scheduled routines, one per file
│   ├── templates/
│   └── tools/                   # aios/ (the code) · vault/ · wiki/ · inspector/ · testbench/ — vault/local/ is yours, unmanaged
├── docs/                        # or the repo root, your choice
│   ├── <briefing>.md            # who this project is, how an agent should work here
│   ├── CLAUDE.md
│   ├── vault/                   # ACE: atlas/ · calendar/ · efforts/ · +/
│   └── wiki/                    # compiled, queryable summary of the vault — generated
├── .claude/skills/              # the framework meta-skills, each with its tests
├── .claude/hooks/               # session digest + the two agent scope hooks (you wire them: § Wiring the hooks)
└── .claude/agents/              # thin harness adapters: librarian · researcher · inspector · testbench
```

**Why `aiOS/` is not in the vault.** It operates on the repo, not only on the notes:
`coverage-gap.py` reads the package tree, the schedules drive git, and the runbooks are read
by agents that never open a note. Keeping it at the root also means one fixed point — every
script derives both the repo root and the vault from its own location, and the vault's
directory is a config key rather than a guess.

**ACE** — Atlas is the mind's landscape (concepts, APIs, documents, personas), Calendar its
rhythm (days, meetings, sprints, releases), Efforts its output (projects, works). The `wiki/`
is a compiled layer: short, single-purpose, source-traceable notes with a
`wiki.catalog.jsonl` an agent can grep before opening broad context.

### The tools

| Script | Answers |
|---|---|
| `vault-lint.py` | Is the vault well-formed? Broken links, orphans, duplicate basenames, frontmatter |
| `contradiction-check.py` | Where does the vault disagree with itself or the code? |
| `spec-check.py` | Which active efforts name which code, and whose turn is it, for the librarian's spec-vs-code proposals? |
| `coverage-gap.py` | What does the vault not document at all — packages, API classes, missing calendar notes (per `calendar.cadence`)? |
| `note-review.py` | Is *this one note* good? |
| `wiki-sync.py` | Is the compiled wiki stale? (lives in `tools/wiki/`, with `wiki-find.py`, which searches the catalog) |
| `research-capture.py` | Does this new note pass, and where does it belong? |
| `open-items.py` | Writes the gitignored ledger `open-items.local.md`, prints one lane (`--lane`) for a human or a hook, and claims, charts and dispatches an effort's items (`--claim`, `--frontier`, `--flow`, `--dispatch`), and lists its tickets in build order (`--build`) |
| `research.py`, `finish-research.py` | Publish a researcher's findings note, and finish its branch for the librarian |
| `verify-claims.py` | Re-measures what a note claims, and fails when a number has moved |
| `vault-report.py` | Rolls the above into one report for the librarian's sweep |

Each has a matching skill in `.claude/skills/`, so an agent routes to it by intent.

The scripts above are thin entry points. The code lives in one stdlib-only package,
`aiOS/tools/aios/`: `core` (the config loader and git), `vault` (one module per tool, with
`open_items/` as a subpackage, and `vault_lib`) and `inspector` (the grader and the PR
client). Each subpackage imports only `core`, and `aios/tests/test_structure.py` holds the
layering rules. Every path a tool had before still works — `vault/vault_lib.py` and
`inspector/client/` stay importable as aliases of their `aios` modules.

### Tests ship with the tooling

`aiOS/tools/run-tests.sh` discovers every Python suite under `aiOS/tools/**/tests` and
`.claude/**/tests` and runs them; `--list` prints them without running any; `--coverage` adds line coverage when `coverage.py` is
installed, and says so plainly when it is not. The suites ship **into the consumer repo**
rather than staying upstream, so a vault can verify its own copy after an upgrade instead of
trusting that a change landed cleanly. They touch no network and no tracker.

### Four agents

`librarian` (maintain the vault), `researcher` (answer one scoped question unattended),
`inspector` (QA a change) and `testbench` (record a flow on a device as evidence for the
owner's preview check) each ship as a vendor-neutral runbook in `aiOS/runbooks/` plus a
thin `.claude/agents/` adapter. The last three are bounded by `PreToolUse` scope hooks
rather than by their own good intentions, once you wire them (§ *Wiring the hooks*): an
allowlist of command heads, writes confined to one note or a scratchpad, and no route to a
tracker except the client the project names in `agents.*.scripts`.

The inspector also ships its **grader**, `aiOS/tools/inspector/grading.py`. Every
finding sits on a five-level ladder — `critical` · `high` · `medium` · `low` · `note` — and
names a rule from `aiOS/runbooks/inspector/severity-rules.toml`, whose level is a floor.
The grader refuses a `critical` finding with no reproduced evidence, a grade under its
rule's floor, and a recommendation the grades contradict (medium or above means *Waiting for
author*). The inspector runs it on its own report in either mode, and your client calls it
before posting. The rule file is seeded: the floors are your team's call. An upgrade adds
a rule new to your vault (MERGE) and never changes one already there; a rule chiron changed
that you never edited comes up as REVIEW, and a rule you deleted stays deleted.

### The orchestrator

`/orchestrator <effort>` runs the build of one effort between two planning rounds, from a
top-level session: a fresh builder per ticket, the `inspector` on each pull request, the
`testbench` when a ticket completes a flow, and a merge into the effort branch. The owner says
`go` to the ticket list (`open-items.py --build <effort>`), answers what was set aside in one
sitting, and alone merges into the base branch. The procedure is
`aiOS/runbooks/orchestrator.runbook.md`.

It stops and says so until the project brings two things:

- **a merge script** that checks the reports itself. `pr.py verdict --pr <N>` gives the review
  and whether it is for the latest commit, `evidence.py result --ticket <id> --commit <sha>`
  each criterion's verdict, and `open-items.py --build <effort> --json` which ticket completes
  a flow;
- **its facts**, in `aiOS/runbooks/local/orchestrator.md`: that script, the live notes, the stop
  file, the builder and the release pull request.

The runbook's *What the project brings* lists both in full.

### Wiring the hooks

chiron installs four hooks into `.claude/hooks/` and **wires none of them**:
`.claude/settings.json` is your file, and chiron never writes it. Until you wire them they
are inert — and for the three scope hooks that means the researcher, inspector and testbench run with
**no boundary at all**, while their runbooks tell them it is enforced. Every installer plan
lists an unwired or partly wired hook under `HOOKS` until it is fixed.

Merge this into `.claude/settings.json` (not `settings.local.json`, which wires one machine
and leaves every other clone unbounded); keep any entries you already have:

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

The scope hooks sit on one matcher: each judges only calls whose `agent_type` is its own
agent and exits 0 for everything else, so none constrains the main session or another
agent. The matcher must name all four tools the hooks judge. Neither agent is granted
`Edit` or `NotebookEdit` today, so those two are a backstop — but a project that adds one
to an agent's `tools:` line would otherwise hand it a write the hook never sees. Any
matcher that selects those four works, as Claude Code reads it: a `|` or `,` list of
names, or a regex. A hook that **times out lets the call through**, so keep the `timeout`:
both scope hooks are plain Python over one stdin payload and finish in well under a
second, and a crash refuses the call. Moved the hooks with `--map`? Point the commands at
the new folder. Then `python3 -m unittest discover -s .claude/hooks/tests` checks the
wiring as well as the hooks.

### The inspector's pull-request client

Reviewing a PR (the inspector's mode 2) goes through `aiOS/tools/inspector/pr.py`: the verbs
`show`, `story`, `diff`, `tree`, `body`, `policy`, `threads`, `shard`, `merge`, `verdict` and `sync`, on a tracker-neutral core with
one adapter per tracker. **GitHub** goes through `gh`, so it posts as whoever `gh` is logged
in as. **Azure DevOps** goes through its REST API, with a token from `SYSTEM_ACCESSTOKEN`
(a pipeline), `AZURE_DEVOPS_EXT_PAT`, or the macOS Keychain (service `ado-pat`, account
`$USER`). No verb votes or moves a ticket, and `sync`, the only one that writes, posts
nothing the grader refuses. On Azure DevOps a finding with no line in the diff, and each
follow-up, gets a thread on the PR, which a comment-resolution policy counts; GitHub has no
resolvable thread outside the diff, so there the summary lists them.

Choose the tracker when you install, and the interview asks:

```bash
python3 ~/.chiron/tools/chiron-install.py --target . --apply --tracker github
python3 ~/.chiron/tools/chiron-install.py --target . --apply --tracker ado \
  --ado-org acme --ado-project "Cargo App" --ado-repo mobile
```

The choice is kept in the manifest, so upgrades re-render the same config. On an existing
install, `aios.config.toml` is already yours, so set the keys below by hand. With no
tracker, mode 2 is unavailable. On another tracker, name your own client in `scripts`.

Every setting lives in `aiOS/aios.config.toml`. A dotted key names a table and the key in it
— `agents.inspector.acHeadings` is written

```toml
[agents.inspector]
acHeadings = ["Done when"]
```

and the seeded file says what each key does in a comment beside it.

| Key | What it does | Default |
|---|---|---|
| `agents.inspector.tracker` | `github` or `ado`: which adapter `pr.py` loads | `""` (no client) |
| `agents.inspector.scripts` | the client the scope hook lets the inspector run; `["aiOS/tools/inspector/pr.py"]` | `[]` |
| `agents.inspector.buildCommands` | the project's toolchain the inspector may run (`flutter`, `npm`, …). A listed tool runs every verb it has; narrow it with `.claude/hooks/local/inspector_toolchain.py` (below) | `[]` |
| `agents.inspector.localRules` | `true` when the project keeps toolchain rules of its own in `.claude/hooks/local/inspector_toolchain.py`. If that file goes missing, every `buildCommands` command is then refused; with `false` they run without it | `false` |
| `agents.inspector.testAffecting` | what `tree` counts as able to change a test result: an entry ending in `/` matches a directory, any other a path suffix (`.dart`, `pubspec.yaml`, `goldens/`) | `[]` (every dirty path counts) |
| `agents.inspector.releaseTargets` | PRs into these branches are release integration, which `sync` refuses without `--force` | `[]` (nothing gated) |
| `agents.inspector.releaseSources` | PRs out of these branches are release integration too | `[]` |
| `agents.inspector.acHeadings` | the headings a ticket's acceptance criteria sit under, matched at level 2 or 3 in any case; the list replaces the default, so name every one your tickets use (`["Done when"]`) | `["Acceptance", "Acceptance criteria"]` |
| `agents.inspector.bodyCheck` | GitHub only: the CI check that already fails a body missing a template heading, so `body` leaves that to it | `""` |
| `agents.inspector.bodyScript` | the project's own PR-body check, a Python script in this repository that `body` runs **instead of** the template check and the linked-ticket check: `<script> --pr N` prints a JSON list of `{"rule", "summary", "fix"}`, each `rule` one in `severity-rules.toml`, whose `level` and `ceiling` decide whether it blocks or only reports, and exits non-zero only when it could not check | `""` (the template check) |
| `ado.org`, `ado.project`, `ado.repoName` | the Azure DevOps board (`--ado-org`, `--ado-project`, `--ado-repo`) | none; required for `ado` |
| `ado.repoId` | optional; the API uses it in place of the name | none |
| `ado.bodyFields` | optional; the board's own work-item fields to read into a ticket's body, each under a heading (`{ "Custom.ActualResult" = "Actual result" }`); Repro Steps is always read | none |

**Narrowing a build tool.** `buildCommands` grants a tool whole: the hook judges where it
starts and the paths it is given, not which of its verbs run, so with `dart` listed `dart test` and `dart run` both
pass. A project that needs only the verbs that read writes its own rule in
`.claude/hooks/local/inspector_toolchain.py`:

```python
def refuse_toolchain(words, where, scope):
    """None to allow the command, or the refusal as text."""
    if words[0] == 'dart' and words[1:2] not in (['test'], ['analyze']):
        return '`dart` runs here only to test and analyze.'
    return None
```

`words` is the command as the program receives it, `where` the folder it runs in, and
`scope` the hook's own names (`in_scratchpad`, `in_review_tree`). The hook calls it for a
`buildCommands` tool it has already allowed, so the rule can only refuse. A file that
cannot be loaded, or returns anything but `None` or text, refuses every build command;
set `agents.inspector.localRules = true` so a missing one does too.
`local/` is yours: the installer never writes or reports it.

The testbench's keys, and its project note:

| Key | What it does | Default |
|---|---|---|
| `agents.testbench.tracker` | `github` or `ado`: where `evidence.py attach` puts a flow's package. On `ado` the zip is a work-item attachment on each ticket; on `github`, which has no API to attach a file to an issue, it is the asset of a draft release tagged `testbench/<flow>-<sha7>`. `evidence.py result --ticket <id> [--commit <sha>]` reads it back from there as JSON, with a verdict (`shown`, `fails`, `gap`) per criterion, for a script that decides on a merge | the inspector's tracker, at install |
| `agents.testbench.scripts` | the client the scope hook lets the testbench run | `["aiOS/tools/testbench/evidence.py"]` |
| `agents.testbench.buildCommands` | the commands that set up and build the app, each a **prefix**: `["flutter pub get", "flutter build"]` allows only commands starting with those words. A one-word entry (`"flutter"`) grants the whole tool, including any verb that runs a command of the caller's choosing (`npm pkg set` then `npm run`, `fastlane run sh`), so list the narrowest prefixes. A prefix grants every option of its command except those that hand the tool code or a program (`--node-options`, `--script-shell`, `--git`, a `data:` URL, …) or choose where it fetches from (`--registry`, `--proxy`), under any number of dashes or abbreviated; narrow a tool's options further in `local/testbench_toolchain.py`. Run only in a worktree under the scratchpad, with every path in an argument inside it; `exec`/`x`/`dlx` as the subcommand are refused, and so is a head that runs another program by name (`xcrun`, `env`, `npx`, `uv`, `node`, a shell), whatever is listed. Narrow it further in `.claude/hooks/local/testbench_toolchain.py`, the inspector's seam under its own name; there `scope.line`, `scope.index` and `scope.joins` give the whole command line, so a rule can tie a step to the one finished before it (a `|` runs both at once, and a `cd` between two steps is a command of the line too), and `scope.refuse_bash(step, where)` judges each step a wrapper runs (a script runner's body) as though typed. The *Checks* procedure's tests, analysers and emulator checks are prefixes here too (`flutter test`, `melos run check:`) | `[]` |
| `agents.testbench.deviceCli` | the device CLI verbs that drive the device, each a **prefix** like `buildCommands` (`"agent-device open"`, `"agent-device screenshot"`, …; the head by name or absolute path, without spaces; `~/` is the home directory and `~name/` that user's, as in the shell, and an absolute head may hold `*` within one path segment, for a harness that gives the CLI a new path per device session, such as `"~/.t3/userdata/device/targets/*/agent-device open"`). A one-word entry grants every verb, including those that install code or reach hosted devices (`plugins add`, `connect cloud`), so list the verbs. It may drive a phone connected to this machine (`--serial`, `--udid`). Options that point it away from this machine's devices or at code (`--config`, `--remote-config`, `--daemon-*`, `--provider`, `--lease-*`, `--bundle-url`, `--metro-*`, a `--platform` other than ios or android) are refused on any verb. It never runs beside, and the testbench never writes, a config file the CLI reads by itself (`agent-device.json`). It runs only from the scratchpad, outside every worktree, and every argument that could be a path (one holding a `/`, or ending in a file kind such as `.png`) must land there, but for the app build `install` or `reinstall` reads from a worktree. `reinstall` uninstalls first, wiping the app's data, and the hook does not tie it to `wipeSerials`: list that verb only where every device the CLI can reach is a test device | `[]` |
| `agents.testbench.setupScripts` | the project's setup scripts, each a whole command line after `python3`, run exactly as written: a script of the repository and its words (`"aiOS/tools/backend/access_code.py --driver tb_a --json"`, one entry per test account). Any other option, value or script is refused | `[]` |
| `agents.testbench.wipeSerials` | the adb serials of phones the testbench may uninstall the app from, before installing its build. An uninstall wipes the app's data, so list only test phones; on any other phone holding the app the run stops and reports. Beside it the hook allows only `adb -s <serial> shell settings get global zen_mode` and `… shell cmd notification set_dnd <state>`, for Do Not Disturb. adb is never a build command or device CLI, whatever `buildCommands` or `deviceCli` lists: listed, it would bring back every other adb verb | `[]` |
| `agents.testbench.appIds` | the app ids an uninstall may name: the app under test per platform (`com.example.app.dev`), so a listed phone loses only that app | `[]` |
| `agents.testbench.exactOptions` | long options the project's build tools take exactly as spelled, which the hook would otherwise read as an abbreviation of an option that points the tool at another folder (`--project` of `--project-dir`): `["--project"]` for firebase's CLI. The list holds for every tool in `buildCommands`: list an option only when none of them reads it as an abbreviation. An option that is itself one of those refused (`--prefix`, `--directory`, …) stays refused, and the value of a listed one still gets the path rule | `[]` |
| `agents.testbench.scratchFiles` | the files the testbench may write inside its own worktree, with the Write tool only, as globs relative to the worktree's root (`*` within one segment): a throwaway test that renders a changed screen headlessly for the runbook's *Checks* procedure (`["apps/*/test/zz_*_test.dart"]`). Never a file the branch tracks, in any spelling, and never a glob whose file name is all wildcards and dots (`test/*`, `*.*`) or that holds a bracket expression. That rule is a syntax check only: a broad glob such as `*.yaml` still grants a build file, so how narrow a glob is stays the project's to keep. **Listing one turns the hook's Bash rules into a promise for whatever that test does**: a test runner runs it as though the branch held it, so code the testbench wrote can reach the network or run a program. Keeping it off any backend is the testbench's rule, not the hook's; list one only when the project accepts that | `[]` |
| `agents.testbench.localRules` | `true` when the project keeps toolchain rules of its own in `.claude/hooks/local/testbench_toolchain.py`. If that file goes missing, every `buildCommands` and `deviceCli` command is then refused; with `false` they run without it. `setupScripts` and the adb forms never go through that file | `false` |

The testbench cannot run without `aiOS/runbooks/local/testbench.md`: the project's build, app,
sign-in, accounts, device CLI and, optionally, its known flows. The runbook's *What `local/testbench.md` holds*
says what each section must name; a command the run needs and the note lacks stops it. It records on a connected phone when
one is listed, else on a simulator. Timings from a phone come from a profile build; on a
simulator or emulator the package says they are not the app's real performance.

And the vault tools':

| Key | What it does | Default |
|---|---|---|
| `baseBranch` | the branch work merges into; research and dispatch read `origin/<it>` (`--base-branch`) | at install: what `origin/HEAD` names, else a local `main`/`master`, else `main` (never the branch checked out); unset, the tools read `main` |
| `assignees.self`, `assignees.people` | your handle, and git email → handle for a team: who an open item's lane is | `""`, `{}` |
| `calendar.cadence` | calendar notes expected every working day; `[]` makes day notes scratch and turns on `[DAY-CITE]` | `["days", "briefings"]` |
| `calendar.absences` | declared days off, skipped by the cadence checks | `[]` |
| `schedules.off` | shipped schedules switched off, by name; each schedule's prompt reads it first | `[]` |
| `code.*` | the repo's layout for coverage-gap (`packageDir`, `appDir`, `featureDir`, `sourceExt`, `testSuffix`, `apiClassMarker`, `apiClassExclude`, `packagePattern`) and `testCommand` for verify-claims | unset: each check off |
| `pathRoots` | folders whose bare paths in an open item count as deliverables | `[]` |
| `clientOnlyMarkers` | phrases marking an API field client-side only, for contradiction-check | `[]` |
| `agentDocs.commandsRetired` | `.claude/commands/` is retired in favour of skills | `false` |
| `docPaths.absent` | paths the agent docs name that are correctly absent, for `test_doc_paths.py` | `[]` |
| `commits.types`, `commits.scope` | the commit convention `commit_rules` checks | Conventional Commits, any scope |

An upgrade lists any of these a vault's config does not set under **CONFIG** in its plan
(`newConfigKeys` in `--json`) — the value recommended for this repo, and what the tools
use while it stays unset — so the agent running it can ask for each. Setting a key, even to
its default, clears it from the list.

Unless `agents.inspector.bodyScript` replaces it, `body` checks the PR against the repo's own template: `.github/PULL_REQUEST_TEMPLATE.md`
on GitHub, and `pull_request_template.md` in `.azuredevops/`, `.vsts/`, `docs/` or the
repo root on Azure DevOps.

## Upgrading without losing your work

Running the skill on an existing vault does a **three-way comparison** per file: what's on
disk, what chiron ships now, and what chiron shipped when you installed. That third fact is
the whole trick — without it, "you customised this" and "upstream moved on" look identical,
so an upgrade must either destroy local edits or never update anything.

| Your file | Upstream | Result |
|---|---|---|
| untouched | changed | **updated** |
| you edited it | changed | **left alone**, reported as a conflict |
| missing | exists | **added** |
| exists | retired | **deleted** only if untouched — otherwise kept |

**A JSON config is converted, once.** Before 4.0.0 the config was `aiOS/aios.config.json`. An
upgrade rewrites it as `aiOS/aios.config.toml` with every value carried over (**CONVERT**),
reads the TOML back to check, and only then deletes the JSON. A value TOML cannot hold — a
`null` — leaves the JSON where it is (**UNCONVERTED**, naming the key), and the tools go on
reading it until the key is fixed and the upgrade re-run. The conversion also waits while
an edited copy of a chiron tool that still opens the JSON is left as CONFLICT or KEEP, and when
any other write in the run failed; the note names what to reconcile first. A script of your own that parses
the config as JSON (a `local/` script, a `queue-select.py`) needs changing to read TOML, or
to use `vault_lib.CONFIG`, which reads either.

`.chiron-hashes.json` records every hash chiron has ever shipped, so even a vault created
before chiron existed can be *adopted*: a file matching any shipped hash is provably ours
and safe to overwrite; one matching none is yours and is never touched.
`.chiron-seed-rules.json` does the same for the severity rules, rule by rule, so an upgrade
can tell a rule new to your vault, which it adds, from one you deleted, which it leaves.
`chiron-release.py` writes both. The manifest also records the rules your vault was given,
which settles it for anything installed from an unreleased checkout, and the ones an
upgrade could not write (a read-only list, or one the merge would have broken), which are
offered again on the next run although your manifest is already at that release.

Two file classes, distinguished by which directory they ship from:

- **`aiOS/`, `skills/`, `hooks/`** — *managed*. No project tokens, so they upgrade
  automatically for as long as you don't edit them. Skills ship filed by category
  ([`skills/knowledge/vault-wiki-sync`](skills/knowledge/README.md)) and install flat, as
  `.claude/skills/vault-wiki-sync`.
- **`seeds/`** — *seeded*. Rendered once from your project's facts, then yours forever. When
  upstream moves, you get a diff and a merge, never an overwrite. The maps live here, which
  is why your own routing rules survive every upgrade. Two seeds merge themselves, adding
  only what you lack and touching nothing you have: the vault's `.gitignore` by line, and
  the inspector's severity rules by rule.

**Configure behaviour; edit prose freely.** Everything project-specific about *how chiron
runs* — the briefing note's name, the wiki skill's name, capture vocabulary, repo-root mode —
is in `aiOS/aios.config.toml`. Editing a **script** instead forks it permanently from upstream
bug fixes, so project-specific scripts belong in `aiOS/tools/vault/local/`, which the installer
never manages. A project with a tracker joins it to `research.py publish` there:
`local/research_publish.py` defines `publish(**kwargs)`, and the entry script stays chiron's.

A **skill** or a **runbook** has the same seam for prose. A skill reads `local/notes.md`
beside its `SKILL.md` when the project has one, and a runbook reads `local/<name>.md` in
the runbooks folder: the tracker's state names, which skill files a story, a worked example
from the project's own history. The shipped file stays chiron's and keeps taking upgrades.

Editing a framework **prose** file that has no such seam — a template, a map — is a
different matter, and it is fine. Nothing is lost: the file becomes a CONFLICT and is never
overwritten. You give up automatic upstream updates to that one file, and you gain a home
for knowledge that would otherwise be stranded somewhere less findable.

## Repo layout

```
chiron/
├── VERSION  CHANGELOG.md  migrations.json  .chiron-hashes.json  .chiron-seed-rules.json
├── .claude-plugin/marketplace.json # both plugins, defined entirely here
├── aiOS/    seeds/    hooks/      # payload — installed into consumer repos
├── skills/                         # payload too, filed by category, installed flat
│   ├── knowledge/                  # the vault skills, and the installer — has a README
│   ├── aios/                       # wayfinder, writing-for-agents, c4-diagrams — has a README
│   └── productivity/               # grilling; no vault required
└── tools/                          # chiron's own machinery — never installed
    ├── chiron-install.py           # install · adopt · upgrade · verify
    ├── chiron-release.py           # version bump + shipped-hash history
    └── selftest.sh                 # end-to-end install, upgrade, CONFLICT and IDEMPOTENCE scenarios
```

Both plugin entries use `"source": "./"` with `"strict": false`, so each names the skill
directories it exposes (`./skills/knowledge/bootstrap-vault`, `./skills/productivity`) and
nothing under `skills/` needs its own `plugin.json`. Adding a skill to a published category
means editing one file — or nothing at all, if the category is already listed.

A category documents itself: [`skills/knowledge/README.md`](skills/knowledge/README.md) covers
the seven vault skills, which script each owns, why `bootstrap-vault` is the only one not
installed into a repo, and the checklist for adding another;
[`skills/aios/README.md`](skills/aios/README.md) covers the three that need the installed
aiOS but are not vault skills, and the open-item fields `wayfinder` shares with
`open-items.py`.

The framework is versioned as **one unit**: `VERSION` covers every payload directory —
`aiOS/`, `seeds/`, `skills/` and `hooks/`.

### Contributing / releasing

Commit and PR titles are **`type(ticket): summary`** — the issue number with no `#`, since
GitHub appends the PR number itself on squash merge. Types: `feat` · `fix` · `refactor` ·
`docs` · `build` · `chore` · `test`. No issue? Use an area scope (`docs(readme):`) or drop the
scope; don't invent a number. Rebase onto `main` rather than merging it in, so a PR shows only
its own work. `CLAUDE.md` carries these in full, and `.github/PULL_REQUEST_TEMPLATE.md`
applies automatically.

Before a PR:

```bash
bash tools/selftest.sh                       # must be green before anything else
claude plugin validate .                     # if .claude-plugin/ changed
```

**A release is the Release workflow** (Actions → Release → Run workflow, on `main`, choosing
`patch`, `minor` or `major`). It runs the selftest, then `chiron-release.py --bump` (which
turns `## [Unreleased]` into `## [X.Y.Z] — <date>`) and `--check`, and only if all pass
opens a `chore: release X.Y.Z` PR, merges it and tags the merge commit `vX.Y.Z`. The
workflow's header says where a failed run leaves things. A consumer takes the release when
it upgrades with `bootstrap-vault`.

`chiron-release.py` pins every marketplace plugin entry to the new `VERSION` and `--check`
fails if one has drifted. That entry's `version` is what decides whether an installed plugin
ever sees an update, so a stale one silently strands users on whatever they first installed.

`selftest.sh` builds throwaway repos and asserts on real applied trees — including that a
locally edited file is byte-identical after an upgrade, that applying twice writes nothing,
and that a file edited before a *rename* survives being moved. Those three are
non-negotiable: everything else being wrong wastes time, while those being wrong destroys
someone's notes silently.

Renames and retirements go in `migrations.json`, applied in version order before the diff:

```json
[{"version": "1.1.0",
  "renames": [["{vault}/aiOS/old.py", "aiOS/new.py"]],
  "retires": ["{vault}/aiOS/templates/gone.md"],
  "moves": [["{vault}/oldNotes", "{vault}/notes"]],
  "note": "surfaced to the agent for follow-up a file copy can't express"}]
```

A **move** renames a whole directory that may hold the consumer's own files — the notes
folder, a `local/` escape hatch. It is judged by the disk rather than the version: it runs
whenever the old directory exists and the new one holds no file. When both hold files it
is reported BLOCKED and `--apply` refuses to write anything at all until they are merged.
A rename that a later release's move carries straight back to its old path (2.0.0's
`vault-health` → `ideaverse-vault-health`, undone by 3.0.0) is dropped, not run twice.

## License

Apache-2.0. `skills/aios/writing-for-agents/` carries its own MIT `LICENSE`: it is ported
from Matt Pocock's skill of the same name.
