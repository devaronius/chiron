"""
contradiction-check — find places where the vault disagrees with itself or the code.

Five detectors, each aimed at drift this vault has actually suffered:

  1. STATUS   — the same [[open_item]] carrying different [status::] in different notes,
                or a checkbox disagreeing with its own [status::]. This is the drift that
                happened on 2026-07-28: the docking-status-UI item stayed `open` in the
                07-23 day note after the work shipped in a7318e203.
  2. DEADLINE — a note stating a date in prose that disagrees with the [due::] recorded
                for the same commitment. 2026-07-31 is restated as prose in 16 notes, so
                one drifting copy is the realistic failure.
  3. STALE    — frontmatter `updated:` at least STALE_DAYS behind the last commit that
                MODIFIED the file. Gated at 2 days because a 1-day gap is just commit lag.
                Modifications only, because this repo squash-merges: a7318e203 ADDED ~40
                notes at once, which would otherwise read as every note being days stale.
                A commit changing only the `updated:` line is a bump, not a modification.
  4. CONTRACT — a field a note attributes to a swagger schema that the schema does not
                declare. Precedent: the 07-28 note records correcting exactly this for
                `dockCodes` and `externalOrderId`. HEURISTIC — the claim side is prose,
                so treat hits as "go look", not as proof.
  5. METHOD   — a `METHOD /path` in the wiki whose path an API clipping lists under other
                methods only. Precedent: a compiled API note said GET for a paginated list
                the clipping lists as POST, from its first compile until a lookup answered
                wrong.

Deliberately NOT detected: generic "do X vs don't do X" conflicting advice. A regex
cannot judge that, and the skill wrapping this script has an analytical phase that can.

The entry script is aiOS/tools/vault/contradiction-check.py; this module is its logic.

Usage:
  python3 aiOS/tools/vault/contradiction-check.py
  python3 aiOS/tools/vault/contradiction-check.py --json
  python3 aiOS/tools/vault/contradiction-check.py --only status,deadline
  python3 aiOS/tools/vault/contradiction-check.py --only stale --changed-since [REF]

The last form is for a PR gate: the stale detector over only the vault and compiled wiki
notes the PR changes, so it starts green over the backlog the nightly sweep owes. REF
defaults to the configured base (`origin/<baseBranch>` from aios.config.json). The
nightly run reads the vault only: the wiki's backlog would open it red.

Exit codes:
  0 — no contradictions
  1 — contradictions found (need human resolution)
  2 — `--changed-since` could not diff against REF (a shallow clone has no base ref)
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from aios.vault.vault_lib import (
    Vault,
    item_key,
    load_notes,
    parse_open_items,
    swagger_enum_members,
    swagger_schemas,
)

STALE_DAYS = 2
ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
DATED_RECORD_RE = re.compile(r"^\s*(→|\|)")
# A date competes with a [due::] only when the prose frames it as a deadline; a bare
# date ("Progress, 2026-10-06", "Settled 2026-10-20") records when something happened.
DEADLINE_DATE_RE = re.compile(
    r"\b(?:due|deadline|by|until|before|no later than|targeted|target|scheduled for"
    r"|expires|expire|ends|end)\b\W{0,3}(?:on\s+)?(\d{4}-\d{2}-\d{2})", re.I)
BACKTICK_RE = re.compile(r"`([^`\n]+)`")
FIELD_TOKEN_RE = re.compile(r"^[a-z][A-Za-z0-9]*$")

# Notes that document the item schema itself rather than carrying real items.
SCHEMA_DOC_NOTES = {"open_item"}
PLACEHOLDER_ITEM_RE = re.compile(r"^<.*>$|^\s*$")

# Backticked tokens that are language/framework vocabulary, never wire fields. The
# framework set covers what any JSON-over-HTTP project sees; add language-specific
# vocabulary via `codeVocabulary` in aios.config.json rather than editing this file;
# `find_contract_conflicts` adds the vault's to this set.
NON_FIELD_TOKENS = {
    "json", "int", "string", "bool", "double", "float", "null", "true", "false",
    "get", "post", "put", "patch", "delete", "required", "nullable", "build",
}

# A note may mention a field precisely to record that it does NOT exist — e.g. an API
# note documenting a field that an earlier revision claimed and the spec never had.
# Backticked tokens sitting near any of these are being disclaimed, not claimed.
NEGATION_MARKERS = (
    "no such field", "does not exist", "doesn't exist", "not exist", "never existed",
    "corrected", "absent from", "no longer", "removed", "retired", "does not appear",
    "not in the spec", "neither field exists", "an earlier revision",
)
NEGATION_WINDOW = 200
# A note may call a member the client's own name for something, not the wire's — in a
# different paragraph from the one listing it, so the window above misses it. The marker
# must share a clause with the member, so one mention clears only the member it names.
# A project adds its client language's phrase (`clientOnlyMarkers` in aios.config.json).
CLIENT_ONLY_MARKERS = ("client-only", "client only", "client-side", "client name")

# A word in more than this share of notes (and in more than GENERIC_MIN_NOTES notes, so a
# small vault is never judged) cannot say two lines are the same commitment.
GENERIC_SHARE = 0.25
GENERIC_MIN_NOTES = 10

STOPWORDS = {
    "the", "a", "an", "and", "or", "for", "to", "of", "on", "in", "with", "is", "are",
    "be", "by", "at", "from", "that", "this", "it", "as", "not", "no", "should", "must",
    "still", "now", "was", "were", "has", "have", "had", "into", "via", "per", "than",
}


# ── 1. Open-item status conflicts ──────────────────────────────

def find_status_conflicts(notes: list[dict]) -> list[dict]:
    items = [
        i for i in parse_open_items(notes)
        if i["basename"] not in SCHEMA_DOC_NOTES
        and not PLACEHOLDER_ITEM_RE.match(i["text"])
    ]
    by_key: dict[str, list[dict]] = defaultdict(list)
    for i in items:
        key = item_key(i["text"])
        if len(key.split()) >= 3:  # very short keys collide by accident
            by_key[key].append(i)

    out = []
    for key, group in sorted(by_key.items()):
        statuses = {i["status"] for i in group if i["status"]}
        if len(statuses) > 1:
            out.append({
                "kind": "status",
                "severity": "critical",
                "item": key,
                "detail": "same open-item carries conflicting status across notes",
                "evidence": [f"{i['note']}: [status:: {i['status']}]" for i in group],
            })
        for i in group:
            if i["checked"] and i["status"] in {"open", "blocked"}:
                out.append({
                    "kind": "status", "severity": "critical", "item": key,
                    "detail": f"checked box but [status:: {i['status']}]",
                    "evidence": [i["note"]],
                })
            elif not i["checked"] and i["status"] == "done":
                out.append({
                    "kind": "status", "severity": "warning", "item": key,
                    "detail": "unchecked box but [status:: done]",
                    "evidence": [i["note"]],
                })
    return out


# ── 2. Deadline / date conflicts ───────────────────────────────

def _keywords(text: str) -> set[str]:
    words = re.findall(r"[a-z]{4,}", item_key(text))
    return {w for w in words if w not in STOPWORDS}


def _generic_words(notes: list[dict]) -> set[str]:
    """Words so common across the vault that sharing one proves nothing."""
    seen = Counter(w for n in notes for w in set(re.findall(r"[a-z]{4,}", n["body"].lower())))
    limit = max(GENERIC_MIN_NOTES, GENERIC_SHARE * len(notes))
    return {w for w, count in seen.items() if count > limit}


def find_deadline_conflicts(notes: list[dict]) -> list[dict]:
    """Prose ISO dates that disagree with the [due::] of the same commitment."""
    generic = _generic_words(notes)
    # A closed item has no live deadline — whatever date its prose sits near,
    # there is nothing to reconcile. Only open commitments can conflict.
    dated = [i for i in parse_open_items(notes)
             if i["due"] and i["status"].lower() != "done"]
    out = []
    seen: set[tuple] = set()

    for item in dated:
        kws = _keywords(item["text"]) - generic
        if len(kws) < 3:
            continue
        for n in notes:
            if n["basename"] in SCHEMA_DOC_NOTES:
                continue
            for line in n["body"].splitlines():
                low = line.lower()
                if sum(1 for k in kws if k in low) < 3:
                    continue
                if "raised::" in line or "created" in low:
                    continue
                # An audit-trail (`→ <date> …`) or table row records when something
                # happened; its date is not a competing deadline.
                if DATED_RECORD_RE.match(line):
                    continue
                # If the line states the correct date anywhere, any other date on it
                # belongs to something else (deadline summary lines name several).
                if item["due"] in line:
                    continue
                for found in DEADLINE_DATE_RE.findall(line):
                    # The item itself naming the date means it is recorded as
                    # superseded ("delayed from X to Y"), not contradicted.
                    if found in item["text"]:
                        continue
                    key = (n["path"], item["due"], found)
                    if key in seen:
                        continue
                    seen.add(key)
                    out.append({
                        "kind": "deadline", "severity": "critical",
                        "item": item["text"][:70],
                        "detail": f"[due:: {item['due']}] but this line says {found}",
                        "evidence": [f"{n['path']}: {line.strip()[:120]}"],
                    })

    # Same commitment, two different due:: values.
    by_key: dict[str, set[str]] = defaultdict(set)
    where: dict[str, list[str]] = defaultdict(list)
    for i in dated:
        k = item_key(i["text"])
        by_key[k].add(i["due"])
        where[k].append(f"{i['note']}: [due:: {i['due']}]")
    for k, dues in by_key.items():
        if len(dues) > 1:
            out.append({
                "kind": "deadline", "severity": "critical", "item": k,
                "detail": f"same commitment carries different due dates: {', '.join(sorted(dues))}",
                "evidence": where[k],
            })
    return out


# ── 3. Stale frontmatter ───────────────────────────────────────

def find_stale_updated(notes: list[dict], vault: Vault) -> list[dict]:
    out = []
    for n in notes:
        fm_updated = str(n["frontmatter"].get("updated", "")).strip()
        if not ISO_DATE_RE.fullmatch(fm_updated):
            continue
        git_date = vault.git_last_modified(n["abspath"])
        if not git_date or not ISO_DATE_RE.fullmatch(git_date):
            continue
        try:
            gap = (date.fromisoformat(git_date) - date.fromisoformat(fm_updated)).days
        except ValueError:
            continue
        if gap >= STALE_DAYS:
            out.append({
                "kind": "stale", "severity": "warning", "item": n["path"],
                "detail": f"updated: {fm_updated} but last commit {git_date} ({gap}d behind)",
                "evidence": [n["path"]],
            })
    return out


# ── 4. API contract claims ─────────────────────────────────────

def find_contract_conflicts(notes: list[dict], vault: Vault) -> list[dict]:
    """Fields attributed to a swagger schema that the schema does not declare.

    HEURISTIC. Only inspects paragraphs opening with **SchemaName** where SchemaName is
    a real schema in a parseable clipping, and only flags lowerCamelCase backticked
    tokens absent from EVERY schema of that spec (so cross-references don't fire). An
    enum's `x-enum-varnames` count as declared for that enum alone, matched case-insensitively.
    """
    specs: dict[str, dict[str, set[str]]] = {}
    enum_members: dict[str, dict[str, set[str]]] = {}
    for n in notes:
        if n["path"].startswith("atlas/apis/"):
            s = swagger_schemas(n)
            if s:
                specs[n["basename"]] = s
                enum_members[n["basename"]] = {
                    name: {m.lower() for m in members}
                    for name, members in swagger_enum_members(n).items()
                }
    if not specs:
        return []

    claim_docs: list[tuple[str, str]] = [(n["path"], n["body"]) for n in notes]
    for p in vault.wiki.rglob("*.md"):
        try:
            claim_docs.append((p.relative_to(vault.root).as_posix(), p.read_text(encoding="utf-8")))
        except OSError:
            continue

    non_field_tokens = NON_FIELD_TOKENS | {str(t) for t in vault.config["codeVocabulary"]}
    markers = CLIENT_ONLY_MARKERS + tuple(
        str(m).lower() for m in vault.config.get("clientOnlyMarkers") or ())
    out = []
    for spec_name, schemas in specs.items():
        all_props: set[str] = set().union(*schemas.values()) if schemas else set()
        for path, text in claim_docs:
            for para in re.split(r"\n\s*\n", text):
                m = re.match(r"\s*\*\*`?([A-Za-z0-9]+)`?\*\*", para)
                if not m:
                    continue
                schema = m.group(1)
                if schema not in schemas:
                    continue
                for tm in BACKTICK_RE.finditer(para):
                    tok = tm.group(1).strip()
                    if not FIELD_TOKEN_RE.match(tok) or tok in non_field_tokens:
                        continue
                    if tok in all_props or tok.lower() in enum_members[spec_name].get(schema, ()):
                        continue  # an enum's members may be PascalCase on the wire, camelCase in the client
                    if any(
                        f"`{tok}`" in clause and any(m in clause.lower() for m in markers)
                        for clause in re.split(r"[;.]\s|\n", text)
                    ):
                        continue  # the note calls this very member the client's own name
                    window = para[
                        max(0, tm.start() - NEGATION_WINDOW): tm.end() + NEGATION_WINDOW
                    ].lower()
                    if any(marker in window for marker in NEGATION_MARKERS):
                        continue  # the note is disclaiming this field, not claiming it
                    out.append({
                        "kind": "contract", "severity": "warning",
                        "item": f"{schema}.{tok}",
                        "detail": (
                            f"`{tok}` attributed to {schema} but absent from every schema "
                            f"in {spec_name} (heuristic — verify against the clip)"
                        ),
                        "evidence": [path],
                    })
    return out


# ── 5. Endpoint methods ────────────────────────────────────────

HTTP_METHOD = r"(GET|POST|PUT|PATCH|DELETE)"
CLIPPING_ENDPOINT_RE = re.compile(rf"^\|\s*`?{HTTP_METHOD}`?\s*\|\s*`?(/[^`|\s]+)`?\s*\|", re.M)
WIKI_ENDPOINT_RE = re.compile(rf"`{HTTP_METHOD}\s+(/[^`\s]+)`")
# A wiki note may name the service before the path the clipping lists: /orders/api/...
SERVICE_PREFIX_RE = re.compile(r"^/([A-Za-z]+)(?=/api/)")


def _split_endpoint(path: str) -> tuple[str | None, str]:
    """(service named by the prefix, or None; the path as the clipping lists it, lowercased)."""
    path = path.split("?")[0]
    m = SERVICE_PREFIX_RE.match(path)
    return (m.group(1).lower(), path[m.end():].lower()) if m else (None, path.lower())


def find_method_conflicts(notes: list[dict], vault: Vault) -> list[dict]:
    """A `METHOD /path` in the wiki whose path a clipping lists under other methods only.

    A claim naming its service (/orders/api/...) is held to that service's clipping
    (orders_api) alone; an unprefixed claim to every clipping listing the path.
    """
    # (service, path) -> methods; the service is the clipping's name less `_api`.
    listed: dict[tuple[str, str], set[str]] = defaultdict(set)
    spelled: dict[str, str] = {}
    for n in notes:
        if n["path"].startswith("atlas/apis/"):
            service = n["basename"].removesuffix("_api").lower()
            for method, path in CLIPPING_ENDPOINT_RE.findall(n["body"]):
                _, key = _split_endpoint(path)
                listed[(service, key)].add(method)
                spelled[key] = path

    out = []
    seen: set[tuple[str, str, str]] = set()
    for p in sorted(vault.wiki.rglob("*.md")):
        rel = p.relative_to(vault.root).as_posix()
        for method, path in WIKI_ENDPOINT_RE.findall(p.read_text(encoding="utf-8")):
            service, key = _split_endpoint(path)
            clippings = {s: m for (s, k), m in listed.items()
                         if k == key and service in (None, s)}
            allowed = set().union(*clippings.values())
            if not clippings or method in allowed or (rel, key, method) in seen:
                continue
            seen.add((rel, key, method))
            out.append({
                "kind": "method", "severity": "critical",
                "item": spelled[key],
                "detail": (f"wiki says {method}, "
                           + "; ".join(f"{s}_api lists {', '.join(sorted(m))}"
                                       for s, m in sorted(clippings.items()))),
                "evidence": [rel],
            })
    return out


# ── Report ─────────────────────────────────────────────────────

DETECTORS = {
    "status": ("Open-item status conflicts", find_status_conflicts),
    "deadline": ("Deadline / date conflicts", find_deadline_conflicts),
    "stale": ("Stale frontmatter `updated:`", find_stale_updated),
    "contract": ("API contract claims (heuristic)", find_contract_conflicts),
    "method": ("Endpoint methods", find_method_conflicts),
}
# Detectors that read the vault beyond its notes (git history, the wiki, config).
VAULT_DETECTORS = {"stale", "contract", "method"}
SEV_ORDER = {"critical": 0, "warning": 1}


class GitError(Exception):
    """git could not say what a ref changed."""


def changed_note_paths(vault: Vault, ref: str) -> set[str]:
    """Paths of the vault and compiled wiki notes changed between `ref` and HEAD.

    A vault note is keyed by its path under vault/, a wiki note by `wiki/` plus its path
    under wiki/, so the two trees cannot collide. Raises GitError when git cannot answer. A shallow CI clone has no base ref, and an
    empty answer there would read as "nothing changed" and pass every PR.
    """
    cmd = ["git", "diff", "--name-only", "--diff-filter=AMR", f"{ref}...HEAD",
           "--", str(vault.source), str(vault.wiki)]
    try:
        proc = subprocess.run(cmd, cwd=vault.repo_root, capture_output=True, text=True)
    except OSError as exc:
        raise GitError(f"cannot run git: {exc}") from exc
    if proc.returncode:
        raise GitError(f"git cannot diff {ref}...HEAD: {proc.stderr.strip()}")
    source = vault.source.relative_to(vault.repo_root)
    wiki = vault.wiki.relative_to(vault.repo_root)
    out: set[str] = set()
    for line in proc.stdout.splitlines():
        if not line.endswith(".md"):
            continue
        path = Path(line)
        if path.is_relative_to(wiki):
            out.add("wiki/" + path.relative_to(wiki).as_posix())
        else:
            out.add(path.relative_to(source).as_posix())
    return out


def run(only: set[str], vault: Vault, changed: set[str] | None = None) -> dict:
    """`changed` narrows the stale detector to those note paths, and adds the compiled wiki
    notes among them; the others, and the stale detector without `changed`, read the vault only.

    The wiki is checked only through `changed`. It can carry a backlog the nightly run
    would open red on — a single bulk edit can leave a third of the wiki behind.
    """
    notes = vault.load_notes()
    results: dict[str, list[dict]] = {}
    for key, (_, fn) in DETECTORS.items():
        if key not in only:
            continue
        if key == "stale" and changed is not None:
            wiki = [{**n, "path": "wiki/" + n["path"]} for n in load_notes(vault.wiki)]
            results[key] = fn([n for n in notes + wiki if n["path"] in changed], vault)
        else:
            results[key] = fn(notes, vault) if key in VAULT_DETECTORS else fn(notes)
    total = sum(len(v) for v in results.values())
    critical = sum(1 for v in results.values() for f in v if f["severity"] == "critical")
    return {
        "notes_scanned": len(notes),
        "detectors": sorted(results),
        "total": total,
        "severity": "CRITICAL" if critical else ("WARNING" if total else "CLEAN"),
        "findings": results,
    }


def format_report(res: dict) -> str:
    lines = [
        f"Contradiction Check — {res['notes_scanned']} notes scanned",
        f"Severity: {res['severity']}",
    ]
    if not res["total"]:
        lines.append(f"\n✓ No contradictions found (detectors run: {', '.join(res['detectors'])}).")
        return "\n".join(lines)
    lines.append(f"Total findings: {res['total']}\n")

    for key, (label, _) in DETECTORS.items():
        items = res["findings"].get(key)
        if not items:
            continue
        lines.append(f"── {label} ({len(items)}) ──")
        for f in sorted(items, key=lambda x: SEV_ORDER.get(x["severity"], 9)):
            mark = "!!" if f["severity"] == "critical" else " !"
            lines.append(f"  {mark} {f['item']}")
            lines.append(f"       {f['detail']}")
            for e in f["evidence"][:4]:
                lines.append(f"       - {e}")
        lines.append("")

    lines.append("Resolve in the OWNING note (flip [status::], correct the date), then re-run")
    lines.append("open-items.py so the ledger clears.")
    return "\n".join(lines)


# `--changed-since` given without a REF: the vault's configured base, resolved in `main`.
BASE_REF = object()


def main(argv: list[str] | None = None, vault: Vault | None = None) -> int:
    vault = vault or Vault.default()
    ap = argparse.ArgumentParser(description="Find self-contradictions in the vault.")
    ap.add_argument("--json", action="store_true", help="Machine-readable output.")
    ap.add_argument(
        "--only", default="",
        help=f"Comma-separated subset of detectors: {','.join(DETECTORS)}",
    )
    ap.add_argument(
        "--changed-since", metavar="REF", nargs="?", const=BASE_REF,
        help="Run the stale detector over only the vault and wiki notes changed between REF and HEAD "
             "(a PR gate: `--only stale --changed-since`). REF defaults to the configured base, "
             "origin/<baseBranch>.",
    )
    args = ap.parse_args(argv)

    only = {s.strip() for s in args.only.split(",") if s.strip()} or set(DETECTORS)
    unknown = only - set(DETECTORS)
    if unknown:
        print(f"unknown detector(s): {', '.join(sorted(unknown))}", file=sys.stderr)
        return 1

    changed = None
    if args.changed_since:
        ref = vault.base_ref if args.changed_since is BASE_REF else args.changed_since
        try:
            changed = changed_note_paths(vault, ref)
        except GitError as exc:
            print(f"contradiction-check: {exc}", file=sys.stderr)
            return 2
    res = run(only, vault, changed)
    print(json.dumps(res, indent=2) if args.json else format_report(res))
    return 1 if res["total"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
