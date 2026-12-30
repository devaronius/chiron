#!/usr/bin/env bash
# selftest — exercise chiron-install.py against throwaway repos.
#
# The installer overwrites and deletes files inside a vault holding months of someone's
# notes, and every interesting path (adopt with no manifest, rename migration,
# pristine-only retirement, conflict detection) is the kind of logic that looks right and
# is not. A dry run only proves what the PLAN says; the bug class to fear is "plan says one
# thing, apply does another", so every assertion here runs against a real applied tree.
#
# The two scenarios that matter most are CONFLICT and IDEMPOTENCE. Everything else being
# wrong wastes time; those two being wrong destroys work silently.
#
# Self-contained: fixtures are built from chiron itself, so this runs on any checkout.
#
# Usage: tools/selftest.sh [--keep]

set -uo pipefail

CHIRON="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/chiron-selftest.XXXXXX")"
KEEP=0
[ "${1:-}" = "--keep" ] && KEEP=1

# Its own commits, and the suites it runs with `unittest` directly, read a git config of the
# run's own: under the caller's, a developer with commit.gpgsign signs each one with their
# key and waits on their gpg-agent (#132). Scenario 1 sets a caller's config of its own.
printf '[user]\n\tname = selftest\n\temail = selftest@example.com\n[commit]\n\tgpgsign = false\n[tag]\n\tgpgsign = false\n' > "$WORK/gitconfig"
export GIT_CONFIG_GLOBAL="$WORK/gitconfig" GIT_CONFIG_NOSYSTEM=1

# The upgrade fixtures must sit ABOVE whatever this checkout ships, or "upgrade" is
# indistinguishable from "verify" and scenario 4 tests nothing. Derived, never hardcoded:
# chiron's own version keeps moving, and a fixture pinned to a number it has since reached
# fails as a passing test that stopped exercising its own path.
NEXT=$(python3 -c "import re,sys;a,b,_=(list(map(int,re.findall(r'\d+',sys.argv[1])))+[0,0,0])[:3];print(f'{a}.{b+1}.0')" "$(cat "$CHIRON/VERSION")")
NEXT2=$(python3 -c "import re,sys;a,b,_=(list(map(int,re.findall(r'\d+',sys.argv[1])))+[0,0,0])[:3];print(f'{a}.{b+2}.0')" "$(cat "$CHIRON/VERSION")")

PASS=0; FAIL=0
ok   () { PASS=$((PASS+1)); printf '    \033[32m✓\033[0m %s\n' "$1"; }
bad  () { FAIL=$((FAIL+1)); printf '    \033[31m✗\033[0m %s\n' "$1"; }
check() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 (want '$3', got '$2')"; fi; }
head1() { printf '\n\033[1m%s\033[0m\n' "$1"; }
inst () { python3 "$CHIRON/tools/chiron-install.py" "$@"; }
# The vault's TOML config: `tget FILE EXPR` prints EXPR over it as `c`; `tedit FILE CODE`
# runs CODE on it as `c` and writes it back with the installer's own TOML writer.
tget () { python3 -c 'import sys,tomllib;c=tomllib.load(open(sys.argv[1],"rb"));print(eval(sys.argv[2]))' "$1" "$2"; }
tedit () { python3 - "$1" "$2" "$CHIRON/tools/chiron-install.py" <<'PYT'
import importlib.util, sys, tomllib
path, code, installer = sys.argv[1:4]
spec = importlib.util.spec_from_file_location("chiron_install", installer)
ci = importlib.util.module_from_spec(spec); spec.loader.exec_module(ci)
c = tomllib.load(open(path, "rb")); exec(code)
open(path, "w", encoding="utf-8").write(ci.to_toml(c))
PYT
}

cleanup() { if [ "$KEEP" = 1 ]; then echo "kept: $WORK"; else rm -rf "$WORK"; fi; }
trap cleanup EXIT

# How many lines under plan section $2 mention $3.
sect () { awk -v want="$2" '/^[A-Z]+ /{cur=$1} cur==want && /^  /{print}' <<<"$1" | grep -c -- "$3"; }

new_repo () {
  local d="$WORK/$1"; mkdir -p "$d"
  ( cd "$d" && git init -q && git config user.email t@t && git config user.name t )
  echo "$d"
}

# ── 0. lint ───────────────────────────────────────────────────
# macOS's /bin/bash is 3.2, and under a UTF-8 locale it reads the bytes of a non-ASCII
# character straight after `$name` as part of the name: `$label` then `…` reads as one
# unbound variable, which `set -u` aborts on mid-run, with no result line. Whether that
# happens depends on the shell's locale, so it passes under LC_ALL=C and slips through.
# Brace it: `${label}…`. The rule has no exceptions: a match inside a comment or single
# quotes, where bash never expands it, is flagged too, and bracing it costs nothing.
# Checked here, before any scenario runs, so the failure names the line instead.
head1 "0. lint — shell scripts"
lint=$(python3 - "$CHIRON" <<'PYL'
import os, re, sys
root = sys.argv[1]
pat = re.compile(rb'\$[A-Za-z_][A-Za-z0-9_]*[\x80-\xff]')
for d, dirs, files in os.walk(root):
    dirs[:] = sorted(x for x in dirs if x != ".git")
    for f in sorted(files):
        if f.endswith(".sh"):
            p = os.path.join(d, f)
            for n, line in enumerate(open(p, "rb"), 1):
                if pat.search(line):
                    print(f"      {os.path.relpath(p, root)}:{n}")
PYL
); lint_rc=$?
# A scan that crashed (an unreadable or dangling *.sh, no python3) found nothing because it
# looked at nothing: that is a failure, not a clean pass.
if [ "$lint_rc" -ne 0 ]; then
  bad "the lint scan itself failed (python3 exited $lint_rc), so nothing after the error was checked"
  printf '\n\033[1mResult:\033[0m %d passed, %d failed\n' "$PASS" "$FAIL"
  exit 1
elif [ -z "$lint" ]; then
  ok "no \$name runs straight into a non-ASCII character (bash 3.2 would read it as part of the name)"
else
  bad "\$name runs straight into a non-ASCII character; brace it as \${name} at:"
  printf '%s\n' "$lint"
  printf '\n\033[1mResult:\033[0m %d passed, %d failed\n' "$PASS" "$FAIL"
  exit 1
fi

# ── 1. install ────────────────────────────────────────────────
head1 "1. install — empty repo"
T=$(new_repo install)
inst --target "$T" --apply --project-name "Acme" --project-domain "Payments." --roles "Dev,QA" >/dev/null
[ -f "$T/aiOS/tools/vault/vault_lib.py" ]  && ok "tools installed at repo root" || bad "tools installed at repo root"
[ -f "$T/aiOS/.chiron-install.json" ]          && ok "manifest written"          || bad "manifest written"
[ -f "$T/docs/project-brief.md" ]              && ok "briefing seeded"           || bad "briefing seeded"
[ -f "$T/.claude/skills/vault-wiki-sync/SKILL.md" ] && ok "skills installed" || bad "skills installed"
[ -f "$T/.claude/agents/librarian.md" ]        && ok "agent adapter installed"   || bad "agent adapter installed"
[ -f "$T/.claude/hooks/open-items-lane.py" ]   && ok "session hook installed"    || bad "session hook installed"
[ -d "$T/docs/vault/efforts/works" ]       && ok "ACE skeleton scaffolded"   || bad "ACE skeleton scaffolded"
if [ -e "$T/docs/aiOS" ]
  then bad "aiOS is not installed inside the vault"
  else ok "aiOS is not installed inside the vault"; fi
if [ -e "$T/.claude/skills/bootstrap-vault" ]
  then bad "installer must not be copied into the target"
  else ok "installer not copied into target"; fi
if grep -q '{{' "$T/docs/project-brief.md"
  then bad "seed tokens substituted"
  else ok "seed tokens substituted"; fi
if grep -rq '{{PROJECT_NAME}}\|{{VAULT_PREFIX}}' "$T/aiOS/runbooks/" "$T/aiOS/tools/" "$T/aiOS/templates/" "$T/.claude/skills/" "$T/.claude/hooks/"
  then bad "managed payload carries no install tokens"
  else ok "managed payload carries no install tokens"; fi
if grep -rq '{{' "$T/aiOS/runbooks/"
  then bad "no runbook carries an unfilled placeholder"
  else ok "no runbook carries an unfilled placeholder"; fi
if python3 -c "import tomllib;tomllib.load(open('$T/aiOS/aios.config.toml','rb'))" 2>/dev/null
  then ok "aios.config.toml is valid TOML"; else bad "aios.config.toml is valid TOML"; fi
[ -e "$T/aiOS/aios.config.json" ] && bad "no JSON config beside it" || ok "no JSON config beside it"
( cd "$T" && python3 aiOS/tools/wiki/wiki-sync.py --update >/dev/null 2>&1 )
out=$( cd "$T" && python3 aiOS/tools/wiki/wiki-sync.py 2>&1 )
grep -q "Wiki is in sync" <<<"$out" && ok "wiki baseline in sync" || bad "wiki baseline in sync"
out=$( cd "$T" && python3 aiOS/tools/vault/vault-lint.py 2>&1 )
if grep -q "FATAL" <<<"$out"; then bad "fresh install lints without FATAL"
  else ok "fresh install lints without FATAL"; fi
if ( cd "$T" && python3 aiOS/tools/vault/vault-report.py >/dev/null 2>&1 )
  then ok "vault-report runs" ; else bad "vault-report runs"; fi
out=$( cd "$T" && python3 aiOS/tools/vault/coverage-gap.py 2>&1 )
if grep -q "Coverage Analysis" <<<"$out"
  then ok "coverage-gap runs with no code config"
  else bad "coverage-gap runs with no code config"; fi
out=$( cd "$T" && python3 aiOS/tools/vault/open-items.py --lane 2>&1 ); rc=$?
check "open-items --lane exits 0 on an empty vault" "$rc" "0"
out=$( cd "$T" && python3 .claude/hooks/open-items-lane.py 2>&1 ); rc=$?
check "session hook exits 0 with nothing ripe" "$rc" "0"
# The live view is a hand-written seed; the ledger table goes to the gitignored .local.md.
grep -q '^FROM "docs/vault"$' "$T/docs/open-items.md" 2>/dev/null \
  && ok "open-items.md seeded, its Dataview reading the notes folder" \
  || bad "open-items.md seeded, its Dataview reading the notes folder"
view=$(shasum < "$T/docs/open-items.md" 2>/dev/null)
( cd "$T" && python3 aiOS/tools/vault/open-items.py >/dev/null 2>&1 )
[ -f "$T/docs/open-items.local.md" ] && ok "open-items.py writes open-items.local.md" \
                                     || bad "open-items.py writes open-items.local.md"
check "open-items.py leaves the hand-written open-items.md alone" \
  "$(shasum < "$T/docs/open-items.md" 2>/dev/null)" "$view"
out=$( cd "$T" && python3 aiOS/tools/vault/vault-report.py --stdout 2>&1 )
check "a fresh install's skill-map has a correct row for every skill (no [MAP])" \
  "$(grep -c '\[MAP\]' <<<"$out")" "0"
for skill in wayfinder orchestrator writing-for-agents c4-diagrams; do
  [ -f "$T/.claude/skills/$skill/SKILL.md" ] && ok "$skill installed flat from skills/aios/" \
                                             || bad "$skill installed flat from skills/aios/"
done
[ -f "$T/.claude/skills/pdf-builder/md2pdf.py" ] && ok "pdf-builder installed with its script" \
                                                 || bad "pdf-builder installed with its script"
for agent in librarian researcher inspector testbench; do
  [ -f "$T/.claude/agents/$agent.md" ] && ok "$agent adapter installed" \
                                       || bad "$agent adapter installed"
  [ -f "$T/aiOS/runbooks/$agent.runbook.md" ] && ok "$agent runbook installed" \
                                              || bad "$agent runbook installed"
done
[ -f "$T/.claude/hooks/researcher-scope.py" ] && ok "researcher scope hook installed" \
                                              || bad "researcher scope hook installed"
[ -f "$T/.claude/hooks/inspector-scope.py" ]  && ok "inspector scope hook installed" \
                                              || bad "inspector scope hook installed"
[ -f "$T/.claude/hooks/testbench-scope.py" ]  && ok "testbench scope hook installed" \
                                              || bad "testbench scope hook installed"
[ -f "$T/aiOS/runbooks/orchestrator.runbook.md" ] && ok "orchestrator runbook installed" \
                                              || bad "orchestrator runbook installed"
[ -f "$T/aiOS/runbooks/review-orchestrator.runbook.md" ] && ok "review-orchestrator runbook installed" \
                                              || bad "review-orchestrator runbook installed"
[ -f "$T/aiOS/runbooks/inspector/severity-rules.toml" ] && ok "severity rules seeded" \
                                                        || bad "severity rules seeded"
# The payload ships its own suites so a consumer can verify their copy after an upgrade.
# Run them in the INSTALLED tree, not chiron's — that is the copy that has to work, and a
# suite that only passes upstream is the failure this assertion exists to catch.
# It runs under a caller whose global git config signs every commit with a gpg that
# records the call and fails, as a developer's with commit.gpgsign does (#132): a test
# commit signed with the caller's key waits on their gpg-agent, and fails when it fails.
cat > "$WORK/caller-gpg" <<EOF
#!/bin/sh
echo called >> "$WORK/caller-gpg.log"; exit 1
EOF
chmod +x "$WORK/caller-gpg"
printf '[user]\n\tname = caller\n\temail = caller@example.com\n[commit]\n\tgpgsign = true\n[tag]\n\tgpgsign = true\n[gpg]\n\tprogram = %s\n' \
  "$WORK/caller-gpg" > "$WORK/caller.gitconfig"
out=$( cd "$T" && GIT_CONFIG_GLOBAL="$WORK/caller.gitconfig" bash aiOS/tools/run-tests.sh 2>&1 )
grep -qE "^all [0-9]+ suites pass" <<<"$out" && ok "every shipped suite passes where installed" \
                                      || { bad "every shipped suite passes where installed"; printf '%s\n' "$out" | tail -12; }
check "no suite signs a commit with the caller's gpg" "$(cat "$WORK/caller-gpg.log" 2>/dev/null | wc -l | tr -d ' ')" "0"
# `--list` names the suites a run would run and runs none (#124). A project's own structure
# test asks it which `tests/` folders are covered, so it has to agree with a real run.
count=$(sed -nE 's/^all ([0-9]+) suites pass.*/\1/p' <<<"$out")
mkdir -p "$T/aiOS/tools/retired/tests"
listed=$( cd "$T" && bash aiOS/tools/run-tests.sh --list 2>&1 ); rc=$?
check "--list exits 0" "$rc" "0"
check "--list names as many suites as a run runs" "$(grep -c . <<<"$listed")" "$count"
check "--list prints only suite folders, relative to the repo" \
  "$(grep -cvE '^(aiOS/tools|\.claude)/.*tests$' <<<"$listed")" "0"
check "--list leaves out a tests/ folder with no test file" "$(grep -c retired <<<"$listed")" "0"
check "--list runs nothing" "$(grep -cE '^(Ran|OK|all [0-9]+ suites)' <<<"$listed")" "0"
rmdir "$T/aiOS/tools/retired/tests" "$T/aiOS/tools/retired"
check "--list is honoured after another option" \
  "$( cd "$T" && bash aiOS/tools/run-tests.sh -v --list 2>&1 )" "$listed"
# A path with a space in it is one suite, for the list and for the run alike.
SP="$WORK/sp ace"; mkdir -p "$SP/aiOS/tools/my tool/tests"
cp "$T/aiOS/tools/run-tests.sh" "$SP/aiOS/tools/run-tests.sh"
printf 'import unittest\nclass T(unittest.TestCase):\n    def test_it(self): pass\n' \
  > "$SP/aiOS/tools/my tool/tests/test_it.py"
check "--list keeps a path with a space whole" \
  "$( cd "$SP" && bash aiOS/tools/run-tests.sh --list 2>&1 )" "aiOS/tools/my tool/tests"
check "and a run there runs that one suite" \
  "$( cd "$SP" && bash aiOS/tools/run-tests.sh 2>&1 | tail -1 )" "all 1 suites pass"
# A suite that reads stdin must not eat the list of suites still to run.
mkdir -p "$SP/aiOS/tools/zz/tests"
printf 'import sys, unittest\nclass T(unittest.TestCase):\n    def test_it(self): sys.stdin.read()\n' \
  > "$SP/aiOS/tools/my tool/tests/test_it.py"
cp "$SP/aiOS/tools/my tool/tests/test_it.py" "$SP/aiOS/tools/zz/tests/test_zz.py"
check "a suite that reads stdin leaves the later suites to run" \
  "$( cd "$SP" && bash aiOS/tools/run-tests.sh 2>&1 | tail -1 )" "all 2 suites pass"
check "and with -v too" \
  "$( cd "$SP" && bash aiOS/tools/run-tests.sh -v 2>&1 | tail -1 )" "all 2 suites pass"
rm -r "$SP/aiOS/tools/zz"
rm "$SP/aiOS/tools/my tool/tests/test_it.py"
listed=$( cd "$SP" && bash aiOS/tools/run-tests.sh --list 2>/dev/null ); rc=$?
check "--list with no suites exits 1 and prints none" "$rc|$listed" "1|"
# A project writes schedules of its own, and they owe chiron's off switch nothing (#107).
printf -- '---\nname: nightly-own\nrequires: []\n---\n\nThe project wrote this one.\n' > "$T/aiOS/schedules/nightly-own.md"
out=$( cd "$T" && bash aiOS/tools/run-tests.sh 2>&1 )
grep -qE "^all [0-9]+ suites pass" <<<"$out" && ok "the suites pass beside a schedule the project wrote" \
                                      || { bad "the suites pass beside a schedule the project wrote"; printf '%s\n' "$out" | tail -12; }
rm "$T/aiOS/schedules/nightly-own.md"

# ── 2. idempotence ────────────────────────────────────────────
head1 "2. idempotence — apply twice writes nothing"
snap () { ( cd "$1" && find aiOS docs .claude -type f -exec shasum {} \; | sort | shasum ); }
before=$(snap "$T")
out=$(inst --target "$T" --apply 2>&1); rc=$?
check "second apply changes no file" "$(snap "$T")" "$before"
check "second apply exits 0"         "$rc" "0"
grep -q "Nothing to do" <<<"$out" && ok "second apply reports nothing to do" \
                                  || bad "second apply reports nothing to do"

# ── fake next-minor (add / change / rename / retire) ──────────
FAKE="$WORK/chiron-$NEXT"
mkdir -p "$FAKE"
( cd "$CHIRON" && tar cf - --exclude=./.git --exclude=./.git/* . ) | ( cd "$FAKE" && tar xf - )
# Every fixture below installs from this checkout, so what it ships counts as shipped. On a
# release commit the history already says so; on a branch that changed a payload file it
# does not until the release records it, and adopt would misread that file as a local edit.
python3 "$FAKE/tools/chiron-release.py" --seed checkout --from "$CHIRON" >/dev/null \
  || bad "fixture could not record this checkout's hashes"
printf '# added in %s\n' "$NEXT" > "$FAKE/aiOS/templates/new-thing.template.md"
printf '\n# changed in %s\n' "$NEXT" >> "$FAKE/aiOS/tools/vault/note-review.py"
mv "$FAKE/aiOS/templates/schedule.template.md" "$FAKE/aiOS/templates/routine.template.md"
rm -f "$FAKE/aiOS/templates/api-note.template.md"
cat > "$FAKE/migrations.json" <<JSON
[{"version": "$NEXT",
  "renames": [["aiOS/templates/schedule.template.md",
               "aiOS/templates/routine.template.md"]],
  "retires": ["aiOS/templates/api-note.template.md"],
  "note": "selftest fixture"}]
JSON
printf '# Changelog\n\n## [%s] — selftest fixture\n' "$NEXT" > "$FAKE/CHANGELOG.md"
python3 "$FAKE/tools/chiron-release.py" --set "$NEXT" >/dev/null || bad "fixture release failed"
UP () { python3 "$FAKE/tools/chiron-install.py" "$@"; }

# ── 3. adopt ──────────────────────────────────────────────────
head1 "3. adopt — vault with no manifest, classified by hash history"
T2=$(new_repo adopt)
inst --target "$T2" --apply --project-name "Legacy" >/dev/null
printf '\n# MY OWN TWEAK\n' >> "$T2/aiOS/tools/vault/research-capture.py"
printf '\nMy own paragraph.\n' >> "$T2/docs/project-brief.md"
mine_rc=$(shasum < "$T2/aiOS/tools/vault/research-capture.py")
rm -f "$T2/aiOS/.chiron-install.json"        # now indistinguishable from a pre-chiron vault

out=$(UP --target "$T2" --plan 2>&1)
grep -q "mode: adopt" <<<"$out" && ok "detected adopt mode" || bad "detected adopt mode"
check "pristine changed file → UPDATE"  "$(sect "$out" UPDATE   'note-review.py')"      "1"
check "user-edited file → CONFLICT"     "$(sect "$out" CONFLICT 'research-capture.py')" "1"
check "edited seed → REVIEW"            "$(sect "$out" REVIEW   'project-brief.md')"    "1"
grep -q "matches a previously shipped version" <<<"$out" \
  && ok "pristine verdict cites the hash history" || bad "pristine verdict cites the hash history"
grep -q "matches no version chiron ever shipped" <<<"$out" \
  && ok "conflict verdict says why" || bad "conflict verdict says why"

UP --target "$T2" --apply >/dev/null 2>&1
check "conflicted file untouched by apply" "$(shasum < "$T2/aiOS/tools/vault/research-capture.py")" "$mine_rc"
grep -q "My own paragraph" "$T2/docs/project-brief.md" && ok "seeded edit preserved" \
                                                       || bad "seeded edit preserved"
[ -f "$T2/aiOS/.chiron-install.json" ] && ok "adopt records a manifest" || bad "adopt records a manifest"

# ── 4. upgrade ────────────────────────────────────────────────
head1 "4. upgrade — migrations then three-way diff"
T3=$(new_repo upgrade)
inst --target "$T3" --apply --project-name "Up" >/dev/null
printf '\n# MY LOCAL EDIT\n' >> "$T3/aiOS/tools/vault/vault-lint.py"
mine=$(shasum < "$T3/aiOS/tools/vault/vault-lint.py")

rm "$T3/aiOS/templates/concept.template.md"      # a shipped file this vault declined
out=$(UP --target "$T3" --plan 2>&1)
grep -q "mode: upgrade" <<<"$out" && ok "detected upgrade mode" || bad "detected upgrade mode"
check "a recorded file deleted here is reported, not re-added" \
  "$(sect "$out" CONFLICT 'concept.template.md')/$(sect "$out" ADD 'concept.template.md')" "1/0"
check "new file → ADD"         "$(sect "$out" ADD      'new-thing.template.md')" "1"
check "changed file → UPDATE"  "$(sect "$out" UPDATE   'note-review.py')"        "1"
check "edited file → CONFLICT" "$(sect "$out" CONFLICT 'vault-lint.py')"         "1"
grep -q "$NEXT: 1 rename(s), 1 retire(s)" <<<"$out" && ok "migrations listed in plan" \
                                                   || bad "migrations listed in plan"

UP --target "$T3" --apply >/dev/null 2>&1
[ -f "$T3/aiOS/templates/new-thing.template.md" ] && ok "added file written" || bad "added file written"
if [ -e "$T3/aiOS/templates/concept.template.md" ]
  then bad "an upgrade leaves a deleted file deleted"; else ok "an upgrade leaves a deleted file deleted"; fi
grep -q "changed in $NEXT" "$T3/aiOS/tools/vault/note-review.py" \
  && ok "changed file updated" || bad "changed file updated"
[ -f "$T3/aiOS/templates/routine.template.md" ] && ok "rename landed at new path" \
                                                      || bad "rename landed at new path"
if [ -e "$T3/aiOS/templates/schedule.template.md" ]
  then bad "rename left nothing at the old path"; else ok "rename left nothing at the old path"; fi
if [ -e "$T3/aiOS/templates/api-note.template.md" ]
  then bad "pristine file retired"; else ok "pristine file retired"; fi
check "manifest now at $NEXT" \
  "$(python3 -c "import json;print(json.load(open('$T3/aiOS/.chiron-install.json'))['chironVersion'])")" \
  "$NEXT"

# ── 5. conflict ───────────────────────────────────────────────
head1 "5. conflict — a locally edited managed file is sacred"
check "edited file byte-identical after apply" "$(shasum < "$T3/aiOS/tools/vault/vault-lint.py")" "$mine"
grep -q "MY LOCAL EDIT" "$T3/aiOS/tools/vault/vault-lint.py" && ok "local edit survived the upgrade" \
                                                              || bad "local edit survived the upgrade"
out=$(UP --target "$T3" --plan 2>&1); rc=$?
check "conflict keeps exit code non-zero" "$rc" "1"
grep -q "CONFLICT" <<<"$out" && ok "conflict still reported after apply" \
                             || bad "conflict still reported after apply"

# a file the user edited must survive its own retirement
printf '\n# mine too\n' >> "$T3/aiOS/runbooks/day-note.runbook.md"
rm -f "$FAKE/aiOS/runbooks/day-note.runbook.md"
cat > "$FAKE/migrations.json" <<JSON
[{"version": "$NEXT2", "retires": ["aiOS/runbooks/day-note.runbook.md"],
  "note": "retire a file the user edited"}]
JSON
printf '# Changelog\n\n## [%s] — selftest fixture\n' "$NEXT2" > "$FAKE/CHANGELOG.md"
python3 "$FAKE/tools/chiron-release.py" --set "$NEXT2" >/dev/null
out=$(UP --target "$T3" --plan 2>&1)
check "modified retire → KEEP" "$(sect "$out" KEEP 'day-note.runbook.md')" "1"
UP --target "$T3" --apply >/dev/null 2>&1
[ -f "$T3/aiOS/runbooks/day-note.runbook.md" ] && ok "edited file survived retirement" \
                                                      || bad "edited file survived retirement"

# ── 6. local renames ─────────────────────────────────────────
head1 "6. --map — a consumer's own name is followed, not overwritten"
T4=$(new_repo remap)
inst --target "$T4" --apply --project-name "Renamed" \
     --map skills/knowledge/vault-wiki-sync=.claude/skills/cca-wiki-sync >/dev/null
[ -f "$T4/.claude/skills/cca-wiki-sync/SKILL.md" ] && ok "skill installed under the local name" \
                                                    || bad "skill installed under the local name"
if [ -e "$T4/.claude/skills/vault-wiki-sync" ]
  then bad "upstream name not also created"; else ok "upstream name not also created"; fi
out=$(inst --target "$T4" --plan 2>&1)
grep -q "Nothing to do" <<<"$out" && ok "rename followed without repeating --map" \
                                  || bad "rename followed without repeating --map"

# A conflicted renamed file must keep its mapping, or the next run adds a second copy
# under the upstream name beside the one the consumer renamed.
printf '\n<!-- local tweak -->\n' >> "$T4/.claude/skills/cca-wiki-sync/SKILL.md"
inst --target "$T4" --apply >/dev/null 2>&1
out=$(inst --target "$T4" --plan 2>&1)
check "conflicted rename → CONFLICT, not ADD" "$(sect "$out" CONFLICT 'cca-wiki-sync')" "1"
check "no duplicate under the upstream name"  "$(sect "$out" ADD '.claude/skills/vault-wiki-sync')" "0"
if [ -e "$T4/.claude/skills/vault-wiki-sync" ]
  then bad "upstream name still not created"; else ok "upstream name still not created"; fi

# Renamed back to the name chiron ships: the disk says so, and the record follows.
T4B=$(new_repo remap-back)
inst --target "$T4B" --apply --project-name "Back" \
     --map skills/knowledge/vault-wiki-sync=.claude/skills/cca-wiki-sync >/dev/null
mv "$T4B/.claude/skills/cca-wiki-sync" "$T4B/.claude/skills/vault-wiki-sync"
out=$(inst --target "$T4B" --plan 2>&1)
check "a file moved back to its shipped name is not re-added under the old one" \
  "$(sect "$out" ADD 'cca-wiki-sync')" "0"
inst --target "$T4B" --apply >/dev/null 2>&1
if [ -e "$T4B/.claude/skills/cca-wiki-sync" ]
  then bad "the old name stays gone"; else ok "the old name stays gone"; fi
check "the manifest forgets the old name" \
  "$(grep -c 'cca-wiki-sync' "$T4B/aiOS/.chiron-install.json")" "0"

# ── 7. the 2.0.0 move ────────────────────────────────────────
head1 "7. 2.0.0 — a 1.x tree is moved, not re-added"
# A 1.x vault kept aiOS INSIDE the vault, scripts in scripts/, the runbook in agents/, and
# the skills unprefixed. Built by hand from today's payload: what is under test is the
# rename machinery, so the file contents are deliberately current — a file that moved and a
# file that was re-added look identical unless the old path is checked too.
T5=$(new_repo migrate)
mkdir -p "$T5/docs/aiOS/scripts" "$T5/docs/aiOS/agents" "$T5/docs/aiOS/maps" \
         "$T5/docs/aiOS/templates" "$T5/.claude/skills/wiki-sync" "$T5/docs/ideaVerse" \
         "$T5/docs/wiki"
cp "$CHIRON/aiOS/tools/vault/vault_lib.py"       "$T5/docs/aiOS/scripts/vault_lib.py"
cp "$CHIRON/aiOS/tools/vault/note-review.py"     "$T5/docs/aiOS/scripts/note-review.py"
cp "$CHIRON/aiOS/tools/wiki/wiki-sync.py"            "$T5/docs/aiOS/scripts/wiki-sync.py"
cp "$CHIRON/aiOS/runbooks/librarian.runbook.md"      "$T5/docs/aiOS/agents/librarian.md"
cp "$CHIRON/aiOS/runbooks/day-note.runbook.md"       "$T5/docs/aiOS/templates/day-note.runbook.md"
cp "$CHIRON/skills/knowledge/vault-wiki-sync/SKILL.md" "$T5/.claude/skills/wiki-sync/SKILL.md"
printf '\n# MY 1.x EDIT\n' >> "$T5/docs/aiOS/scripts/note-review.py"
mine_1x=$(shasum < "$T5/docs/aiOS/scripts/note-review.py")
cat > "$T5/docs/aiOS/.chiron-install.json" <<JSON
{"chironVersion": "1.1.1", "installedAt": "2026-09-16", "upgradedAt": "2026-09-16",
 "vaultRoot": "docs", "vaultAtRepoRoot": false,
 "tokens": {"PROJECT_NAME": "Legacy", "BRIEFING_NOTE": "project-brief"}, "files": {}}
JSON

out=$(inst --target "$T5" --plan 2>&1)
grep -q "mode: upgrade" <<<"$out" && ok "pre-2.0.0 manifest found under the vault" \
                                  || bad "pre-2.0.0 manifest found under the vault"
grep -q "2.0.0: 25 rename(s)" <<<"$out" && ok "the move is listed as migrations" \
                                        || bad "the move is listed as migrations"

inst --target "$T5" --apply >/dev/null 2>&1
[ -f "$T5/aiOS/tools/vault/vault_lib.py" ] && ok "script moved to the repo root" \
                                               || bad "script moved to the repo root"
[ -f "$T5/aiOS/tools/wiki/wiki-sync.py" ]      && ok "wiki-sync moved to its own group" \
                                               || bad "wiki-sync moved to its own group"
[ -f "$T5/aiOS/runbooks/librarian.runbook.md" ] && ok "agent runbook moved and renamed" \
                                                || bad "agent runbook moved and renamed"
[ -f "$T5/aiOS/runbooks/day-note.runbook.md" ] && ok "day-note runbook left templates/" \
                                               || bad "day-note runbook left templates/"
if [ -e "$T5/docs/aiOS/scripts" ] || [ -e "$T5/docs/aiOS/agents" ]
  then bad "nothing left behind at the 1.x paths"
  else ok "nothing left behind at the 1.x paths"; fi
[ -f "$T5/.claude/skills/vault-wiki-sync/SKILL.md" ] && ok "skill renamed, not re-added" \
                                                         || bad "skill renamed, not re-added"
if [ -e "$T5/.claude/skills/wiki-sync/SKILL.md" ]
  then bad "old skill name removed"; else ok "old skill name removed"; fi
[ -f "$T5/aiOS/.chiron-install.json" ] && ok "manifest now at the repo root" \
                                       || bad "manifest now at the repo root"
if [ -e "$T5/docs/aiOS/.chiron-install.json" ]
  then bad "legacy manifest deleted"; else ok "legacy manifest deleted"; fi
check "a file edited before the move survives it" \
  "$(shasum < "$T5/aiOS/tools/vault/note-review.py")" "$mine_1x"
out=$(inst --target "$T5" --plan 2>&1)
check "no re-add of a moved file"  "$(sect "$out" ADD 'scripts/')" "0"

# ── 8. the 3.0.0 move ───────────────────────────────────────
head1 "8. 3.0.0 — a 2.0.0 tree's directories move, own files and all"
# Built from today's install, then put back into the 2.0.0 shape by hand: what is under
# test is the move machinery, so contents stay current and the old paths are what differ.
T6=$(new_repo rename)
inst --target "$T6" --apply --project-name "Renamed" \
     --map skills/knowledge/vault-wiki-sync=.claude/skills/cca-wiki-sync >/dev/null
mv "$T6/docs/vault" "$T6/docs/ideaVerse"
mv "$T6/aiOS/tools/vault" "$T6/aiOS/tools/ideaVerse"
for d in "$T6"/.claude/skills/vault-*; do
  n=$(basename "$d"); [ "$n" = vault-health ] && old=ideaverse-vault-health || old=ideaverse-${n#vault-}
  mv "$d" "$T6/.claude/skills/$old"
done
printf -- '---\nup: []\n---\n\nMy own note.\n' > "$T6/docs/ideaVerse/atlas/concepts/mine.md"
printf 'print("mine")\n' > "$T6/aiOS/tools/ideaVerse/local/mine.py"
printf '\n# MY 2.0.0 EDIT\n' >> "$T6/aiOS/tools/ideaVerse/vault-lint.py"
mine_lint=$(shasum < "$T6/aiOS/tools/ideaVerse/vault-lint.py")
# A 2.0.0 adapter predates the non-negotiable markers; it is seeded, so the upgrade leaves
# it for the user to merge, and the shipped parity suite has to say so until they do.
cp "$T6/.claude/agents/inspector.md" "$WORK/inspector-adapter.md"
perl -pi -e 's/<!-- nn:[a-z0-9-]+ --> //g' "$T6/.claude/agents/inspector.md"
python3 - "$T6/aiOS/.chiron-install.json" <<'PY'
import json, sys
path = sys.argv[1]
m = json.load(open(path))
def old(k):
    for new, was in (("aiOS/tools/vault/", "aiOS/tools/ideaVerse/"),
                     (".claude/skills/vault-health/", ".claude/skills/ideaverse-vault-health/"),
                     (".claude/skills/vault-", ".claude/skills/ideaverse-"),
                     ("docs/vault/", "docs/ideaVerse/")):
        if k.startswith(new):
            return was + k[len(new):]
    return k
m["chironVersion"] = "2.0.0"
m["files"] = {old(k): v for k, v in m["files"].items()}
json.dump(m, open(path, "w"), indent=2)
PY

out=$(inst --target "$T6" --plan 2>&1)
grep -q "mode: upgrade" <<<"$out" && ok "2.0.0 manifest read as an upgrade" \
                                  || bad "2.0.0 manifest read as an upgrade"
grep -q "3.0.0: 9 directory move(s)" <<<"$out" && ok "the moves are listed as migrations" \
                                               || bad "the moves are listed as migrations"
check "notes folder → MOVE"            "$(sect "$out" MOVE 'docs/vault')"              "1"
check "edited tool → CONFLICT"         "$(sect "$out" CONFLICT 'aiOS/tools/vault/vault-lint.py')" "1"
check "no ADD under a moved directory" "$(sect "$out" ADD '/vault/')"                  "0"
check "mapped skill not re-added"      "$(sect "$out" ADD 'vault-wiki-sync')"          "0"

inst --target "$T6" --apply >/dev/null 2>&1
[ -f "$T6/docs/vault/atlas/concepts/mine.md" ] && ok "own note moved with its folder" \
                                              || bad "own note moved with its folder"
[ -f "$T6/aiOS/tools/vault/local/mine.py" ]    && ok "local/ script moved with it" \
                                              || bad "local/ script moved with it"
if [ -e "$T6/docs/ideaVerse" ] || [ -e "$T6/aiOS/tools/ideaVerse" ]
  then bad "nothing left at the old directories"; else ok "nothing left at the old directories"; fi
check "an edited tool survives the move byte for byte" \
  "$(shasum < "$T6/aiOS/tools/vault/vault-lint.py")" "$mine_lint"
[ -f "$T6/.claude/skills/vault-health/SKILL.md" ] && ok "ideaverse-vault-health → vault-health" \
                                                  || bad "ideaverse-vault-health → vault-health"
if ls -d "$T6"/.claude/skills/ideaverse-* >/dev/null 2>&1
  then bad "no ideaverse-* skill left"; else ok "no ideaverse-* skill left"; fi
[ -f "$T6/.claude/skills/cca-wiki-sync/SKILL.md" ] && ok "--map name kept across the move" \
                                                   || bad "--map name kept across the move"
if [ -e "$T6/.claude/skills/vault-wiki-sync" ]
  then bad "mapped skill not duplicated"; else ok "mapped skill not duplicated"; fi
out=$(inst --target "$T6" --plan 2>&1)
check "second plan moves nothing"   "$(sect "$out" MOVE '/')" "0"
check "second plan adds nothing"    "$(sect "$out" ADD '/')"  "0"
check "old adapter → REVIEW"        "$(sect "$out" REVIEW '.claude/agents/inspector.md')" "1"
out=$( cd "$T6" && bash aiOS/tools/run-tests.sh 2>&1 )
grep -q "test_every_runbook_rule_reaches_the_adapter" <<<"$out" \
  && ok "unmerged adapter fails the parity suite after upgrade" \
  || bad "unmerged adapter fails the parity suite after upgrade"
cp "$WORK/inspector-adapter.md" "$T6/.claude/agents/inspector.md"     # the merge
# Only the inspector suite: this tree renamed a skill with --map, and the vault suite's
# doc-path check then (correctly) finds the librarian adapter naming the upstream path.
out=$( cd "$T6" && python3 -m unittest discover -s aiOS/tools/inspector/tests 2>&1 ); rc=$?
check "the merged adapter passes the inspector suite" "$rc" "0"

# ── 9. a blocked move ────────────────────────────────────────
head1 "9. blocked — both folders hold notes, so neither is touched"
T7=$(new_repo blocked)
inst --target "$T7" --apply --project-name "Both" >/dev/null
python3 -c "import json,sys;p=sys.argv[1];m=json.load(open(p));m['chironVersion']='2.0.0';json.dump(m,open(p,'w'))" \
  "$T7/aiOS/.chiron-install.json"
mkdir -p "$T7/docs/ideaVerse/atlas"
printf 'old\n' > "$T7/docs/ideaVerse/atlas/old.md"
before=$( cd "$T7" && find docs -type f -exec shasum {} \; | sort | shasum )
out=$(inst --target "$T7" --plan 2>&1); rc=$?
check "both folders → BLOCKED"      "$(sect "$out" BLOCKED 'docs/vault')" "1"
check "a blocked move exits 1"      "$rc" "1"
inst --target "$T7" --apply >/dev/null 2>&1
out=$(inst --target "$T7" --apply 2>&1); rc=$?
check "a blocked apply exits 1"     "$rc" "1"
grep -q "nothing written" <<<"$out" && ok "a blocked apply says it wrote nothing" \
                                    || bad "a blocked apply says it wrote nothing"
check "apply leaves both folders as they were" \
  "$( cd "$T7" && find docs -type f -exec shasum {} \; | sort | shasum )" "$before"
check "a blocked apply does not stamp the new version" \
  "$(python3 -c "import json;print(json.load(open('$T7/aiOS/.chiron-install.json'))['chironVersion'])")" \
  "2.0.0"

# ── 10. someone else's vault/ ────────────────────────────────
head1 "10. an unrelated vault/ is not a chiron vault"
T8=$(new_repo hashicorp)
mkdir -p "$T8/vault" && printf 'storage "file" {}\n' > "$T8/vault/config.hcl"
out=$(inst --target "$T8" --plan 2>&1)
grep -q "mode: install" <<<"$out" && ok "read as a fresh install, not an adopt" \
                                  || bad "read as a fresh install, not an adopt"
inst --target "$T8" --apply --project-name "Infra" >/dev/null 2>&1
[ -d "$T8/docs/vault/atlas" ] && ok "notes land in docs/vault" || bad "notes land in docs/vault"
if [ -e "$T8/vault/atlas" ] || [ -e "$T8/vault/vault" ]
  then bad "nothing written into their vault/"; else ok "nothing written into their vault/"; fi
T9=$(new_repo explicit)
mkdir -p "$T9/vault/atlas" "$T9/vault/efforts"
inst --target "$T9" --apply --vault-root docs --project-name "Explicit" >/dev/null 2>&1
[ -f "$T9/docs/project-brief.md" ] && ok "--vault-root wins over detection" \
                                   || bad "--vault-root wins over detection"

# ── 11. optional modules ─────────────────────────────────────
head1 "11. --module archive — opt-in folders, kept on upgrade"
T10=$(new_repo modules)
inst --target "$T10" --apply --project-name "Plain" >/dev/null
[ -d "$T10/docs/vault/atlas/collections" ] && bad "no module folders without --module" || ok "no module folders without --module"
grep -q "module:archive" "$T10/aiOS/maps/vault-map.md" && bad "module section stripped from the map" || ok "module section stripped from the map"
inst --target "$T10" --apply --module archive >/dev/null
[ -d "$T10/docs/vault/atlas/people" ] && ok "module folders scaffolded on opt-in" || bad "module folders scaffolded on opt-in"
[ -f "$T10/aiOS/tools/vault/archive-lint.py" ] && ok "module tools installed" || bad "module tools installed"
[ -f "$T10/docs/vault/atlas/collections/collections.md" ] && ok "module hub seeded" || bad "module hub seeded"
check "module recorded in the manifest" \
  "$(python3 -c "import json;print(json.load(open('$T10/aiOS/.chiron-install.json'))['modules'])")" "['archive']"
[ "$(tget "$T10/aiOS/aios.config.toml" "'modules' in c")" = True ] && bad "config carries no modules key" || ok "config carries no modules key"
T11=$(new_repo modules-fresh)
inst --target "$T11" --apply --project-name "Archive" --module archive >/dev/null
grep -q "atlas/collections/" "$T11/aiOS/maps/vault-map.md" && ok "fresh install: map has the archive section" || bad "fresh install: map has the archive section"
grep -q "module:archive" "$T11/aiOS/maps/vault-map.md" && bad "fresh install: no module markers left in the map" || ok "fresh install: no module markers left in the map"
mt=$( cd "$T11" && python3 -m unittest discover -s aiOS/tools/vault/tests -p 'test_archive*' 2>&1 | tail -1 )
check "module tests pass in the installed repo, none skipped" "$mt" "OK"
T12=$(new_repo modules-map)
inst --target "$T12" --apply --project-name "Mapped" --module archive --map aiOS/tools/vault=aiOS/tools/notes >/dev/null
[ -f "$T12/aiOS/tools/notes/archive-lint.py" ] && ok "--map moves module files too" || bad "--map moves module files too"
out=$(inst --target "$T10" --plan)
sect "$out" ADD "" | grep -q . && bad "a later run without --module keeps the module" || ok "a later run without --module keeps the module"
grep -q "archive-lint.py" <<<"$(sect "$out" RETIRE "")" && bad "module files are not retired" || ok "module files are not retired"
( cd "$T10" && python3 aiOS/tools/vault/archive-lint.py --quiet ) && ok "archive-lint runs clean on the seeds" || bad "archive-lint runs clean on the seeds"
inst --target "$T10" --plan --module nope >/dev/null 2>&1
check "an unknown module is refused" "$?" "2"

# ── 12. the inspector's PR client ────────────────────────────
head1 "12. --tracker — the inspector's PR client, chosen at install"
cfg () { tget "$1/aiOS/aios.config.toml" "repr(($2))"; }
check "no tracker by default: no client, no ado section" \
  "$(cfg "$T" "c['agents']['inspector']['tracker'], c['agents']['inspector']['scripts'], 'ado' in c")" "('', [], False)"
T13=$(new_repo tracker-github)
inst --target "$T13" --apply --project-name "Hub" --tracker github >/dev/null
check "github: tracker set and pr.py named" \
  "$(cfg "$T13" "c['agents']['inspector']['tracker'], c['agents']['inspector']['scripts']")" \
  "('github', ['aiOS/tools/inspector/pr.py'])"
[ -f "$T13/aiOS/tools/inspector/client/github.py" ] && ok "the client ships" || bad "the client ships"
T14=$(new_repo tracker-ado)
inst --target "$T14" --apply --project-name "Board" --tracker ado >/dev/null 2>&1
check "ado without its board is refused" "$?" "2"
inst --target "$T14" --apply --project-name "Board" --tracker ado \
  --ado-org acme --ado-project "Cargo App" --ado-repo mobile >/dev/null
check "ado: the board is written under ado" \
  "$(cfg "$T14" "c['agents']['inspector']['tracker'], c['ado']")" \
  "('ado', {'org': 'acme', 'project': 'Cargo App', 'repoName': 'mobile'})"
out=$(inst --target "$T14" --plan)
check "a re-run keeps the tracker without the flags" \
  "$(sect "$out" REVIEW "aios.config.toml")$(sect "$out" CONFLICT "aios.config.toml")" "00"
# No token reachable, so the run stops before any request leaves the machine.
out=$( cd "$T14" && env -u SYSTEM_ACCESSTOKEN AZURE_DEVOPS_EXT_PAT= USER=chiron-selftest-nobody \
    python3 aiOS/tools/inspector/pr.py show --pr 1 2>&1 )
grep -q "no Azure DevOps token" <<<"$out" \
  && ok "pr.py loads the installed config and reaches the ado adapter" \
  || bad "pr.py loads the installed config and reaches the ado adapter"


# ── 13. executable bits ───────────────────────────────────────
head1 "13. executable bits — scripts land runnable, and a lost bit is repaired"
T15=$(new_repo exec-bits)
inst --target "$T15" --apply --project-name "Exec" >/dev/null
[ -x "$T15/aiOS/tools/run-tests.sh" ] && ok "run-tests.sh is executable on install" \
  || bad "run-tests.sh is executable on install"
[ -x "$T15/.claude/hooks/open-items-lane.py" ] && ok "hooks keep their executable bit" \
  || bad "hooks keep their executable bit"
[ -x "$T15/aiOS/tools/vault/vault_lib.py" ] && bad "a plain source file is not made executable" \
  || ok "a plain source file is not made executable"
chmod -x "$T15/aiOS/tools/run-tests.sh"
before=$(shasum "$T15/aiOS/tools/run-tests.sh" | cut -d' ' -f1)
out=$(inst --target "$T15" --plan)
check "a lost bit is planned as CHMOD" "$(sect "$out" CHMOD "run-tests.sh")" "1"
check "and not as CONFLICT or UPDATE" \
  "$(sect "$out" CONFLICT "run-tests.sh")$(sect "$out" UPDATE "run-tests.sh")" "00"
inst --target "$T15" --apply >/dev/null
[ -x "$T15/aiOS/tools/run-tests.sh" ] && ok "apply restores the bit" || bad "apply restores the bit"
check "CHMOD leaves the bytes alone" "$(shasum "$T15/aiOS/tools/run-tests.sh" | cut -d' ' -f1)" "$before"
out=$(inst --target "$T15" --plan)
check "and the next plan is clean" "$(sect "$out" CHMOD "")" "0"
chmod +x "$T15/aiOS/tools/vault/vault_lib.py"
out=$(inst --target "$T15" --plan)
check "a bit the consumer added is not drift" "$(sect "$out" CHMOD "vault_lib.py")" "0"
echo "# local edit" >> "$T15/aiOS/tools/wiki/wiki-sync.py"
chmod -x "$T15/aiOS/tools/wiki/wiki-sync.py"
out=$(inst --target "$T15" --plan)
check "an edited script that lost its bit is CONFLICT and says so" \
  "$(sect "$out" CONFLICT "wiki-sync.py.*not executable")" "1"
# Git records only "executable or not"; group and other follow the consumer's umask.
T15b=$(new_repo exec-umask)
( umask 027 && inst --target "$T15b" --apply --project-name "Strict" >/dev/null )
check "umask 027 installs scripts 750" \
  "$(python3 -c "import os,sys;print(oct(os.stat(sys.argv[1]).st_mode&0o777))" "$T15b/aiOS/tools/run-tests.sh")" "0o750"
out=$( umask 027 && inst --target "$T15b" --plan )
check "and 750 is not drift" "$(sect "$out" CHMOD "")" "0"

# ── 14. tracker hint ──────────────────────────────────────────
head1 "14. tracker hint — no --tracker on a repo with a known origin says so"
T16=$(new_repo hint-github)
git -C "$T16" remote add origin git@github.com:acme/shop.git
out=$(inst --target "$T16" --plan)
grep -q "no tracker chosen.*--tracker github" <<<"$out" \
  && ok "github origin suggests --tracker github" || bad "github origin suggests --tracker github"
out=$(inst --target "$T16" --plan --tracker github)
grep -q "no tracker chosen" <<<"$out" && bad "silent once a tracker is given" \
  || ok "silent once a tracker is given"
T17=$(new_repo hint-ado)
git -C "$T17" remote add origin https://acme@dev.azure.com/acme/Cargo/_git/mobile
out=$(inst --target "$T17" --plan)
grep -q -- "--tracker ado --ado-org acme --ado-project Cargo --ado-repo mobile" <<<"$out" \
  && ok "ado origin suggests the full ado flags" || bad "ado origin suggests the full ado flags"
T16b=$(new_repo hint-fresh)
git -C "$T16b" remote add origin git@github.com:acme/shop.git
out=$(inst --target "$T16b" --plan)
grep -q "Add --tracker github to this run" <<<"$out" \
  && ok "before install, the hint says to add the flag" || bad "before install, the hint says to add the flag"
out=$(inst --target "$T16b" --apply --project-name "Shop")
grep -q "seeded, so a re-run will not write it.*tracker = \"github\".*under \[agents.inspector\]" <<<"$out" \
  && ok "after install, the hint names the config keys, not a re-run" \
  || bad "after install, the hint names the config keys, not a re-run"
hint_for () {
  local d; d=$(new_repo "hint-$1"); git -C "$d" remote add origin "$2"
  inst --target "$d" --plan --json | python3 -c "import json,sys;print(json.load(sys.stdin)['trackerHint'])"
}
check "ssh dev.azure.com, encoded project" \
  "$(hint_for ssh 'git@ssh.dev.azure.com:v3/acme/Cargo%20App/mobile')" \
  "--tracker ado --ado-org acme --ado-project 'Cargo App' --ado-repo mobile"
check "https dev.azure.com, encoded project is decoded and quoted" \
  "$(hint_for enc 'https://acme@dev.azure.com/acme/My%20Project/_git/mobile')" \
  "--tracker ado --ado-org acme --ado-project 'My Project' --ado-repo mobile"
check "visualstudio.com: the user name is not the org" \
  "$(hint_for vsts 'https://someone@acme.visualstudio.com/DefaultCollection/Cargo/_git/mobile.git')" \
  "--tracker ado --ado-org acme --ado-project Cargo --ado-repo mobile"
check "vs-ssh.visualstudio.com" \
  "$(hint_for vsssh 'acme@vs-ssh.visualstudio.com:v3/acme/Cargo/mobile')" \
  "--tracker ado --ado-org acme --ado-project Cargo --ado-repo mobile"
d=$(new_repo hint-json); git -C "$d" remote add origin git@github.com:acme/shop.git
check "--json says flag before install" \
  "$(inst --target "$d" --plan --json | python3 -c "import json,sys;j=json.load(sys.stdin);print(j['trackerHintVia'],repr(j['trackerHintConfig']))")" "flag ''"
inst --target "$d" --apply --project-name "Shop" >/dev/null
rm "$d/aiOS/.chiron-install.json"                              # adopt: config exists, no manifest
check "--json says config, with the keys, once the config is seeded" \
  "$(inst --target "$d" --plan --json | python3 -c "import json,sys;j=json.load(sys.stdin);print(j['mode'],j['trackerHintVia'],'tracker = \"github\"' in j['trackerHintConfig'])")" "adopt config True"
d=$(new_repo hint-adopt); git -C "$d" remote add origin git@github.com:acme/shop.git
mkdir -p "$d/docs/vault/atlas" "$d/docs/vault/efforts"
printf -- '---\ntitle: Note\n---\n\nA note.\n' > "$d/docs/vault/atlas/note.md"
check "adopt with no aiOS/ yet is a flag case, not config" \
  "$(inst --target "$d" --plan --json | python3 -c "import json,sys;j=json.load(sys.stdin);print(j['mode'],j['trackerHintVia'])")" "adopt flag"
check "--apply --json is still a plan, so still flag" \
  "$(inst --target "$d" --apply --json | python3 -c "import json,sys;print(json.load(sys.stdin)['trackerHintVia'])")" "flag"
check "an unknown host suggests nothing" "$(hint_for gitlab 'https://gitlab.com/a/b.git')" ""
T18=$(new_repo hint-none)
out=$(inst --target "$T18" --plan)
grep -q "no tracker chosen" <<<"$out" && bad "no origin, no hint" || ok "no origin, no hint"
inst --target "$T16" --apply --project-name "Shop" >/dev/null
out=$(inst --target "$T16" --plan)
grep -q "no tracker chosen" <<<"$out" && bad "verify does not nag" || ok "verify does not nag"
# ── 15. the aios package ──────────────────────────────────────
head1 "15. aios — a 3.1.0 vault crosses the move into aiOS/tools/aios/, a moved script edited"
# 3.1.0 is the last release whose tools held their own code. From the next one the code
# lives in aiOS/tools/aios/ and every old path is a shim — so a consumer's edit to an old
# path must come out of the upgrade as a CONFLICT, never overwritten by the shim, and
# nothing may move or retire it. Built from the real 3.1.0 tree: a synthesised "old
# layout" would test what this script believes 3.1.0 was, not what consumers have.
PRE_AIOS=v3.1.0
OLD="$WORK/chiron-pre-aios"
if git -C "$CHIRON" rev-parse -q --verify "$PRE_AIOS^{commit}" >/dev/null; then
  mkdir -p "$OLD" && git -C "$CHIRON" archive "$PRE_AIOS" | tar -x -C "$OLD"
  # Before the release bumps VERSION, a vault at the same number is in verify mode, and
  # bootstrap-vault installs from a pulled checkout, so a consumer meets this tree that
  # way first. Verify writes UPDATEs; it must add the package those shims import, while a
  # recorded file the user deleted stays a report.
  T20=$(new_repo pre-aios-verify)
  python3 "$OLD/tools/chiron-install.py" --target "$T20" --apply --project-name "Pre" >/dev/null
  rm "$T20/aiOS/templates/base.md"
  out=$(inst --target "$T20" --apply 2>&1)
  # Only verify keeps a deletion (chiron-install.py, "On verify a missing file"); once
  # VERSION moves past 3.1.0 this run is an upgrade, which restores the file.
  if [ "$(cat "$OLD/VERSION")" = "$(cat "$CHIRON/VERSION")" ]; then
    grep -q "mode: verify" <<<"$out" && ok "same VERSION: verify mode" || bad "same VERSION: verify mode"
    [ -e "$T20/aiOS/templates/base.md" ] && bad "a recorded file the user deleted stays deleted" \
                                         || ok "a recorded file the user deleted stays deleted"
  fi
  [ -f "$T20/aiOS/tools/aios/vault/vault_lint.py" ] && ok "the package is added alongside the shims" \
                                                    || bad "the package is added alongside the shims"
  out=$( cd "$T20" && python3 aiOS/tools/vault/vault-lint.py -q 2>&1 )
  grep -q "Traceback" <<<"$out" && bad "the shims run" || ok "the shims run"
  out=$( cd "$T20" && bash aiOS/tools/run-tests.sh 2>&1 )
  grep -qE "^all [0-9]+ suites pass" <<<"$out" && ok "every shipped suite passes" \
    || { bad "every shipped suite passes"; printf '%s\n' "$out" | tail -12; }

  NEW="$WORK/chiron-aios"
  mkdir -p "$NEW"
  ( cd "$CHIRON" && tar cf - --exclude=./.git --exclude=./.git/* . ) | ( cd "$NEW" && tar xf - )
  printf '# Changelog\n\n## [%s] — selftest fixture\n' "$NEXT" > "$NEW/CHANGELOG.md"
  python3 "$NEW/tools/chiron-release.py" --set "$NEXT" >/dev/null || bad "aios fixture release failed"
  T19=$(new_repo pre-aios)
  python3 "$OLD/tools/chiron-install.py" --target "$T19" --apply --project-name "Pre" >/dev/null
  grep -q "^def scan" "$T19/aiOS/tools/vault/open-items.py" \
    && ok "fixture: 3.1.0's open-items.py holds its own code" \
    || bad "fixture: 3.1.0's open-items.py holds its own code"
  printf '\n# MY LOCAL EDIT\n' >> "$T19/aiOS/tools/vault/open-items.py"
  mine=$(shasum < "$T19/aiOS/tools/vault/open-items.py")
  # A library edit is the quieter case: after the move no tool imports this copy.
  printf '\n# MY LIBRARY EDIT\n' >> "$T19/aiOS/tools/vault/vault_lib.py"

  out=$(python3 "$NEW/tools/chiron-install.py" --target "$T19" --plan 2>&1)
  grep -q "mode: upgrade" <<<"$out" && ok "detected upgrade mode" || bad "detected upgrade mode"
  check "edited moved script → CONFLICT"  "$(sect "$out" CONFLICT 'aiOS/tools/vault/open-items.py')" "1"
  check "pristine moved script → UPDATE"  "$(sect "$out" UPDATE   'aiOS/tools/vault/vault-lint.py')" "1"
  check "edited vault_lib.py → CONFLICT"  "$(sect "$out" CONFLICT 'aiOS/tools/vault/vault_lib.py')" "1"
  check "the package → ADD"               "$(sect "$out" ADD      'aiOS/tools/aios/vault/open_items/items.py')" "1"
  # The shims stand at every old script path; only the pre-package tests retire (4.0.0).
  check "no old script retired or moved"  "$(awk '/^[A-Z]+ /{cur=$1} cur=="RETIRE" && /^  /{print}' <<<"$out" | grep 'aiOS/tools/' | grep -vc '/tests/')" "0"
  check "the pre-package tests retire"    "$(sect "$out" RETIRE '/tests/test_')" "8"

  python3 "$NEW/tools/chiron-install.py" --target "$T19" --apply >/dev/null 2>&1
  check "edited moved script byte-identical after apply" \
    "$(shasum < "$T19/aiOS/tools/vault/open-items.py")" "$mine"
  grep -q "Entry script for \`aios.vault.vault_lint\`" "$T19/aiOS/tools/vault/vault-lint.py" \
    && ok "pristine moved script became the shim" || bad "pristine moved script became the shim"
  [ -f "$T19/aiOS/tools/aios/vault/open_items/__init__.py" ] && ok "package installed" \
                                                             || bad "package installed"
  # The edited copy is the consumer's 3.1.0 code, and it imports vault_lib — now an alias
  # of aios.vault.vault_lib — so it keeps running until they reconcile it.
  ( cd "$T19" && python3 aiOS/tools/vault/open-items.py --lane >/dev/null 2>&1 ) \
    && ok "the edited 3.1.0 script still runs on the new layout" \
    || bad "the edited 3.1.0 script still runs on the new layout"
  # Until they are reconciled the aios suite names them: the script still edits sys.path
  # the pre-aios way, and neither holds the shim. A red suite pointing at the files is the
  # reconciliation prompt; a green one would let an inert library edit pass unnoticed.
  out=$( cd "$T19" && bash aiOS/tools/run-tests.sh 2>&1 )
  check "unreconciled: only the structure suite fails" \
    "$(grep '^FAILED: ' <<<"$out")" "FAILED: aiOS/tools/aios/tests"
  grep -q "aiOS/tools/vault/open-items.py" <<<"$out" \
    && ok "unreconciled: the guard names the edited script" \
    || { bad "unreconciled: the guard names the edited script"; printf '%s\n' "$out" | tail -12; }
  grep -q "vault/vault_lib.py" <<<"$out" \
    && ok "unreconciled: the inert library edit is named too" \
    || { bad "unreconciled: the inert library edit is named too"; printf '%s\n' "$out" | tail -12; }

  # Upstream moves the shim again: the edit must still read as the consumer's.
  printf '\n# changed in %s\n' "$NEXT2" >> "$NEW/aiOS/tools/vault/open-items.py"
  printf '# Changelog\n\n## [%s] — selftest fixture\n' "$NEXT2" > "$NEW/CHANGELOG.md"
  python3 "$NEW/tools/chiron-release.py" --set "$NEXT2" >/dev/null
  out=$(python3 "$NEW/tools/chiron-install.py" --target "$T19" --plan 2>&1)
  check "next release: still CONFLICT, never UPDATE" \
    "$(sect "$out" CONFLICT 'aiOS/tools/vault/open-items.py')$(sect "$out" UPDATE 'aiOS/tools/vault/open-items.py')" "10"

  # Reconciled — here by taking upstream's shim — the whole shipped suite is green again.
  cp "$NEW/aiOS/tools/vault/open-items.py" "$T19/aiOS/tools/vault/open-items.py"
  cp "$NEW/aiOS/tools/vault/vault_lib.py"  "$T19/aiOS/tools/vault/vault_lib.py"
  python3 "$NEW/tools/chiron-install.py" --target "$T19" --apply >/dev/null 2>&1
  out=$( cd "$T19" && bash aiOS/tools/run-tests.sh 2>&1 )
  grep -qE "^all [0-9]+ suites pass" <<<"$out" && ok "reconciled: every shipped suite passes" \
    || { bad "reconciled: every shipped suite passes"; printf '%s\n' "$out" | tail -12; }
else
  printf '    \033[33m-\033[0m skipped: %s is not in this clone (fetch tags to run it)\n' "$PRE_AIOS"
fi

# ── 16. a .gitignore is merged by line ────────────────────────
head1 "16. .gitignore — the ledger's line is added, the repo's own lines stay"
T21=$(new_repo gitignore-root)
printf '.obsidian/\nnode_modules' > "$T21/.gitignore"
out=$(inst --target "$T21" --apply --at-repo-root --project-name "Root" 2>&1)
grep -q "REVIEW" <<<"$out" && bad "an existing .gitignore is not a REVIEW" \
                          || ok "an existing .gitignore is not a REVIEW"
check "its own lines stay"            "$(grep -cE '^(\.obsidian/|node_modules)$' "$T21/.gitignore")" "2"
check "the ledger line is added once" "$(grep -c '^open-items.local.md$' "$T21/.gitignore")" "1"
grep -q '^FROM "vault"$' "$T21/open-items.md" 2>/dev/null \
  && ok "at the repo root the live view reads vault/" || bad "at the repo root the live view reads vault/"
before=$(shasum < "$T21/.gitignore")
out=$(inst --target "$T21" --apply --at-repo-root 2>&1)
check "a second apply leaves it alone" "$(shasum < "$T21/.gitignore")" "$before"
grep -q "Nothing to do" <<<"$out" && ok "and has nothing to do" || bad "and has nothing to do"
( cd "$T21" && git check-ignore -q open-items.local.md ) && ok "git ignores the ledger" \
                                                         || bad "git ignores the ledger"
T22=$(new_repo gitignore-crlf)
printf '.obsidian/\r\n' > "$T22/.gitignore"
inst --target "$T22" --apply --at-repo-root --project-name "Crlf" >/dev/null 2>&1
check "a CRLF file keeps CRLF"        "$(grep -c $'\r$' "$T22/.gitignore")" "2"
T23=$(new_repo gitignore-covered)
printf '*.local.md\n' > "$T23/.gitignore"
inst --target "$T23" --apply --at-repo-root --project-name "Covered" >/dev/null 2>&1
check "a rule that already covers it adds nothing" "$(cat "$T23/.gitignore")" "*.local.md"
T24=$(new_repo gitignore-negated)
printf '*.md\n!open-items.local.md\n' > "$T24/.gitignore"
inst --target "$T24" --apply --at-repo-root --project-name "Negated" >/dev/null 2>&1
check "a rule you negated is left alone" "$(cat "$T24/.gitignore")" "$(printf '*.md\n!open-items.local.md')"
T27=$(new_repo gitignore-negated-glob)
printf '*.md\n!*.local.md\n' > "$T27/.gitignore"
inst --target "$T27" --apply --at-repo-root --project-name "NegGlob" >/dev/null 2>&1
check "a negation in another form too"  "$(cat "$T27/.gitignore")" "$(printf '*.md\n!*.local.md')"
T25=$(new_repo gitignore-local-only)
printf 'tmp/\n' > "$T25/.gitignore"                 # an existing file, so the merge decides
printf '*.local.md\n' >> "$T25/.git/info/exclude"
inst --target "$T25" --apply --at-repo-root --project-name "Local" >/dev/null 2>&1
check "a machine-local exclude does not count" "$(grep -c '^open-items.local.md$' "$T25/.gitignore")" "1"
T26=$(new_repo gitignore-symlink)
printf 'theirs\n' > "$WORK/linked.gitignore"; ln -s "$WORK/linked.gitignore" "$T26/.gitignore"
out=$(inst --target "$T26" --apply --at-repo-root --project-name "Linked" 2>&1)
check "a symlinked .gitignore is a REVIEW" "$(sect "$out" REVIEW '.gitignore')" "1"
check "and its target is not written"     "$(cat "$WORK/linked.gitignore")" "theirs"

# ── 17. project values: asked at install, listed at upgrade ──
head1 "17. config — the base branch is asked for, and an upgrade lists what the config lacks"
T28=$(new_repo config-base)
( cd "$T28" && git checkout -q -b feat/x && git commit -q --allow-empty -m init )
inst --target "$T28" --apply --project-name "Base" >/dev/null 2>&1
check "a feature branch is never taken for the base" \
  "$(tget "$T28/aiOS/aios.config.toml" "c['baseBranch']")" "main"
git init -q --bare "$WORK/origin-dev.git"
( cd "$T28" && git push -q "$WORK/origin-dev.git" HEAD:refs/heads/development )
git -C "$WORK/origin-dev.git" symbolic-ref HEAD refs/heads/development
git clone -q "$WORK/origin-dev.git" "$WORK/config-clone"
out=$(inst --target "$WORK/config-clone" --plan --project-name "Clone" 2>&1)
grep -q "base branch: development  (from origin/HEAD" <<<"$out" \
  && ok "origin/HEAD names the base, and the plan says so" \
  || bad "origin/HEAD names the base, and the plan says so"
# What the plan shows vs what applies while unset: the clone's base is `development`, the
# tools' own default `main` — both are said, and --json keeps them apart.
inst --target "$WORK/config-clone" --apply --project-name "Clone" >/dev/null 2>&1
tedit "$WORK/config-clone/aiOS/aios.config.toml" 'c.pop("baseBranch")'
out=$(inst --target "$WORK/config-clone" --plan 2>&1)
grep -qF 'baseBranch = "development" (unset: "main")' <<<"$out" \
  && ok "CONFIG shows the recommendation and what applies while unset" \
  || bad "CONFIG shows the recommendation and what applies while unset"
check "--json keeps the two apart" \
  "$(inst --target "$WORK/config-clone" --plan --json | python3 -c "import json,sys;k=[k for k in json.load(sys.stdin)['newConfigKeys'] if k['key']=='baseBranch'][0];print(k['recommended'], k['default'])")" \
  "development main"
python3 - "$WORK/config-clone/aiOS/.chiron-install.json" <<'PY2'
import json, sys
p = sys.argv[1]; m = json.load(open(p)); m["tokens"]["BASE_BRANCH"] = 'a"b'; json.dump(m, open(p, "w"))
PY2
out=$(inst --target "$WORK/config-clone" --plan 2>&1)
grep -q "is not a readable table" <<<"$out" && bad "a bad stored base branch falls back" \
  || { grep -qF 'baseBranch = "development"' <<<"$out" && ok "a bad stored base branch falls back" \
                                                        || bad "a bad stored base branch falls back"; }
T31=$(new_repo config-quotes)
inst --target "$T31" --apply --project-name "Q" --briefing-note 'a"b' --wiki-skill 'w"x' >/dev/null 2>&1
check "a quote in a name still makes valid TOML" \
  "$(tget "$T31/aiOS/aios.config.toml" "c['briefingNote'], c['wikiSkillName']")" "('a\"b', 'w\"x')"
grep -q "Nothing to do" <<<"$(inst --target "$T31" --plan 2>&1)" \
  && ok "and a re-run keeps the names it was installed with" \
  || bad "and a re-run keeps the names it was installed with"
tedit "$T31/aiOS/aios.config.toml" 'c["baseBranch"] = "a b"'
grep -q "sets baseBranch to \"a b\", which chiron cannot use (the tools still read it); using 'main'" \
  <<<"$(inst --target "$T31" --plan 2>&1)" \
  && ok "a config baseBranch chiron cannot use is said, with what is used instead" \
  || bad "a config baseBranch chiron cannot use is said, with what is used instead"
# chiron's own seed broken (a bug, never the vault's): the plan says so and goes on.
BROKEN="$WORK/chiron-broken-seed"; mkdir -p "$BROKEN"
( cd "$CHIRON" && tar cf - --exclude=./.git --exclude=./.git/* . ) | ( cd "$BROKEN" && tar xf - )
python3 - "$BROKEN/seeds/aios.config.toml" <<'PY2'
import sys
p = sys.argv[1]; s = open(p).read(); open(p, "w").write(s.replace('rootNotes = []', 'rootNotes = [],,', 1))
PY2
out=$(python3 "$BROKEN/tools/chiron-install.py" --target "$T31" --plan 2>&1)
grep -q "chiron's seeded aios.config.toml does not render" <<<"$out" && ! grep -q Traceback <<<"$out" \
  && ok "a seed of ours that does not parse is said, and the plan goes on" \
  || bad "a seed of ours that does not parse is said, and the plan goes on"
T30=$(new_repo config-adopt)
( cd "$T30" && git commit -q --allow-empty -m init )
inst --target "$T30" --apply --project-name "Adopt" --base-branch development >/dev/null 2>&1
rm -f "$T30/aiOS/.chiron-install.json"
out=$(inst --target "$T30" --plan 2>&1)
grep -q "base branch: development  (from aiOS/aios.config.toml" <<<"$out" \
  && ok "adopt names the branch the config already sets" \
  || bad "adopt names the branch the config already sets"
check "a branch name the config cannot hold is refused" \
  "$(inst --target "$WORK/config-clone" --plan --project-name C --base-branch 'a"b' >/dev/null 2>&1; echo $?)" "2"
T29=$(new_repo config-flag)
inst --target "$T29" --apply --project-name "Flag" --base-branch origin/development >/dev/null 2>&1
check "--base-branch is written, origin/ stripped" \
  "$(tget "$T29/aiOS/aios.config.toml" "c['baseBranch']")" "development"
out=$(inst --target "$T29" --plan 2>&1)
grep -q "^CONFIG" <<<"$out" && bad "a fresh config lacks nothing" || ok "a fresh config lacks nothing"
tedit "$T29/aiOS/aios.config.toml" '
for k in ("baseBranch", "pathRoots", "commits", "rootNotes"):
    c.pop(k)
c["calendar"].pop("cadence")'
out=$(inst --target "$T29" --plan 2>&1)
check "an upgrade lists each missing key" "$(sect "$out" CONFIG '= ')" "4"
grep -q "  calendar.cadence = " <<<"$out" && ok "a nested key is named by its path" \
                                        || bad "a nested key is named by its path"
check "--json carries them" \
  "$(inst --target "$T29" --plan --json | python3 -c "import json,sys;print(sorted(k['key'] for k in json.load(sys.stdin)['newConfigKeys']))")" \
  "['baseBranch', 'calendar.cadence', 'commits', 'pathRoots']"
# A project running the testbench hears of each key added to it since; one without the
# section is asked about it once (#204).
T29B=$(new_repo config-testbench)
inst --target "$T29B" --apply --project-name "Bench" >/dev/null 2>&1
bench_keys () { inst --target "$T29B" --plan --json | python3 -c "import json,sys;print(sorted(k['key'] for k in json.load(sys.stdin)['newConfigKeys']))"; }
tedit "$T29B/aiOS/aios.config.toml" '
for k in ("localRules", "exactOptions"):
    c["agents"]["testbench"].pop(k)'
check "an upgrade lists each testbench key the section lacks" "$(bench_keys)" \
  "['agents.testbench.exactOptions', 'agents.testbench.localRules']"
grep -q '  agents.testbench.localRules = false  — true when the project keeps rules' \
  <<<"$(inst --target "$T29B" --plan 2>&1)" && ok "and says what each is for" \
                                            || bad "and says what each is for"
tedit "$T29B/aiOS/aios.config.toml" 'c["agents"]["testbench"] = {}'
check "no testbench key is missing a description" "$(bench_keys)" \
  "$(python3 -c "
import re,sys,tomllib
part=open(sys.argv[1]).read().split('[agents.testbench]')[1]
part=re.split(r'\n\[(?!agents\.testbench)', part)[0]
print(sorted('agents.testbench.'+k for k in tomllib.loads('[agents.testbench]'+part)['agents']['testbench']))" "$CHIRON/seeds/aios.config.toml")"
tedit "$T29B/aiOS/aios.config.toml" 'c["agents"].pop("testbench")'
check "a config without the section is asked about it once" "$(bench_keys)" "['agents.testbench']"
grep -q "  rootNotes = " <<<"$out" && bad "a framework key you removed is not nagged about" \
                                 || ok "a framework key you removed is not nagged about"
printf '[' > "$T29/aiOS/aios.config.toml"
grep -q "is not a readable table" <<<"$(inst --target "$T29" --plan 2>&1)" \
  && ok "an unreadable config is said, not skipped silently" \
  || bad "an unreadable config is said, not skipped silently"

# ── 18. a conflict new to the manifest ───────────────────────
head1 "18. a CONFLICT new to the manifest records no hash, and a stale hash heals"
# The GCMS case (#22): the consumer wrote a file before chiron shipped one at that path. The
# upgrade that ships it finds it CONFLICT, and the manifest has no record of it yet. Its
# on-disk hash is the consumer's edit; recorded, the next upstream change reads it as
# "unchanged since install" and overwrites it.
FIX="$WORK/chiron-conflict-new"
mkdir -p "$FIX"
( cd "$CHIRON" && tar cf - --exclude=./.git --exclude=./.git/* . ) | ( cd "$FIX" && tar xf - )
python3 "$FIX/tools/chiron-release.py" --seed checkout --from "$CHIRON" >/dev/null \
  || bad "fixture could not record this checkout's hashes"
NEWF=aiOS/templates/client-note.template.md
printf '# shipped in %s\n' "$NEXT" > "$FIX/$NEWF"
printf '# Changelog\n\n## [%s] — selftest fixture\n' "$NEXT" > "$FIX/CHANGELOG.md"
python3 "$FIX/tools/chiron-release.py" --set "$NEXT" >/dev/null || bad "fixture release failed"
FX () { python3 "$FIX/tools/chiron-install.py" "$@"; }
mrec () {  # mrec <tree> <dest> <field>: a manifest entry's field, or "-" when absent
  python3 -c "import json,sys;e=json.load(open(sys.argv[1]+'/aiOS/.chiron-install.json'))['files'].get(sys.argv[2]);print('-' if e is None else e.get(sys.argv[3],'-'))" "$@"
}

T30=$(new_repo conflict-new)
inst --target "$T30" --apply --project-name "Own" >/dev/null
printf '# ours, written before chiron shipped one\n' > "$T30/$NEWF"
mine=$(shasum < "$T30/$NEWF")
check "fixture: the file is new to the manifest" "$(mrec "$T30" "$NEWF" src)" "-"
out=$(FX --target "$T30" --plan 2>&1)
check "the consumer's own file → CONFLICT" "$(sect "$out" CONFLICT "$NEWF")" "1"
FX --target "$T30" --apply >/dev/null 2>&1
check "the conflict is recorded"          "$(mrec "$T30" "$NEWF" src)"    "$NEWF"
check "…without the edited file's hash"   "$(mrec "$T30" "$NEWF" sha256)" "-"

printf '# shipped in %s, changed\n' "$NEXT2" > "$FIX/$NEWF"
printf '# Changelog\n\n## [%s] — selftest fixture\n' "$NEXT2" > "$FIX/CHANGELOG.md"
python3 "$FIX/tools/chiron-release.py" --set "$NEXT2" >/dev/null
out=$(FX --target "$T30" --plan 2>&1)
check "upstream changes it: still CONFLICT, never UPDATE" \
  "$(sect "$out" CONFLICT "$NEWF")$(sect "$out" UPDATE "$NEWF")" "10"
FX --target "$T30" --apply >/dev/null 2>&1
check "the local edit survives the upgrade" "$(shasum < "$T30/$NEWF")" "$mine"
before=$(snap "$T30")
FX --target "$T30" --apply >/dev/null 2>&1
check "a second apply changes no file"      "$(snap "$T30")" "$before"
check "…and still records no hash"          "$(mrec "$T30" "$NEWF" sha256)" "-"

# A file byte-identical to the payload whose recorded hash is stale — GCMS had two, and a
# conflict resolved by taking upstream is the same case with no hash at all. Left as they
# are, the next upstream change reads "edited since install": CONFLICT for good.
STALE=aiOS/tools/vault/research-capture.py
python3 - "$T30/aiOS/.chiron-install.json" "$STALE" <<'PY3'
import json, sys
p, k = sys.argv[1:]; m = json.load(open(p))
m["files"][k]["sha256"] = "0" * 64
json.dump(m, open(p, "w"), indent=2)
PY3
cp "$FIX/$NEWF" "$T30/$NEWF"                   # the conflict, resolved to upstream's
FX --target "$T30" --apply >/dev/null 2>&1
check "a stale hash is replaced by the payload's" \
  "$(mrec "$T30" "$STALE" sha256)" "$(shasum -a 256 < "$T30/$STALE" | cut -d' ' -f1)"
check "a resolved conflict gets the payload's hash" \
  "$(mrec "$T30" "$NEWF" sha256)" "$(shasum -a 256 < "$FIX/$NEWF" | cut -d' ' -f1)"
out=$(FX --target "$T30" --apply 2>&1); rc=$?
grep -q "Nothing to do" <<<"$out" && ok "healed: a second apply has nothing to do" \
                                  || bad "healed: a second apply has nothing to do"
check "healed: and exits 0" "$rc" "0"

# ── 19. running a tool leaves git status clean ───────────────
head1 "19. __pycache__ — every payload tree with Python ignores it, and a run leaves git clean"
# Structural: each installed tree holding a .py file ships a .gitignore with the rule —
# aiOS/ (modules install into it), hooks/, and every skill directory. A new skill with a
# script and no .gitignore fails here rather than in a consumer's `git status`.
missing=$(python3 - "$CHIRON" <<'PY19'
import pathlib, sys
root = pathlib.Path(sys.argv[1])
trees = [root / "aiOS", root / "hooks"] + [s.parent for s in (root / "skills").rglob("SKILL.md")]
for t in trees:
    if not any(p for p in t.rglob("*.py") if "__pycache__" not in p.parts):
        continue
    g = t / ".gitignore"
    if not g.is_file() or "__pycache__/" not in g.read_text().split():
        print(t.relative_to(root))
PY19
)
check "every payload tree with Python ships __pycache__/ in a .gitignore" "$missing" ""
# Behavioural: what the researcher's one command did in a live run (#43).
T40=$(new_repo pycache)
inst --target "$T40" --apply --project-name "Pycache" --base-branch main >/dev/null 2>&1
( cd "$T40" && git add -A && git commit -qm install )
( cd "$T40" && python3 aiOS/tools/vault/research-capture.py check docs/vault/atlas/concepts/open_item.md \
    && python3 -m unittest discover -s .claude/hooks/tests ) >/dev/null 2>&1
made=$(find "$T40" -name __pycache__ -type d -not -path '*/.git/*' | wc -l | tr -d ' ')
[ "$made" -gt 0 ] && ok "the tools wrote bytecode ($made __pycache__ folders)" \
                  || bad "the tools wrote bytecode (none found: this scenario tests nothing)"
# The global ignore file is switched off, as the installer's own check does: a developer
# whose ~/.config/git/ignore lists __pycache__/ would otherwise pass this with no .gitignore
# shipped at all.
check "and git status shows none of it" \
  "$(cd "$T40" && git -c core.excludesFile=/dev/null status --porcelain --untracked-files=all | grep -c __pycache__)" "0"

# ── 20. the installed hook tests pass in every vault layout ──
head1 "20. hook tests — the copies a consumer gets pass at docs/, a named vault and the repo root"
# The hook tests install with the hooks so a consumer can check their own copy. They once
# spelled the vault `docs/vault/`, so in a repo-root install 7 failed against a hook that
# was right: a red suite that tells a consumer their boundary is broken when it is not.
for layout in "" "--vault-root notes" "--at-repo-root"; do
  T41=$(new_repo "hooktests-${layout//[^a-z]/}")
  # shellcheck disable=SC2086
  inst --target "$T41" --apply --project-name "Hooks" --base-branch main $layout >/dev/null 2>&1
  ( cd "$T41" && python3 -m unittest discover -s .claude/hooks/tests ) >/dev/null 2>&1
  check "the installed hook tests pass (${layout:-default})" "$?" "0"
done

# ── 21. an unwired hook is reported, the documented entry wires all three ──
head1 "21. hook wiring — HOOKS lists what settings.json leaves unwired, and the docs' entry clears it"
# chiron never writes .claude/settings.json, so an installed scope hook can sit inert while
# the agents' runbooks call their boundary enforced (#42). The plan says so, and the entry
# the README and bootstrap-vault give must actually wire every hook it ships.
T42=$(new_repo hookwiring)
out=$(inst --target "$T42" --apply --project-name "Wire" --base-branch main 2>&1)
check "a fresh install lists all four hooks as unwired" "$(sect "$out" HOOKS 'not wired')" "4"
wiring=$(python3 - "$CHIRON" <<'PY21'
import json, pathlib, re, sys
root = pathlib.Path(sys.argv[1])
def entry(path, heading):
    text = (root / path).read_text(encoding="utf-8")
    return json.loads(re.search(heading + r".*?```json\n(.*?)```", text, re.S).group(1))
readme = entry("README.md", "### Wiring the hooks")
skill = entry("skills/knowledge/bootstrap-vault/SKILL.md", "### The hooks")
print("same" if readme == skill else "differ")
print(json.dumps(readme))
PY21
)
check "the README and the bootstrap-vault skill give the same entry" "$(head -1 <<<"$wiring")" "same"
mkdir -p "$T42/.claude" && tail -1 <<<"$wiring" > "$T42/.claude/settings.json"
out=$(inst --target "$T42" --plan 2>&1)
check "with the documented entry, nothing is listed" "$(grep -c '^HOOKS' <<<"$out")" "0"
check "and --json reports no unwired hook" \
  "$(inst --target "$T42" --plan --json | python3 -c 'import json,sys;print(len(json.load(sys.stdin)["unwiredHooks"]))')" "0"
tests=$(cd "$T42" && python3 -m unittest discover -s .claude/hooks/tests -v 2>&1)
check "the installed wiring tests run, and pass, for every scope hook" \
  "$(grep -c 'test_the_matcher_covers_every_tool_the_hook_polices .* ok$' <<<"$tests")" "3"
python3 - "$T42/.claude/settings.json" <<'PY21'
import json, sys
p = sys.argv[1]; d = json.load(open(p))
d["hooks"]["PreToolUse"][0]["matcher"] = "Bash|Write|NotebookEdit"
json.dump(d, open(p, "w"))
PY21
out=$(inst --target "$T42" --plan 2>&1)
check "a matcher without Edit is listed for every scope hook" "$(sect "$out" HOOKS 'missing Edit ')" "3"
tests=$(cd "$T42" && python3 -m unittest discover -s .claude/hooks/tests 2>&1)
check "and the installed wiring tests fail on it" "$(grep -c '^FAIL: test_the_matcher_covers' <<<"$tests")" "3"

# Edits the wired settings in place: `jset <file> <python expression over d>`.
jset () { python3 - "$1" "$2" <<'PY21'
import json, sys
p, expr = sys.argv[1:]; d = json.load(open(p)); exec(expr); json.dump(d, open(p, "w"))
PY21
}
S42="$T42/.claude/settings.json"; L42="$T42/.claude/settings.local.json"
# Matchers as Claude Code reads them: a comma list is exact names, anything else a regex.
tail -1 <<<"$wiring" > "$S42"
jset "$S42" 'd["hooks"]["PreToolUse"][0]["matcher"] = "Bash, Write, Edit, NotebookEdit"'
check "a comma-list matcher wires them" "$(inst --target "$T42" --plan 2>&1 | grep -c '^HOOKS')" "0"
check "and the installed wiring tests agree" \
  "$(cd "$T42" && python3 -m unittest discover -s .claude/hooks/tests >/dev/null 2>&1; echo $?)" "0"
jset "$S42" 'd["hooks"]["PreToolUse"][0]["matcher"] = ".*"'
check "a regex matcher wires them" "$(inst --target "$T42" --plan 2>&1 | grep -c '^HOOKS')" "0"
check "and the installed wiring tests agree" \
  "$(cd "$T42" && python3 -m unittest discover -s .claude/hooks/tests >/dev/null 2>&1; echo $?)" "0"
jset "$S42" 'd["hooks"]["PreToolUse"][0]["matcher"] = "Bash|Write|Edit$|Notebook"'
check "a regex matcher is searched, not anchored" "$(inst --target "$T42" --plan 2>&1 | grep -c '^HOOKS')" "0"
check "and the installed wiring tests agree" \
  "$(cd "$T42" && python3 -m unittest discover -s .claude/hooks/tests >/dev/null 2>&1; echo $?)" "0"
jset "$S42" 'd["hooks"]["SessionStart"][0]["matcher"] = "resume"'
check "a session hook that never fires at startup is listed" \
  "$(sect "$(inst --target "$T42" --plan 2>&1)" HOOKS 'missing startup')" "1"
# One machine's settings bound one machine.
tail -1 <<<"$wiring" > "$S42"
python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); json.dump({"hooks": {"SessionStart": d["hooks"].pop("SessionStart")}}, open(sys.argv[2], "w")); json.dump(d, open(sys.argv[1], "w"))' "$S42" "$L42"
check "a hook wired only in settings.local.json is listed as local only" \
  "$(sect "$(inst --target "$T42" --plan 2>&1)" HOOKS 'local only')" "1"
rm -f "$L42"
# A settings file chiron cannot read is reported, never a crash: it is the consumer's file.
for bad in 'not json' '[]' '{"hooks": ["x"]}' '{"hooks": "x"}' \
           '{"hooks": {"PreToolUse": [{"matcher": "*", "hooks": 5}]}}' \
           '{"hooks": {"PreToolUse": {"matcher": "*"}}}' '{"hooks": {"PreToolUse": [{"matcher": 7, "hooks": [{"command": "researcher-scope.py"}]}]}}'; do
  printf '%s' "$bad" > "$S42"
  out=$(inst --target "$T42" --plan 2>&1); rc=$?
  check "settings $bad: the plan still runs (exit 0)" "$rc" "0"
  grep -q Traceback <<<"$out" && bad "settings $bad: no traceback" || ok "settings $bad: no traceback"
done
python3 -c 'import sys; open(sys.argv[1], "w").write("[" * 200000 + "]" * 200000)' "$S42"
out=$(inst --target "$T42" --plan 2>&1); rc=$?
check "settings nested 200000 deep: the plan still runs (exit 0)" "$rc" "0"
grep -q Traceback <<<"$out" && bad "settings nested 200000 deep: no traceback" \
                            || ok "settings nested 200000 deep: no traceback"
for bad in 'not json' '[]'; do
  printf '%s' "$bad" > "$S42"
  check "settings $bad is named as not a JSON object" \
    "$(inst --target "$T42" --plan 2>&1 | grep -c 'not readable as a JSON object, so read as wiring nothing: .claude/settings.json')" "1"
done
# A hook moved with --map is found where it sits, and wiring it there clears the list.
T43=$(new_repo hookwiring-map)
out=$(inst --target "$T43" --apply --project-name "Map" --base-branch main --map hooks=.claude/myhooks 2>&1)
check "a --map'ped hook is listed at its new path" \
  "$(sect "$out" HOOKS '.claude/myhooks/researcher-scope.py')" "1"
# A later run has no ADD to go by: the hook is found through the manifest's record of it.
check "a later plan still finds it there" \
  "$(sect "$(inst --target "$T43" --plan 2>&1)" HOOKS '.claude/myhooks/researcher-scope.py')" "1"
mkdir -p "$T43/.claude" && tail -1 <<<"$wiring" | sed 's#/.claude/hooks/#/.claude/myhooks/#g' > "$T43/.claude/settings.json"
check "wired at that path, nothing is listed" "$(inst --target "$T43" --plan 2>&1 | grep -c '^HOOKS')" "0"

# ── 22. the config and the manifest survive any content ─────
head1 "22. aios.config.toml and the manifest — whatever they hold, a run finishes and says so"
# Both sit in the consumer's repo and can hold anything. A file nested past the parser's
# stack raised RecursionError past the readers' catch, and a manifest of the wrong shape
# raised KeyError on a field access: every plan, apply and verify ended in a traceback
# (#48). Exit 1 stays what it means — the plan needs a human — never a crash.
T48=$(new_repo unreadable)
inst --target "$T48" --apply --project-name "Odd" --base-branch main >/dev/null 2>&1
( cd "$T48" && git add -A && git commit -qm install )
deep48 () { python3 -c 'import sys; open(sys.argv[1], "w").write("[" * 200000 + "]" * 200000)' "$1"; }
for file in aiOS/aios.config.toml aiOS/.chiron-install.json; do
  cp "$T48/$file" "$WORK/keep48"
  for shape in deep '[]' 'not json' '{"files": 5}'; do
    for run in --plan --apply; do
      if [ "$shape" = deep ]; then deep48 "$T48/$file"; else printf '%s' "$shape" > "$T48/$file"; fi
      out=$(inst --target "$T48" $run 2>&1); rc=$?
      tb=$(grep -c Traceback <<<"$out")
      check "$file holding $shape: $run ends without a traceback" "$tb" "0"
      [ "$rc" -le 1 ] && ok "$file holding $shape: $run exits 0 or 1 (got $rc)" \
                      || bad "$file holding $shape: $run exits 0 or 1 (got $rc)"
      case "$file" in
        *config*) check "$file holding $shape: $run names it" \
                    "$(grep -c 'aios.config is not a readable table' <<<"$out")" "1" ;;
        *)        [ "$run" = --plan ] && check "$file holding $shape: $run names it" \
                    "$(grep -c 'is not a manifest this chiron can read' <<<"$out")" "1" ;;
      esac
      cp "$WORK/keep48" "$T48/$file"
    done
  done
done
# Refused only where nothing sound is left: a vault outside the repo would be written to.
m48 () { python3 - "$T48/aiOS/.chiron-install.json" "$1" <<'PY22'
import json, sys
p, expr = sys.argv[1:]; d = json.load(open(p)); exec(expr); json.dump(d, open(p, "w"))
PY22
}
for root in '""' '"/tmp/x"' '"../x"'; do
  m48 "d['vaultRoot'] = $root"
  out=$(inst --target "$T48" --plan --json 2>&1)
  check "a vaultRoot of $root is refused" "$(grep -c 'is not a manifest this chiron can read' <<<"$out")" "1"
  check "and nothing is planned outside the repo" \
    "$(sed -n '/^{/,$p' <<<"$out" | python3 -c 'import json,sys;print(sum(a["dest"].startswith(("/","..")) for a in json.load(sys.stdin)["actions"]))')" "0"
  git -C "$T48" checkout -q -- aiOS/.chiron-install.json
done
# Untidy is cleaned and read, never refused: main read these as a sound manifest.
for edit in 'd["upgradedAt"] = None' 'd["files"][next(iter(d["files"]))]["shipped"] = 3' \
            'd["files"][next(iter(d["files"]))]["installedAs"] = 5'; do
  m48 "$edit"
  out=$(inst --target "$T48" --plan 2>&1)
  check "a manifest with $edit is still read as it was" \
    "$(grep -c 'is not a manifest\|mode: adopt' <<<"$out")" "0"
  git -C "$T48" checkout -q -- aiOS/.chiron-install.json
done
m48 'd["files"][next(k for k in d["files"] if k.endswith("researcher-scope.py"))]["installedAs"] = "../../outside.md"'
check "an installedAs outside the repo is not followed" \
  "$(inst --target "$T48" --plan --json 2>/dev/null | grep -c 'outside.md')" "0"
git -C "$T48" checkout -q -- aiOS/.chiron-install.json
# A record field nested past json.dumps's stack is dropped on read, so the re-write holds.
python3 - "$T48/aiOS/.chiron-install.json" <<'PY22'
import json, sys
p = sys.argv[1]; d = json.load(open(p)); k = next(iter(d["files"]))
s = json.dumps(d).replace('"files": {"%s": {' % k,
                          '"files": {"%s": {"note": %s, ' % (k, "[" * 118000 + "]" * 118000), 1)
open(p, "w").write(s)
PY22
out=$(inst --target "$T48" --apply 2>&1)
check "a record nested too deep to re-write: --apply ends without a traceback" "$(grep -c Traceback <<<"$out")" "0"
check "and writes a manifest that reads back" \
  "$(python3 -c 'import json,sys;json.load(open(sys.argv[1]));print(1)' "$T48/aiOS/.chiron-install.json" 2>/dev/null)" "1"
git -C "$T48" checkout -q -- aiOS/.chiron-install.json
check "and a sound manifest is still read as it was" \
  "$(inst --target "$T48" --plan 2>&1 | grep -c 'is not a manifest\|mode: adopt')" "0"
# Paths the filesystem refuses, and a string read as a boolean: each ended a run, or
# moved the vault, while passing a check that read only the path's text.
for edit in 'd["files"][next(iter(d["files"]))]["installedAs"] = "."' \
            'd["files"][next(iter(d["files"]))]["installedAs"] = "aiOS"' \
            'd["vaultRoot"] = "do\0cs"'; do
  for run in --plan --apply; do
    m48 "$edit"
    out=$(inst --target "$T48" $run 2>&1)
    check "a manifest with $edit: $run ends without a traceback" "$(grep -c Traceback <<<"$out")" "0"
    git -C "$T48" checkout -q -- . && git -C "$T48" clean -qfd
  done
done
m48 'd["vaultAtRepoRoot"] = "false"'
out=$(inst --target "$T48" --apply 2>&1)
check "vaultAtRepoRoot \"false\" leaves the vault where it is" \
  "$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["vaultRoot"])' "$T48/aiOS/.chiron-install.json")" "docs"
check "and adds no vault at the repo root" "$([ -e "$T48/vault" ] && echo 1 || echo 0)" "0"
git -C "$T48" checkout -q -- . && git -C "$T48" clean -qfd
# TOML has dates and times, which JSON never did: a value of the wrong type is said, not a
# traceback.
cp "$T48/aiOS/aios.config.toml" "$WORK/keep48t"
python3 - "$T48/aiOS/aios.config.toml" <<'PY22'
import re, sys
p = sys.argv[1]; t = open(p).read()
open(p, "w").write(re.sub(r'(?m)^baseBranch = .*$', 'baseBranch = 2026-01-01', t, count=1))
PY22
for run in --plan --apply; do
  out=$(inst --target "$T48" $run 2>&1)
  check "a date for baseBranch: $run ends without a traceback, and says so" \
    "$(grep -c Traceback <<<"$out"; grep -c 'sets baseBranch to "2026-01-01"' <<<"$out")" "$(printf '0\n1')"
done
cp "$WORK/keep48t" "$T48/aiOS/aios.config.toml"
# Paths whose text passes every check and the filesystem still refuses: a file standing
# where a folder must go, a name past the limit. No check of the text predicts them all, so
# --apply itself catches the refusal: listed as NOT WRITTEN, exit 1, and a manifest that
# still reads back — never a traceback with half the files written and none recorded.
long48=$(printf 'x%.0s' $(seq 300))
SCOPE48='next(k for k in d["files"] if k.endswith("researcher-scope.py"))'
for edit in 'd["vaultRoot"] = "aiOS/aios.config.toml"' "d[\"vaultRoot\"] = \"$long48\"" \
            "d[\"files\"][$SCOPE48][\"installedAs\"] = \"aiOS/aios.config.toml/x.py\"" \
            "d[\"files\"][$SCOPE48][\"installedAs\"] = \"$long48\""; do
  label="${edit:0:60}"
  m48 "$edit"
  out=$(inst --target "$T48" --apply 2>&1); rc=$?
  check "a manifest with ${label}…: --apply ends without a traceback" "$(grep -c Traceback <<<"$out")" "0"
  case "$edit" in
    *vaultRoot*) check "and exits 1, a human needed" "$rc" "1"
                 check "and lists what was not written" "$(grep -c '^NOT WRITTEN' <<<"$out")" "1" ;;
    # Nothing is at the bad name and the file is at the name chiron ships, so the record
    # is read as a file moved back: nothing to write, and the bad name is forgotten.
    *)           check "and finds the file at its shipped name, nothing to do" "$rc" "0"
                 check "and forgets the bad name" \
                   "$(grep -c 'installedAs' "$T48/aiOS/.chiron-install.json")" "0" ;;
  esac
  check "and writes a manifest that reads back" \
    "$(python3 -c 'import json,sys;json.load(open(sys.argv[1]));print(1)' "$T48/aiOS/.chiron-install.json" 2>/dev/null)" "1"
  git -C "$T48" checkout -q -- . && git -C "$T48" clean -qfd
done
# A refused write is reason enough for exit 1 on its own: a run with nothing else to say
# must not report success over a folder it could not make.
rm -rf "$T48/aiOS/tools/vault/local"; printf 'x' > "$T48/aiOS/tools/vault/local"
out=$(inst --target "$T48" --apply 2>&1); rc=$?
check "a scaffold folder the filesystem refuses is listed as NOT WRITTEN" \
  "$(sect "$out" NOT 'aiOS/tools/vault/local')" "1"
check "and that alone exits 1" "$rc" "1"
rm -f "$T48/aiOS/tools/vault/local"
# The manifest itself refused: said, exit 1, never a traceback.
mv "$T48/aiOS/.chiron-install.json" "$WORK/keep48m"; mkdir "$T48/aiOS/.chiron-install.json"
out=$(inst --target "$T48" --apply 2>&1); rc=$?
check "a manifest path the filesystem refuses: no traceback" "$(grep -c Traceback <<<"$out")" "0"
check "and it is said" "$(grep -c '^✗ manifest not written' <<<"$out")" "1"
check "and exits 1" "$rc" "1"
rmdir "$T48/aiOS/.chiron-install.json"; mv "$WORK/keep48m" "$T48/aiOS/.chiron-install.json"
git -C "$T48" checkout -q -- . && git -C "$T48" clean -qfd
# A refused migration rename stops the apply. Migrations are chosen by version, so a run
# that went on would stamp the new one and never offer the rename again: the re-run the
# report asks for would add a fresh copy and say "Nothing to do", the consumer's edited
# file stranded at its old path.
T50=$(new_repo refused-rename)
mkdir -p "$T50/docs/aiOS/scripts" "$T50/docs/aiOS/agents" "$T50/docs/ideaVerse"
cp "$CHIRON/aiOS/tools/vault/note-review.py" "$T50/docs/aiOS/scripts/note-review.py"
cp "$CHIRON/aiOS/runbooks/librarian.runbook.md" "$T50/docs/aiOS/agents/librarian.md"  # lands
printf '\n# MY 1.x EDIT\n' >> "$T50/docs/aiOS/scripts/note-review.py"
mine50=$(shasum < "$T50/docs/aiOS/scripts/note-review.py")
cat > "$T50/docs/aiOS/.chiron-install.json" <<JSON
{"chironVersion": "1.1.1", "installedAt": "2026-09-16", "upgradedAt": "2026-09-16",
 "vaultRoot": "docs", "vaultAtRepoRoot": false,
 "tokens": {"PROJECT_NAME": "Legacy", "BRIEFING_NOTE": "project-brief"}, "files": {}}
JSON
mkdir -p "$T50/aiOS"; printf 'x' > "$T50/aiOS/tools"     # where the renames must go
out=$(inst --target "$T50" --apply 2>&1); rc=$?
check "a refused rename: no traceback" "$(grep -c Traceback <<<"$out")" "0"
check "and it is listed as NOT WRITTEN" \
  "$(sect "$out" NOT 'docs/aiOS/scripts/note-review.py → ')" "1"
check "and exits 1" "$rc" "1"
check "the renames that landed before it are named (#50)" \
  "$(sect "$out" RENAMED 'docs/aiOS/agents/librarian.md → aiOS/runbooks/librarian.runbook.md')" "1"
check "and are on disk as named" "$([ -f "$T50/aiOS/runbooks/librarian.runbook.md" ] && echo 1 || echo 0)" "1"
check "and only those: nothing refused or skipped is named as done" "$(sect "$out" RENAMED ' → ')" "1"
check "and nothing past the renames is written: the old manifest stands" \
  "$([ -e "$T50/aiOS/.chiron-install.json" ] && echo 1 || echo 0)$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["chironVersion"])' "$T50/docs/aiOS/.chiron-install.json")" "01.1.1"
rm -f "$T50/aiOS/tools"
out=$(inst --target "$T50" --apply 2>&1)
check "a run that is not stopped has no RENAMED section" "$(grep -c '^RENAMED' <<<"$out")" "0"
check "cleared and re-run, the edited file is moved, not replaced" \
  "$(shasum < "$T50/aiOS/tools/vault/note-review.py" 2>/dev/null)" "$mine50"
check "and nothing is left at the old path" \
  "$([ -e "$T50/docs/aiOS/scripts/note-review.py" ] && echo 1 || echo 0)" "0"
check "and the next plan keeps the edit a CONFLICT, nothing else to do" \
  "$(inst --target "$T50" --plan 2>&1 | grep -E '^[A-Z]+ +\(' | grep -vc '^HOOKS')$(sect "$(inst --target "$T50" --plan 2>&1)" CONFLICT 'aiOS/tools/vault/note-review.py')" "11"
# A refused directory move stops the apply too. Going on wrote the payload's UPDATE into a
# half-made destination and stamped the version, and the next run was BLOCKED: two folders
# holding files, for the user to merge by hand.
T51=$(new_repo refused-move)
inst --target "$T51" --apply --project-name "Moved" --base-branch main >/dev/null 2>&1
mv "$T51/aiOS/tools/vault" "$T51/aiOS/tools/ideaVerse"
mv "$T51/docs/vault" "$T51/docs/ideaVerse"                  # a move that lands
printf 'print("mine")\n' > "$T51/aiOS/tools/ideaVerse/local/mine.py"
printf '# an older shipped copy\n' > "$T51/aiOS/tools/ideaVerse/vault-report.py"
python3 - "$T51/aiOS/.chiron-install.json" <<'PY22'
import hashlib, json, sys
p = sys.argv[1]; m = json.load(open(p)); m["chironVersion"] = "2.0.0"
m["files"] = {k.replace("aiOS/tools/vault/", "aiOS/tools/ideaVerse/", 1).replace("docs/vault/", "docs/ideaVerse/", 1): v
              for k, v in m["files"].items()}
m["files"]["aiOS/tools/ideaVerse/vault-report.py"]["sha256"] = hashlib.sha256(b"# an older shipped copy\n").hexdigest()
json.dump(m, open(p, "w"), indent=2)
PY22
check "fixture: the plan moves the folder and updates a file inside it" \
  "$(inst --target "$T51" --plan 2>&1 | grep -c '^MOVE\|^  aiOS/tools/vault/vault-report.py')" "2"
# The refusal leaves the destination's parent writable, so that an apply which went on would
# land the UPDATE in the destination and leave both folders holding files (#51). An empty
# destination is cleared before the move, and here it holds a folder that cannot be emptied:
# portable, since it is only a permission bit, where a flag on the source would be macOS-only.
mkdir -p "$T51/aiOS/tools/vault/stuck/inner"
chmod 555 "$T51/aiOS/tools/vault/stuck"
out=$(inst --target "$T51" --apply 2>&1); rc=$?
chmod 755 "$T51/aiOS/tools/vault/stuck"
check "a refused move: no traceback" "$(grep -c Traceback <<<"$out")" "0"
check "and it stops, exit 1" "$(grep -c '^✗ stopped' <<<"$out")$rc" "11"
check "the move that landed before it is named under MOVE, the refused one under NOT WRITTEN (#50)" \
  "$(sect "$out" MOVE 'docs/vault')$(sect "$out" MOVE 'aiOS/tools/vault')$(sect "$out" NOT 'aiOS/tools/vault')" "101"
check "and it is on disk as named" "$([ -d "$T51/docs/vault" ] && [ ! -e "$T51/docs/ideaVerse" ] && echo 1 || echo 0)" "1"
check "and nothing is written into the destination, nor the version stamped" \
  "$(find "$T51/aiOS/tools/vault" -type f 2>/dev/null | wc -l | tr -d ' ')$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["chironVersion"])' "$T51/aiOS/.chiron-install.json")" "02.0.0"
inst --target "$T51" --apply >/dev/null 2>&1
check "cleared and re-run, the folder moves with the consumer's own script" \
  "$(cat "$T51/aiOS/tools/vault/local/mine.py" 2>/dev/null)" 'print("mine")'
check "and the next plan is not BLOCKED" "$(inst --target "$T51" --plan 2>&1 | grep -c '^BLOCKED')" "0"
# What is refused when read is refused when asked for: the installer never writes a
# manifest it would then refuse.
T49=$(new_repo outside)
inst --target "$T49" --plan --vault-root ../shared >/dev/null 2>&1
check "--vault-root outside the repo is refused (exit 2)" "$?" "2"
inst --target "$T49" --plan --map aiOS/tools/vault=../ext >/dev/null 2>&1
check "--map outside the repo is refused (exit 2)" "$?" "2"
inst --target "$T49" --plan --map aiOS/tools/vault= >/dev/null 2>&1
check "--map with no destination is refused (exit 2)" "$?" "2"
inst --target "$T49" --plan --map hooks=.claude/myhooks >/dev/null 2>&1
check "--map inside the repo is still taken" "$?" "0"

# ── 23. the severity rules are merged by rule ───────────────
head1 "23. severity rules — a new rule is added on upgrade, and nothing of the vault's is touched"
# The rule list is a seed, so it used to come up as REVIEW and gain nothing until someone
# merged it by hand (#52). A rule new to the vault is now appended; the vault's own floors,
# its own rules and a rule it deleted stay as they are.
# A vault installed before the manifest recorded which rules it was given: the record is
# dropped, so the history alone decides, as it does for every vault upgraded from 3.1.0.
# It says 3.1.0, as such a vault's manifest does. Left at this checkout's VERSION, it
# reads once that VERSION is released as a vault that was shipped the new rule and
# deleted it, and every check below inverts on the release commit.
norec23 () { python3 - "$1/aiOS/.chiron-install.json" <<'PY23'
import json, sys
p = sys.argv[1]; m = json.load(open(p))
m["files"]["aiOS/runbooks/inspector/severity-rules.toml"].pop("rules", None)
m["chironVersion"] = "3.1.0"
json.dump(m, open(p, "w"), indent=2)
PY23
}
T52=$(new_repo rules-merge)
inst --target "$T52" --apply --project-name "Rules" --base-branch main >/dev/null 2>&1
R52="$T52/aiOS/runbooks/inspector/severity-rules.toml"
check "an install records the rules it gave the vault" \
  "$(python3 -c 'import json,sys;print("resource-lifetime" in json.load(open(sys.argv[1]))["files"]["aiOS/runbooks/inspector/severity-rules.toml"]["rules"])' "$T52/aiOS/.chiron-install.json")" "True"
norec23 "$T52"
# The seed as 3.0.0–3.1.0 shipped it: today's, without the rule this release adds.
python3 - "$CHIRON/seeds/inspector-severity-rules.toml" "$R52" <<'PY23'
import re, sys
src, dst = sys.argv[1:]
text = open(src).read()
text = re.sub(r"\[resource-lifetime\]\n(?:[^\[\n].*\n)*\n", "", text)
text = re.sub(r'(\[naming\]\nlevel = )"medium"', r'\1"high"', text)        # the vault's own floor
open(dst, "w").write(text + '\n[my-rule]\nlevel = "low"\ncovers = "ours"\nwhy = "ours"\n')
PY23
grep -q '^\[resource-lifetime\]' "$R52" && bad "fixture: the 3.1.0 list lacks the new rule" \
                                       || ok "fixture: the 3.1.0 list lacks the new rule"
out=$(inst --target "$T52" --plan 2>&1)
check "the plan adds the new rule, as a MERGE" \
  "$(sect "$out" MERGE 'severity-rules.toml  — adds rule(s) resource-lifetime')" "1"
check "and does not send the file to REVIEW" "$(sect "$out" REVIEW 'severity-rules.toml')" "0"
inst --target "$T52" --apply >/dev/null 2>&1
rules52 () { python3 -c 'import sys,tomllib;d=tomllib.load(open(sys.argv[1],"rb"));print(sys.argv[2] in d, d.get("naming",{}).get("level"), "my-rule" in d)' "$R52" "$1"; }
check "after --apply the rule is there, the vault's floor and own rule kept" \
  "$(rules52 resource-lifetime)" "True high True"
check "and the vault's grader now takes a finding under it" \
  "$(cd "$T52" && python3 -c 'import sys;sys.path.insert(0,"aiOS/tools");from aios.inspector import grading;print(grading.load_rules()["resource-lifetime"]["ceiling"])')" "medium"
check "a second plan says nothing about the file" \
  "$(inst --target "$T52" --plan 2>&1 | grep -c 'severity-rules.toml')" "0"
check "and records it as given" \
  "$(python3 -c 'import json,sys;print("resource-lifetime" in json.load(open(sys.argv[1]))["files"]["aiOS/runbooks/inspector/severity-rules.toml"]["rules"])' "$T52/aiOS/.chiron-install.json")" "True"
# A rule the vault deleted was shipped to it, so it is never added back.
python3 - "$R52" <<'PY23'
import re, sys
p = sys.argv[1]; t = open(p).read()
open(p, "w").write(re.sub(r"\[naming\]\n(?:[^\[\n].*\n)*\n", "", t))
PY23
check "a rule the vault deleted is not added back" \
  "$(inst --target "$T52" --plan 2>&1 | grep -c 'severity-rules.toml')" "0"
# The new rule, deleted after it was given: never added back, though no release lists it.
python3 - "$R52" <<'PY23'
import re, sys
p = sys.argv[1]; t = open(p).read()
open(p, "w").write(re.sub(r"\n\[resource-lifetime\]\n(?:[^\[\n].*\n)*", "\n", t))
PY23
check "a rule given by an unreleased checkout, then deleted, is not added back" \
  "$(inst --target "$T52" --plan 2>&1 | grep -c 'severity-rules.toml')" "0"
# What TOML holds and JSON does not, or a key no table: read as TOML reads them.
git -C "$T52" show HEAD:aiOS/runbooks/inspector/severity-rules.toml > "$R52" 2>/dev/null || true
T55=$(new_repo rules-toml)
inst --target "$T55" --apply --project-name "Toml" --base-branch main >/dev/null 2>&1
norec23 "$T55"
R55="$T55/aiOS/runbooks/inspector/severity-rules.toml"
python3 - "$R55" <<'PY23'
import re, sys
p = sys.argv[1]; t = open(p).read()
t = re.sub(r"\[resource-lifetime\]\n(?:[^\[\n].*\n)*\n", "", t)
open(p, "w").write(t.replace("[naming]\n", "[naming]\ntuned = 2026-11-30\n", 1))
PY23
out=$(inst --target "$T55" --apply 2>&1)
check "a TOML date in a rule: no traceback" "$(grep -c Traceback <<<"$out")" "0"
check "and the new rule is still added" "$(sect "$out" MERGE 'adds rule(s) resource-lifetime')" "1"
python3 - "$R55" <<'PY23'
import re, sys
p = sys.argv[1]; t = open(p).read()
t = re.sub(r"\n\[resource-lifetime\]\n(?:[^\[\n].*\n)*", "\n", t)
open(p, "w").write('resource-lifetime = "off"\n' + t)
PY23
norec23 "$T55"
out=$(inst --target "$T55" --apply 2>&1)
check "a plain key with the rule's name is the rule: no MERGE, no REVIEW" \
  "$(sect "$out" MERGE 'severity-rules.toml')$(sect "$out" REVIEW 'severity-rules.toml')" "00"
check "and the list still parses" \
  "$(python3 -c 'import sys,tomllib;tomllib.load(open(sys.argv[1],"rb"));print(1)' "$R55" 2>/dev/null)" "1"
# A merge the filesystem refuses gives nothing, so the rule is offered again once cleared.
git -C "$T52" show HEAD:aiOS/runbooks/inspector/severity-rules.toml > "$R52" 2>/dev/null || true
python3 - "$R52" <<'PY23'
import re, sys
p = sys.argv[1]; t = open(p).read()
open(p, "w").write(re.sub(r"\n\[resource-lifetime\]\n(?:[^\[\n].*\n)*", "\n", t))
PY23
norec23 "$T52"
chmod 444 "$R52"
out=$(inst --target "$T52" --apply 2>&1); rc=$?
chmod 644 "$R52"
check "a refused rule merge is NOT WRITTEN, exit 1" "$(sect "$out" NOT 'severity-rules.toml')$rc" "11"
check "and the rule is offered again once cleared" \
  "$(sect "$(inst --target "$T52" --plan 2>&1)" MERGE 'adds rule(s) resource-lifetime')" "1"
# A list installed under another name keeps that name, and its record, through a merge.
T56=$(new_repo rules-map)
inst --target "$T56" --apply --project-name "Map" --base-branch main \
     --map seeds/inspector-severity-rules.toml=aiOS/runbooks/inspector/team-rules.toml >/dev/null 2>&1
python3 - "$T56/aiOS/runbooks/inspector/team-rules.toml" <<'PY23'
import re, sys
p = sys.argv[1]; t = open(p).read()
open(p, "w").write(re.sub(r"\[resource-lifetime\]\n(?:[^\[\n].*\n)*\n", "", t))
PY23
norec23 "$T56"
inst --target "$T56" --apply >/dev/null 2>&1
check "a merge into a --map'd list keeps its name and records its rules" \
  "$(python3 -c 'import json,sys;r=json.load(open(sys.argv[1]))["files"]["aiOS/runbooks/inspector/severity-rules.toml"];print(r.get("installedAs"), "resource-lifetime" in r.get("rules", []))' "$T56/aiOS/.chiron-install.json")" \
  "aiOS/runbooks/inspector/team-rules.toml True"
out=$(inst --target "$T56" --plan 2>&1)
check "and the next plan has nothing to say about it" "$(grep -c 'rules.toml' <<<"$out")" "0"
# A list that does not parse is never written into: REVIEW, said why.
printf '[broken\n' > "$R52"
out=$(inst --target "$T52" --apply 2>&1)
check "an unreadable list: no traceback" "$(grep -c Traceback <<<"$out")" "0"
check "and it is a REVIEW that says why" "$(sect "$out" REVIEW 'not readable as TOML')" "1"
check "and it is left as it was" "$(cat "$R52")" "[broken"

# A rule chiron changes later: a REVIEW where the vault kept chiron's wording, silence
# where it tuned the rule itself. The vault's copy is never rewritten either way.
RFIX="$WORK/chiron-rules-next"; mkdir -p "$RFIX"
( cd "$CHIRON" && tar cf - --exclude=./.git --exclude=./.git/* . ) | ( cd "$RFIX" && tar xf - )
python3 - "$RFIX/seeds/inspector-severity-rules.toml" <<'PY23'
import re, sys
p = sys.argv[1]; t = open(p).read()
open(p, "w").write(re.sub(r'(\[pr-title-format\]\nlevel = )"medium"', r'\1"high"', t))
PY23
printf '# Changelog\n\n## [%s] — selftest fixture\n' "$NEXT" > "$RFIX/CHANGELOG.md"
python3 "$RFIX/tools/chiron-release.py" --set "$NEXT" >/dev/null || bad "rules fixture release failed"
check "a release records the seed's rules, and --check verifies them" \
  "$(python3 -c 'import json,sys;h=json.load(open(sys.argv[1]));print(sys.argv[2] in h["seeds/inspector-severity-rules.toml"])' "$RFIX/.chiron-seed-rules.json" "$NEXT")$(python3 "$RFIX/tools/chiron-release.py" --check >/dev/null 2>&1; echo $?)" "True0"
# Once released, the new rule is in the history too — at the new version, which a vault
# on the old one never had. A 3.1.0 vault (its list without the rule, no record) gets it;
# one that was given it and deleted it does not.
T54=$(new_repo rules-after-release)
inst --target "$T54" --apply --project-name "After" --base-branch main >/dev/null 2>&1
python3 - "$T54/aiOS/runbooks/inspector/severity-rules.toml" <<'PY23'
import re, sys
p = sys.argv[1]; t = open(p).read()
open(p, "w").write(re.sub(r"\[resource-lifetime\]\n(?:[^\[\n].*\n)*\n", "", t))
PY23
check "after the release, a vault given it and then deleting it does not get it back" \
  "$(python3 "$RFIX/tools/chiron-install.py" --target "$T54" --plan 2>&1 | grep -c 'resource-lifetime')" "0"
norec23 "$T54"
check "after the release, a vault on the old version still gets the new rule" \
  "$(sect "$(python3 "$RFIX/tools/chiron-install.py" --target "$T54" --plan 2>&1)" MERGE 'adds rule(s) resource-lifetime')" "1"
# On adopt there is no version and no record: a released rule the list lacks may be one
# the team deleted, so it is named for review, never added — once.
rm -f "$T54/aiOS/.chiron-install.json"
out=$(python3 "$RFIX/tools/chiron-install.py" --target "$T54" --apply 2>&1)
check "on adopt, a released rule the list lacks is a REVIEW naming it" \
  "$(sect "$out" REVIEW 'lacks rule(s) resource-lifetime')" "1"
check "and is not added" "$(grep -c '^\[resource-lifetime\]' "$T54/aiOS/runbooks/inspector/severity-rules.toml")" "0"
check "and the next run takes that as the team's choice" \
  "$(python3 "$RFIX/tools/chiron-install.py" --target "$T54" --plan 2>&1 | grep -c 'resource-lifetime')" "0"
T53=$(new_repo rules-upstream)
inst --target "$T53" --apply --project-name "Up" --base-branch main >/dev/null 2>&1
before=$(cat "$T53/aiOS/runbooks/inspector/severity-rules.toml")
out=$(python3 "$RFIX/tools/chiron-install.py" --target "$T53" --apply 2>&1)
check "a rule chiron changed that the vault never edited is a REVIEW, named" \
  "$(sect "$out" REVIEW 'upstream changed rule(s) pr-title-format')" "1"
check "and the vault's copy is not rewritten" \
  "$(cat "$T53/aiOS/runbooks/inspector/severity-rules.toml")" "$before"
sed -i.bak '/^\[pr-title-format\]/,/^why/ s/^level = "medium"/level = "low"/' "$T53/aiOS/runbooks/inspector/severity-rules.toml"
check "a rule the vault tuned itself is left unmentioned" \
  "$(python3 "$RFIX/tools/chiron-install.py" --target "$T53" --plan 2>&1 | grep -c 'severity-rules.toml')" "0"
# A merge the filesystem refuses on the upgrade to a release still stamps the manifest
# with that release, whose history lists the rule. The rule is kept as owed (`pending`),
# so it is offered again rather than read as one the team deleted. Through the real
# refusal, against a released fixture, so it holds at any VERSION.
T60=$(new_repo rules-refused-on-release)
inst --target "$T60" --apply --project-name "Owed" --base-branch main >/dev/null 2>&1
norec23 "$T60"
R60="$T60/aiOS/runbooks/inspector/severity-rules.toml"
python3 - "$R60" <<'PY23'
import re, sys
p = sys.argv[1]; t = open(p).read()
open(p, "w").write(re.sub(r"\[resource-lifetime\]\n(?:[^\[\n].*\n)*\n", "", t))
PY23
chmod 444 "$R60"
python3 "$RFIX/tools/chiron-install.py" --target "$T60" --apply >/dev/null 2>&1
chmod 644 "$R60"
check "a merge refused on the release: the manifest is at that release, the rule owed" \
  "$(python3 -c 'import json,sys;m=json.load(open(sys.argv[1]));r=m["files"]["aiOS/runbooks/inspector/severity-rules.toml"];print(m["chironVersion"], r.get("pending"))' "$T60/aiOS/.chiron-install.json")" \
  "$NEXT ['resource-lifetime']"
check "and the next run offers it again" \
  "$(sect "$(python3 "$RFIX/tools/chiron-install.py" --target "$T60" --plan 2>&1)" MERGE 'adds rule(s) resource-lifetime')" "1"
python3 "$RFIX/tools/chiron-install.py" --target "$T60" --apply >/dev/null 2>&1
check "and once written, it is given and owed no more" \
  "$(python3 -c 'import json,sys;r=json.load(open(sys.argv[1]))["files"]["aiOS/runbooks/inspector/severity-rules.toml"];print("resource-lifetime" in r["rules"], "pending" in r)' "$T60/aiOS/.chiron-install.json")$(grep -c '^\[resource-lifetime\]' "$R60")" \
  "True False1"
# Two rules owed, and the team pastes one in by hand, as the REVIEW notes invite: the
# other is still offered.
EXTRA="$WORK/chiron-rules-extra"; mkdir -p "$EXTRA"
( cd "$CHIRON" && tar cf - --exclude=./.git --exclude=./.git/* . ) | ( cd "$EXTRA" && tar xf - )
printf '\n[zz-a]\nlevel = "low"\ncovers = "a"\nwhy = "a"\n\n[zz-b]\nlevel = "low"\ncovers = "b"\nwhy = "b"\n' \
  >> "$EXTRA/seeds/inspector-severity-rules.toml"
printf '# Changelog\n\n## [%s] — selftest fixture\n' "$NEXT" > "$EXTRA/CHANGELOG.md"
python3 "$EXTRA/tools/chiron-release.py" --set "$NEXT" >/dev/null || bad "extra fixture release failed"
T61=$(new_repo rules-owed-one-by-hand)
inst --target "$T61" --apply --project-name "Hand" --base-branch main >/dev/null 2>&1
R61="$T61/aiOS/runbooks/inspector/severity-rules.toml"
chmod 444 "$R61"
python3 "$EXTRA/tools/chiron-install.py" --target "$T61" --apply >/dev/null 2>&1
chmod 644 "$R61"
printf '\n[zz-a]\nlevel = "low"\ncovers = "ours"\nwhy = "ours"\n' >> "$R61"
check "two rules owed, one pasted in by hand: the other is still offered" \
  "$(sect "$(python3 "$EXTRA/tools/chiron-install.py" --target "$T61" --plan 2>&1)" MERGE 'adds rule(s) zz-b — ')" "1"
# A list under another name (--map): what the upgrade merged there is given, so a rule
# the team then deletes stays deleted.
T62=$(new_repo rules-mapped)
inst --target "$T62" --apply --project-name "Mapped" --base-branch main >/dev/null 2>&1
mkdir -p "$T62/custom"; mv "$T62/aiOS/runbooks/inspector/severity-rules.toml" "$T62/custom/rules.toml"
MAP62="seeds/inspector-severity-rules.toml=custom/rules.toml"
out=$(python3 "$EXTRA/tools/chiron-install.py" --target "$T62" --apply --map "$MAP62" 2>&1)
check "a mapped list: the upgrade merges the new rules there" \
  "$(grep -c '^\[zz-[ab]\]' "$T62/custom/rules.toml")" "2"
python3 - "$T62/custom/rules.toml" <<'PY23'
import re, sys
p = sys.argv[1]; t = open(p).read()
open(p, "w").write(re.sub(r"\n\[zz-[ab]\]\n(?:[^\[\n].*\n)*", "\n", t))
PY23
check "and once the team deletes them, the next run does not add them back" \
  "$(python3 "$EXTRA/tools/chiron-install.py" --target "$T62" --plan --map "$MAP62" 2>&1 | grep -c 'adds rule(s)')" "0"
# A rule the team deleted, which a release then drops from the seed and a later one brings
# back: the history up to the vault's version says it was given, so it stays deleted —
# by upgrade, and by adopt, where the plan only names it for review.
DROP="$WORK/chiron-rules-drop"; BACK="$WORK/chiron-rules-back"; mkdir -p "$DROP" "$BACK"
for d in "$DROP" "$BACK"; do
  ( cd "$CHIRON" && tar cf - --exclude=./.git --exclude=./.git/* . ) | ( cd "$d" && tar xf - )
done
python3 - "$DROP/seeds/inspector-severity-rules.toml" <<'PY23'
import re, sys
p = sys.argv[1]; t = open(p).read()
open(p, "w").write(re.sub(r"\[naming\]\n(?:[^\[\n].*\n)*\n", "", t))
PY23
printf '# Changelog\n\n## [%s] — selftest fixture\n' "$NEXT" > "$DROP/CHANGELOG.md"
python3 "$DROP/tools/chiron-release.py" --set "$NEXT" >/dev/null || bad "drop fixture release failed"
cp "$DROP/.chiron-seed-rules.json" "$BACK/.chiron-seed-rules.json"
printf '# Changelog\n\n## [%s] — selftest fixture\n' "$NEXT2" > "$BACK/CHANGELOG.md"
python3 "$BACK/tools/chiron-release.py" --set "$NEXT2" >/dev/null || bad "back fixture release failed"
for how in upgrade adopt; do
  T57=$(new_repo "rules-dropped-and-back-$how")
  inst --target "$T57" --apply --project-name "Back" --base-branch main >/dev/null 2>&1
  norec23 "$T57"
  python3 - "$T57/aiOS/runbooks/inspector/severity-rules.toml" <<'PY23'
import re, sys
p = sys.argv[1]; t = open(p).read()
open(p, "w").write(re.sub(r"\[naming\]\n(?:[^\[\n].*\n)*\n", "", t))
PY23
  [ "$how" = adopt ] && rm "$T57/aiOS/.chiron-install.json"
  python3 "$DROP/tools/chiron-install.py" --target "$T57" --apply >/dev/null 2>&1
  check "$how: a deleted rule a release drops and a later one restores is not added back" \
    "$(python3 "$BACK/tools/chiron-install.py" --target "$T57" --plan 2>&1 | grep -c 'adds rule(s).*naming')" "0"
done
# A damaged record is no licence: the history still says the deleted rule was given.
T59=$(new_repo rules-damaged-record)
inst --target "$T59" --apply --project-name "Damaged" --base-branch main >/dev/null 2>&1
python3 - "$T59/aiOS/runbooks/inspector/severity-rules.toml" <<'PY23'
import re, sys
p = sys.argv[1]; t = open(p).read()
open(p, "w").write(re.sub(r"\[naming\]\n(?:[^\[\n].*\n)*\n", "", t))
PY23
for bogus in '[]' '["x"]'; do
  python3 - "$T59/aiOS/.chiron-install.json" "$bogus" <<'PY23'
import json, sys
p, r = sys.argv[1:]; m = json.load(open(p))
m["files"]["aiOS/runbooks/inspector/severity-rules.toml"]["rules"] = json.loads(r)
json.dump(m, open(p, "w"), indent=2)
PY23
  check "a rules record of $bogus does not add back a rule the team deleted" \
    "$(inst --target "$T59" --plan 2>&1 | grep -c 'adds rule(s).*naming')" "0"
done
# ── 24. the config moves from JSON to TOML ──────────────────
head1 "24. aios.config — an upgrade converts a JSON config to TOML, every value kept"
# A vault configured before 4.0.0 holds aios.config.json, edited by its team. A TOML seed
# added beside it would be read first and silently put every value back to the default,
# so the upgrade converts the JSON instead, and removes it only once the TOML reads back
# the same. Built from the real 3.1.0 tree, as section 15 is.
if [ -d "$OLD/tools" ]; then
  T56=$(new_repo json-config)
  python3 "$OLD/tools/chiron-install.py" --target "$T56" --apply --project-name "Json" \
    --tracker github >/dev/null 2>&1
  python3 - "$T56/aiOS/aios.config.json" <<'PY24'
import json, sys
p = sys.argv[1]; c = json.load(open(p))
c["baseBranch"] = "develop"
c["assignees"]["people"] = {"sam@example.com": "sam", "a.b@example.com": "ab"}
c["calendar"]["absences"] = [{"from": "2026-12-24", "to": "2026-12-26", "why": "holidays"}]
c["commits"]["scope"] = "\\d+"
c["agents"]["inspector"]["testAffecting"] = [".dart", "goldens/"]
json.dump(c, open(p, "w"), indent=2)
PY24
  cp "$T56/aiOS/aios.config.json" "$WORK/json56"
  out=$(inst --target "$T56" --plan 2>&1)
  check "the plan converts the JSON config" "$(sect "$out" CONVERT 'aiOS/aios.config.toml')" "1"
  check "and does not seed a TOML one beside it" "$(sect "$out" ADD 'aios.config.toml')" "0"
  inst --target "$T56" --apply >/dev/null 2>&1
  check "every value is carried over" \
    "$(python3 -c 'import json,sys,tomllib;print(tomllib.load(open(sys.argv[1],"rb"))==json.load(open(sys.argv[2])))' \
       "$T56/aiOS/aios.config.toml" "$WORK/json56")" "True"
  [ -e "$T56/aiOS/aios.config.json" ] && bad "the JSON config is removed" || ok "the JSON config is removed"
  check "and so is its manifest record, and no temp file is left" \
    "$(grep -c 'aios.config.json' "$T56/aiOS/.chiron-install.json"; ls "$T56/aiOS" | grep -c chiron-tmp)" "$(printf '0\n0')"
  out=$(inst --target "$T56" --plan 2>&1)
  check "a re-run neither converts again nor asks for a review" \
    "$(sect "$out" CONVERT '')$(sect "$out" REVIEW 'aios.config.toml')" "00"
  out=$( cd "$T56" && python3 -c \
    'import sys; sys.path.insert(0, "aiOS/tools"); from aios.inspector import pr; print(pr.settings(pr.load_config())["tracker"])' 2>&1 )
  check "the tools read the converted config" "$out" "github"
  printf '\n# ours\n' >> "$T56/aiOS/aios.config.toml"
  check "edited afterwards, it is the team's seed like any other: REVIEW" \
    "$(sect "$(inst --target "$T56" --plan 2>&1)" REVIEW 'aios.config.toml')" "1"

  T57=$(new_repo json-config-null)
  python3 "$OLD/tools/chiron-install.py" --target "$T57" --apply --project-name "Null" >/dev/null 2>&1
  python3 - "$T57/aiOS/aios.config.json" <<'PY24'
import json, sys
p = sys.argv[1]; c = json.load(open(p)); c["baseBranch"] = "trunk"; c["code"]["testCommand"] = None
json.dump(c, open(p, "w"), indent=2)
PY24
  cp "$T57/aiOS/aios.config.json" "$WORK/json57"
  out=$(inst --target "$T57" --apply 2>&1); rc=$?
  check "a null TOML cannot hold is UNCONVERTED, naming the key" \
    "$(sect "$out" UNCONVERTED '`code.testCommand` is null')" "1"
  check "and needs a human" "$rc" "1"
  [ -e "$T57/aiOS/aios.config.toml" ] && bad "and no TOML config is written" || ok "and no TOML config is written"
  check "and the JSON is untouched" "$(cmp -s "$T57/aiOS/aios.config.json" "$WORK/json57"; echo $?)" "0"
  out=$( cd "$T57" && python3 -c \
    'import sys; sys.path.insert(0, "aiOS/tools"); from aios.vault.vault_lib import Vault; print(Vault.default().base_branch)' 2>&1 )
  check "and the tools keep reading the JSON" "$out" "trunk"
  out=$(inst --target "$T57" --plan 2>&1)
  grep -q "add it to aiOS/aios.config.json, at its dotted path .* do not create aios.config.toml by hand" <<<"$out" \
    && ok "CONFIG names the JSON as the file to edit while it is the config" \
    || bad "CONFIG names the JSON as the file to edit while it is the config"
  grep -q '^  agents.inspector.acHeadings = \["Acceptance", "Acceptance criteria"\]' <<<"$out" \
    && ok "and gives each value in JSON" || bad "and gives each value in JSON"
  # A TOML file beside the JSON is read in its place: the JSON's values are out of effect,
  # and every run says so until a person merges and deletes it.
  cp -R "$T57" "$WORK/json-both"; T58="$WORK/json-both"
  printf 'baseBranch = "main"\n' > "$T58/aiOS/aios.config.toml"
  out=$(inst --target "$T58" --plan 2>&1); rc=$?
  check "a JSON config beside a TOML one is UNCONVERTED, said to be unread" \
    "$(sect "$out" UNCONVERTED 'aios.config.toml exists, so this JSON config is not read')" "1"
  check "and needs a human" "$rc" "1"
  python3 - "$T57/aiOS/aios.config.json" <<'PY24'
import json, sys
p = sys.argv[1]; c = json.load(open(p)); del c["code"]["testCommand"]; json.dump(c, open(p, "w"))
PY24
  inst --target "$T57" --apply >/dev/null 2>&1
  check "once the key is fixed, the next run converts it" \
    "$(tget "$T57/aiOS/aios.config.toml" "c['baseBranch']"; [ -e "$T57/aiOS/aios.config.json" ] && echo json-left)" "trunk"
  # Refused at plan time, not half way through the write: a JSON `\ud800` escape is a
  # string Python reads and no UTF-8 file can hold.
  T59=$(new_repo json-config-surrogate)
  python3 "$OLD/tools/chiron-install.py" --target "$T59" --apply --project-name "Sur" >/dev/null 2>&1
  python3 - "$T59/aiOS/aios.config.json" <<'PY24'
import sys
p = sys.argv[1]; t = open(p).read(); open(p, "w").write(t.replace('"self": ""', '"self": "me\\ud800"', 1))
PY24
  out=$(inst --target "$T59" --apply 2>&1)
  check "a lone surrogate is UNCONVERTED at plan time, without a traceback" \
    "$(sect "$out" UNCONVERTED 'not converted'; grep -c Traceback <<<"$out")" "$(printf '1\n0')"
  [ -e "$T59/aiOS/aios.config.toml" ] && bad "and no TOML file is left to hide the JSON" \
                                      || ok "and no TOML file is left to hide the JSON"
  # A write the filesystem refuses mid-conversion leaves nothing behind but the JSON.
  T60=$(new_repo json-config-refused)
  python3 "$OLD/tools/chiron-install.py" --target "$T60" --apply --project-name "Ro" >/dev/null 2>&1
  cp "$T60/aiOS/aios.config.json" "$WORK/json60"
  chmod a-w "$T60/aiOS"
  out=$(inst --target "$T60" --apply 2>&1)
  chmod u+w "$T60/aiOS"
  check "a refused conversion is NOT WRITTEN, the JSON kept" \
    "$(sect "$out" NOT 'not converted, aiOS/aios.config.json kept'; grep -c Traceback <<<"$out")" "$(printf '1\n0')"
  check "and nothing of it is left on disk" \
    "$(ls "$T60/aiOS" | grep -c 'aios.config.toml'; cmp -s "$T60/aiOS/aios.config.json" "$WORK/json60"; echo $?)" \
    "$(printf '0\n0')"
  # A symlinked config is not replaced by a file.
  T61=$(new_repo json-config-link)
  python3 "$OLD/tools/chiron-install.py" --target "$T61" --apply --project-name "Ln" >/dev/null 2>&1
  mv "$T61/aiOS/aios.config.json" "$WORK/shared61.json"; ln -s "$WORK/shared61.json" "$T61/aiOS/aios.config.json"
  out=$(inst --target "$T61" --apply 2>&1)
  check "a symlinked JSON config is UNCONVERTED, the link kept" \
    "$(sect "$out" UNCONVERTED 'it is a symlink'; [ -L "$T61/aiOS/aios.config.json" ] && echo link)" "$(printf '1\nlink')"
  # A reader the consumer edited keeps their copy (CONFLICT), which reads only the JSON:
  # converting would delete the file it reads, and a scope hook would run unconfigured.
  T62=$(new_repo json-config-edited-hook)
  python3 "$OLD/tools/chiron-install.py" --target "$T62" --apply --project-name "Hk" >/dev/null 2>&1
  printf '\n# ours\n' >> "$T62/.claude/hooks/researcher-scope.py"
  out=$(inst --target "$T62" --apply 2>&1)
  check "an edited config reader holds the conversion, named" \
    "$(sect "$out" UNCONVERTED '.claude/hooks/researcher-scope.py (CONFLICT) — take chiron')" "1"
  [ -e "$T62/aiOS/aios.config.json" ] && [ ! -e "$T62/aiOS/aios.config.toml" ] \
    && ok "and the JSON stays the config" || bad "and the JSON stays the config"
  # Merged the way the note asks — chiron's version plus their own edit — it is still a
  # CONFLICT, and no longer holds anything: it reads the TOML now.
  { cat "$CHIRON/hooks/researcher-scope.py"; printf '\n# ours\n'; } > "$T62/.claude/hooks/researcher-scope.py"
  inst --target "$T62" --apply >/dev/null 2>&1
  [ -e "$T62/aiOS/aios.config.toml" ] && [ ! -e "$T62/aiOS/aios.config.json" ] \
    && ok "once it is merged, the next run converts" || bad "once it is merged, the next run converts"
  # A reader of an earlier release, under a name this one no longer ships: 3.1.0's
  # vault_lib, edited, kept as CONFLICT, still imported by `local/` scripts.
  T64=$(new_repo json-config-old-reader)
  python3 "$OLD/tools/chiron-install.py" --target "$T64" --apply --project-name "Vl" >/dev/null 2>&1
  printf '\n# ours\n' >> "$T64/aiOS/tools/vault/vault_lib.py"
  out=$(inst --target "$T64" --apply 2>&1)
  check "an edited reader of an earlier release holds the conversion too" \
    "$(sect "$out" UNCONVERTED 'aiOS/tools/vault/vault_lib.py (CONFLICT)')" "1"
  # A script that only names the JSON in a comment or message reads the config through
  # vault_lib: its edit is a CONFLICT, and the conversion goes ahead — and keeps the mode.
  T66=$(new_repo json-config-mention-only)
  python3 "$OLD/tools/chiron-install.py" --target "$T66" --apply --project-name "Mo" >/dev/null 2>&1
  printf '\n# ours\n' >> "$T66/aiOS/tools/vault/contradiction-check.py"
  chmod 600 "$T66/aiOS/aios.config.json"
  out=$(inst --target "$T66" --apply 2>&1)
  check "a script that only mentions the JSON does not hold the conversion" \
    "$(sect "$out" CONFLICT 'contradiction-check.py'; sect "$out" UNCONVERTED 'aios.config.json')" "$(printf '1\n0')"
  check "the TOML keeps the JSON's file mode" \
    "$(python3 -c 'import os,sys; print(oct(os.stat(sys.argv[1]).st_mode & 0o777))' "$T66/aiOS/aios.config.toml")" "0o600"
  # A test that opens the JSON fails loudly instead of running on defaults, so it does
  # not hold the conversion — chiron's own hook tests write a JSON fixture.
  T67=$(new_repo json-config-edited-test)
  python3 "$OLD/tools/chiron-install.py" --target "$T67" --apply --project-name "Kp" >/dev/null 2>&1
  printf '\n# ours\n' >> "$T67/aiOS/tools/vault/tests/test_coverage_gap.py"
  printf '\n# ours\n' >> "$T67/.claude/hooks/tests/test_inspector_scope.py"
  out=$(inst --target "$T67" --apply 2>&1)
  check "an edited test does not hold the conversion" \
    "$(sect "$out" UNCONVERTED 'aios.config.json'; [ -e "$T67/aiOS/aios.config.toml" ] && echo converted)" \
    "$(printf '0\nconverted')"
  # A filesystem without hard links (exFAT): the conversion falls back to a checked rename.
  T68=$(new_repo json-config-no-hardlinks)
  python3 "$OLD/tools/chiron-install.py" --target "$T68" --apply --project-name "Ex" >/dev/null 2>&1
  python3 - "$CHIRON/tools/chiron-install.py" "$T68" >/dev/null 2>&1 <<'NOLINK'
import errno, importlib.util, os, sys
def no_link(*_):
    raise OSError(errno.ENOTSUP, "Operation not supported")
os.link = no_link
s = importlib.util.spec_from_file_location("ci", sys.argv[1])
m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
sys.argv = ["chiron-install.py", "--target", sys.argv[2], "--apply"]
m.main()
NOLINK
  [ -e "$T68/aiOS/aios.config.toml" ] && [ ! -e "$T68/aiOS/aios.config.json" ] \
    && [ -z "$(ls "$T68/aiOS" | grep chiron-tmp)" ] \
    && ok "without hard links the conversion renames into place" \
    || bad "without hard links the conversion renames into place"
  # The hold is judged where the repo sits, not by its parents: a repo under a directory
  # called tests/ is not a test.
  mkdir -p "$WORK/tests"
  T70=$(new_repo tests/json-config-under-tests)
  python3 "$OLD/tools/chiron-install.py" --target "$T70" --apply --project-name "Ut" >/dev/null 2>&1
  printf '\n# ours\n' >> "$T70/.claude/hooks/researcher-scope.py"
  out=$(inst --target "$T70" --apply 2>&1)
  check "a repo under a tests/ directory still holds the conversion" \
    "$(sect "$out" UNCONVERTED 'researcher-scope.py (CONFLICT)'; [ -e "$T70/aiOS/aios.config.json" ] && echo kept)" \
    "$(printf '1\nkept')"
  # A 2.x vault's tools move in the same run (ideaVerse → vault): the edited vault_lib is
  # still at its old path when the plan is made, and must hold the conversion all the same.
  if git -C "$CHIRON" rev-parse -q --verify "v2.0.0^{commit}" >/dev/null; then
    OLD2="$WORK/chiron-v2"; mkdir -p "$OLD2" && git -C "$CHIRON" archive v2.0.0 | tar -x -C "$OLD2"
    T69=$(new_repo json-config-moved-reader)
    python3 "$OLD2/tools/chiron-install.py" --target "$T69" --apply --project-name "Mv" >/dev/null 2>&1
    printf '\n# ours\n' >> "$T69/aiOS/tools/ideaVerse/vault_lib.py"
    out=$(inst --target "$T69" --apply 2>&1)
    check "an edited reader a MOVE carries holds the conversion" \
      "$(sect "$out" UNCONVERTED 'aiOS/tools/vault/vault_lib.py (CONFLICT)'; [ -e "$T69/aiOS/aios.config.json" ] && [ ! -e "$T69/aiOS/aios.config.toml" ] && echo kept)" \
      "$(printf '1\nkept')"
  else
    bad "v2.0.0 is not in this clone: fetch the tags, then re-run"
  fi
  # Nothing chiron ships may itself hold the conversion: once a consumer takes chiron's
  # version of every file, it must run.
  held=$(cd "$CHIRON" && git ls-files '*.py' | python3 -c '
import importlib.util, sys
from pathlib import Path
s = importlib.util.spec_from_file_location("ci", "tools/chiron-install.py")
m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
print(" ".join(p for p in sys.stdin.read().split() if m.reads_only_json_config(Path(p))))')
  check "no shipped script opens only the JSON config" "$held" ""
  # A reader whose update the filesystem refuses is still the old one: no conversion.
  T65=$(new_repo json-config-reader-refused)
  python3 "$OLD/tools/chiron-install.py" --target "$T65" --apply --project-name "Rf" >/dev/null 2>&1
  chmod 444 "$T65/.claude/hooks/researcher-scope.py"
  out=$(inst --target "$T65" --apply 2>&1)
  chmod 644 "$T65/.claude/hooks/researcher-scope.py"
  check "a refused write elsewhere in the run holds the conversion" \
    "$(sect "$out" NOT 'not converted, aiOS/aios.config.json kept: other writes'; [ -e "$T65/aiOS/aios.config.json" ] && echo kept)" \
    "$(printf '1\nkept')"
  inst --target "$T65" --apply >/dev/null 2>&1
  [ -e "$T65/aiOS/aios.config.toml" ] && [ ! -e "$T65/aiOS/aios.config.json" ] \
    && ok "and the next run, with nothing refused, converts" \
    || bad "and the next run, with nothing refused, converts"
  # The manifest write failing after a conversion must not leave the TOML a REVIEW for good.
  T63=$(new_repo json-config-no-manifest)
  python3 "$OLD/tools/chiron-install.py" --target "$T63" --apply --project-name "Mf" >/dev/null 2>&1
  chmod 444 "$T63/aiOS/.chiron-install.json"
  inst --target "$T63" --apply >/dev/null 2>&1
  chmod 644 "$T63/aiOS/.chiron-install.json"
  inst --target "$T63" --apply >/dev/null 2>&1
  out=$(inst --target "$T63" --plan 2>&1)
  check "a conversion whose manifest write failed is still known for one" \
    "$(sect "$out" REVIEW 'aios.config.toml'; grep -c 'aios.config.json' "$T63/aiOS/.chiron-install.json")" \
    "$(printf '0\n0')"
else
  bad "v3.1.0 is not in this clone: fetch the tags, then re-run"
fi
# An older python3 is stopped before the import that needs 3.11, and told why.
for py in /usr/bin/python3 python3.9 python3.10; do
  command -v "$py" >/dev/null 2>&1 || continue
  "$py" -c 'import sys; sys.exit(sys.version_info >= (3, 11))' || continue
  out=$("$py" "$CHIRON/tools/chiron-install.py" --target "$T" --plan 2>&1); rc=$?
  check "$py: an older Python is refused, exit 2" "$rc" "2"
  grep -q "chiron needs Python 3.11 or newer" <<<"$out" && ! grep -q Traceback <<<"$out" \
    && ok "$py: and told which version it needs" || bad "$py: and told which version it needs"
  break
done

# ── 25. a real 1.x vault, upgraded to today ─────────────────
head1 "25. 1.x — a real v1.0.0 vault upgrades, vault-health's round trip and all"
# 2.0.0 renames skills/vault-health/ to ideaverse-vault-health/ and 3.0.0 moves it back,
# so the file ends where it started. Run as two steps, the move found vault-health/ full and
# BLOCKED every 1.x upgrade; moved back by hand, the edited SKILL.md was planned as an ADD
# and overwritten. The rename is now dropped: vault-health/ is not touched at all, the
# consumer's own files and links in it included. Built from the real v1.0.0 tree, as
# section 15 is, so the test is of what 1.x consumers have.
if git -C "$CHIRON" rev-parse -q --verify "v1.0.0^{commit}" >/dev/null; then
  OLD1="$WORK/chiron-v1"; mkdir -p "$OLD1" && git -C "$CHIRON" archive v1.0.0 | tar -x -C "$OLD1"
  for how in as-installed moved-by-hand own-files; do
    T71=$(new_repo "v1-$how")
    python3 "$OLD1/tools/chiron-install.py" --target "$T71" --apply --project-name "V1" >/dev/null 2>&1
    printf '\n# MY 1.x EDIT\n' >> "$T71/.claude/skills/vault-health/SKILL.md"
    mine=$(shasum < "$T71/.claude/skills/vault-health/SKILL.md")
    [ "$how" = moved-by-hand ] && mv "$T71/.claude/skills/vault-health" "$T71/.claude/skills/ideaverse-vault-health"
    if [ "$how" = own-files ]; then
      mkdir -p "$T71/.claude/skills/vault-health/references" "$T71/shared"
      echo mine > "$T71/.claude/skills/vault-health/references/notes.md"
      ln -s ../../../shared "$T71/.claude/skills/vault-health/refs"
    fi
    out=$(inst --target "$T71" --plan 2>&1)
    # Only a directory moved back by hand has anything to move; otherwise there is none.
    want_moves=0; [ "$how" = moved-by-hand ] && want_moves=1
    check "$how: nothing is BLOCKED, and vault-health moves only if it was moved away" \
      "$(sect "$out" BLOCKED ''; sect "$out" MOVE '.claude/skills/vault-health ')" \
      "$(printf '0\n%s' "$want_moves")"
    check "$how: the edited SKILL.md is a CONFLICT, not an ADD" \
      "$(sect "$out" CONFLICT 'vault-health/SKILL.md'; sect "$out" ADD 'vault-health/SKILL.md')" \
      "$(printf '1\n0')"
    inst --target "$T71" --apply >/dev/null 2>&1
    check "$how: the edit survives the apply" \
      "$(shasum < "$T71/.claude/skills/vault-health/SKILL.md")" "$mine"
    if [ -e "$T71/.claude/skills/ideaverse-vault-health" ] || [ -e "$T71/.claude/skills/ideaverse-wiki-sync" ]
      then bad "$how: no ideaverse-* skill directory left behind"
      else ok "$how: no ideaverse-* skill directory left behind"; fi
    [ -f "$T71/aiOS/aios.config.toml" ] && [ ! -e "$T71/aiOS/aios.config.json" ] \
      && ok "$how: and the JSON config is converted" || bad "$how: and the JSON config is converted"
    if [ "$how" = own-files ]; then
      [ "$(cat "$T71/.claude/skills/vault-health/references/notes.md" 2>/dev/null)" = mine ] \
        && [ -L "$T71/.claude/skills/vault-health/refs" ] \
        && ok "$how: the consumer's own file and link in vault-health/ stay" \
        || bad "$how: the consumer's own file and link in vault-health/ stay"
    fi
    out=$(inst --target "$T71" --plan 2>&1)
    check "$how: a second run moves and adds nothing" \
      "$(sect "$out" MOVE ''; sect "$out" ADD ''; sect "$out" CONFLICT 'vault-health/SKILL.md')" \
      "$(printf '0\n0\n1')"
  done
  # A rename that is not undone, then a move: a run refused the move leaves the skill in
  # between, at ideaverse-note-review/. The next run must read it there — walked back to
  # its 1.x path it is "missing", an ADD that overwrites it once the move carries it over.
  T72=$(new_repo v1-refused-move)
  python3 "$OLD1/tools/chiron-install.py" --target "$T72" --apply --project-name "V1" >/dev/null 2>&1
  printf '\n# MY 1.x EDIT\n' >> "$T72/.claude/skills/note-review/SKILL.md"
  mine=$(shasum < "$T72/.claude/skills/note-review/SKILL.md")
  echo stray > "$T72/.claude/skills/vault-note-review"        # a file where the move goes
  inst --target "$T72" --apply >/dev/null 2>&1
  rm "$T72/.claude/skills/vault-note-review"
  out=$(inst --target "$T72" --plan 2>&1)
  check "after a refused move, the half-moved edited skill is a CONFLICT, not an ADD" \
    "$([ -f "$T72/.claude/skills/ideaverse-note-review/SKILL.md" ] && echo between
       sect "$out" CONFLICT 'vault-note-review/SKILL.md'; sect "$out" ADD 'vault-note-review/SKILL.md')" \
    "$(printf 'between\n1\n0')"
  inst --target "$T72" --apply >/dev/null 2>&1
  check "and the re-run keeps the edit" \
    "$(shasum < "$T72/.claude/skills/vault-note-review/SKILL.md")" "$mine"
else
  bad "v1.0.0 is not in this clone: fetch the tags, then re-run"
fi

# ── 26. a 1.x vault outside docs/ ─────────────────
head1 "26. 1.x — a vault installed with --vault-root notes upgrades, not adopts"
# 1.x kept its manifest under the vault, and only docs/ was looked in: a vault anywhere
# else adopted, a fresh TOML config was seeded beside the JSON one (every value back to
# its default) and the whole aiOS added a second time. Every 1.x test above used docs/.
if git -C "$CHIRON" rev-parse -q --verify "v1.0.0^{commit}" >/dev/null; then
  OLD1="$WORK/chiron-v1"
  [ -d "$OLD1" ] || { mkdir -p "$OLD1" && git -C "$CHIRON" archive v1.0.0 | tar -x -C "$OLD1"; }
  v1_notes () {   # a v1.0.0 install under notes/ whose config holds a value of the team's own
    local t; t=$(new_repo "$1")
    python3 "$OLD1/tools/chiron-install.py" --target "$t" --apply --project-name V1 \
      --vault-root "${2:-notes}" >/dev/null 2>&1
    python3 - "$t/${2:-notes}/aiOS/aios.config.json" <<'PY'
import json, sys
c = json.load(open(sys.argv[1])); c["codeVocabulary"] = ["widget"]
open(sys.argv[1], "w").write(json.dumps(c, indent=2) + "\n")
PY
    echo "$t"
  }
  for flag in without with; do
    T73=$(v1_notes "v1-notes-$flag")
    args=(--target "$T73"); [ "$flag" = with ] && args+=(--vault-root notes)
    out=$(inst "${args[@]}" --plan 2>&1)
    check "$flag --vault-root: the plan is an upgrade that converts the config, not seeds it" \
      "$(head -1 <<<"$out" | grep -o 'mode: [a-z]*'; sect "$out" CONVERT 'aiOS/aios.config.toml'
         sect "$out" ADD 'aiOS/aios.config.toml')" "$(printf 'mode: upgrade\n1\n0')"
    inst "${args[@]}" --apply >/dev/null 2>&1
    check "$flag --vault-root: the team's value is in the converted TOML" \
      "$(tget "$T73/aiOS/aios.config.toml" 'c.get("codeVocabulary")')" "['widget']"
    check "$flag --vault-root: nothing left in notes/aiOS — no JSON, no manifest, no second aiOS" \
      "$(find "$T73/notes/aiOS" -type f | wc -l | tr -d ' ')" "0"
    out=$(inst --target "$T73" --plan 2>&1)
    check "$flag --vault-root: the next run verifies, adding nothing" \
      "$(head -1 <<<"$out" | grep -o 'mode: [a-z]*'; sect "$out" ADD '')" "$(printf 'mode: verify\n0')"
  done

  # Two 1.x vaults: which one is upgraded is the consumer's call, not the installer's.
  T74=$(v1_notes v1-two-vaults)
  python3 "$OLD1/tools/chiron-install.py" --target "$T74" --apply --project-name V1 \
    --vault-root kb >/dev/null 2>&1
  inst --target "$T74" --plan >/dev/null 2>&1
  check "two 1.x vaults and no --vault-root: refused" "$?" "2"
  out=$(inst --target "$T74" --plan --vault-root kb 2>&1)
  check "with --vault-root kb, that one upgrades, warning that notes/ is left as it is" \
    "$(grep -o 'mode: [a-z]*' <<<"$out"; grep -c 'the 1.x vault in notes/ is left' <<<"$out")" \
    "$(printf 'mode: upgrade\n1')"
  # docs/ is one of the two as much as any other folder. (1.x itself would upgrade docs/
  # rather than install a second vault, so notes/ is brought in from another repo.)
  T76=$(new_repo v1-docs-and-notes)
  python3 "$OLD1/tools/chiron-install.py" --target "$T76" --apply --project-name V1 >/dev/null 2>&1
  cp -R "$(v1_notes v1-notes-donor)/notes" "$T76/"
  inst --target "$T76" --plan >/dev/null 2>&1
  check "a 1.x vault in docs/ and another in notes/, no flag: refused" "$?" "2"

  # A flag naming one folder is never traded for a vault in another, nor does it install
  # a second vault beside one: kb/ holds none, notes/ does, so the run is refused.
  T77=$(v1_notes v1-flag-names-other)
  out=$(inst --target "$T77" --plan --vault-root kb 2>&1); rc=$?
  check "--vault-root kb with the 1.x vault in notes/: refused, naming notes/" \
    "$rc $(grep -c 'names no 1.x vault, but one is in notes/' <<<"$out")" "2 1"

  # The flag picks one of two; the other keeps its manifest, so it can still be upgraded.
  inst --target "$T76" --apply --vault-root notes >/dev/null 2>&1
  [ -f "$T76/docs/aiOS/.chiron-install.json" ] && [ ! -e "$T76/notes/aiOS/.chiron-install.json" ] \
    && ok "--vault-root notes upgrades notes/ and leaves docs/' 1.x manifest alone" \
    || bad "--vault-root notes upgrades notes/ and leaves docs/' 1.x manifest alone"

  # The flag spelled another way still names the folder; a symlinked vault is followed,
  # as 1.x followed it. Both upgraded on main, and must still.
  T80=$(new_repo v1-docs-spelled)
  python3 "$OLD1/tools/chiron-install.py" --target "$T80" --apply --project-name V1 >/dev/null 2>&1
  check "a docs/ vault with --vault-root ./docs: upgrades" \
    "$(inst --target "$T80" --plan --vault-root ./docs 2>&1 | head -1 | grep -o 'mode: [a-z]*')" \
    "mode: upgrade"
  mkdir -p "$WORK/v1-docs-store"; mv "$T80/docs" "$WORK/v1-docs-store/docs"
  ln -s "$WORK/v1-docs-store/docs" "$T80/docs"
  out=$(inst --target "$T80" --plan 2>&1)
  check "a symlinked docs/ vault, no flag: upgrades, converting its config" \
    "$(head -1 <<<"$out" | grep -o 'mode: [a-z]*'; sect "$out" CONVERT 'aiOS/aios.config.toml')" \
    "$(printf 'mode: upgrade\n1')"

  # A package with a chiron install of its own (2.0.0 on) is not a 1.x vault: it neither
  # blocks an install at the root nor the upgrade of a 1.x vault beside it.
  T81=$(v1_notes v1-beside-package); mkdir -p "$T81/pkg"
  inst --target "$T81/pkg" --apply --project-name Pkg >/dev/null 2>&1
  out=$(inst --target "$T81" --plan 2>&1); rc=$?
  check "a 1.x notes/ vault beside a package's own chiron install: upgrades" \
    "$(head -1 <<<"$out" | grep -o 'mode: [a-z]*')" "mode: upgrade"
  # A package whose own install puts its vault at its root has vault/ and
  # aiOS/aios.config.json side by side — a 1.x vault's layout. Neither that (today's
  # install) nor a 1.x one at the package's root is a vault, or a config, of the repo's:
  # the root install seeds its own config, says nothing, and exits 0.
  for how in today v1; do
    T82=$(new_repo "package-at-root-$how"); mkdir -p "$T82/pkg"
    if [ "$how" = today ]; then inst --target "$T82/pkg" --apply --project-name Pkg --at-repo-root
    else python3 "$OLD1/tools/chiron-install.py" --target "$T82/pkg" --apply --project-name Pkg \
           --at-repo-root; fi >/dev/null 2>&1
    out=$(inst --target "$T82" --plan 2>&1); rc=$?
    check "a fresh install beside a package installed at its own root ($how): seeded as usual" \
      "$rc $(grep -o 'mode: [a-z]*' <<<"$out") $(sect "$out" ADD 'aiOS/aios.config.toml') $(sect "$out" UNCONVERTED '') $(grep -c '^⚠' <<<"$out")" \
      "0 mode: install 1 0 0"
  done

  # Its manifest gone (manifests are committed, but), a package is still not a lost 1.x
  # vault: it has a .claude/ of its own, which 1.x only ever put at the repo root.
  rm "$T82/pkg/aiOS/.chiron-install.json"
  out=$(inst --target "$T82" --plan 2>&1); rc=$?
  check "and with the package's own manifest gone: still seeded as usual" \
    "$rc $(sect "$out" ADD 'aiOS/aios.config.toml') $(sect "$out" UNCONVERTED '')" "0 1 0"

  # A backup of the vault beside it is a copy, not the vault moved; and --at-repo-root
  # does not override the layout a 1.x install already has, as it never did.
  T84=$(new_repo v1-docs-backup)
  python3 "$OLD1/tools/chiron-install.py" --target "$T84" --apply --project-name V1 >/dev/null 2>&1
  # As a clone has it: git keeps no empty folder, and a new vault's efforts/ is empty.
  rm -rf "$T84/docs/ideaVerse/efforts"
  cp -R "$T84/docs" "$T84/docs-backup"
  # And atlas/'s only file is a seed the consumer may delete: the live vault is still
  # told by its own manifest.
  rm -rf "$T84/docs/ideaVerse/atlas"
  out=$(inst --target "$T84" --plan 2>&1)
  check "a docs/ vault with a docs-backup/ copy beside it: upgrades docs/, saying the copy is left" \
    "$(grep -o 'mode: [a-z]*' <<<"$out"; grep -c 'docs-backup/ looks like a copy' <<<"$out")" \
    "$(printf 'mode: upgrade\n1')"
  # Once docs/ is upgraded it has no 1.x manifest to recognise it by. Its manifest at the
  # root lost too, the backup is still a copy — not the vault moved — and its config is
  # not offered in place of the team's.
  T85=$(new_repo v1-docs-backup-upgraded); cp -R "$T84/." "$T85/"
  inst --target "$T85" --apply >/dev/null 2>&1
  rm "$T85/aiOS/.chiron-install.json" "$T85/aiOS/aios.config.toml"
  out=$(inst --target "$T85" --plan 2>&1); rc=$?
  check "upgraded beside its backup, root manifest and config lost: an adopt, not a refusal" \
    "$rc $(grep -o 'mode: [a-z]*' <<<"$out") $(sect "$out" UNCONVERTED 'docs-backup')" "1 mode: adopt 0"
  rm -rf "$T84/docs-backup"
  out=$(inst --target "$T84" --plan --at-repo-root 2>&1)
  check "a docs/ vault with --at-repo-root: still that vault's upgrade" \
    "$(grep -o 'mode: [a-z]*' <<<"$out"; sect "$out" CONVERT 'aiOS/aios.config.toml')" \
    "$(printf 'mode: upgrade\n1')"
  if [ -d "$T84/DOCS" ]; then      # a case-insensitive disk: DOCS is docs, not a second vault
    out=$(inst --target "$T84" --plan --vault-root DOCS 2>&1)
    check "--vault-root DOCS on a case-insensitive disk: upgrades, warning of nothing" \
      "$(grep -o 'mode: [a-z]*' <<<"$out"; grep -c '^⚠' <<<"$out")" "$(printf 'mode: upgrade\n0')"
  fi

  # An alias of the vault is the same vault, not a second one.
  T83=$(new_repo v1-docs-alias)
  python3 "$OLD1/tools/chiron-install.py" --target "$T83" --apply --project-name V1 >/dev/null 2>&1
  ln -s docs "$T83/documentation"
  check "a docs/ vault with a documentation -> docs alias: upgrades" \
    "$(inst --target "$T83" --plan 2>&1 | grep -o 'mode: [a-z]*')" "mode: upgrade"

  # Moved after 1.x installed it: its manifest still names notes/. Upgrading it would
  # recreate notes/ beside it, so the run says what happened instead.
  T78=$(v1_notes v1-moved); mv "$T78/notes" "$T78/kb"
  for flag in without with; do
    args=(--target "$T78"); [ "$flag" = with ] && args+=(--vault-root kb)
    out=$(inst "${args[@]}" --plan 2>&1); rc=$?
    check "a vault moved from notes/ to kb/, $flag --vault-root: refused, naming notes/" \
      "$rc $(grep -c 'says its vault is notes/' <<<"$out")" "2 1"
  done

  # Moved out of docs/, with docs/ then reused for something else: still the vault moved,
  # not a copy of a docs/ vault — a copy would leave its config to be shadowed.
  T86=$(new_repo v1-docs-moved-reused)
  python3 "$OLD1/tools/chiron-install.py" --target "$T86" --apply --project-name V1 >/dev/null 2>&1
  mv "$T86/docs" "$T86/notes"; mkdir "$T86/docs"; echo '# api' > "$T86/docs/api.md"
  out=$(inst --target "$T86" --plan 2>&1); rc=$?
  check "a vault moved out of docs/, docs/ reused: refused as moved, the way out named" \
    "$rc $(grep -c 'docs/ holds no vault' <<<"$out") $(grep -c 'old copy kept for reference' <<<"$out")" \
    "2 1 1"

  # Some other tool's aiOS/aios.config.json — no chiron notes beside it — is not a vault's.
  T79=$(new_repo other-aios-config); mkdir -p "$T79/pkg/aiOS" "$T79/locked"
  echo '{}' > "$T79/pkg/aiOS/aios.config.json"; chmod 000 "$T79/locked"
  out=$(inst --target "$T79" --plan 2>&1); rc=$?
  chmod 755 "$T79/locked"
  check "a fresh install beside an unreadable folder and another tool's aios.config.json: seeded as usual" \
    "$rc $(sect "$out" ADD 'aiOS/aios.config.toml') $(sect "$out" UNCONVERTED '')" "0 1 0"

  # The manifest lost: nothing says this is a vault to upgrade, but its config must not be
  # shadowed by a fresh one — UNCONVERTED, naming it, and no TOML written.
  T75=$(v1_notes v1-notes-lost-manifest)
  rm "$T75/notes/aiOS/.chiron-install.json"
  # Claude Code run from inside the vault leaves a .claude/ there; that is no package.
  # And as cloned, with no empty efforts/.
  rm -rf "$T75/notes/ideaVerse/efforts"
  mkdir -p "$T75/notes/.claude"; echo '{}' > "$T75/notes/.claude/settings.local.json"
  out=$(inst --target "$T75" --plan 2>&1)
  check "a lost manifest: the 1.x config is UNCONVERTED, and no TOML is seeded beside it" \
    "$(sect "$out" UNCONVERTED 'notes/aiOS/aios.config.json'; sect "$out" ADD 'aiOS/aios.config.toml')" \
    "$(printf '1\n0')"
  check "and its advice names the flag that keeps the vault in notes/" \
    "$(grep -c 're-run with --vault-root notes' <<<"$out")" "1"
  inst --target "$T75" --apply >/dev/null 2>&1
  [ ! -e "$T75/aiOS/aios.config.toml" ] && [ -f "$T75/notes/aiOS/aios.config.json" ] \
    && ok "and the apply leaves the JSON where it is, with no TOML to shadow it" \
    || bad "and the apply leaves the JSON where it is, with no TOML to shadow it"
else
  bad "v1.0.0 is not in this clone: fetch the tags, then re-run"
fi

# ── 27. release — the CHANGELOG section is cut from [Unreleased] ──
head1 "27. release — chiron-release cuts [Unreleased] into the new version, or refuses"
REL="$WORK/chiron-release"
mkdir -p "$REL"
( cd "$CHIRON" && tar cf - --exclude=./.git --exclude=./.git/* . ) | ( cd "$REL" && tar xf - )
echo '9.8.0' > "$REL/VERSION"
TODAY=$(date +%Y-%m-%d)
printf '# Changelog\n\n## [Unreleased]\n\n### Added\n\n- **A thing** (#1).\n\n## [9.8.0] — 2026-01-01\n\n- old\n' \
  > "$REL/CHANGELOG.md"
python3 "$REL/tools/chiron-release.py" --bump minor >/dev/null 2>&1
check "entries under [Unreleased] become the new version's section, dated today" \
  "$(cat "$REL/VERSION"; grep -c "^## \[9.9.0\] — $TODAY$" "$REL/CHANGELOG.md"; grep -c '^## \[Unreleased\]' "$REL/CHANGELOG.md")" \
  "$(printf '9.9.0\n1\n0')"
check "and the release checks clean" \
  "$(python3 "$REL/tools/chiron-release.py" --check >/dev/null 2>&1; echo $?)" "0"

relfiles() { (cd "$REL" && cat VERSION CHANGELOG.md .chiron-hashes.json .chiron-seed-rules.json .claude-plugin/marketplace.json | shasum); }
echo '9.9.0' > "$REL/VERSION"
printf '# Changelog\n\n## [Unreleased]\n\n### Added\n\n## [9.9.0] — 2026-01-02\n\n- x\n' > "$REL/CHANGELOG.md"
before=$(relfiles)
code=$(python3 "$REL/tools/chiron-release.py" --bump patch >/dev/null 2>&1; echo $?)
check "an [Unreleased] with no entry refuses, and no file changes" "$code $(relfiles)" "1 $before"

printf '# Changelog\n\n## [9.9.0] — 2026-01-02\n\n- x\n' > "$REL/CHANGELOG.md"
before=$(relfiles)
code=$(python3 "$REL/tools/chiron-release.py" --bump patch >/dev/null 2>&1; echo $?)
check "no [Unreleased] and no section for the version refuses, and no file changes" \
  "$code $(relfiles)" "1 $before"

printf '# Changelog\n\n## [Unreleased]\n\n- new\n\n## [9.9.0] — 2026-01-02\n\n- quotes `### [9.9.1]` and ## [9.9.1] in prose\n' > "$REL/CHANGELOG.md"
python3 "$REL/tools/chiron-release.py" --set 9.9.1 >/dev/null 2>&1
check "a mention of the version in prose is no section: [Unreleased] is still cut" \
  "$(grep -c "^## \[9.9.1\] — $TODAY$" "$REL/CHANGELOG.md")" "1"
echo '9.9.0' > "$REL/VERSION"

printf '# Changelog\n\n## [9.9.1] — written by hand\n\n- x\n' > "$REL/CHANGELOG.md"
python3 "$REL/tools/chiron-release.py" --bump patch >/dev/null 2>&1
check "a section written for the version is left as written" \
  "$(cat "$REL/VERSION"; grep -c '^## \[9.9.1\] — written by hand$' "$REL/CHANGELOG.md")" \
  "$(printf '9.9.1\n1')"

printf '\n\033[1mResult:\033[0m %d passed, %d failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ] || exit 1
