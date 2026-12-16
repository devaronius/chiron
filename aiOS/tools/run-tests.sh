#!/usr/bin/env bash
# Every Python test suite the aiOS and its skills ship.
#
#   aiOS/tools/run-tests.sh              all suites
#   aiOS/tools/run-tests.sh -v           unittest's per-test output
#   aiOS/tools/run-tests.sh --coverage   line coverage over aiOS/tools and .claude
#   aiOS/tools/run-tests.sh --list       the suites a run would run, and run none
#
# No network, no fixtures outside a temp directory, nothing that needs a PAT: the tools
# under test are pure, and the ones that are not are stubbed by their own suites.
#
# It lives in `aiOS/tools/` rather than under `.claude/` because the aiOS is the
# vendor-neutral ring — a repo with no Claude Code in front of it still has to be able to
# verify its own tooling.
set -uo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"      # repo root
mode="${1:-}"
failed=()
found=0

# Discovered, not listed. A hardcoded roster is how a suite goes unrun for a week: the
# tests exist, the runner does not know about them, and nothing says so. Both rings are
# searched — `aiOS/tools/**/tests` (the framework's own) and `.claude/**/tests` (the
# skills and hooks, which ship their tests beside them).
# A `tests/` folder with no `test_*.py` is not a suite: a retired suite leaves its folder
# behind (the installer deletes files, not directories), and unittest fails one that ran
# nothing.
suites="$(find "$here/aiOS/tools" "$here/.claude" -type d -name tests -not -path '*/__pycache__/*' 2>/dev/null \
          | while read -r d; do ls "$d"/test_*.py >/dev/null 2>&1 && printf '%s\n' "$d"; done | sort)"

# `--list` is the same discovery with nothing run, so a project's own structure test can
# ask which `tests/` folders are covered instead of copying the `find` above.
case " $* " in *" --list "*) mode="--list" ;; esac          # wherever it stands
if [ "$mode" = "--list" ]; then
  if [ -z "$suites" ]; then
    echo "No test suites found under aiOS/tools/**/tests or .claude/**/tests." >&2
    exit 1
  fi
  while IFS= read -r suite; do printf '%s\n' "${suite#"$here"/}"; done <<<"$suites"
  exit 0
fi

# The suites commit in throwaway repos, and so do the tools they drive. Under the caller's
# global git config each of those commits is signed with the caller's own key when they set
# commit.gpgsign, and waits on their gpg-agent: a slow or failing agent turns into test
# errors that pass on a re-run (#132). So git reads a config of the run's own — an identity,
# no signing — and neither the caller's global nor the system one.
gitconfig="$(mktemp "${TMPDIR:-/tmp}/run-tests-gitconfig.XXXXXX")"
trap 'rm -f "$gitconfig"' EXIT
printf '[user]\n\tname = run-tests\n\temail = run-tests@example.com\n[commit]\n\tgpgsign = false\n[tag]\n\tgpgsign = false\n' > "$gitconfig"
export GIT_CONFIG_GLOBAL="$gitconfig" GIT_CONFIG_NOSYSTEM=1

# A suite gets an empty stdin: one that read the real one would eat the list of suites
# still to run, or wait on a terminal for ever.
run_suite () {                                   # $1 = suite dir, $2 = label
  if [ "$mode" = "-v" ]; then
    printf '%s\n' "--- $2"
    $PY -m unittest discover -s "$1" -v </dev/null
  else
    local output status
    output="$($PY -m unittest discover -s "$1" 2>&1 </dev/null)"; status=$?
    printf '%-44s %s\n' "$2" "$(printf '%s' "$output" | grep -E '^(OK|FAILED|Ran)' | tr '\n' ' ')"
    [ $status -eq 0 ] || printf '%s\n' "$output"
    return $status
  fi
}

PY="python3"
if [ "$mode" = "--coverage" ]; then
  if python3 -c 'import coverage' 2>/dev/null; then
    PY="python3 -m coverage run --append --source=$here/aiOS/tools,$here/.claude"
    python3 -m coverage erase
  else
    # Saying so beats reporting "no coverage" as if it were 0%.
    echo "coverage.py is not installed — running the suites without it (pip install coverage)"
    mode=""
  fi
fi

# Read by line, never split on spaces: a path with a space in it is still one suite.
while IFS= read -r suite; do
  [ -n "$suite" ] || continue
  found=$((found + 1))
  run_suite "$suite" "${suite#"$here"/}"
  [ $? -eq 0 ] || failed+=("${suite#"$here"/}")
done <<<"$suites"

echo
# An unmatched glob would otherwise exit 0 having run nothing — a green result that
# tested nothing is worse than a red one.
if [ "$found" -eq 0 ]; then
  echo "No test suites found under aiOS/tools/**/tests or .claude/**/tests." >&2
  exit 1
fi

if [ "$mode" = "--coverage" ]; then
  echo
  python3 -m coverage report --skip-empty
fi

if [ ${#failed[@]} -eq 0 ]; then
  echo "all $found suites pass"
else
  printf 'FAILED: %s\n' "${failed[*]}"
  exit 1
fi
