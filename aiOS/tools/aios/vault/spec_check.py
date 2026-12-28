"""What the librarian's spec-vs-code step reads: each active effort and the code it names.

The judgment — does the code do what the note specifies? — is the model's, in the daily
sweep (`librarian.runbook.md`, step 5). This module does the part a script can: which
efforts are active, which of the paths each one names exist as code, which efforts the
sweep must leave alone, and which disagreements a person already promoted to an open item
that is still open, so the sweep does not propose them again.

    spec-check.py                          JSON: {"efforts": [...], "skipped": [...]}
    spec-check.py --compared NOTE          record that NOTE was compared today: it agrees
    spec-check.py --compared NOTE --found FILE    the same, keeping what it disagrees on

A sweep compares only a few efforts, so they take turns: `efforts` starts with the one
never compared, then the one compared longest ago, and ends with those that name no code.
Each carries when it was last `compared` and the proposals it `found` then. The report is
rebuilt on every sweep, so without `found` a proposal would vanish on the next one.

The record is machine-local, beside the claims, and never committed: in the vault it would
turn every quiet sweep into a change to review, and go with a sweep that is discarded.
Losing it only starts the turns over.

An effort is a note under `efforts/works/` with `status: active`. A note marked
`[branch:: effort/<slug>]` is skipped: the copy on the base branch is stale by design, so
judging it against the code would report the effort's own progress as drift.

A promoted disagreement is an open item in the effort note whose description starts
`Spec vs code: <what differs>.`; its `title::`, else that `<what differs>`, is how a rerun
knows it.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

from aios.vault.open_items.claims import claims_dir
from aios.vault.open_items.items import (
    BACKTICKED, PATHISH, bare_path_re, branch_of, path_roots, scan_notes)
from aios.vault.vault_lib import Vault, parse_frontmatter

# The prefix a promoted disagreement's description starts with, any case, bold or not,
# the colon inside the bold or after it.
PREFIX_RE = re.compile(r"^\s*\**\s*spec vs code\s*(?::\s*\**|\**\s*:)\s*(.*)$", re.I | re.S)
WORKS = "efforts/works/"
# A line reference after a path: `pin.dart:42`, `pin.dart:42-60`, `pin.dart#L42`.
LINE_REF = re.compile(r"(?::\d+(?:-\d+)?|#L\d+(?:-L?\d+)?)$")


def _path(token: str) -> str:
    return LINE_REF.sub("", token.strip().rstrip(",;:."))


def raised_key(desc: str) -> str | None:
    """`<what differs>` of a promoted disagreement, from its description: the text after
    the prefix up to the first full stop. None when the item is no promoted one."""
    m = PREFIX_RE.match(desc)
    if m is None:
        return None
    return re.split(r"\.(?:\s|$)", m.group(1), maxsplit=1)[0].strip()


def named_paths(text: str, roots: tuple[str, ...]) -> list[str]:
    """Every path the note names, in order, de-duplicated: backticked anywhere, bare only
    under a known repo folder ([roots]). Whether it exists is the caller's question."""
    out: list[str] = []
    for m in BACKTICKED.finditer(text):
        t = _path(m.group(1))
        if PATHISH.match(t) and "/" in t and t not in out:
            out.append(t)
    bare = bare_path_re(roots)
    if bare is not None:
        for m in bare.finditer(BACKTICKED.sub(lambda m: " " * len(m.group()), text)):
            t = _path(m.group(1))
            if t not in out:
                out.append(t)
    return out


def _is_code(vault: Vault, rel: str) -> bool:
    """A path inside the repo that exists, is not part of the vault, and is narrower than
    a top-level folder: a note that says "everything under `apps/`" points at the whole
    codebase, not at code to read."""
    if len([p for p in rel.split("/") if p not in ("", ".")]) < 2:
        return False
    root = vault.repo_root.resolve()
    path = (vault.repo_root / rel).resolve()
    if not path.is_relative_to(root) or not path.exists():
        return False
    notes = ((vault.source, vault.wiki) if vault.config["vaultAtRepoRoot"]
             else (vault.root,))
    return not any(path.is_relative_to(n.resolve()) for n in notes)


def record_path() -> Path:
    """This machine's record, shared by every worktree of the repository."""
    return claims_dir().parent / "spec-checks.json"


def read_record(path: Path) -> dict[str, dict]:
    """Note → {"compared": <ISO date>, "found": <markdown>}. An unreadable record, or entry,
    counts as never compared: it may cost a repeat, never a sweep."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {note: e for note, e in data.items()
            if isinstance(e, dict) and isinstance(e.get("compared"), str)
            and isinstance(e.get("found"), str)}


def write_record(path: Path, record: dict[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")   # whole or not at all
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def survey(vault: Vault, record: dict[str, dict] | None = None) -> dict:
    """The active efforts in the order their turn comes, each with the code it names, the
    disagreements already raised and its last comparison from [record], and the efforts the
    sweep must leave alone, with why."""
    record = record or {}
    roots = path_roots(vault)
    notes = []
    for path in sorted((vault.source / WORKS).glob("*.md")):
        rel = path.relative_to(vault.source).as_posix()
        notes.append((rel, path.read_text(encoding="utf-8")))
    efforts, skipped = [], []
    for rel, text in notes:
        status = str(parse_frontmatter(text)[0].get("status") or "").strip().lower()
        if status != "active":
            continue
        branch = branch_of(rel, text)
        if branch:
            skipped.append({"note": rel, "why": f"runs on {branch}; the copy here is stale"})
            continue
        code = [p for p in named_paths(text, roots) if _is_code(vault, p)]
        # One note at a time: the scan de-duplicates descriptions across notes, which
        # would hide one effort's item behind the same wording in another.
        raised = [i.title or raised_key(i.desc) for i in scan_notes([(rel, text)])
                  if i.status != "done" and raised_key(i.desc) is not None]
        last = record.get(rel, {})
        efforts.append({"note": rel, "code": code, "raised": raised,
                        "compared": last.get("compared"), "found": last.get("found", "")})
    efforts.sort(key=lambda e: (not e["code"], e["compared"] or "", e["note"]))
    return {"efforts": efforts, "skipped": skipped}


def main(argv: list[str] | None = None, vault: Vault | None = None, *,
         record: Path | None = None, today: dt.date | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="List each active effort, the code it names and the spec-vs-code "
                    "disagreements already raised on it, as JSON, the one whose turn "
                    "it is first.")
    ap.add_argument("--compared", metavar="NOTE",
                    help="record that this effort was compared with its code today")
    ap.add_argument("--found", metavar="FILE",
                    help="with --compared: its proposals, as written in the report "
                         "('-' reads stdin); without it the effort agrees with its code")
    args = ap.parse_args(argv)
    if args.found and not args.compared:
        ap.error("--found needs --compared")
    vault = vault or Vault.default()
    path = record or record_path()
    known = read_record(path)
    out = survey(vault, known)
    if not args.compared:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    listed = {e["note"]: e for e in out["efforts"]}
    if not listed.get(args.compared, {}).get("code"):
        print(f"{args.compared} is not an active effort that names code; "
              "use a `note` this command lists", file=sys.stderr)
        return 2
    found = ""
    if args.found:
        found = (sys.stdin.read() if args.found == "-"
                 else Path(args.found).read_text(encoding="utf-8")).strip()
        if not found:
            print("--found is empty: leave it out when the effort agrees with its code",
                  file=sys.stderr)
            return 2
    known[args.compared] = {"compared": (today or dt.date.today()).isoformat(), "found": found}
    write_record(path, {note: e for note, e in known.items() if note in listed})
    print(f"recorded {args.compared}")
    return 0
