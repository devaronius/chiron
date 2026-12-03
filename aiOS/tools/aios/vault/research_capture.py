"""
research-capture — validate and place a new note before it enters the vault.

Three subcommands:

  check <path>    Is this note ready to capture? Frontmatter for its flavour, resolvable
                  wikilinks (across the whole vault), unique basename, real body.
  suggest <text>  Which vault folder does this content belong in? Scores the vault
                  taxonomy (atlas/concepts, atlas/apis, efforts/works, calendar/..., …).
  exists <term>   Is this already documented? Matches basename, first heading and aliases
                  so a new note doesn't duplicate an existing concept.

Usage:
  python3 aiOS/tools/vault/research-capture.py check vault/atlas/concepts/foo.md
  python3 aiOS/tools/vault/research-capture.py suggest "the retry budget is three attempts"
  python3 aiOS/tools/vault/research-capture.py exists "retry budget"

Exit codes:
  0 — ready / suggestion produced
  1 — issues found that need resolution
"""
from __future__ import annotations

import argparse
import re
from collections.abc import Mapping
from pathlib import Path

from aios.vault.vault_lib import (
    Vault,
    is_clipping,
    kind_issue,
    parse_frontmatter,
    required_fields_for,
    research_author_issue,
)

MIN_BODY_CHARS = 50
DATE_BASENAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# The vault's real taxonomy. Keys are folders under vault/; values are the
# vocabulary that signals a note belongs there.
TAXONOMY: dict[str, list[str]] = {
    "atlas/concepts": [
        "concept", "definition", "terminology", "glossary", "what is", "ubiquitous",
        "enum", "status", "state", "taxonomy", "axis", "pattern", "means",
        # How our code is designed is behaviour, not a document (vault-map → documents/).
        "architecture", "convention", "structure",
        # kind: behaviour — how the code works
        "gotcha", "state machine", "layering",
    ],
    # The last-resort folder: only its four kinds score here — external, process,
    # stakeholder reference, backend request. Generic words ("guide", "build",
    # "setup") used to send design notes here and filled it up.
    "atlas/documents": [
        "vendor", "external system", "third party", "department", "device",
        "step by step", "how to", "onboarding", "deploy",
        "hand-over", "handover", "stakeholder",
        "backend request", "backend team",
        # kind: process — how the team works
        "work item", "board", "lifecycle", "commit message", "acceptance criteria",
    ],
    "atlas/apis": [
        "swagger", "openapi", "endpoint", "payload", "contract", "viewmodel",
        "schema", "request", "response", "curl",
    ],
    "atlas/personas": ["persona", "user type", "actor", "role", "operator"],
    "efforts/projects": [
        "project", "client", "customer", "rollout", "go-live", "milestone",
    ],
    "efforts/works": [
        "epic", "work in progress", "wip", "migration", "refactor", "feature",
        "implementation", "phase",
    ],
    "calendar/meetings": ["meeting", "uat", "kick-off", "kickoff", "call", "attendees", "agenda"],
    "calendar/research": [
        "research", "investigation", "spike", "findings", "comparison",
        # dated checks that expire at the next upgrade (vault-map → concepts/)
        "bottom line", "upgrade", "does bumping", "nothing changes",
    ],
    "calendar/releases": ["release", "version", "store", "changelog", "rollout notes"],
    "calendar/sprints": ["sprint", "velocity", "backlog", "retro"],
    "calendar/days": ["day note", "today", "daily log"],
}

# Domain vocabulary is per project, so it is configured rather than shipped: the entries
# in `captureKeywords` EXTEND the framework taxonomy above instead of replacing it, so a
# vault gains its own terms without forking this file.
def build_taxonomy(capture_keywords: Mapping) -> dict[str, list[str]]:
    taxonomy = {folder: list(words) for folder, words in TAXONOMY.items()}
    for _folder, _words in capture_keywords.items():
        taxonomy.setdefault(_folder, []).extend(str(w) for w in _words)
    return taxonomy


# ── check ──────────────────────────────────────────────────────

def _date_pair_exempt(abs_path: Path, others: list[Path], source: Path) -> bool:
    """One note per calendar subfolder per date is by design, not a duplicate.

    Mirrors `vault-lint.check_duplicate_basenames`: a date names both a
    calendar/days/ note and a calendar/briefings/ note, and the vault links them
    path-style ([[briefings/2026-07-23]]). Without this the two tools disagree and
    every day note reports one permanent false positive.
    """
    if not DATE_BASENAME_RE.match(abs_path.stem):
        return False
    try:
        paths = [abs_path.relative_to(source).as_posix()] + [
            p.relative_to(source).as_posix() for p in others
        ]
    except ValueError:
        return False  # checking a file outside the vault — no exemption applies
    folders = {p.rsplit("/", 1)[0] for p in paths}
    return len(folders) == len(paths) and all(f.startswith("calendar/") for f in folders)


def check_note_ready(note_path: Path, vault: Vault) -> list[str]:
    source = vault.source
    if not note_path.exists():
        return [f"[FATAL] File not found: {note_path}"]

    abs_path = note_path.resolve()
    fm, body = parse_frontmatter(abs_path.read_text(encoding="utf-8"))
    note = {
        "path": abs_path.name, "abspath": abs_path, "basename": abs_path.stem,
        "frontmatter": fm, "body": body.strip(),
    }
    issues: list[str] = []

    missing = required_fields_for(note) - set(fm.keys())
    if missing:
        kind = "clipping" if is_clipping(note) else "note"
        issues.append(f"[FATAL] {kind} missing required frontmatter: {', '.join(sorted(missing))}")

    # Duplicate basename: any OTHER vault note already using this stem.
    others = [
        p for p in source.rglob("*.md")
        if p.stem == abs_path.stem and p.resolve() != abs_path
    ]
    if others and not _date_pair_exempt(abs_path, others, source):
        where = ", ".join(p.relative_to(source).as_posix() for p in others)
        issues.append(f"[DUPE] Basename '{abs_path.stem}' already used by: {where}")

    try:
        rel_path = abs_path.relative_to(source.resolve()).as_posix()
    except ValueError:
        rel_path = ""  # checking a file outside the vault — the folder rule does not apply
    note["basename"] = abs_path.stem
    problem = kind_issue(note, rel_path)
    if problem:
        tag, reason = problem
        issues.append(f"[{tag}] {reason}")

    problem = research_author_issue(note, rel_path)
    if problem:
        tag, reason = problem
        issues.append(f"[{tag}] {reason}")

    for t in vault.unresolved_targets(note, vault.resolvable_basenames()):
        issues.append(f"[BROKEN] Wikilink [[{t}]] resolves to nothing in the vault")

    if len(note["body"]) < MIN_BODY_CHARS:
        issues.append(f"[EMPTY] Body has only {len(note['body'])} chars — too short to be useful")

    return issues


# ── suggest ────────────────────────────────────────────────────

def suggest_location(text: str, taxonomy: Mapping[str, list[str]] = TAXONOMY) -> dict[str, int]:
    low = text.lower()
    scores = {
        folder: sum(1 for kw in kws if kw in low)
        for folder, kws in taxonomy.items()
    }
    scores = {k: v for k, v in scores.items() if v > 0}
    if not scores:
        # No signal — concepts is the vault's default home for a new idea.
        scores["atlas/concepts"] = 1
    return dict(sorted(scores.items(), key=lambda kv: kv[1], reverse=True))


# ── exists ─────────────────────────────────────────────────────

def _normalise(text: str) -> str:
    """Fold separators so `person identity` and `person_identity` are one term."""
    return re.sub(r"[\s_-]+", " ", text.strip().lower())


def check_existing_term(term: str, vault: Vault) -> list[str]:
    """Notes already covering `term`, one line each, listing every axis that hit.

    Basenames are compared **after normalising separators**. Vault basenames are
    snake_case, so exact equality never fired for a term anybody would actually
    type — only for the literal filename. Title and alias stay substring matches:
    they are prose, and a caller searching `personRefId` should find
    `# Person identity — what personRefId is`. That looser reach is why the
    basename axis can stay exact-after-normalising without costing recall.
    """
    low = term.lower()
    wanted = _normalise(term)
    hits: dict[str, list[str]] = {}

    def record(rel: str, reason: str) -> None:
        reasons = hits.setdefault(rel, [])
        if reason not in reasons:
            reasons.append(reason)

    for note in vault.load_notes():
        rel = note["path"]
        if _normalise(note["basename"]) == wanted:
            record(rel, "basename match")
        m = re.search(r"^#\s+(.+)$", note["body"], re.MULTILINE)
        if m and low in m.group(1).lower():
            record(rel, f"title match: '{m.group(1).strip()}'")
        aliases = note["frontmatter"].get("aliases", [])
        if isinstance(aliases, str):
            aliases = [aliases]
        for alias in aliases:
            if alias and low in str(alias).lower():
                record(rel, f"alias match: '{alias}'")

    # One line per note, not per axis — the count then reads as "notes found".
    return [f"{rel} ({'; '.join(reasons)})" for rel, reasons in hits.items()]


# ── Main ───────────────────────────────────────────────────────

def main(argv: list[str] | None = None, vault: Vault | None = None) -> int:
    vault = vault or Vault.default()
    ap = argparse.ArgumentParser(description="Validate and place a note before capture.")
    sub = ap.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check", help="Check whether a note is ready to capture")
    p_check.add_argument("path", type=Path, help="Path to the .md file")

    p_sug = sub.add_parser("suggest", help="Suggest a vault folder for unfiled text")
    p_sug.add_argument("text", type=str, help="Content to analyse")

    p_ex = sub.add_parser("exists", help="Check whether a term is already documented")
    p_ex.add_argument("term", type=str, help="Term to search for")

    args = ap.parse_args(argv)

    if args.command == "check":
        issues = check_note_ready(args.path, vault)
        if issues:
            print(f"❌ {args.path.name} is NOT ready to capture:\n")
            for i in issues:
                print(f"  {i}")
            return 1
        print(f"✓ {args.path.name} is ready to capture!")
        return 0

    if args.command == "suggest":
        print("Suggested vault locations:\n")
        for loc, score in suggest_location(args.text, build_taxonomy(vault.config["captureKeywords"])).items():
            print(f"  {loc}/ (score: {score})")
        return 0

    results = check_existing_term(args.term, vault)
    if results:
        print(f"Found {len(results)} match(es) for '{args.term}':\n")
        for r in results:
            print(f"  - {r}")
    else:
        print(f"No existing notes found for '{args.term}'.")
    return 0
