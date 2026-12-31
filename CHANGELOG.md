# Changelog

All notable changes to the chiron aiOS framework. The framework is versioned as **one
unit** — `VERSION` covers everything under `aiOS/`, `seeds/`, `skills/` and `hooks/`. Semver:

- **major** — layout or contract breaks that need a migration step
- **minor** — new files, skills or templates; backward compatible
- **patch** — fixes to existing files

## [4.21.1] — 2026-12-31

### Fixed

- **On GitHub, `pr.py policy` answers `none` for a commit whose checks were all skipped**, such as a draft PR that CI skips, where it said `approved` (#247).
- **`pr.py body` reports a missing template heading when the `bodyCheck` run was skipped**, where it left the heading to a check that never ran (#247).

## [4.21.0] — 2026-12-30

### Added

- **The orchestrator runs an effort's build between two planning rounds**: `/orchestrator <effort>` and `orchestrator.runbook.md` dispatch a builder, the inspector and the testbench per ticket, and merge into the effort branch only through the project's own merge script (#234).
- **A ticket names its recorded flow in `flow::` and a release point in `release::`**, and `open-items.py --build <effort> [--json]` lists the effort's tickets in build order with what each waits on, the flow it completes and the release points reached, read from the remote (#234).
- **`pr.py verdict --pr <N>` prints what the posted review recommends, for which commit, and whether that is still the PR's head**; it exits 3 when no review is posted (#234).
- **Wayfinder's hand-off ends with the owner's `go`** on that list when an orchestrator builds the effort, with release points marked and a `plan` proposed for each risky story (#234).

### Changed

- **The inspector's summary names the full sha it reviewed beside its recommendation, and `sync` refuses a report whose `commit` is missing or is not the PR's head**, where it posted an old review over newer commits (#234).

## [4.20.0] — 2026-12-30

### Added

- **A testbench package gives every acceptance criterion a verdict**, `shown`, `fails` or `gap`, in the manifest's `criteria`, and `check` refuses a package where one is missing, is another word or disagrees with `gaps` (#233).
- **`evidence.py result --ticket <id> [--commit <sha>]` prints the packages attached to a ticket as JSON**: the flow, the commit, each criterion's verdict and the gaps, for a script that decides on a merge (#233).
- **`evidence.py attach` refuses when another recording of the same flow and commit is stored**, where it skipped the ticket or said `attached` over the old one (#233).
- **The testbench records on a ticket's own branch before its merge**, when the flow's other tickets are already in it (#233).

### Changed

- **A criterion the screen shows while the app logged an error at its step counts as `fails`**, unless it is the failure the criterion asks for, where the report called it shown with a remark (#233).

## [4.19.0] — 2026-12-29

### Added

- **The live map lists what is left to do above the tree**, one line per item with its state and everything it waits on by name, five in view and the rest a scroll away; a double-click on a row centres it on the map, and the `left` button hides the list.

### Changed

- **A blocked item on the live map has an amber outline**, where it was grey, or gold on a starter.

### Fixed

- **The live map names an effort an item waits on**, where its node said only `active · 5 open`.

## [4.18.2] — 2026-12-28

### Fixed

- **The inspector hook's tests pass in a checkout right under a scratchpad**, where the runbook puts a review worktree and `make ..` is rightly allowed (#227).

## [4.18.1] — 2026-12-28

### Fixed

- **A build option that points a tool at another folder is refused in any case**, so `npm --PREFIX sub` no longer passes the testbench and inspector hooks where `--prefix` is refused (#186).
- **The same options are refused under any number of dashes**, so `npm -prefix <dir>`, `gradle -project-dir <dir>` and `terraform -chdir=<dir>` no longer pass the testbench and inspector hooks (#220).
- **The inspector hook refuses a build command given a path outside the repository, its worktrees and the scratchpad**, however the option is spelled, as the testbench hook already did for its worktree (#222).
- **xcodebuild's `-enableCodeCoverage` and `-packageCachePath` are allowed** in the testbench and inspector hooks, which read them as make's `-C <dir>` (#224).

## [4.18.0] — 2026-12-28

### Changed

- **The librarian's spec-vs-code step compares five efforts a sweep, longest unchecked first**, and carries an earlier sweep's proposals until they are promoted or the effort is compared again; `spec-check.py --compared` keeps the turns in a machine-local record (#158).

### Fixed

- **One unreviewed `daily-librarian` sweep no longer stops every later one**: the next run keeps its uncommitted work on a local `librarian/unreviewed-<time>` branch and carries on, and still pauses on work that may be a person's (#215).

## [4.17.3] — 2026-12-28

### Added

- **`agents.testbench.localRules = true` makes the testbench hook refuse build and device commands when `local/testbench_toolchain.py` is missing**, instead of running them without the project's rules (#198).
- **`agents.inspector.localRules = true` makes the inspector hook refuse build commands when `local/inspector_toolchain.py` is missing**, instead of running them without the project's rules (#203).

### Fixed

- **An upgrade lists each `[agents.testbench]` key a config lacks**, where it named the section only when all of it was missing (#204).
- **A `SYSTEM_ACCESSTOKEN` with a newline no longer ends up in an error message**: whitespace around a token or PAT is dropped, and a token a header cannot carry is refused without showing it (#210).
- **A `local/testbench_toolchain.py` that calls `sys.exit` refuses the command** instead of allowing it (#198).
- **The research template's open-item line carries `[assignee:: <who>]`**, so an item copied from it no longer lands unrouted.
- **An `[assignee:: <who>]` nobody filled in reads as unrouted**, so the digest shows the item instead of hiding it as someone else's.
- **A `local/inspector_toolchain.py` that exits, or raises anything else, refuses the command** instead of allowing it (#203).
- **`pr.py show` lists a linked ticket it cannot read with its `error`** and still returns the PR and its other tickets, instead of failing; a review with an unread ticket cannot recommend Approve (#207).
- **A linked ticket whose parent cannot be read carries `parent_error`** and counts as unread, instead of being reviewed as if there were no criteria (#209).
- **`wiki-sync` fails on a wiki page with no body, or one the catalog names that is missing**, and `vault-report` lists it as LOST (#169).

## [4.17.2] — 2026-12-24

### Added

- **`test_open_items_panel.py` checks what the live task-flow panel draws**: gold and cut lines, the drawer, the zoom to fit, and which wheels stay put.

## [4.17.1] — 2026-12-24

### Added

- **`test_open_items_panel.py` runs the live task-flow panel's own script in node and hovers, clicks and double-clicks it**, so a lost handler fails a test.

### Fixed

- **The live task-flow panel draws the line from the centre to a scoped-out starter as rust dashes**, like the item's other lines.

## [4.17.0] — 2026-12-23

### Added

- **The PR summary carries a report's `handoff`, its `test_plan` and the findings no rule covers**, listed under *Proposed rules*, and a sharded merge keeps the first two (#191).

### Changed

- **On Azure DevOps, `sync` posts a finding with no line in the diff, and each follow-up, as a thread of its own** instead of a line in the summary (#191).
- **`grading.py` refuses two findings, or two follow-ups, with the same slug and path**, since `sync` would match both to one thread (#191).

### Fixed

- **`sync` no longer closes a follow-up thread as "No longer reproduces"** (#191).
- **`sync` recognises its own thread on a path with a space in it**, so a second run posts no duplicate (#191).

## [4.16.0] — 2026-12-23

### Added

- **`agents.testbench.exactOptions` lets a build tool's own long option through when the hook would read it as an abbreviation of a refused one**, so `firebase --project demo-x` runs (#174).
- **Double-clicking an outside node in the live task-flow panel opens its effort's wheel beside
  this one**, any number of efforts deep, with every link between two open wheels drawn item to
  item, and a double-click on an opened wheel's centre closes it.
- **`pr.py threads --pr N [--full]` lists every thread on a pull request**, on GitHub and
  Azure DevOps, so the inspector does not repeat a point a human already made.
- **`agents.inspector.bodyScript` names a project's own PR-body check**, which `pr.py body`
  runs in place of the template check.
- **`ado.bodyFields` reads a board's own work-item fields into a ticket's body**, such as a
  Bug's Actual Result.

### Changed

- **The live task-flow panel (`open-items.py --serve` / `--show`) draws the effort as a
  radial skill tree** in plain SVG with no CDN, laid out by a new `layout.py`, with hover
  tracing and a pinned drawer per item, while the committed `## Task flow` mermaid is unchanged.

### Fixed

- **An `after::` that names an item in another effort is drawn as an outside node with its
  effort, title and state**, in the panel and in the committed `## Task flow`, where it was a
  bare `N<id>` box; the next ledger run redraws the maps that hold such a link.
- **The testbench hook refuses a verb that runs a command from the line (`npm exec`, `pnpm dlx`) behind leading options too**, so `npm --loglevel silent exec git` no longer gets through (#185).

## [4.15.0] — 2026-12-23

### Added

- **`pr.py shard` and `pr.py merge` split a pull request over the inspector's cap into
  shards and combine their reports**, and `grading.py` lets a sharded review recommend
  `Approve` only when its shards read every changed file outside the exempt patterns.
- **The review orchestrator runbook runs a sharded review from a top-level session**, with
  the inspector's shard and seam modes, Step 3 asking `pr.py shard` whether a PR is over the
  cap, and `sync` refusing a shard's report or one flagged `run_sharded`.

## [4.14.0] — 2026-12-23

### Added

- **The testbench runs a change's checks as well as recording a flow** (#174): a *Checks* procedure for integration tests, emulator checks, headless renders and goldens; `agents.testbench.scratchFiles` for a throwaway render test in its worktree; `scope.line`, `scope.index` and `scope.refuse_bash` in `local/testbench_toolchain.py`; and `reinstall` of a worktree's app build.

### Changed

- **`wiki-find` matches an alias that is a code identifier only as a whole name**, so a
  common word like `refresh` no longer lists every note whose code names contain it.
- **The `api-note` runbook ends with a five-part report**: what was implemented, what was
  left undone, the commands run with their exit codes, issues discovered, and whether each
  step was followed.

## [4.13.0] — 2026-12-21

### Added

- **`open-items.py --lane <lane> --json` carries each item's effort branch as `branch`**
  (`""` when its note is unmarked). The item already knew the `[branch:: …]` its note is
  marked with; the JSON dropped it, so a consumer's agent queue that must leave effort
  work alone had nothing to filter on (#165).

## [4.12.0] — 2026-12-21

### Added

- **`wiki-sync --update` puts each wiki note's code identifiers in its catalog row's
  `aliases`.** A question naming an identifier (`DashboardPaneModel`) sent the agent to
  `wiki-find` it, and the catalog describes notes in words: measured in a consumer vault,
  the bare identifier matched no row in 8 of 24 runs, and each miss cost a broad second
  search. An identifier is a backticked camelCase, PascalCase-with-an-inner-capital or
  snake_case token of five or more characters (`HTTPClient` and Dart's `_private` names
  too; a trailing `(...)` or `<...>` is dropped); paths, dotted names and plain words are
  left out. It is append-only, so the source's aliases stay first and a second run changes
  nothing, and only the rows that change are rewritten, each in its own JSON style and
  line ending. A refused `--update` writes nothing.
  `wiki-find` matches aliases without printing them, so the cost is a longer answer to a
  broad query (2,8 rows to 3,9 on average, replayed on that vault's searches).

## [4.11.0] — 2026-12-21

### Added

- **A testbench device CLI head may be a glob** (#160). `agents.testbench.deviceCli` matched
  a head exactly as spelled, so a harness that hands out the CLI at a new path per device
  session (T3 Code's `~/.t3/userdata/device/targets/<session>/agent-device`) fit no entry.
  An absolute head may now hold `*` within one path segment, never across `/` and never
  matching `.` or `..`, and a leading `~/` in the entry is the home directory (`~name/`
  that user's, as in the shell), so a committed config holds no personal path. The
  command's head is matched as the shell will run it: a quoted or escaped `~` is not the
  home directory. A globbed head gets every check a listed one gets; a relative head with
  a `*` matches nothing, since the scratchpad the CLI runs from is writable by the
  testbench.

## [4.10.0] — 2026-12-18

### Added

- **The librarian judges each active effort's spec against the code it names** (#151). Step 5
  of the daily sweep reads each `status: active` note under `efforts/works/` beside the code it
  names, and writes each disagreement as a proposal in `vault-report.md` section 6, titled
  `Spec vs code: <what differs>`. It raises and never fixes: whether the code or the spec is
  wrong is a person's call. It raises no open item unattended either; a person promotes a
  proposal on demand, and the runbook gives the item's shape (for the vault owner, dated the
  day raised). New `aiOS/tools/vault/spec-check.py` prints, as JSON, each active effort with
  the code paths it names that exist (narrower than a top-level folder, line references
  dropped) and the disagreements already promoted and still open, which the sweep does not
  propose again. A note on its own effort branch is skipped. The
  contradiction-check detectors are unchanged.

- **A `plan` item type, so a person approves an agent's plan before it builds** (#150).
  `open-items.py` reads `→ <date> approved: <person>` under a `needs:: plan` item; a build
  that names the plan in `after::` reaches the frontier, and is ready for the agent lane, only
  once the plan is done and approved by a person (never `agent`). A plan marked done without
  that line holds its build, the task flow draws it blocked, and the ledger run names it with a
  `⚠️` line. The wayfinder
  skill's type table and the open_item note describe it, and the task flow draws it in teal.
  `--dispatch` tells the session that writes a plan to write it as indented lines under the item
  and end by blocking it on its approver, dated today, and releasing its claim, so it reaches their digest and is not
  handed out again, and calls an `agent` plan misrouted, as it does every type but a task; the agent
  queue is unchanged.

- **The testbench reads the live log, and runs unattended on a test phone** (#154), from
  its first run by hand on a phone. It reads the app's log through the flow, marked per
  step, and reports **Log findings** (exceptions, crashes, failed requests, each tied to its
  step) and **Seen outside the criteria** (unverified, never a verdict); a criterion the
  screen cannot show is shown by an excerpt, `logs/<ticket>-<ac>.txt`. `evidence.py` gains
  `collect` (makes the package's folders, and moves a recording, screenshot or log excerpt
  out of place, such as a recording a remote `record stop` left at its root, into its folder) and `frames` (sheets of one frame a second beside the package, all read), and
  `check` now refuses a package without `video/*.mp4`, with anything outside the layout
  (at its root, in a folder holding another kind, a symlink the upload would skip), or holding a bearer token, a JWT or a refresh token. Three keys, all empty by
  default: `agents.testbench.setupScripts`, whole `python3` command lines of the repository's
  own scripts that the hook runs as written (a sign-in code tool for a named test account);
  `agents.testbench.wipeSerials`, the test phones whose app may be uninstalled before a fresh
  install; and `agents.testbench.appIds`, the app ids that uninstall may name. The hook also
  allows `adb -s <serial>` reading and setting Do Not Disturb, put back at the end of the
  run, and nothing else of adb, whatever `buildCommands` or `deviceCli` lists. Frames need `ffmpeg` on PATH.

- **A testbench agent records a flow on a device as evidence for the owner's preview
  check** (#152). When an agent built the change, the effort's owner approves a *flow* (the
  tickets that together complete it) without building it locally. The testbench records it
  at a named effort-branch commit that carries every ticket — a video end to end, a
  screenshot per acceptance criterion named by ticket and criterion, frame timings, and
  every gap — as one package, checks it with `aiOS/tools/testbench/evidence.py check`, and
  attaches it to each ticket with `evidence.py attach`: uploaded once, one comment per
  ticket naming the flow, commit and link, skipped on a ticket that already carries it.
  It never approves: no code path moves a ticket. `agents.testbench.buildCommands` holds
  command prefixes (`flutter build`, `flutter pub get`) and `agents.testbench.deviceCli` verb
  prefixes (`agent-device screenshot`), allowlists: a denylist of verbs never closed. Ships as `aiOS/runbooks/testbench.runbook.md`,
  the `.claude/agents/testbench.md` adapter, and `.claude/hooks/testbench-scope.py`, which
  allows the toolchain in `agents.testbench.buildCommands`, the device CLI in
  `agents.testbench.deviceCli`, `evidence.py`, git reads and worktrees, and writes only into
  the session scratchpad. It builds only in a worktree under the scratchpad, never in the
  checkout in place; refuses a head that runs another program by name (`xcrun`, `env`,
  `npx`, a shell) as a build command or device CLI whatever is listed, and the verbs that run
  a command given on the line (`exec`, `x`, `dlx`); refuses writes into a worktree, so the
  build runs what the branch holds; runs the device CLI only from the scratchpad and judges
  every argument of it that could be a path as a write; and takes as the package only a
  `tb-evidence-<flow>` folder directly in the scratchpad, holding no `.git`. A project
  narrows it further in `.claude/hooks/local/testbench_toolchain.py`. It records on a connected phone when
  one is listed, else on a simulator; it cannot tell the app under test from another app on
  a phone, so "only the app under test" stays the agent's to keep. A project's build, app, sign-in, accounts, device CLI and flows go in
  `aiOS/runbooks/local/testbench.md`, without which it stops. Two things differ from the
  issue: **frame timings come from a profile build on a phone**, or from a debug build on a
  simulator, labelled there as not real performance in the package and each comment,
  because profile mode does not run on an iOS Simulator and an Android Emulator's
  numbers are the host's; and on **GitHub**, which cannot attach a file to an issue, the package is the
  asset of a draft release tagged `testbench/<flow>-<sha7>`. A vault upgrading gets the new
  `[agents.testbench]` table listed as missing config keys, and the hook listed under
  `HOOKS` until `.claude/settings.json` wires it (README, *Wiring the hooks*).

### Fixed

- **The effort branch's empty start commit is advised before its first push** (#146).
  `open-items.py`'s warning and the `open_item` concept note said to start an effort
  branch with `git commit --allow-empty` once it existed, but a branch that takes only pull
  requests refuses that push. Both now say to make it when the branch is created, before its
  first push, that a pushed branch gets a commit of its own with the first ticket pull
  request merged into it, and that ticket branches cut before that read their own copy once
  rebased onto it. The concept note is seeded, so an installed vault merges the sentence by
  hand.
- **The start-commit warning names an effort that has merged into the base** (#148). Merged
  by a merge commit or a fast-forward, an effort's tip is a base commit again, as a fresh
  effort's is, and git cannot tell the two apart; with the `[branch::]` marker still on the
  note, the warning told a finished effort to start its branch. It now names both cases: a
  new effort gets its start commit, a merged one has its marker removed. The `open_item`
  concept note says to remove the marker once the effort has merged, and that a squash
  merge leaves nothing to warn about; it is seeded, so an installed vault merges that
  sentence by hand.

## [4.9.2] — 2026-12-16

### Fixed

- **On the base branch, a marked note stays untouched while its effort is fresh** (#140).
  4.9.1's check (#135) counted the base itself as building on an effort branch with no
  commit of its own, so the ledger's graph redraw rewrote the marked note there and
  `--flow --write` wrote it. `builds_on` is back to 4.9.0's rule. Git cannot tell a ticket
  branch cut from a fresh effort from any branch of the base, so **an effort branch
  starts with a commit of its own** (`git commit --allow-empty -m 'start effort/<slug>'`),
  and `open-items.py` names a marked note's effort branch on stderr until it has one. The
  open-item concept note says so.
- **The task-flow side panel reads a ticket branch's own copy of a marked note** (#142).
  `--serve` scanned without the base branch, so on a ticket branch behind an effort that
  moved on, the panel showed the effort tip's copy. `make_server` and `flow_json` take
  `base=`; a test double of `scan` patched into the flow module needs the keyword.
- **`run-tests.sh` no longer signs the suites' test commits with your key** (#132). The
  suites inherited your global git config, so with `commit.gpgsign` set every test commit
  went through your gpg-agent, and a slow or failing agent read as test errors that passed
  on a re-run. A run now gives git a config of its own (an identity, no signing) and
  ignores the global and system ones. A suite run with `python3 -m unittest` directly
  still reads yours.

## [4.9.1] — 2026-12-15

### Fixed

- **A ticket branch cut from a fresh effort branch reads its own copy of the effort note**
  (#135). With a base, `builds_on` answered yes only when the ticket branch and the effort
  shared a commit the base lacked, so a branch cut from an effort with no commit of its
  own yet, which is how every effort starts, read the note from the effort tip: its own
  closed items read open and the ledger's redraw skipped the note. A ref that carries the
  whole effort now builds on it, with or without a base.

## [4.9.0] — 2026-12-15

### Added

- **`open-items.py` reads an effort note marked with its effort branch from that branch**
  (#126). An `efforts/` note carrying `[branch:: effort/<slug>]` is read from
  `origin/effort/<slug>` (or the local branch) by the ledger, the lane digest, the
  frontier and the task flow, unless the checkout or `--ref` builds on that branch.
  An item done on the branch no longer shows as open or ripe elsewhere. A blocker the
  note carries (`after::`, or a `blocked-by::` ticket) releases a waiter in the same
  effort at its merge into the branch, and any other waiter only once the note's copy on
  that waiter's branch reads done. Off the branch, the ledger's graph redraw skips the
  note and `--flow --write` refuses it. `scan()` takes `base=`, the branch efforts merge
  into; a test double of `scan` needs the keyword.

### Fixed

- **pdf-builder's tests skip, rather than error, without python-markdown** (#128). Four
  rendering tests lacked the guard their neighbours carry, so a consumer without the
  package saw the suite fail after an upgrade.

### Changed

- **The librarian treats a note marked with its effort branch as read-only** (#126):
  it fixes nothing in it and reports its findings for the effort's owner.

## [4.8.0] — 2026-12-12

### Added

- **`run-tests.sh --list` prints the suites a run would run** (#124), one folder per
  line, relative to the repo, in run order, and runs none. A project's own structure
  test can now assert that every tooling `tests/` folder is covered without keeping a
  second runner or a copy of the discovery. It is honoured wherever it stands among
  the options. The inspector may run it.

### Fixed

- **`run-tests.sh` keeps a suite path with a space in it whole** (#124). The run split
  it into fragments and failed on each.

### Changed

- **`run-tests.sh` gives each suite an empty stdin** (#124). A suite that read the
  runner's stdin could eat the list of suites still to run. A suite that was fed through
  `data | run-tests.sh` now reads nothing.

## [4.7.3] — 2026-12-12

### Changed

- **`test_structure.py` gives a project's own structure tests public names** (#121).
  `private_reaches` and `rel` lose their underscore. A project keeps its own structural
  rules in a test file beside chiron's and imports these helpers; with private names it
  reached into another module's `_name`, and a rename here broke it unseen. A test now
  pins the public names (`TOOLS`, `REPO`, `OURS`, `rel`, `private_reaches`). A project
  that imported `_private_reaches` or `_rel` switches to the new names.

## [4.7.2] — 2026-12-12

### Fixed

- **The inspector may run a project's own hook suite alone** (#119). `python3 -m unittest
  discover -s .claude/hooks/local/tests` was refused, though `hooks/tests/README.md` puts a
  project's hook tests there; a reviewer could reach that suite only by running every
  suite.

## [4.7.1] — 2026-12-11

### Changed

- **The inspector runbook settles how a recorded red is run, and how a revert is restored**
  (#117). Running a red at its commit takes a second worktree, which Step 5 told the
  reviewer not to make; the runbook now names it as an exception, removed straight
  after, and says a revert at head that fails on its assertion discharges the same
  claim; non-negotiable 4 says the same in the runbook and in the inspector's agent seed.
  A reverted file is restored with `git cat-file --filters HEAD:<path> > <path>`, which
  writes it as a checkout would, where the runbook used to say to retype it. Tests hold the
  hook to that, and run the command on a file with converted line endings: the restore is
  allowed in a worktree under the scratchpad and refused in the repository.

## [4.7.0] — 2026-12-11

### Added

- **`story` returns the parent's criteria for a work item that has none** (#115). A task
  under a story, or a GitHub sub-issue, was reviewed against its title and earned
  `missing-ac`, though its criteria sit on the parent. Both adapters gain `parent_of`
  (`System.Parent` on Azure DevOps, the sub-issue parent on GitHub); `story` then numbers
  the parent's criteria (`#44244 AC1`), names the parent under `parent`, and fingerprints
  them, so the basis check notices when the parent's criteria change. One level up, and
  only when the item has none of its own. A GitHub parent in another repository counts as
  none, and a parent that cannot be read leaves the item as it stands, with the failure in
  `reason`.

### Changed

- **The inspector runbook leaves room for a project's coverage measurement, and says three
  things it only implied** (#112). "Never add coverage instrumentation" now excepts a bounded
  way the project's note names, and the inspector's agent seed says the same. A check
  is attributed to the pull request template only when the template carries it. Where the
  client returns a child item's parent, the child takes the parent's criteria, the basis
  line names both, and no `missing-ac` finding follows. The guards line has an example.
- **The hook tests' README names where a project's own hook code, tests and notes go**
  (#112): `local/` beside the hooks.

### Fixed

- **The inspector could write git config** (#109). `git config <key> <value> --get` writes,
  and the hook passed any `git config` with a read flag anywhere in it. Only the word right
  after `config` that is no valueless modifier (`--global`, `--show-origin`, …) decides
  now; `git config get` and `git config list` are read as reads. A read whose first word
  is an option with a value (`--default x --get`, `--file f --list`) is refused.
- **The researcher could rewrite a note that holds open items** (#109). The runbook said it
  must not; only the `protectedPaths` prefix list stood behind it, and a prefix cannot name
  such a note in the researcher's own folder. A vault note that git tracks and that holds an
  open item is refused, under any name that opens the same file; the researcher's own draft, untracked until it is published, stays
  writable with its **Open** section.
- **The researcher's scratchpad is the session's** (#109). With a `session_id` in the
  payload only `<temp root>/<project>/<session_id>/scratchpad` counts; without one, any
  `scratchpad` segment outside the repo still does.
- **The researcher's named scripts take a value that spans lines** (#111). Every newline
  was refused, quoted or not, so a publish with a multi-line description failed. A newline
  inside `'…'` is now read as the shell reads it, and only an argument of a configured
  script may hold one; for every other command, and in the inspector hook, it stays
  refused. A backslash before a newline is refused everywhere outside `'…'`. The
  researcher runbook's one-command note says so.
- **`test_a_configured_script_is_allowed` no longer fails where `research.py` is
  configured** (#109), which is what the researcher runbook prescribes.

## [4.6.1] — 2026-12-11

### Fixed

- **The schedule-switch test no longer fails on a project's own schedules** (#107). 4.6.0's
  `test_every_shipped_schedule_reads_the_switch` read every file in `aiOS/schedules/`, so an
  installed vault with schedules of its own failed `aiOS/tools/run-tests.sh`. In an installed
  vault it now reads the manifest and holds only chiron's files to the guard line.

## [4.6.0] — 2026-12-11

### Added

- **A shipped schedule is switched off in the config** (#102). Retiring `daily-briefing`
  or `daily-day-note` meant editing the file (`enabled: false`), which made it a CONFLICT
  no upgrade updated again; deleting it brought it back on the next upgrade. `schedules.off`
  in `aios.config.toml` lists the schedules that are off, and every shipped schedule's
  prompt opens by reading it. `vault-report` reports `[SCHED]` for a listed name with no
  schedule file, and for a listed schedule whose prompt never reads the switch.

### Changed

- **`schedule.template.md` is shaped as the prompt it produces** (#101): the opening
  sentence, the goal, the steps, the guardrails last and the summary, as the shipped
  schedules are written, with the author's notes below a rule. It names the `[SCHED]`
  check, and it resolves the repo as `daily-librarian` does: the checkout the job started
  in, never a `cd` to another.

### Fixed

- **A file installed under a mapped name can move back to the name chiron ships** (#98).
  The manifest's `installedAs` won over everything, so after such a rename the plan kept
  adding the file under the old name and no flag changed it. Nothing at the recorded name
  and the file at the other now reads as a move, and the record follows.
- **An upgrade no longer re-adds a shipped file the project deleted** (#99). A recorded
  file that is missing was left out on verify and written back on an upgrade, so a declined
  file returned with every release. It is reported as a CONFLICT in both; removing its
  record from the manifest takes it again.
- **The librarian's step 0 runs without Python, and ships with a test that runs it**
  (#100). It read `baseBranch` through `tomllib`, so under a scheduler whose `python3`
  is older than 3.11 the block exited before syncing. It now reads the key with `sed`.
  `test_daily_librarian_schedule.py` lifts the block out of the schedule and runs it
  against throwaway repositories: main checkout and linked worktree, dirty, ahead,
  detached with unmerged commits, a path with a space, `$REPO` unset.

## [4.5.0] — 2026-12-11

### Added

- **A project's own notes on a shipped skill or runbook have a place** (#94). One
  project fact added to a shipped skill made it a CONFLICT that no upgrade updated again.
  Every shipped skill now reads `local/notes.md` beside its `SKILL.md` when it exists, and
  every runbook `local/<name>.md` in the runbooks folder; where the project's note is more
  specific it wins. `local/` is the project's own, as it is for the vault tools and the
  hooks. `writing-for-agents` says where such a fact goes.
- **The sprint note has a build for vaults whose day notes are scratch** (#95).
  `calendar.cadence = []` turned on `[DAY-CITE]` and left the runbook knowing only the
  merge build. The records build reads commits, releases, the tracker's sprint work
  items, the vault's dated trail, chat once for the range and one monitoring pull at
  sprint end; a day note in range is read for leads and never cited, and nothing is
  deleted. The sprint written up is the last past one. The sprint-note and day-note
  templates say what changes in such a vault.

## [4.4.0] — 2026-12-11

### Changed

- **`pdf-builder` renders references after APA 7, numbers pages and wraps code** (#84).
  The reference list is alphabetized and unnumbered, one paragraph per entry with a
  hanging indent, and sits before the first `## Appendix` heading. A `[[note]]` cited
  first in an entry renders as a book: author from the note's `author:` field, else its
  git authors, one per person across spellings. Pages are numbered top right, except
  the title page and the contents. A code block wraps where it clipped at the margin,
  and one of 40 lines or more may break across pages. The vault a cited note is looked
  up in comes from `aios.config.toml`, as the test harness already read it.
- **`daily-librarian` syncs its checkout first and leaves a no-op sweep clean** (#85).
  The sweep now works in the checkout the job started in, where it used to `cd` to the
  main checkout: a worktree harness forbids leaving its directory, and the main checkout
  may hold someone's edits. Step 0 fetches the base branch and fast-forwards a main
  checkout or detaches a linked worktree onto it; a checkout holding unreviewed work
  pauses the run with one push notification and changes nothing. A sweep that only
  re-dated `vault-report.md` restores it, so the next run is not paused by its own
  leftovers. Step 3 names the runbook's step 3b, which finishes open research branches.
  The schedule template tells a retired schedule to open with an `enabled: false` guard.
- **`wayfinder` documents an effort as a blocker** (#86). `open-items.py` has read
  `[blocked-by:: [[effort]]]` since 4.2.0, done once that effort's note says
  `status: shipped`, and the skill named only tickets, so a blocker on another map was
  written as a `→` line no tool reads. The field, the frontier and the hand-off step now
  say it.
- **The researcher runbook says when the review opens, and not to publish an over-large
  question** (#87). The paired review becomes takeable when the research pull request
  merges. A question too big for one context is reported and left unpublished; the text
  said only not to grow the run, which left a half-answered note free to be published.

### Fixed

- **Six runbooks shipped `created: {{date}}` unfilled** (#88). `api-note`,
  `daily-briefing`, `day-note`, `inspector`, `researcher` and `sprint-note` carried the
  placeholder in their frontmatter, and a runbook is a managed file, which the installer
  copies without filling anything. They carry real dates now, and selftest refuses a
  `{{` in an installed runbook.

## [4.3.0] — 2026-12-10

### Added

- **A project declares its own correctly absent paths** (#80). `test_doc_paths.py` fails
  on a path the agent docs name that does not exist, and its allowlist lived only in the
  test file, which an upgrade replaces: a consumer with a file made at run time, or a
  branch name that looks like a path, could only edit the test and keep it as a CONFLICT.
  `docPaths.absent` in `aios.config.toml` lists them, and the allowlist's own rule holds
  them too: an entry no prose names, or whose file now exists, fails. The test also reads
  the `aios.config.json` of a vault whose conversion is still held.
- **A project joins its tracker to `research.py publish` in a file of its own** (#81).
  The entry script told a project to pass `publish` to `main` there, and the entry script
  is a managed file: the edit made it a CONFLICT an upgrade never updated again.
  `publish` now comes from `aiOS/tools/vault/local/research_publish.py` when the project
  has one: a `publish(**kwargs)` taking `item`, `slug`, `note`, `title`, `description`
  and `edits`. A file that does not load, or defines no `publish`, refuses the publish
  and does not read as "no tracker". With no file, `publish` exits 1 as before. A
  consumer that edited `aiOS/tools/vault/research.py` moves its `publish` to the new file
  and takes chiron's entry script back.

## [4.2.0] — 2026-12-10

### Added

- **An effort can block an item** (#74). `[blocked-by:: [[effort_note]]]` holds an item
  until that effort's note says `status: shipped` — not until the effort has no open
  items, which it also has between its last grill and its handoff. The item is off the
  frontier and out of the agent lane meanwhile, both efforts' task flows draw the edge
  (the blocking effort as an outside node, the waiting item as one its map box `holds`),
  and a ledger run reports a name no effort note carries.
- **`open-items.py --show <effort>`** prints the URL of an effort's live task flow,
  serving it first when nothing does (#74). `--panel` stays silent on a live server, so
  a closed tab had no way back.
- **A ledger run redraws the committed task flows** (#74). Every effort note that already
  carries the graph markers and whose drawing changed is rewritten, with `updated:` set to
  today, so a status change lands with every graph it moves. `wiki-sync` leaves the graph
  block out of a source's hash, so a redraw is not a CHANGED source.
- `Item.completed` carries a done item's `completed::` date (#74).

These three are MobileCarrier's work since the 4.0.0 port, merged onto chiron's own
changes to the same files.

### Fixed

- **vault-report honours a pre-4.0 wiki baseline** (#76). 4.0.0 accepts a 3.x baseline's
  whole-file hash until the next `--update`, but `vault_report` compared the hashes
  directly, so right after an upgrade it listed every source as CHANGED while
  `wiki-sync.py` reported the wiki in sync. The librarian reads the report, so it would
  have recompiled the whole wiki. The report now uses `wiki_sync.same_source`.
- **wiki-sync skips the `+/` inbox** (#77). It hashed every note under the vault, so an
  unfiled capture showed as NEW and UNCOVERED, `--update` refused over it, and once
  forced, its path reached the committed `wiki/.wiki-sync.json`. One consumer files raw
  mail there and gitignores it for the personal data. That consumer carries a local
  edit of `aios/vault/wiki_sync.py` making the same change: take this version, and it
  stops being a CONFLICT.

## [4.1.0] — 2026-12-10

### Added

- **Both scope hooks allow `set -o pipefail && ` in front of a piped command** (#69). A
  pipeline exits with its last command's status, so a checker piped into `tail` read as
  exit 0 after a crash, and neither agent could say otherwise: `;` is not a join the
  hooks take, and `set` was not on either allowlist. The one form allowed is
  `set -o pipefail`, first on the line, joined by `&&`. Every other `set` stays refused:
  `set -a` exports each later assignment. The inspector's runbook names the form where it
  tells the inspector not to pipe a command whose exit code it reports.
- **A project narrows a build tool to the verbs it trusts** (#68).
  `agents.inspector.buildCommands` grants a tool whole, so a project whose tool both reads
  and writes under one name (`dart test` and `dart run`, `flutter test` and
  `flutter test --update-goldens`) could not list it without also granting the rest, and
  had to keep an edited copy of the hook. The hook now calls
  `.claude/hooks/local/inspector_toolchain.py`, when the project has one, for each build
  command it has already allowed: `refuse_toolchain(words, where, scope)` returns `None`
  or the refusal. It can only refuse, never allow what the hook refused, and a file that
  cannot be loaded refuses every build command. With no file, nothing changes. The
  installer never writes or reports `local/`. README § *The inspector's pull-request
  client* has an example.


### Fixed

- **The inspector's `sed -n` can no longer write a file** (#66). The hook read a sed
  address as "slash, anything but a slash, slash", while sed reads `\/` inside one as a
  literal slash. So `sed -n '/\/,/w ./p' a.txt` passed as two addresses and a `p`, and sed
  ran it as one address and `w ./p`, writing a file named `p` in the repository. An
  address now holds no backslash, and the refusal says so. The researcher's copy of the
  rule changes with it; the researcher was never exposed, because `sed` is not on its
  allowlist.
- **The inspector fetches only from a named remote** (#67). `git fetch`, `ls-remote` and
  `remote show` took any remote, a repository under the scratchpad included. git runs
  upload-pack in a local remote, under that repository's config, which the inspector
  could have written. Nothing there ran a program on git 2.54, but a review has no use
  for such a remote. A remote is now a name this repository's config holds, or for
  `ls-remote` a network URL; a local path, `.`, `file://` and `<helper>::` are refused,
  and so is every named remote when the config cannot be read. The options of the three
  verbs come from a list spelled in full, so `--refm x origin` or `-qo x origin` cannot
  make git take another word as the remote; `-u`, which older gits read on `ls-remote`
  as `--upload-pack`, is not on it.

## [4.0.0] — 2026-12-10

### Added

- **Three skills, filed under the new `skills/aios/`** (#27). **`wayfinder`** charts the
  decisions between an effort and its destination as typed open items (`needs::`,
  `after::`, `title::`, `step::`), works them one at a time, and dispatches the frontier;
  it is the skill the `open-items.py` flags `--frontier`, `--flow`, `--coverage`,
  `--dispatch`, `--claim` and `--panel` were written for, and it ships an effort-note
  template and the backbone reference for refining a Feature into stories.
  **`writing-for-agents`** (MIT, ported from Matt Pocock's) says which container a document
  an agent reads belongs in and how to write it, and names what `vault-report` §5 checks.
  **`c4-diagrams`** draws C4 context, container and component views as hand-placed SVG with
  `c4svg.py`, from an invented worked example (`example_shop.py`) with tests. None is a
  plugin: each needs the installed layout.
- **The skill-map lists every shipped skill.** `grill-me` and `grill-with-docs` (user
  only) had no row, so `vault-report` reported `[MAP]` for both in every installed vault;
  the three new skills join them, with a line on when `wayfinder` beats `grilling`.

- **MobileCarrier's vault tools, merged with chiron's** (#25). `aios/core` and `aios/vault`
  now match MobileCarrier's file for file, with chiron's generalisations kept, so later
  syncs are copies. New: open-item lanes for whoever is at the keyboard
  (`assignees.people`), same-day claims, a dependency graph and frontier dispatch
  (`open-items.py --dispatch`), closing an item from the PR that finishes it,
  `finish-research.py` and `research.py show`, `wiki-find.py` with a warning for over-long
  wiki notes, the wiki's `updated:` check, the API METHOD-vs-clipping contradiction, and
  vault-lint's research-author and agent-lane checks, and its day-citation check where day
  notes are scratch (`days` not in `calendar.cadence`). `commit_rules` joins
  `aios/core`.
- **The installer asks for the project's values, and an upgrade lists the ones a vault
  lacks.** `--base-branch` (default: what `origin/HEAD` names) writes `baseBranch`; the
  seeded `aios.config.toml` carries every key. An upgrade's plan shows a **CONFIG** section
  — each key the vault's own config lacks, with its default and what it does
  (`newConfigKeys` in `--json`) — and bootstrap-vault asks the user for each.
- **`commit_rules`** checks Conventional Commits types with any scope; `commits.types` and
  `commits.scope` narrow it.
- **New config keys, neutral by default:** `baseBranch` (`main`; read as `origin/<it>`),
  `pathRoots` (`[]`), `calendar.cadence` (`["days", "briefings"]`), `clientOnlyMarkers`
  (`[]`), `agentDocs.commandsRetired` (`false`). `code.*` keys keep chiron's rule: unset
  means the check is off — no language defaults.

- **The inspector checks resource lifetime** (#52). A registration, subscription,
  listener, stream, timer or controller the diff adds or changes is read for how long it
  lives against how long it is used, and for what releases it. It reports under a new
  seeded rule, `resource-lifetime`: floor and ceiling `medium`, so it is graded medium and
  no higher until its false-positive rate is known. The runbook's Step 4 routing note now
  names wiring files (DI registrations, service locators, providers) as a trigger, routed
  to the skill that owns lifetimes. Found downstream: a service-locator registration kept
  an API client in memory for the app's whole life although it was used only on save, and
  nothing made the inspector look.
- **The inspector's severity rules merge themselves on upgrade** (#52). The rule list was a
  seed like any other: a new rule arrived as REVIEW and reached no vault until someone
  merged it by hand. The installer now appends each rule new to the vault — one no chiron
  version up to the vault's own shipped — and changes nothing already there: your floors,
  your own rules, and a rule you deleted stay as they are. A rule chiron changes that you
  never edited is a REVIEW naming it. To tell a new rule from a deleted one, the manifest
  records the rules each vault was given, and each release records its rules in
  `.chiron-seed-rules.json` (filled in from the tags for 3.0.0–3.1.0) for vaults upgraded
  from before the record. On adopt, with neither, a released rule the list lacks is named
  once as a REVIEW and never added.
- **A project names the heading its acceptance criteria sit under** (#46). The inspector's
  PR client found a ticket's criteria only under `## Acceptance` or `## Acceptance
  criteria`, so a project whose tickets say `## Done when` got "no acceptance criteria" on
  every ticket, and the inspector fell back to reading the checklist by judgement. New key
  `agents.inspector.acHeadings`: a list of heading texts, matched at level 2 or 3 in any
  case and spacing. It replaces the default rather than adding to it; unset or empty, the
  default applies and nothing changes. A value that is not a list of texts is refused by
  name. When `story` finds no criteria, its `reason` now names the headings it looked for.
  An upgrade lists the key under CONFIG.

### Changed

- **The config is TOML: `aiOS/aios.config.toml`** (#46). It was `aios.config.json`, which
  cannot carry a comment, so what each key meant lived only in the README. The seed now
  says, beside each key, what it does. The standard library reads TOML (`tomllib`), so
  chiron still needs no package, and the inspector's severity rules were TOML already.
  **An upgrade converts the JSON config in place** (new plan section **CONVERT**): every
  value carried over, read back and compared, and only then the JSON deleted. It is never
  seeded afresh beside the JSON, which the tools would have read in its place, putting
  every value back to the default. A value TOML cannot hold, a `null`, stops the
  conversion and names the key (**UNCONVERTED**); nothing is written and every reader,
  the scope hooks included, falls back to the JSON until the key is fixed. The conversion
  is also held while a tool that still opens only the JSON stays — an edited copy of a
  hook or library left as CONFLICT or KEEP — and when any other write in the run was
  refused, so a reader is never left behind looking for a file that is gone. A converted
  config is recorded in the manifest and is not REVIEW until it is edited. The CONFIG
  listing and the tracker hint now give TOML (`key = value` under its `[table]`).
- **chiron needs Python 3.11 or newer**, and says so. The installer checks before the
  import that needs it and exits 2 naming the interpreter it was given, rather than
  stopping on `ModuleNotFoundError: No module named 'tomllib'`, which is what macOS's
  `/usr/bin/python3` (3.9) met. 3.11 was already needed in practice (the installer and the
  inspector's grader import `tomllib`); it is now said in the README and the skill. 3.10
  and older are end-of-life.
- **The open-items ledger is `open-items.local.md`, gitignored**, without the Dataview
  block; the hand-written `open-items.md` holds the live view (seeded with #27). A new seed
  adds `open-items.local.md` to the vault's `.gitignore` — merged by line into one that
  exists, the repo's own lines kept. `open-items.py --check` is gone.
- **A blocked open item goes to its assignee**, or to `assignees.self` when the agent or
  nobody holds it — no longer always to the human. With no `self` configured it is
  unrouted, so the human digest still shows it. With no `assignees.people`, the lane is
  the owner's.
- `verify-claims` waits up to 180 s by default (was 25 s; `--timeout`), and wiki-sync
  ignores a frontmatter `updated:` bump when hashing sources (a 3.x baseline still reads as
  in sync until the next `--update`).
- **The pre-package tests retire** (migration 4.0.0): their cases moved to
  `aiOS/tools/aios/vault/tests/`. `vault_lib`'s module-level names (`SOURCE_DIR`, `CONFIG`,
  …) still resolve, so `local/` scripts and `archive-lint.py` run unchanged.

- **One inspector scope hook** (#26, closes #20 and #23): chiron's strict command reader
  with MobileCarrier's confinements on top. A Write — the tool or a `>` redirect, now
  allowed there — lands only in the session's own scratchpad, found from the payload's
  `session_id` (with none, the old "any `scratchpad` folder" rule stays). Write targets,
  `git -C` and `worktree add/remove` are judged where symlinks land, not by spelling.
  `git worktree prune` is refused and `remove` takes one scratchpad worktree. A
  `buildCommands` tool starts only in the repository or a registered worktree — in the
  scratchpad, one whose links stay there — and the common options that point it
  elsewhere are refused; it still runs the branch's code, so list only tools you would
  let the inspector run. A `-C` after git's subcommand (`diff -C`) is the verb's flag,
  not a directory. find, grep, rg, sort and uniq take only their reading options, `printf -v` is
  refused, and a hook crash, or a malformed `agents.inspector` config, refuses the inspector's call instead of letting it run.
  `contradiction-check.py` (`--json`, `--only`) joins the reporters, and `unittest
  discover` reaches the nested `aiOS/tools/aios/*/tests` suites.
- **The inspector's `sync` reopens a finding the author marked fixed** while it still
  reproduces (#26), with one "Still reproduces" reply — once: resolved again after that
  reply, it is the author's decision. On Azure DevOps only the `fixed` status counts
  (`won't fix` and `by design` are left alone); on GitHub, which has one resolved state,
  any resolve does. A report-only finding is never reopened. Threads are now matched on
  path and slug without the ticket, so a PR that gains a ticket between passes keeps its
  threads, and `sync` warns when the ticket's acceptance criteria changed since the review
  (the report's `basis_fingerprint`, from `story`).

- **The tools' code moved into one package, `aiOS/tools/aios/`** (#24), behaviour
  unchanged: `aios/core` (config, git), `aios/vault` (one module per vault tool, the wiki
  compiler, `vault_lib`, and `open_items/` split into `items`, `ledger` and `cli`) and
  `aios/inspector` (`grading`, `pr` and the `client` adapters). Every old path stays: each
  script is now an entry script over its module, so every command line, flag and output is
  the same; `vault/vault_lib.py`, `inspector/grading.py` and `inspector/client/` are
  aliases of their `aios` modules, so a `local/` script that imports them still runs.
  `aios/tests/test_structure.py` enforces the layering: only entry scripts touch
  `sys.path`, with one bootstrap line, and a subpackage imports only `core`. The archive
  module's `archive-lint.py` imports `aios.vault.vault_lib` the same way.
- **Reconciling a local edit of a moved file:** the upgrade reports it as CONFLICT and
  leaves it alone, and `aios/tests/test_shims.py` fails naming it until you move the edit
  into its `aios` module (or `local/`) and take the shim. An edited *script* keeps running
  meanwhile. An edited `vault/vault_lib.py`, `inspector/grading.py` or `inspector/client/*`
  does **not** take effect any more: the tools import the `aios` module, not your copy.
- **The installer adds new files on verify, too.** A file the manifest never recorded is
  new upstream and is now ADDed rather than reported as "present upstream, missing here";
  a recorded file you deleted is still only reported. Verify already wrote UPDATEs, so a
  checkout between releases could write the shims without the package they import.

- **The prose describes the tools as they are now** (#27). The vault skills: `vault-health`
  lists every lint tag (INBOX-LINK, DOC-KIND, CONCEPT-KIND, RESEARCH-AUTHOR, DAY-CITE,
  AGENT-LANE, `[INFO] RETIRE`) and which exit 1; `vault-contradiction-check` the `method`
  detector and `--changed-since`; `vault-coverage-gap` the calendar gaps per
  `calendar.cadence`; `vault-wiki-sync` the `⚠ LONG` bucket and how to split a note;
  `vault-research-capture` the `kind:` and `author:` checks; `vault-note-review` its
  process-voice and persona-source checks; and `vault-modeling` gains `retire-effort.md`,
  the procedure behind `[INFO] RETIRE`.
- **The agents' runbooks and adapters follow the ported tools** (#27). The **inspector**
  describes the merged scope hook (writes in the session's scratchpad, judged where
  symlinks land; `worktree add --detach`, one scratchpad worktree per `remove`, no
  `prune`; where a `buildCommands` tool may start), `contradiction-check.py` among the docs
  reporters, and `sync` reopening a fixed finding. It gains a review rule: a script that
  rewrites git history needs fixtures with a merge commit, two commits editing one line,
  and local equal to remote, and a missing shape is a medium finding. The **researcher** works a
  `needs:: research` open item: `research.py show` for the question, `research.py publish`
  where the project's entry script joins a tracker, `author:` and `up:` set, and the
  review item never reworded. The **librarian** finishes researchers' branches with
  `finish-research.py`, splits a LONG wiki note as a tier-1 fix, and treats
  `open-items.local.md` as the generated ledger.
- **The open-item convention ships through the seed** (#27): `open_item.md` carries the
  whole field set (`needs::`, `after::`, `blocked-by::`, `title::`, `step::`, `owner::`,
  `completed::`), why an item is corrected under a `→` line rather than reworded (its id is
  a hash of the text), lanes by person (`assignees.people`), same-day claims, the frontier
  and dispatch, and closing an item in the PR that finishes it — a convention, since chiron
  ships no closing tool. **`open-items.md` is now a seed**: the hand-written live view, a
  Dataview block over the vault and a pointer to `open-items.py`.
- No runbook, template or schedule mentions `open-items.py --check` or a committed,
  generated `open-items.md` any more.
- `grilling` ends a session when every branch has an agreed decision, or the user says
  stop, and restates the decisions.

### Fixed

- **The inspector grader approves a full read that records its coverage** (#35).
  `grading.py` treated any `coverage` as a capped review, so a report carrying
  `"coverage": "all 12 files"` — the runbook's own example — was refused `Approve`. A
  findings file now says `"capped": true` or `false` whenever it carries `coverage`, and
  only `capped` takes `Approve` away. A report with `coverage` and no `capped` is refused,
  so a left-out flag cannot read as a full read; `capped` must be a boolean; `capped: true`
  needs `coverage` and the in-part recommendation (unless a medium-or-worse finding sends
  it back), and the in-part recommendation needs `capped: true`. The runbook's Steps 3
  and 7 and its JSON example say so. A findings file written to the old shape with `coverage` set is
  now refused until it states `capped`.
- **Both scope hooks read `~` where the shell does** (#40). `inspector-scope.py` and
  `researcher-scope.py` expanded `~` in every path word, but the shell expands it only at
  the start of an unquoted word, so `echo x > '~/scratchpad/x'` and `curl -o'~/x'` were
  judged as `$HOME/…` while the shell wrote `./~/…`. The command reader now expands a
  bare `~` where bash and zsh both do, before a `/` or at a word's end, and nowhere else:
  `'~/x'`, `\~/x`, `a~/x` and the value in `-o~/x` are a folder named `~`. Where the two
  shells disagree it refuses, since it cannot know which one runs the command:
  - `''~/x` and `~'me'/x`: literal to bash, expanded by zsh;
  - any `~name`: a user's home, and in zsh also a variable's value (`~HOME`);
  - an unquoted `~` after an unquoted `=` or `:` in a word bash reads as an assignment —
    an unquoted `NAME=` or `NAME+=`, whatever is quoted after it (`a=~/x`, `a="x":~/x`,
    `a+=~/x`). Any non-ASCII character counts as a name's: macOS bash in a UTF-8 locale
    expands `ê=~/x`;
  - a word starting with `=`, empty quotes aside: zsh's `=git` and `''=git` are git's own
    path, and `> =git` wrote to it — a hole that predates this change.

  A Write tool's `file_path` still has its `~` expanded. A test compares every word the
  reader accepts with what real bash and zsh pass the program.
- **A 1.x vault outside `docs/` upgrades instead of being adopted** (#57). A 1.x manifest
  lived under the vault, and the installer looked for one only under `docs/`. So a vault
  installed with `--vault-root notes` was adopted: a fresh `aiOS/aios.config.toml` was
  seeded beside its `notes/aiOS/aios.config.json`, every value went back to its default,
  and the whole aiOS was added a second time at the repo root. The lookup now finds the
  1.x manifest in whichever top-level folder holds it. It refuses rather than guesses when
  two folders hold one, or when the vault was moved after 1.x installed it, naming both.
  It passes over a backup copy of the vault, a package with a chiron install of its own,
  and a folder it can't read. A 1.x config whose manifest was lost is reported as
  UNCONVERTED, and no TOML is seeded beside it.
- **A 1.x upgrade leaves `vault-health` where it is** (#8). 2.0.0 renamed it into
  `ideaverse-vault-health/` and 3.0.0 moved it back, so the rename counted as arriving in
  the folder the move was leaving. Every 1.x upgrade was BLOCKED there. The workaround,
  moving the folder back by hand, got an edited `SKILL.md` overwritten. A rename that a
  later release's move carries straight back is now dropped, so `vault-health/` is not
  touched. A skill left half-moved by a stopped run is read where it stands, so an edit to
  it stays a CONFLICT instead of being planned as an ADD.
- **A stopped `--apply` names what it already moved** (#50). When a migration rename or
  directory move is refused, the apply stops before anything else is written, and its
  report used to list only the refused paths. The renames and moves that landed first were
  done but unnamed, though the user was told to clear a path and re-run. They are now
  listed: renamed files under **RENAMED**, directories under **MOVE**. A run that is not
  stopped reports as before.
- **A run finishes whatever `aiOS/aios.config.toml` and the manifest hold** (#48). A file
  nested past the parser's stack, a manifest of the wrong shape, or a path in it that the
  filesystem refuses each ended plan, apply and verify in a traceback, part-way through a
  write. The config is now reported as unreadable; the manifest is cleaned on read and
  refused (read as an adopt) only when it names no vault inside the repo. A write the
  filesystem refuses is listed under the new **NOT WRITTEN** section and exits 1, with the
  rest applied and the manifest written; a refused migration rename or directory move stops the
  apply before anything else is written, so the next run retries it. `--vault-root` and `--map` outside the repo are
  refused with exit 2.
- **A CONFLICT new to the manifest no longer records your edit's hash** (#22). The
  installer recorded the on-disk hash of every payload file the manifest did not know yet,
  including one it had just left as CONFLICT (or a seed left as REVIEW). That made a
  local edit read as "unchanged since install", so the next `--apply` — any version,
  upstream change or not — listed it as UPDATE and overwrote it. Such a file is now recorded with `src`/`cls` only; with no hash, the next
  plan checks it against every version chiron ever shipped, so an edit stays a CONFLICT.
  A hash is recorded only for a file byte-identical to what this version ships.
- **A stale recorded hash heals itself.** A file already identical to the payload whose
  manifest entry holds some other hash (or none, after you resolved a conflict by taking
  upstream's version) is recorded with the payload's hash on `--apply`. Before, the next
  upstream change read it as "edited since install" and reported CONFLICT for good. **A hash
  the bug already recorded is not repaired**, and it cannot be told apart from a real install
  record. Run `--plan` before your next `--apply`: an edited file listed under UPDATE as
  "unchanged since install" carries one. Delete that entry's `sha256` from
  `aiOS/.chiron-install.json`, and the plan reports it as CONFLICT instead.
- **The inspector's `tree` verb hands it a worktree command its own hook allows** (#21).
  `pr.py tree` on a mismatched head printed `git worktree add <scratchpad>/wt <ref>`, which
  the 3.1.0 `inspector-scope.py` refuses for lacking `--detach` — so the inspector was
  refused the command its client told it to run. Both adapters (GitHub and Azure DevOps)
  now print `git worktree add --detach …`, and a test feeds each hint through the hook's
  real decision function, so the client and the hook cannot drift apart again.
- `grill-with-docs` named a `domain-modeling` skill, renamed in 2.0.0 (to `ideaverse-modeling`,
  since `vault-modeling`), so
  it always fell back to a plain grilling session.
- The doc-paths test (`aiOS/tools/vault/tests/test_doc_paths.py`) listed `open-items.md` as
  the generated file; it is `open-items.local.md`.
- **The researcher's scope hook reads commands like the shell** (#19). It used the
  regex splitter the inspector dropped in 3.1.0, and only judged each command's head, so
  `find … -exec`, `sort -o`, `gzip <file>` (which replaces the file), `curl -o` and any `>`
  redirect wrote or ran past it. It now carries the inspector's reader and its read-only
  option lists, copied unchanged, and a test fails when the two copies differ. On top:
  a redirect and a file `curl` writes get the Write rule (the note or a scratchpad), and
  `curl -w` prints `%{…}` variables only (`%output{file}` writes any file since curl 8.3);
  `gzip` writes to stdout only; `research-capture.py` and the configured scripts must be
  this repository's own copies, not a file of that name in the scratchpad; a `curl` URL
  must carry its scheme and be on a configured host by scheme, host, port and path, with
  no dot segment and no glob,
  where the old check was a substring of the whole line (a bare host name allows http and
  https on their default ports); and a crash refuses the call instead of letting it run.
  `file` is off the list, as it is for the inspector (`file -C` writes).
- **The researcher greps the wiki catalog where it is** (#41). Its runbook gave the
  catalog as `wiki/wiki.catalog.jsonl` and called that vault-relative, but the agent's
  shell runs at the repo root, so with the default `vaultDir: docs` the grep found no file
  and the vault-first step read as "the vault has nothing". The runbook now names its two
  roots as the librarian's does — the vault is the repo root under `vaultAtRepoRoot`, the
  `vaultDir` folder otherwise — says to put the vault in front of a path it names, and
  that a path the researcher is given (its note path, what `--dispatch` prints) is already
  repo-relative and used as given. The agent adapter carries the installed catalog path
  (`{{VAULT_PREFIX}}wiki/wiki.catalog.jsonl`).
- **Running a tool leaves no untracked `__pycache__/` behind** (#43). Python writes
  bytecode beside each module it imports, so the researcher's one
  `research-capture.py check` left three untracked folders under `aiOS/tools/` in a run whose
  promise is "the repo gets exactly one new file" — and a `git add -A` would have committed
  them into a managed tree. `aiOS/`, `.claude/hooks/` and the two skills that carry Python
  (`c4-diagrams`, `pdf-builder`) now ship a managed `.gitignore` holding `__pycache__/`.
  Not `sys.dont_write_bytecode` in each entry script: that misses every caller who imports
  the package another way, a test run among them.
- **The installed researcher hook tests pass in every vault layout.** They spelled the
  vault `docs/vault/`, so in a repo-root install, or one with `--vault-root` naming another
  folder, 7 failed against a hook that was right: a red suite telling a consumer their
  boundary was broken when it was not. They now work the path out from
  `aios.config.toml` and check the hook's `VAULT` against it, and the selftest runs the
  installed copies in all three layouts.
- **An unwired hook is reported, and the docs say how to wire all three** (#42). chiron
  installs `researcher-scope.py`, `inspector-scope.py` and `open-items-lane.py` but never
  writes `.claude/settings.json`, and only the last had a settings entry documented. So a
  consumer could install the researcher and inspector, whose runbooks call their boundary
  enforced, with no boundary at all — and nothing said so. Every installer plan now lists
  a hook that `settings.json` leaves unwired, wires for too few tools (matchers read as
  Claude Code reads them, a name list or a regex), or wires only in `settings.local.json`,
  under `HOOKS` (`unwiredHooks` in `--json`). A settings file it cannot read is named,
  never a crash. README § *Wiring the hooks* and `bootstrap-vault` give the one entry for
  all three, and the skill's report step names an unwired scope hook rather than calling
  the agents bounded. The researcher's hook tests gain the wiring checks the inspector's
  had, and both read matchers the same way: `Edit` used to pass on `NotebookEdit`.

### Upgrading to 4.0.0 — known, not addressed

- **An edited `inspector.runbook.md` keeps the old findings-file example** (#35). The
  runbook comes up as CONFLICT while the new `grading.py` installs, so an inspector working
  from your copy writes `coverage` without `capped`, and the grader refuses that report
  until it states `capped`. Merge Step 3 and the JSON example's `"capped": false`.
- **A script of your own that reads `aios.config.json` stops finding it** once the upgrade
  converts the config: a `local/` script, a project `queue-select.py` (which `vault-lint`
  hands the config's path, now the TOML one), CI, or `jq` in a hook. Read the TOML with
  `tomllib`, or use `vault_lib.CONFIG`, which reads whichever file the vault has.
  `vault_lib.CONFIG_PATH` now names the TOML file.
- **Your seeded docs still say `aios.config.json`.** The maps and the vault's `CLAUDE.md`
  are yours, so the upgrade does not rewrite them; they come up as REVIEW with the rest of
  this release's seed changes. The shipped doc-path test accepts the old name meanwhile.
- **Every vault tool now needs Python 3.11**, not only the installer and the inspector:
  they share the config loader. Under an older `python3`, the SessionStart lane hook says
  nothing (it never blocks a session), and the scope hooks refuse every call they judge,
  naming Python 3.11: read as empty, the config would have lifted the researcher's
  `protectedPaths`. Wire the hooks to a 3.11+ `python3`. A config that does not parse now
  refuses the same way; before, it read as empty.
- **Seeds are never overwritten, and most of #27 is in seeds.** These arrive as REVIEW and
  need a hand merge: `.claude/agents/{inspector,librarian,researcher}.md`,
  `aiOS/maps/{skill,vault}-map.md`, the vault's `CLAUDE.md`, `open_item.md` and the wiki's
  `open-item.md` with its catalog row. Until the skill-map is merged, `vault-report` reports
  `[MAP]` for `wayfinder`, `writing-for-agents` and `c4-diagrams` (and for `grill-me` and
  `grill-with-docs`, which it already did). The researcher adapter's Orient line also
  carries #41's catalog path now: without the merge an installed researcher keeps grepping
  `wiki/wiki.catalog.jsonl` from the repo root, though the runbook (managed) says otherwise.
- **`resource-lifetime` is added to your severity rules on `--apply`** (#52), as a MERGE.
  It is graded medium, so the first inspector run after the upgrade can send a PR back for
  it. If your `severity-rules.toml` does not parse as TOML, it is a REVIEW instead and nothing
  is added; the runbook then reports the check under `unlisted` until you fix it.
- **An existing vault's `open-items.md` is the old generated table**, committed. The
  upgrade writes the new ledger to `open-items.local.md` and reports the seeded
  `open-items.md` as REVIEW, leaving the old table in place and stale. Replace it with the
  seed by hand (`git rm` is fine: nothing generates it any more).
- **A managed file you edited is CONFLICT and keeps your copy:** the seven `vault-*`
  skills, `grilling`, `grill-with-docs`, the inspector, librarian, researcher, day-note,
  daily-briefing and sprint-note runbooks, the day-note template and the `daily-day-note`
  schedule. GCMS carries local edits of `vault-health`, `vault-modeling`,
  `vault-note-review` and `vault-research-capture`. Merge upstream into your copy; once it
  matches a shipped version, the next upgrade reads it as in sync.
- **A skill of your own with a new skill's name collides with it.** GCMS already has a
  `.claude/skills/wayfinder/` of its own. The upgrade reports its `SKILL.md` as CONFLICT and
  leaves it, but ADDs chiron's `backbone.md` and `effort-note.template.md` into that folder.
  Before #22's fix (in this release) the installer also recorded the CONFLICT file's hash
  as chiron's, so the *next* upgrade overwrote the consumer's skill; now it stays CONFLICT. Decide before upgrading: rename your own skill (its folder and its
  `name:`), or take chiron's and merge your changes into it. (`--map` moves chiron's folder
  but not its `name: wayfinder`, so two skills would still share a name.) If yours is user-only (`disable-model-invocation: true`), the seeded
  skill-map row ("model") will be reported as `[MAP]` until it says `user only`.
- **`research.py publish` publishes nothing as shipped**: its entry script joins no tracker,
  so it exits 1 until the project wires one in, and the researcher hook allows it (and
  `wiki-find.py`) only when `agents.researcher.scripts` names it — the seeded config names
  none. The researcher runbook says the dispatcher supplies the publish command meanwhile.
- **The researcher hook refuses shapes it used to wave through** (#19): `;`, `||`, a
  lone `&`, a leading `NAME=value`, `$` or a backtick inside double quotes, an unquoted
  `?`, `*`, `[` or brace (quote a URL with a query string), `curl -w` beyond `%{…}`,
  `curl -L`, a URL without its scheme or with a `{…}`/`[…]` glob,
  `gzip <file>` without `-c`, `file`, and any redirect outside the note and the scratchpad.
  A dispatch prompt or project runbook that relies on one needs rewording. A local edit
  of `.claude/hooks/researcher-scope.py` is CONFLICT.
- **A `.gitignore` of your own in `aiOS/`, `.claude/hooks/` or the `c4-diagrams` or
  `pdf-builder` skill folder is CONFLICT** (#43): chiron now ships one there and keeps
  yours. Add `__pycache__/` to it, or take chiron's. A `__pycache__/` you already
  committed stays tracked: `git rm -r --cached` it.
- **A local edit of `.claude/hooks/tests/test_researcher_scope.py` is CONFLICT.** At a
  repo-root or named vault its 7 failures may have been quieted by hand; take chiron's copy,
  which passes in every layout.
- **`note-review`'s process-voice check and the research template still assume a team
  audience called `mobile`** — a MobileCarrier value that came in with #25. A project whose
  own audience is called something else sees every note of its own flagged as outside-facing.

## [3.1.0] — 2026-12-02

### Added

- **The inspector's pull-request client** (#9): `aiOS/tools/inspector/pr.py` with the
  verbs `show`, `story`, `diff`, `tree`, `body`, `policy` and `sync`, on a tracker-neutral
  core (`client/core.py`: finding keys, rendering, the release gate, the idempotent sync
  plan, the template-driven body check) and two adapters that only fetch and post —
  `client/github.py` through `gh`, and `client/ado.py` through the Azure DevOps REST API.
  Every adapter ships; `agents.inspector.tracker` picks one, and `scripts` names `pr.py`
  either way. New `agents.inspector` keys: `tracker`, `testAffecting`, `releaseTargets`,
  `releaseSources`, `bodyCheck`. The ADO adapter reads `ado.org`, `ado.project`,
  `ado.repoName` (and optional `ado.repoId`), and a token from `SYSTEM_ACCESSTOKEN`,
  `AZURE_DEVOPS_EXT_PAT` or the macOS Keychain (`ado-pat`). Acceptance criteria now read
  numbered items and items wrapped onto a second line. Built in GCMS (devaronius/gcms#206)
  and ported from MobileCarrier's ADO client.
- **`--tracker github|ado`** on `chiron-install.py` (with `--ado-org`, `--ado-project`,
  `--ado-repo` for `ado`) turns the client on at install: the seeded `aios.config.json` gets
  the tracker, `pr.py` in `scripts`, and the `ado` section. Kept in the manifest, so upgrades
  re-render the same config. `bootstrap-vault`'s interview asks for it, and the README lists
  every inspector setting.

- **Optional modules** (`modules/<name>/`, `--module <name>`, repeatable). A module mirrors
  the payload layout (`aiOS/`, `seeds/`) and declares extra scaffold directories in
  `module.json`. The choice is stored in the manifest (`modules`), so upgrades keep it;
  opting in on an up-to-date install runs as an upgrade. Seeded files carry module sections
  between `<!-- module:<name> -->` markers: a chosen module's section is installed without
  its markers, the others are dropped. On an existing install the seeded vault map then shows
  as a REVIEW, so a human or agent merges the new section in. A module the manifest names but
  chiron no longer ships is reported and left alone. `--map` also applies to module files.
- **`archive` module**, for vaults that document an archive rather than an IT system:
  `atlas/collections/` (one note per collection, `kind: objects | photos | documents`, with a
  full transcription that is the master record) and `atlas/people/` (one note per person
  named in the sources, organisation facts only), the collection and person templates,
  `register-import.py` (`init`, `diff`, `apply --rows`: a delivered spreadsheet is merged row
  by row on named key columns, never overwritten, and note-only columns are kept) and
  `archive-lint.py` (collection kinds, person basenames, forbidden personal data outside HTML
  comments, facts against master lists configured under `archive.masterLists` in
  `aios.config.json`). Module tests ship as `aiOS/tools/vault/tests/test_archive_module.py`. First built in the
  Catharina Gilde Helmond vault.

### Changed — the inspector reads commands like the shell, and reports in five sections

- **A strict command reader in `inspector-scope.py`** (#15). The regex splitter read
  commands differently from the shell in a new place every time a consumer probed it,
  through twelve review rounds on its testbench (devaronius/gcms#294). Each command is now
  read once by a small lexer that handles quoting, escapes, operators and redirection file
  descriptors in one left-to-right pass, as the shell does. Nothing is stripped or split
  before the quoting is known, so `w\\ 2>&1` stays the word `w 2`. The command must be
  plain words joined by `&&` or `|`.
  - The only redirections allowed are `2>&1` and `>/dev/null`.
  - Refused: newlines, comments (found by reading with and without them), `;`, `||`, a
    lone `&`, subshells, heredocs, a leading `NAME=value`, and an unquoted `$`, backtick,
    `{`, `}`, `*`, `?` or `[`. The harmless redirections are matched only at a word start
    (in `c16>&1` the `6` is part of the path). `cd` takes one existing directory and is
    followed, so git is judged in the directory it really runs in; a `cd` inside a pipe
    is refused, because a pipeline's subshells move nothing.
- **git only reads, in a repository git registered.**
  - git runs only where the repository it opens is the repo or a live registered worktree
    (`git worktree list`, prunable entries skipped), so a bare repo or `.GIT` the agent
    wrote cannot run its config.
  - `--upload-pack`, `--receive-pack`, `--exec`, `--output`, `--ext-diff` and
    `--textconv` are refused in any abbreviation, and `--git-dir` / `--work-tree` are
    refused.
  - `fetch` takes no refspec and no `--refmap`; `worktree add` requires `--detach` and
    `remove` takes only `--force`.
  - `branch`, `remote` and `symbolic-ref` are allowed only in their listing forms.
- **Read-only heads stay read-only.**
  - `sort` loses `--output`, `--compress-program`, `--batch-size` and `-T`, including inside
    a short-option cluster such as `-no`; `uniq` loses its output operand, `-` included;
    `rg` loses `--pre`.
  - `sed` is limited to `sed -n '<range>p'`, and `find` loses its run and delete actions.
  - `awk`, `file` and `mktemp` are gone.
- **Writes** resolve `..` and symlinks before the scratchpad check, never land inside a
  `.git` (any case), and never in a `scratchpad` folder inside the repo. "Inside the repo"
  is decided by file identity (`samefile`), not by spelling, so a case-swapped path on a
  case-insensitive filesystem is still the repo.
- **`python3 -m unittest` and `run-tests.sh`** run only with the working directory in the
  repo or a registered worktree, because `-m` imports from it first.
- **The configured client, the reporters, the suites and `run-tests.sh`** run only from
  the repo or a live registered worktree, not from a file of that name elsewhere.
- **The inspector's report** carries five sections after the recommendation and basis:
  1. what was tested;
  2. commands run and exit codes (never piped when the code is reported);
  3. issues discovered;
  4. what was left undone;
  5. whether the procedure was followed, per runbook step.

  This is in `inspector.runbook.md` Step 7 and the seeded Claude adapter.

### Fixed

- **`aiOS/tools/vault/tests` passes in chiron's own source tree** (#18). `test_doc_paths`
  and `test_coverage_gap` check the *installed* layout (`aiOS/aios.config.json`,
  `.claude/agents/`, `aiOS/maps/`), which the source tree carries only as seeds, so
  `run-tests.sh` there reported 3 failures and an import error on every run. The four
  installed-layout tests now skip, with that reason, only where `tools/chiron-install.py`
  exists. The installer is never installed, so a vault, including one running on defaults
  without `aios.config.json`, still runs them, and `tools/selftest.sh` runs them in an
  installed vault. `test_coverage_gap` no longer reads the config at import.

- **`wiki-sync.py --update` baselined sources the wiki did not reflect.** It now refuses
  while a NEW source is cited by no wiki note, or a CHANGED source is NOT RECONCILED, and
  lists them; `--force` baselines anyway (calendar notes left uncovered on purpose). The
  first run stays exempt. Seen in a consumer repo: the report listed "NEW (needs a wiki
  note) (30)" and `--update` ran anyway.
- **Installed scripts keep their executable bit.** The installer wrote every file with
  `write_bytes`, so `aiOS/tools/run-tests.sh`, `wiki-sync.py`, `verify-claims.py` and the
  executable hooks all landed mode 644 — `aiOS/tools/run-tests.sh` failed with "permission
  denied". ADD and UPDATE now make a file executable when its source is, as far as the
  consumer's umask allows (0750 under umask 027, as `git checkout` would), and a new
  **CHMOD** bucket repairs an existing install whose bytes are right but whose
  owner-execute bit is missing. Bits are only ever added. An edited script that lost its
  bit stays CONFLICT, and its note says it is not executable. `verify --apply` can
  therefore change a mode; the docs no longer say verify never writes.
- **A stale `bootstrap-vault` skill no longer runs a newer installer's install.** The skill
  arrives through the plugin cache, which updates separately from `~/.chiron`; a 3.0.0
  skill installed 3.0.1 without the tracker question. Step 1 now diffs the skill against the
  payload's copy and, when they differ, follows the payload's instead.
- **The installer says when it is installing without a tracker.** On install, adopt and
  upgrade with no `--tracker`, it reads `origin` and prints the flags it suggests
  (`--tracker github`, or `--tracker ado` with org, project and repo filled in — decoded
  and shell-quoted, from https, ssh and visualstudio.com remotes), so a missed interview
  question surfaces in the plan instead of in a hand-edited config. Once `aios.config.json`
  is seeded a re-run will not write it, so from then on the hint names the config keys to
  set instead of the flag. `--json` carries the flags as `trackerHint`, which case applies
  as `trackerHintVia` (`flag` | `config`), and the keys as `trackerHintConfig`;
  `bootstrap-vault` Step 4 follows the same split.

## [3.0.1] — 2026-11-07

Fixes from the QA pass on 3.0.0.

### Fixed

- **A repo with an unrelated `vault/` directory was taken for an existing install.** With
  no manifest, any `vault/` (HashiCorp, Ansible) set the vault to the repo root, ignored
  `--vault-root`, and switched the mode to adopt. A notes folder is now recognised by its
  ACE layout (`atlas/` and `efforts/`), and an explicit `--vault-root` or `--at-repo-root`
  wins over detection.
- **A BLOCKED directory move now refuses the whole `--apply`.** It used to move nothing but
  still write the new seeds, re-key the manifest and stamp the new version — after which
  the migration and its note never ran again.
- **`bootstrap-vault`'s pre-upgrade lint baseline** ran `aiOS/tools/vault/vault-lint.py`,
  which does not exist yet on a 2.x tree; it now uses whichever tools directory is there.
- **The 3.0.0 migration note** now says to merge the REVIEW on `.claude/agents/inspector.md`:
  until then the inspector grades `blocking`/`should-fix`, which the grader refuses, and the
  adapter-parity suite fails.
- **`inspector-scope.py`** — three ways config could reach git and name a command for a
  read-only verb to run: `--config-env` (and any global option but `-C`, `--git-dir`,
  `--work-tree`, `--namespace`, `--no-pager`, `-P`), a `GIT_*=` environment assignment, and a
  written `git config` (only `--get`, `--get-all`, `--get-regexp`, `--list` pass now). And
  `unittest discover` accepted any directory whose path merely ended in `…/tests`; it is now
  pinned to the repo and to worktrees under the scratchpad.

## [3.0.0] — 2026-11-07

The ideaVerse is renamed to the **vault**, and the inspector grades on a five-level ladder.
The rename moves directories that hold your own notes, so this is a major: `migrations.json`
carries nine directory moves, a new migration kind that an upgrade applies before the diff.

### Changed — the ideaVerse is now the vault

*IdeaVerse* is the name of an external product, so the framework stops using it. The plain
word *vault* was already what the tooling said everywhere (`vault-lint`, `vault-map`).

- **`<vault>/ideaVerse/` → `<vault>/vault/`** — the notes folder. `docs/` remains the
  Obsidian root; `docs/vault/` is the notes inside it. In `vault_lib`, `IDEAVERSE_DIR` is now
  `SOURCE_DIR`, with the old name kept as an alias so a `local/` script still runs.
- **`aiOS/tools/ideaVerse/` → `aiOS/tools/vault/`**, `local/` included.
- **The `ideaverse-*` skills → `vault-*`**, and `ideaverse-vault-health` → `vault-health`.
- **The installer skill `bootstrap-ideaverse` → `bootstrap-vault`**, so the plugin command is
  now `/chiron:bootstrap-vault`. A user-level copy installed by hand keeps the old name until
  it is re-copied.
- `.chiron-hashes.json` carries every moved path's history under its new name, so a file
  that was pristine before the move is still provably pristine after it.

### Added — directory moves in migrations

- **`moves`: rename a whole directory, the consumer's own files with it.** Unlike `renames`
  and `retires`, a move is judged by the disk, not by version: it runs when the old
  directory exists and the new one holds no file, so an adopted vault with no manifest is
  moved too. When both hold files it is **BLOCKED** — reported, exit 1, neither touched,
  because merging two trees of notes is a human's call.
- Renames and moves **chain**: a 1.x tree goes through the 2.0.0 file renames and the 3.0.0
  moves in one run, and the plan judges each file at its oldest path. A manifest record (and
  a `--map` name) written under an old path follows the file to the new one.

### Added — the inspector's severity ladder

- **`critical` · `high` · `medium` · `low` · `note`** replaces `blocking` · `should-fix` ·
  `note`. Each level states what it can prove: `critical` carries `failure` and `evidence`
  (reproduced), `high` a `failure` (named, not run), `medium` and `low` a `fix`. Medium or
  above makes the recommendation `Waiting for author`; a capped review recommends
  `Reviewed in part — nothing at medium or above in what I read`.
- **`aiOS/runbooks/inspector/severity-rules.toml`** (seeded): every finding names a rule, and
  a rule's `level` is a floor the inspector never grades under. An optional `ceiling` holds a
  rule at report-only. The file is the team's; the inspector proposes rules, never writes.
- **`aiOS/tools/inspector/grading.py`** — the checks, tracker-free. The inspector runs it on
  its findings file in either mode; a project's PR client calls `load_report()` before
  `sync`. It refuses a missing `evidence`, a grade under a floor or over a ceiling, a posted
  finding with no `fix`, a follow-up with no `target`, a report written for another PR, and
  a recommendation the grades contradict.
- **Runbook**: `follow_ups`, `unverified` and `checked` beside the findings; optional `body`
  and `policy` client verbs (a PR-body check posted under rule `pr-body`, and build status
  for pending boxes); prose naming a mechanism counts as a claim for the guard check; a
  bug's prose read from its repro fields; findings files named `findings-<pr>.json`.
- **Non-negotiables carry `<!-- nn:slug -->` markers** in the runbook and the adapter, and
  `aiOS/tools/inspector/tests/test_adapter_parity.py` fails when the two sets differ.
- **`inspector-scope.py`**: `git ls-tree` and `git -C <path>` are read-only and allowed
  (`-c` stays refused — a config override can run a command); `vault-report.py` is allowed
  only with `--stdout`; the grader is allowed; and `python3 -m unittest discover -s` over
  one of the repo's own `tests/` directories, so a reviewer can re-run one suite. Refusals
  now say what to do instead.

## [2.0.0] — 2026-10-08

Everything the MobileCarrier vault learned since 1.1.1, brought upstream. The layout moves,
so this is a major: `migrations.json` carries 25 renames and an upgrade applies them before
the three-way diff.

### Changed — the layout

- **`aiOS/` installs at the repo root**, not inside the vault. It operates on the repo, not
  only on the notes: `coverage-gap.py` reads the package tree, schedules drive git, and the
  runbooks are read by agents that never open a note. One fixed point also means every
  script derives both roots from its own location — and the vault's directory becomes a
  config key (`vaultDir`) instead of a guess.
- **`aiOS/scripts/` → `aiOS/tools/<group>/`** — `tools/ideaVerse/` for the vault tools,
  `tools/wiki/` for the compiler. The unmanaged escape hatch moves with it, to
  `aiOS/tools/ideaVerse/local/`.
- **`aiOS/agents/` → `aiOS/runbooks/`**, with `*.runbook.md` names. An agent runbook was
  never agent-specific — `day-note.runbook.md` moves out of `templates/` to join it.
- **The vault skills take an `ideaverse-` prefix** — `wiki-sync` → `ideaverse-wiki-sync`,
  `domain-modeling` → `ideaverse-modeling`, and so on. A repo has skills of its own, and an
  unprefixed `note-review` reads as if it belongs to the project rather than to the vault.
- **The manifest moves with `aiOS/`**, to `<repo>/aiOS/.chiron-install.json`. The installer
  still finds a pre-2.0.0 manifest under the vault, upgrades from it, and deletes the old
  copy so the next run cannot read a stale layout as current.
- `.chiron-hashes.json` re-keys every moved payload path, so a file that was pristine before
  the move is still provably pristine after it. Nothing is reclassified as a conflict by the
  rename alone.

### Added — open-item lanes

- **`assignee::` on an open item — who must act next** — and the lanes derived from it:
  `agent` runs unattended, your own handle (`assignees.self`) is surfaced when ripe, another
  name is silent, and **absent is *unrouted***, never read as `agent`. `status:: blocked`
  outranks the lane, because unblocking is a human act.
- `open-items.py --lane [mine|agent|<name>] [--all] [--json]` — one lane, rendered for a
  human or for a machine. **Ripe ≠ ready**: an undated item is never ripe for the human
  digest but is ready for the agent queue immediately, and an unparseable `due::` is ripe
  *and* not ready, so a typo cannot authorise unattended work.
- **`hooks/open-items-lane.py`** — a new payload class, installed to `.claude/hooks/`. It
  prints the ripe digest at SessionStart and exits 0 whatever happens. chiron does **not**
  write `.claude/settings.json`; `bootstrap-ideaverse` offers the wiring and says plainly
  that the file is inert until a human accepts it.

### Added — tools, runbooks, schedules

- **`coverage-gap.py` + `ideaverse-coverage-gap`** — what the vault does not document at
  all: packages, apps, API classes and feature directories with no note, plus missing day
  notes, briefings and sprint parents. Every code-anchored check is driven by the `code`
  block in `aios.config.json` and **skipped when the key it needs is unset**, so a vault over
  a repo the config does not describe reports nothing rather than nonsense.
- **`verify-claims.py`** — re-measures what a note claims (`<!--verify: …-->` markers) and
  fails when a number has moved. It takes a measurement name, never a command: the tool is
  meant to run unattended over notes that carry pasted clippings, so a marker chooses which
  measurement to call and, for some, a path inside the repo — nothing else. The `tests` and
  `suites` measurements read `code.testCommand` from `aios.config.json` and report
  themselves unavailable when it is unset, rather than guessing a runner.
- **`pdf-builder`** — a note becomes a PDF someone outside the team can read, with one
  command: markdown → HTML → headless Chrome, Obsidian never involved. It knows the vault's
  dialect (frontmatter stripped, `[[wikilinks]]` flattened, callouts boxed, `sources:`
  rendered as a References appendix, mermaid fences drawn) and it paginates deliberately —
  no stranded heading, no table split onto a lone row.

  It is the first skill to **ship its own `tests/`**, which install with it: a consumer can
  verify their copy after an upgrade instead of trusting that a renderer change landed
  cleanly. The suite touches no network, launches no Chrome and writes no PDF. Its
  vault-wide citation test reads `vaultDir` from `aios.config.json` rather than assuming
  `<repo>/docs`, and skips rather than fails on a vault too young to have cited anything.
- **Runbooks**: `api-note`, `daily-briefing`, `sprint-note` join `librarian` and `day-note`.
- **Schedules**: `daily-librarian`, `daily-day-note`, `daily-briefing`. Wiki sync is step 3
  of the librarian's evening sweep rather than a routine of its own — as a separate morning
  job it compiled the wiki hours *before* the day note it was meant to pick up.
- **Templates**: `daily-briefing`, `sprint-note`, `research`. `work.template` gains
  `shipped:`/`stub:`; `concept.template` gains `kind:`; `schedule.template` gains `requires:`
  and the harness-capability vocabulary (`browser-control`, `mcp:<server>`), because a
  schedule is the one file in the vendor-neutral ring allowed to name a harness.

### Added — the agents, and tests that travel with the tooling

- **`researcher` and `inspector` join `librarian`.** Each is a vendor-neutral runbook under
  `aiOS/runbooks/` plus a thin `.claude/agents/` adapter, and the last two are bounded by
  `PreToolUse` scope hooks rather than by their own good intentions: an allowlist of command
  heads, writes confined to one note or a scratchpad, and no raw `git` to the remote.

  **Their tracker coupling is a declared seam, not a hardcoded client.** chiron ships no
  pull-request client — a PR lives on a tracker the framework knows nothing about — so a
  project names one in `agents.<agent>.scripts` and the hooks compile their matchers from
  that. With none configured the researcher still researches and writes its note, and the
  inspector still reviews session code; only *pull-request* mode is unavailable, and it says
  so rather than improvising a route. Same for `agents.inspector.buildCommands` (the
  project's toolchain), `agents.researcher.curlHosts` (probe targets — **empty means `curl`
  is refused outright**, because network reach is granted, never inherited) and
  `agents.researcher.protectedPaths` (notes another session owns exclusively).
- **The Python suites ship into the consumer repo**, under `aiOS/tools/ideaVerse/tests/`,
  `.claude/hooks/tests/` and each skill's own `tests/` — 302 tests. A vault can verify its
  copy after an upgrade instead of trusting that a change landed cleanly, which is the whole
  reason an upgrade is allowed to overwrite anything.
- **`aiOS/tools/run-tests.sh`** discovers every suite under `aiOS/tools/**/tests` and
  `.claude/**/tests` and runs them. `--coverage` adds line coverage when `coverage.py` is
  installed, and says plainly that it is not rather than reporting an absent measurement as
  zero. It sits in the vendor-neutral ring, because a repo with no Claude Code in front of it
  still has to be able to verify its own tooling.
- Four tests needed generalising before they could travel, and each was a latent assumption
  worth naming: the vault's location (now read from `vaultDir`), a hardcoded source count,
  a fixed `code` key set (a vault with no code configures none), and wiring assertions that
  read `.claude/settings.json` — which chiron never writes, so they now **skip** on an
  unwired repo instead of failing it.

### Added — vault rules the scripts now enforce

- **Kinded folders.** `atlas/documents/` notes must declare `kind: external | process |
  stakeholder-reference | backend-request`, and `atlas/concepts/` notes `kind: domain |
  behaviour`. `vault-lint` reports a missing or unknown kind as `[DOC-KIND]`/`[CONCEPT-KIND]`.
  Without it, `documents/` became a dumping ground and `concepts/` collected dated checks
  alongside the domain vocabulary.
- **Declared absences.** `calendar.absences` in `aios.config.json` removes days nobody worked
  from the cadence checks. Each run prints the ranges and the day counts they removed — a
  checker that silently reports less is worse than one that reports too much.
- **Shipped efforts are distilled, then stubbed.** `efforts.stubAfterWorkdays` (14) decides
  when `vault-lint` reports `[INFO] RETIRE`; `vault-map` carries the five-step distillation
  and the rule that a *forecast* is re-measured rather than promoted.
- **`efforts/referrals/`** — outbound artefacts for a reader outside the team, scaffolded
  with the rest of ACE.

### Fixed

- `research-capture.py exists` compared basenames with exact equality
  (`note["basename"].lower() == term.lower()`). Vault basenames are snake_case, so that
  branch **never fired for a term anybody would actually type** — `exists "person identity"`
  matched only by title and alias, and the literal filename was the sole way to reach it.
  The subcommand advertises *"matches basename, first heading and aliases"*: two working axes
  out of three. Basenames now compare after folding separators, so `person identity`,
  `person_identity` and `Person-Identity` are one term. Title and alias matching are
  unchanged and stay substring — they are prose, and a caller searching `personRefId` should
  still find *"Person identity — what personRefId is"*; that looser reach is what lets the
  basename axis stay exact-after-normalising without costing recall.
- `research-capture.py exists` reported a note **once per matching axis**, so a note hit on
  basename, title and alias printed three times and `Found N match(es)` counted hits rather
  than notes. Results are now one line per note listing every axis that matched.
- **A renamed file that the consumer had edited was overwritten by its own migration.** The
  plan is built before `--apply` performs the renames, so every renamed file read as missing
  and the ADD that followed landed on top of the file the rename had just carried over. The
  plan now reads the incoming path when the new one does not exist yet, so a moved file is
  judged on its real content and an edited one comes out CONFLICT. Shipping 25 renames is
  what made this reachable; it has been latent since renames existed.
- A directory emptied by a rename is removed, instead of standing there suggesting the move
  half-failed.

### Upgrading

`--apply` moves every file and writes nothing you have edited. Four things are yours
afterwards, and the migration note repeats them:

1. Point your harness config at the renamed skills, and wire the SessionStart hook.
2. Set `assignees.self` and `vaultDir` in `aios.config.json`.
3. Move anything in `aiOS/scripts/local/` to `aiOS/tools/ideaVerse/local/` — the installer
   never manages that directory, so it cannot move it for you.
4. Merge the two REVIEW maps: `vault-map` and `skill-map` both gained framework sections.

## [1.1.1] — 2026-09-16

### Changed
- **"Configure, don't edit" no longer reads as "never edit a framework file."** The rule
  overstated its own cost and was stranding project knowledge. Editing a framework file
  **loses nothing** — the installer marks it CONFLICT and never overwrites it. What a
  consumer actually gives up is *future upstream updates to that one file*.

  The distinction that matters is prose vs behaviour, not framework vs project:

  - **Prose** — agent runbooks, templates, the maps — is where a project's own knowledge
    legitimately belongs. Editing it is expected, and the CONFLICT is the point: it is how
    local content survives an upgrade.
  - **Behaviour** — anything under `aiOS/scripts/` — should stay byte-identical, because an
    edited script forks permanently from upstream bug fixes. `aios.config.json` and
    `scripts/local/` remain the right homes for project-specific behaviour.

  Found in a consumer vault: a shipped effort's durable content had no home because its
  natural target was a `managed` agent runbook, and the rule read as a prohibition. The
  knowledge stayed in a note nobody would look in. Reworded in `README.md`, the
  `bootstrap-ideaverse` guardrails, and the three seeds that repeat it
  (`project-brief.md`, `vault-root.CLAUDE.md`, `maps/skill-map.md`).
- `seeds/vault-root.CLAUDE.md` now warns that `vault-report.py` **replaces** its judgment
  section, so it should not be run while unrecorded librarian proposals are standing there.

## [1.1.0] — 2026-08-05

### Added
- `.claude-plugin/marketplace.json` — chiron is now a Claude Code plugin marketplace, so
  anyone can `/plugin marketplace add devaronius/chiron` and install from it. Two plugins:
  **`chiron`** (the `bootstrap-ideaverse` installer skill) and **`chiron-productivity`** (the
  grilling skills, useful with or without a vault). Both entries use `"source": "./"` with
  `"strict": false` and name their own skill directories, so no `plugin.json` lives under
  `skills/`. The vault skills stay out of the marketplace on purpose: the installer writes
  them into each repo as managed files, and a global plugin copy would shadow that with an
  unmanaged second one. Plugin skills are namespaced — `/chiron:bootstrap-ideaverse`.
- `chiron-release.py` pins every marketplace plugin entry to `VERSION` on release, and
  `--check` fails when one has drifted. The entry's `version` gates whether installed plugins
  see an update at all, so a stale one strands users on the version they first installed.
- `skills/productivity/grill-me` and `skills/productivity/grill-with-docs` — thin wrappers
  that start a `grilling` session, the second one capturing what the interview settles as
  ideaVerse notes via `domain-modeling`. Both are user-invoked only
  (`disable-model-invocation: true`).

### Changed
- `skills/` now files skills by category: `skills/knowledge/<name>/` for the vault skills,
  `skills/productivity/<name>/` for `grilling` and its wrappers.
  Purely a payload-side layout change — skills still install flat as
  `.claude/skills/<name>/`, because that is where Claude Code discovers them. Nothing moves
  in a consumer repo and no migration is needed.
- `chiron-install.py` finds a skill by the presence of its `SKILL.md` at any depth under
  `skills/`, and flattens the category away on install; `chiron-release.py` reuses that same
  walk. `--map` SRC now includes the category — `--map
  skills/knowledge/wiki-sync=.claude/skills/cca-wiki-sync`.
- `.chiron-hashes.json` history rekeyed to the new payload paths, so a vault installed
  before this release still adopts and upgrades as pristine.

## [1.0.0] — 2026-08-04

First release. Harvested from the ChainCargo Mobile App vault, where the framework grew,
and genericized so it installs into any repo.

### Added
- `aiOS/scripts/` — nine tools: `vault_lib.py` (shared library), `vault-lint.py`,
  `wiki-sync.py`, `open-items.py`, `note-review.py`, `research-capture.py`,
  `contradiction-check.py`, `vault-report.py`.
- `aiOS/aios.config.json` — all project-specific behaviour (briefing note name, wiki skill
  name, capture keywords, code vocabulary, repo-root mode). Scripts read it and are
  otherwise identical across every vault, which is what makes them upgradeable in place.
- `aiOS/agents/librarian.md` — vendor-neutral vault-maintenance runbook, path-relative and
  name-neutral so it upgrades without touching consumer specifics.
- `aiOS/maps/` — `vault-map.md` (ACE taxonomy, naming rules) and `skill-map.md`
  (intent → skill routing, precedence rules).
- `aiOS/templates/` — `base`, `concept`, `work`, `api-note`, `day-note` (+ runbook), and
  `schedule`.
- `skills/` — `bootstrap-ideaverse` (the installer skill), `domain-modeling`, `grilling`,
  `vault-health`, `note-review`, `research-capture`, `contradiction-check`, `wiki-sync`.
- `seeds/` — rendered once at install, then owned by the consumer: the briefing note, the
  vault `CLAUDE.md`, `aios.config.json`, the Claude librarian adapter, the `open_item` seed
  concept, and a wired wiki baseline.
- `tools/chiron-install.py` — install / adopt / upgrade / verify, with a plan shown before
  anything is written.
- `tools/chiron-release.py` — version bump plus the accumulating shipped-hash history.
- Repo-root vaults are supported (`--at-repo-root`) alongside the default `docs/`.

### Fixed relative to the vault this was harvested from
- `REPO_ROOT` resolved to the vault's *parent* unconditionally, which at a repo-root vault
  pointed outside the repo — so `git log` and the skills scan silently read the wrong
  directory. Now driven by `vaultAtRepoRoot`.
- Wikilink resolution walked the whole vault tree, which at a repo-root vault would pull in
  every `README.md`, `CHANGELOG.md` and vendored dependency; broken links would then
  resolve against unrelated files. Now restricted to explicit scan roots — byte-identical
  behaviour for a `docs/`-style vault.
- `vault-report.py` hard-required `coverage-gap.py` and died entirely when it was absent.
  Optional tools now cost their own section, not the whole report.
- The dead-absolute-path check matched only `/Users/…`, missing every Linux home.

### Not included
- `coverage-gap.py` and its skill — the code-side checks are still hardcoded to a Dart
  monorepo (`modules/`, `apps/`, `lib/feats/`, `extends ManagementApi`). Landing in 1.1.0
  behind the `code` globs in `aios.config.json`.
- Morning-briefing and sprint-note templates — their runbooks encode one team's chat tool,
  tracker and crash reporter. The skeleton without the runbook is a form with no
  instructions; deferred until they can ship as a pair.
- `kanban-sync.py` and its board — retired at the source.

### Hash-history baselines
Two pre-release generations are recorded in `.chiron-hashes.json` so vaults created before
chiron existed can be *adopted* rather than reported as one large conflict:

- `0.9.0` — the payload bundled in the old `bootstrap-ideaverse` skill's `assets/`.
- `0.9.1` — the live ChainCargo vault that 1.0.0 was harvested from.

Neither was ever tagged. They exist only so a file that came from us is recognisable as
ours, and never overwrites work that did not.
