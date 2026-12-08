"""
vault-lint — vault structural health check & lint.

Runs structural checks over vault/ and reports issues:
  [FATAL]   — missing required frontmatter fields (note is malformed)
  [BROKEN]  — wikilink [[target]] resolves to nothing anywhere in the vault
  [ORPHAN]  — note is not referenced by any other note (and isn't a root note)
  [EMPTY]   — note has only frontmatter, no substantive body content
  [DUPE]    — two notes share the same basename (basename must be unique)
  [INBOX-LINK] — a filed note links to a note still in the `+/` inbox
  [DOC-KIND] — an atlas/documents/ note has no allowed `kind:` (see vault-map)
  [CONCEPT-KIND] — an atlas/concepts/ note is not `kind: domain` or `kind: behaviour`
  [RESEARCH-AUTHOR] — a calendar/research/ note has no `author:`, or an empty one
  [DAY-CITE] — a note outside calendar/days/ cites a day note, where day notes are
               scratch (`days` not in `calendar.cadence`)
  [STALE]   — wiki is out of sync with the vault (delegates to wiki-sync)
  [AGENT-LANE] — an agent-lane open item the project's queue selector would skip for a
              reason only a person clears. Runs only where a selector is installed at
              aiOS/tools/vault/local/queue-select.py; chiron ships none, so without one
              there is nothing to check and the check reports nothing.
  [INFO]    — informational: notes with no sources cited; shipped efforts due for a
              stub (RETIRE)

Two things this checks that a naive linter gets wrong:

  * Wikilinks resolve across the WHOLE vault root and aiOS, not just vault/. The
    briefing note sits at the vault root; a compiled note lives in wiki/; `[[vault-map]]`
    is an aiOS map. Resolving against vault alone reported 61 broken links of which only ~14
    were real.
  * Required frontmatter is per note flavour. Raw API clippings under atlas/apis/
    carry title/source/created, not up/related/created.

Usage:
  python3 aiOS/tools/vault/vault-lint.py              # full report (exit 1 if issues)
  python3 aiOS/tools/vault/vault-lint.py --quiet      # summary line only
  python3 aiOS/tools/vault/vault-lint.py --fix        # auto-fix what's fixable
  python3 aiOS/tools/vault/vault-lint.py --categories # print category coverage table

Auto-fix (--fix) handles adding a missing 'created' date to an otherwise well-formed
note. Everything else needs human judgment.

Exit codes:
  0 — no issues found
  1 — issues found, or error
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Mapping
from pathlib import Path

from aios.core.config import config_path
from aios.vault.vault_lib import (
    DEFAULT_CONFIG,
    MIN_BODY_CHARS,
    WIKILINK_RE,
    Vault,
    is_clipping,
    kind_issue,
    link_targets,
    required_fields_for,
    research_author_issue,
)


# ── Checks ─────────────────────────────────────────────────────

def check_required_fields(notes: list[dict]) -> list[str]:
    """Notes missing the frontmatter fields their flavour requires."""
    issues = []
    for n in notes:
        missing = required_fields_for(n) - set(n["frontmatter"].keys())
        if missing:
            kind = "clipping" if is_clipping(n) else "note"
            issues.append(
                f"[FATAL] {n['path']}: {kind} missing required fields: {', '.join(sorted(missing))}"
            )
    return issues


def check_broken_wikilinks(notes: list[dict], vault: Vault) -> list[str]:
    """Wikilinks resolving to nothing, grouped by TARGET rather than by source note.

    One absent note is one problem, not N. Reporting per-source turned four missing week
    notes into 19 lines and buried the fact that the fix is "write four notes".
    """
    known = vault.resolvable_basenames()
    by_target: dict[str, list[str]] = {}
    for n in notes:
        for t in vault.unresolved_targets(n, known):
            by_target.setdefault(t, []).append(n["path"])

    issues = []
    for target, sources in sorted(by_target.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        shown = ", ".join(sorted(sources)[:4])
        more = f" (+{len(sources) - 4} more)" if len(sources) > 4 else ""
        issues.append(
            f"[BROKEN] [[{target}]] does not exist — linked from {len(sources)} note(s): {shown}{more}"
        )
    return issues


def check_orphans(notes: list[dict], root_notes: set[str]) -> list[str]:
    """Notes no other note points at (excluding declared entry points)."""
    referenced: set[str] = set()
    for n in notes:
        referenced |= {t.split("/")[-1] for t in link_targets(n)}
        # Plain (non-wikilink) string references in up/related still count.
        for field in ("up", "related"):
            val = n["frontmatter"].get(field, [])
            if isinstance(val, str):
                val = [val]
            for item in val:
                s = str(item).strip()
                if s and "[[" not in s:
                    referenced.add(s)

    issues = []
    for n in notes:
        bn = n["basename"]
        if bn in root_notes:
            continue
        # Chronological records are reached by DATE, not by inbound link — a day note or
        # briefing nobody links to is normal. Their real index is the sprint note they
        # link as parent, and coverage-gap reports a missing one via sprint-note-missing;
        # double-reporting it here as N orphans hides the single root cause.
        if DATE_BASENAME_RE.match(bn) and n["path"].startswith("calendar/"):
            continue
        # A raw clipping is a SOURCE document. Its consumer is the compiled wiki note
        # that cites it, not an inbound vault wikilink — every clipping in this vault is
        # cited by a wiki note while none is linked from another vault note. Whether
        # a clipping was ever compiled is wiki-sync's UNCOVERED bucket, not ours.
        if is_clipping(n):
            continue
        # A note referenced only by itself is still an orphan.
        others = referenced - {bn} if bn not in referenced else referenced
        if bn not in others:
            issues.append(f"[ORPHAN] {n['path']}: not referenced by any other note")
    return issues


INBOX_PREFIX = "+/"


def check_inbox_links(notes: list[dict]) -> list[str]:
    """Filed notes linking to a note that is still in the `+/` inbox.

    The inbox holds unfiled capture that moves out when processed, so a filed note
    depending on one depends on something about to move. Grouped by target like
    [BROKEN]: filing one inbox note fixes every link to it. Found when a bulk import
    left thirteen notes in `+/` and six of them were already linked from filed notes.
    """
    inbox = {n["basename"]: n["path"] for n in notes if n["path"].startswith(INBOX_PREFIX)}
    by_target: dict[str, list[str]] = {}
    for n in notes:
        if n["path"].startswith(INBOX_PREFIX):
            continue
        for t in link_targets(n):
            tail = t.split("|")[0].split("#")[0].split("/")[-1].strip()
            if tail in inbox:
                by_target.setdefault(tail, []).append(n["path"])

    issues = []
    for target, sources in sorted(by_target.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        unique = sorted(set(sources))
        shown = ", ".join(unique[:4])
        more = f" (+{len(unique) - 4} more)" if len(unique) > 4 else ""
        issues.append(
            f"[INBOX-LINK] [[{target}]] is still in the inbox ({inbox[target]}) — file it; "
            f"linked from {len(unique)} filed note(s): {shown}{more}"
        )
    return issues


def check_research_authors(notes: list[dict]) -> list[str]:
    """Research notes with no `author:`, or an empty one."""
    issues = []
    for n in notes:
        problem = research_author_issue(n, n["path"])
        if problem:
            tag, reason = problem
            issues.append(f"[{tag}] {n['path']}: {reason}")
    return issues

def check_note_kinds(notes: list[dict]) -> list[str]:
    """Notes in a kinded folder (documents, concepts) whose `kind:` is missing or unknown."""
    issues = []
    for n in notes:
        problem = kind_issue(n, n["path"])
        if problem:
            tag, reason = problem
            issues.append(f"[{tag}] {n['path']}: {reason}")
    return issues


# Any prefix may lead to `calendar/days/` (sources are often repo-relative), but a dated
# note in another folder, such as `calendar/meetings/`, is not a day note.
DAY_NAME_RE = re.compile(r"^(?:(?:.*/)?calendar/days/|days/)?(\d{4}-\d{2}-\d{2})(?:\.md)?$")
# `Other: calendar/days/…` cites a note in another vault by that vault's name: history
# from where the note came from, not a link into this vault's days. A URL scheme
# (`https://`) is not a vault name.
OTHER_VAULT_RE = re.compile(r"^[A-Za-z][\w.-]*:(?!//)")


def day_notes_are_scratch(vault: Vault) -> bool:
    """Whether day notes are optional scratch here, so citing one is a fault.

    A vault that keeps a day note for every working day (`days` in `calendar.cadence`,
    chiron's default) cites them on purpose — the daily briefing names today's day note
    as its primary source. One that dropped them from the cadence (MobileCarrier) builds
    its records elsewhere, and a citation breaks when the day is deleted.
    """
    calendar = vault.config.get("calendar") or {}
    cadence = calendar.get("cadence", DEFAULT_CONFIG["calendar"]["cadence"])
    return "days" not in cadence


def check_day_citations(notes: list[dict]) -> list[str]:
    """Notes outside `calendar/days/` that cite a day note — by wikilink, or a bare date or path in `sources:` or `related:`.

    Day notes are optional scratch: the sprint note is built from durable records, so a
    missing or deleted day must cost nothing. Where concept notes cited days by bare date,
    every sprint merge that deleted those days broke the citations. A source prefixed with
    another vault's name (`Other: calendar/days/…`) points into that vault and is history,
    not a link.
    """
    issues = []
    for n in notes:
        if n["path"].startswith("calendar/days/"):
            continue
        dates: set[str] = set()
        for t in link_targets(n):
            m = DAY_NAME_RE.match(t.split("|")[0].split("#")[0].strip())
            if m:
                dates.add(m.group(1))
        cited = [n["frontmatter"].get(key) or [] for key in ("sources", "related")]
        for item in [x for c in cited for x in ([c] if isinstance(c, str) else c)]:
            text = str(item).strip()
            if OTHER_VAULT_RE.match(text):
                continue
            link = WIKILINK_RE.fullmatch(text)
            m = DAY_NAME_RE.match(link.group(1).strip() if link else text)
            if m:
                dates.add(m.group(1))
        if dates:
            issues.append(
                f"[DAY-CITE] {n['path']}: cites day note(s) {', '.join(sorted(dates))} — "
                "cite the commit, PR, ticket, effort or sprint note instead"
            )
    return issues


def check_empty_notes(notes: list[dict]) -> list[str]:
    return [
        f"[EMPTY] {n['path']}: only {len(n['body'])} chars of body content"
        for n in notes
        if len(n["body"]) < MIN_BODY_CHARS
    ]


DATE_BASENAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def check_duplicate_basenames(notes: list[dict]) -> list[str]:
    """Basenames used more than once.

    Exempts the vault's deliberate one-per-date-per-kind shape: a date may name both a
    calendar/days/ note and a calendar/briefings/ note. That collision is structural, and
    the vault already works around it by linking path-style ([[briefings/2026-07-23]]).
    Flagging it would add one permanent false positive per date.
    """
    by_name: Counter = Counter(n["basename"] for n in notes)
    issues = []
    for name, count in by_name.most_common():
        if count <= 1:
            continue
        paths = [n["path"] for n in notes if n["basename"] == name]
        if DATE_BASENAME_RE.match(name):
            folders = {p.rsplit("/", 1)[0] for p in paths}
            # One note per calendar subfolder is by design; two in the same one is not.
            if len(folders) == len(paths) and all(f.startswith("calendar/") for f in folders):
                continue
        issues.append(f"[DUPE] basename '{name}' used {count} times: {' | '.join(paths)}")
    return issues


def check_wiki_sync(aios_dir: Path) -> list[str]:
    """Delegate wiki drift detection to wiki-sync.py."""
    issues = []
    script = aios_dir / "tools" / "wiki" / "wiki-sync.py"
    try:
        result = subprocess.run(
            [sys.executable, str(script), "--quiet"],
            capture_output=True, text=True, timeout=30,
        )
        if result.returncode != 0:
            for line in result.stdout.splitlines():
                if "Summary:" in line:
                    issues.append(f"[STALE] wiki drift detected: {line.strip()}")
    except FileNotFoundError:
        issues.append("[STALE] wiki-sync.py not found — cannot check sync status")
    except subprocess.TimeoutExpired:
        issues.append("[STALE] wiki-sync timed out")
    return issues


QUEUE_SELECT = Path("tools") / "vault" / "local" / "queue-select.py"


def _agent_lane_issues(skipped: list[dict]) -> list[str]:
    """One issue per agent-lane item the queue skips for a reason only a person clears
    (the selector marks them `fix: "person"`)."""
    return [f"[AGENT-LANE] {i['desc'][:80].rstrip()} [{i['src']}] — {i['reason']}"
            for i in skipped if i.get("fix") == "person"]


def check_agent_lane(aios_dir: Path) -> list[str]:
    """Run the queue's own selection over the agent lane, so an item it can never work
    fails here, at raise or merge time, not silently at the queue's next scheduled run.
    Board facts are not read: only skips that need no board are a person's to fix.

    The selection is the project's own: this uses a queue selector when one is installed
    at `aiOS/tools/vault/local/queue-select.py` (it reads the lane as JSON on stdin and
    prints `{"skipped": [...]}`). chiron ships no agent queue, so where no selector is
    installed there is no lane to check: no issue, and no error line. Once one is
    installed, a lane that cannot be read fails rather than passing silently.
    """
    tools = aios_dir / "tools" / "vault"
    config = config_path(aios_dir)
    if not (aios_dir / QUEUE_SELECT).is_file():
        return []
    try:
        lane = subprocess.run(
            [sys.executable, str(tools / "open-items.py"), "--lane", "agent", "--all", "--json"],
            capture_output=True, text=True, timeout=60, check=True)
        # The lint reads no board, so a `blocked-by::` ticket would read as "state unknown"
        # and the queue would skip the item at "waits on" before its ticket gate: a
        # ticketless item with a blocker would pass the lint for ever.
        payload = json.loads(lane.stdout)
        for item in payload["items"]:
            item["blocked_by"] = []
        picked = subprocess.run(
            [sys.executable, str(aios_dir / QUEUE_SELECT), str(config)],
            input=json.dumps(payload), capture_output=True, text=True, timeout=60, check=True)
        skipped = json.loads(picked.stdout)["skipped"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as exc:
        return [f"[AGENT-LANE] cannot check the agent lane: {type(exc).__name__}"]
    return _agent_lane_issues(skipped)


def check_missing_sources(notes: list[dict]) -> list[str]:
    """Notes citing nothing.

    Clippings cite their origin in `source:` (singular) — that IS their traceability.
    note-review.py applies the same exemption; without it the two tools disagree about
    the same file (atlas/apis clippings scored EXCELLENT there and INFO here).
    """
    issues = []
    for n in notes:
        if not n["body"]:
            continue
        fm = n["frontmatter"]
        if fm.get("sources") or (is_clipping(n) and fm.get("source")):
            continue
        issues.append(f"[INFO] {n['path']}: no sources cited")
    return issues


def workdays_between(start: datetime.date, end: datetime.date) -> int:
    """Mon–Fri days after `start` up to and including `end`."""
    days, d = 0, start
    while d < end:
        d += datetime.timedelta(days=1)
        if d.weekday() < 5:
            days += 1
    return days


def check_retire_due(notes: list[dict], config: Mapping,
                     today: datetime.date | None = None) -> list[str]:
    """Shipped efforts past their whole-note window that are not yet a stub.

    Informational, not blocking: the stub is written in a session with a human present
    (every claim re-verified against code before it moves to atlas), so this only says
    which notes are due. A note with `stub:` set is already retired.
    """
    today = today or datetime.date.today()
    threshold = int((config.get("efforts") or {}).get("stubAfterWorkdays", 14))
    issues = []
    for n in notes:
        fm = n["frontmatter"]
        if not n["path"].startswith("efforts/works/") or str(fm.get("status", "")).strip() != "shipped":
            continue
        if str(fm.get("stub", "")).strip():
            continue
        raw = str(fm.get("shipped", "")).strip()
        try:
            shipped = datetime.date.fromisoformat(raw)
        except ValueError:
            issues.append(
                f"[INFO] RETIRE {n['path']}: status is shipped but `shipped:` is "
                f"{'missing' if not raw else f'not a date ({raw})'} — add the ship date"
            )
            continue
        age = workdays_between(shipped, today)
        if age >= threshold:
            issues.append(
                f"[INFO] RETIRE {n['path']}: shipped {shipped}, {age} workdays ago "
                f"(stub after {threshold}) — distil into atlas and replace with a stub"
            )
    return issues


def run_checks(notes: list[dict], vault: Vault, with_wiki: bool = True) -> list[str]:
    issues: list[str] = []
    issues += check_required_fields(notes)
    issues += check_broken_wikilinks(notes, vault)
    issues += check_orphans(notes, vault.root_notes)
    issues += check_inbox_links(notes)
    issues += check_note_kinds(notes)
    issues += check_research_authors(notes)
    if day_notes_are_scratch(vault):
        issues += check_day_citations(notes)
    issues += check_empty_notes(notes)
    issues += check_duplicate_basenames(notes)
    if with_wiki:  # the checks that run another script, as a subprocess
        issues += check_wiki_sync(vault.aios_dir)
        issues += check_agent_lane(vault.aios_dir)
    issues += check_missing_sources(notes)
    issues += check_retire_due(notes, vault.config)
    return issues


# The blocking tags, in report order. One list, so a new check cannot be counted in the
# exit code yet missing from the listing and the summary (as RESEARCH-AUTHOR once was).
BLOCKING = ("FATAL", "BROKEN", "ORPHAN", "INBOX-LINK", "DOC-KIND", "CONCEPT-KIND",
            "RESEARCH-AUTHOR", "DAY-CITE", "EMPTY", "DUPE", "STALE", "AGENT-LANE")


# ── Coverage stats ─────────────────────────────────────────────

def print_categories(notes: list[dict]):
    subcats: dict[str, dict[str, list[str]]] = {}
    for n in notes:
        parts = n["path"].split("/")
        top = parts[0] if len(parts) >= 2 else "(root)"
        sub = parts[1] if len(parts) >= 3 else "(direct)"
        subcats.setdefault(top, {}).setdefault(sub, []).append(n["path"])

    print("\n── Category coverage ──\n")
    for top in sorted(subcats):
        print(f"  {top}/")
        for sub in sorted(subcats[top]):
            print(f"    {sub}/ — {len(subcats[top][sub])} note(s)")


def print_summary(issues: list[str], notes: list[dict]):
    counts = {
        p: sum(1 for i in issues if i.startswith(f"[{p}]"))
        for p in (*BLOCKING, "INFO")
    }
    parts = [
        f"{counts[k]} {label}"
        for k, label in (
            ("FATAL", "fatal"), ("BROKEN", "broken links"), ("ORPHAN", "orphans"),
            ("INBOX-LINK", "inbox links"), ("DOC-KIND", "document kinds"),
            ("CONCEPT-KIND", "concept kinds"), ("RESEARCH-AUTHOR", "research authors"),
            ("DAY-CITE", "day citations"),
            ("EMPTY", "empty"), ("DUPE", "duplicates"), ("STALE", "stale wiki"),
            ("AGENT-LANE", "agent-lane items"),
        )
        if counts[k]
    ]
    severity = "clean" if not parts else "ISSUES FOUND"
    print(
        f"\nSummary: {severity} — {len(notes)} notes scanned, "
        f"{counts['INFO']} info" + (f", {', '.join(parts)}" if parts else "")
    )


# ── Auto-fix ───────────────────────────────────────────────────

def apply_fixes(notes: list[dict]) -> int:
    """Add a missing 'created' field to notes that are otherwise well-formed."""
    fixed = 0
    today = datetime.date.today().isoformat()
    for n in notes:
        fm = n["frontmatter"]
        if "created" in fm:
            continue
        anchor = "related" if "related" in fm else ("source" if "source" in fm else None)
        if anchor is None:
            continue
        text = n["abspath"].read_text(encoding="utf-8")
        lines, out, done = text.split("\n"), [], False
        for line in lines:
            out.append(line)
            if not done and re.match(rf"^\s*{anchor}:\s*", line):
                out.append(f"created: {today}")
                done = True
        if done:
            n["abspath"].write_text("\n".join(out), encoding="utf-8")
            fixed += 1
    return fixed


# ── Main ───────────────────────────────────────────────────────

def main(argv: list[str] | None = None, vault: Vault | None = None) -> int:
    vault = vault or Vault.default()
    ap = argparse.ArgumentParser(
        # No abbreviations: `--fi` must not silently become `--fix`.
        # inspector-scope.py allowlists the flags a reviewer may pass, and argparse
        # accepting a prefix would let one through a reviewer never typed.
        allow_abbrev=False, description="Vault structural health check & lint.")
    ap.add_argument("-q", "--quiet", action="store_true", help="Print only the summary line.")
    ap.add_argument("-f", "--fix", action="store_true", help="Auto-fix missing 'created' fields.")
    ap.add_argument("-c", "--categories", action="store_true", help="Print category coverage table.")
    args = ap.parse_args(argv)

    notes = vault.load_notes()
    if not notes:
        print(f"[FATAL] no notes found at {vault.source}", file=sys.stderr)
        return 1

    if not args.quiet:
        print(f"vault-lint   ({vault.source}) — {len(notes)} notes scanned\n")

    if args.fix:
        fixed = apply_fixes(notes)
        if fixed:
            print(f"✓ Fixed {fixed} note(s): added missing 'created' field.\n")
        notes = vault.load_notes()

    issues = run_checks(notes, vault)
    has_issues = any(not i.startswith("[INFO]") for i in issues)

    if not args.quiet:
        for prefix in BLOCKING:
            items = [i for i in issues if i.startswith(f"[{prefix}]")]
            if items:
                print(f"  {prefix} ({len(items)})")
                for item in items:
                    print(f"    {item}")
                print()

        info_items = [i for i in issues if i.startswith("[INFO]")]
        if info_items:
            print(f"  INFO ({len(info_items)} — informational, not blocking)")
            for item in info_items:
                print(f"    {item}")
            print()

        if args.categories:
            print_categories(notes)

    # The summary line is the whole point of --quiet, so it prints in both modes.
    print_summary(issues, notes)

    return 1 if has_issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
