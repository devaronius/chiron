"""
wiki-sync — detect vault source changes that need (re)compiling into the wiki.

It compares the raw source notes under vault/ against:
  1. a content-hash manifest (wiki/.wiki-sync.json) snapshotted at the last compile, and
  2. the wiki catalog (wiki/wiki.catalog.jsonl), whose `sources[]` say which note(s)
     each source was compiled into.

and reports four states of a source:
  + NEW       source exists, no manifest entry      → needs a new wiki note
  ~ CHANGED   content hash differs from manifest     → wiki note(s) may be stale
  - DELETED   manifest entry, file gone              → wiki note(s) orphaned
    UNCOVERED source not cited by any wiki note      → never compiled

and, whatever the manifest says, a wiki page that lost its text: one with no body, or
one its catalog row names that is not there (LOST). That fails the check too.

It does NOT write wiki notes (compilation is a judgment call). After you reconcile
the wiki, run `--update` to re-snapshot the manifest as the new baseline. `--update`
also adds each note's code identifiers to its catalog row's `aliases` (see
`refresh_identifier_aliases`), the one catalog field it writes.

The entry script is aiOS/tools/wiki/wiki-sync.py; this module is its logic. It
operates on wiki/ + vault/ of the `Vault` it is given, so it runs from any
working directory.

Usage:
  python3 aiOS/tools/wiki/wiki-sync.py            # check; exits 1 on drift or a LOST page
  python3 aiOS/tools/wiki/wiki-sync.py --update   # re-snapshot the manifest (new baseline); append code identifiers to catalog aliases
  python3 aiOS/tools/wiki/wiki-sync.py --update --force   # baseline even with uncompiled NEW / NOT RECONCILED sources or LOST pages
  python3 aiOS/tools/wiki/wiki-sync.py --quiet    # only print the summary line
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import re
import sys
from pathlib import Path

# Layout comes from the Vault — one definition of where the vault is, rather than a
# second copy that can drift from it.
from aios.vault.vault_lib import Vault

CATALOG_NAME = "wiki.catalog.jsonl"
MANIFEST_NAME = ".wiki-sync.json"                      # baseline lives with the wiki


FRONTMATTER_UPDATED_LINE = re.compile(rb'^updated:[^\r\n]*\r?\n', re.M)
# The wayfinder task flow between these markers is generated: the open-items ledger redraws
# it whenever a status moves, on this map or another. Hashing it would make each
# redraw a CHANGED source whose compiled note holds nothing to reconcile.
GRAPH_BLOCK = re.compile(rb'<!-- wayfinder:graph -->.*?<!-- /wayfinder:graph -->', re.S)


def sha256(path: Path) -> str:
    """Hash of a source with its frontmatter `updated:` line and its generated task flow
    (`GRAPH_BLOCK`) left out.

    The date is bookkeeping: the nightly sweep bumps it on a note whose prose did not
    move, and hashing it made that bump a CHANGED source that the compiled note, which
    already held the content, then had to be re-dated for. A line starting `updated:` in
    the body is text and stays in.
    """
    data = path.read_bytes()
    if data.startswith(b'---\n') or data.startswith(b'---\r\n'):
        end = data.find(b'\n---', 3)
        if end != -1:
            head = FRONTMATTER_UPDATED_LINE.sub(b'', data[:end + 1], count=1)
            data = head + data[end + 1:]
    data = GRAPH_BLOCK.sub(b'', data)
    h = hashlib.sha256()
    h.update(data)
    return h.hexdigest()


def same_source(path: Path, now: str, baselined: str) -> bool:
    """Whether a source still matches its baseline.

    A baseline written before the `updated:` line was left out of the hash (chiron 3.x)
    holds the whole file's hash, which no longer equals `sha256` for any note carrying
    the line. Accepting it too keeps an upgrade from reporting every such note CHANGED;
    the next `--update` rewrites the baseline in the new form.
    """
    return baselined == now or baselined == hashlib.sha256(path.read_bytes()).hexdigest()


def scan_sources(source: Path) -> dict[str, dict]:
    """All *.md under vault, keyed by path relative to vault root."""
    out: dict[str, dict] = {}
    if not source.is_dir():
        sys.exit(f"vault not found at {source}")
    for p in sorted(source.rglob("*.md")):
        rel = p.relative_to(source).as_posix()
        # The `+/` inbox is unfiled capture, often gitignored (raw mail, personal data):
        # its paths must never reach the committed manifest, and nothing in it is
        # compiled until it is filed.
        if rel.startswith("+/"):
            continue
        out[rel] = {"sha256": sha256(p), "size": p.stat().st_size}
    return out


def load_manifest(manifest: Path) -> dict[str, dict]:
    if not manifest.exists():
        return {}
    return json.loads(manifest.read_text()).get("files", {})


def load_catalog_coverage(catalog: Path) -> dict[str, list[str]]:
    """Map a source token (basename, with and without .md) -> [note ids that cite it]."""
    cover: dict[str, list[str]] = {}
    if not catalog.exists():
        return cover
    for line in catalog.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        for src in row.get("sources", []):
            cover.setdefault(src.lower(), []).append(row["id"])
    return cover


def notes_for(rel_path: str, cover: dict[str, list[str]]) -> list[str]:
    """Which wiki notes cite this source file."""
    name = Path(rel_path).name                 # e.g. app_structure.md
    stem = Path(rel_path).stem                  # e.g. app_structure
    hits: list[str] = []
    for token in (name.lower(), stem.lower()):
        hits += cover.get(token, [])
    return sorted(set(hits))


# A CHANGED source says its *source* moved. It cannot say whether the compiled note
# was actually reconciled, because the manifest hashes sources and never looks at the
# summary. That gap is how a compiled note kept recommending an option its source had
# reversed two revisions earlier: the paragraph in hand was fixed, `--update` was run,
# and every other paragraph was silently baselined as current.
#
# `updated:` is the cheapest available proxy. The vault already requires it to be
# bumped in the same commit as any edit (vault-map, "What created: and updated: mean"),
# so a compiled note whose source moved while its own `updated:` did not is a note
# nobody re-read.
UPDATED_RE = re.compile(r'^updated:\s*(\d{4}-\d{2}-\d{2})', re.M)


def updated_of(path: Path) -> str:
    try:
        head = path.read_text(encoding='utf-8')[:1200]
    except OSError:
        return ''
    found = UPDATED_RE.search(head)
    return found.group(1) if found else ''


def unreconciled(changed: list[str], cover: dict[str, list[str]],
                 catalog_path: Path, source: Path) -> list[tuple[str, str]]:
    """(source, note) pairs where the source moved but its summary's `updated:` did not.

    Compared against the *sources* own `updated:`: if the compiled note is older than
    the source it summarises, the edit has not reached it.
    """
    out = []
    for rel in changed:
        src_date = updated_of(source / rel)
        if not src_date:
            continue
        for note in notes_for(rel, cover):
            note_path = catalog_path.parent / f'{note}.md'
            if not note_path.exists():
                matches = list(catalog_path.parent.rglob(f'{note}.md'))
                if not matches:
                    continue
                note_path = matches[0]
            note_date = updated_of(note_path)
            if note_date and note_date < src_date:
                out.append((rel, f'{note} (updated {note_date} < source {src_date})'))
    return out


# A long note gets read whole to answer one question: measured in a consumer vault,
# 12.507 characters read for a 1.224-character answer. A warning, not drift: it never
# changes the exit code.
LONG_NOTE_CHARS = 8000


def long_notes(wiki: Path) -> list[tuple[str, int]]:
    """(path relative to wiki/, characters) for each note over LONG_NOTE_CHARS."""
    out = []
    for p in sorted(wiki.rglob("*.md")):
        size = len(p.read_text(encoding="utf-8"))
        if size > LONG_NOTE_CHARS:
            out.append((p.relative_to(wiki).as_posix(), size))
    return out


# A question that names a code identifier sends the agent to search the catalog for it,
# and the catalog describes notes in words. Measured in a consumer vault: a bare
# identifier (`DashboardPaneModel`) matched no row in 8 of 24 runs, and each miss cost a
# broad second search, about 1.700 tokens. `wiki-find` matches aliases without printing
# them, so an identifier alias costs nothing until it matches.
TICKED = re.compile(r'`([^`\n]+)`')
IDENTIFIER = re.compile(r'_?[A-Za-z][A-Za-z0-9_]*')
IDENTIFIER_MIN_CHARS = 5


def is_code_identifier(token: str) -> bool:
    """Whether `token` is a code identifier as `code_identifiers` picks them: camelCase,
    PascalCase with an inner capital, or snake_case, at least IDENTIFIER_MIN_CHARS long,
    letters, digits and `_` only. `wiki-find` matches such an alias only whole."""
    if len(token) < IDENTIFIER_MIN_CHARS or not IDENTIFIER.fullmatch(token):
        return False
    return bool(re.search(r'[a-z][A-Z]|[0-9][A-Z][a-z]|[A-Z]{2}[a-z]', token) or '_' in token.lstrip('_'))


def code_identifiers(text: str) -> list[str]:
    """Code identifiers a note names in backticks, in order of first use, deduped
    case-insensitively.

    One is camelCase, PascalCase with an inner capital (`HTTPClient`, `Base64Encoder`
    too), or snake_case, at least IDENTIFIER_MIN_CHARS long, letters, digits and `_` only
    (a Dart `_private` name too); a trailing call `(...)` or type arguments `<...>` are
    dropped. Paths, dotted names, all-caps tokens and plain words are not identifiers: a
    plain word is already in the note's title or description or not worth matching on.
    """
    out: list[str] = []
    seen: set[str] = set()
    for tick in TICKED.findall(text):
        token = re.sub(r'(\(.*\)|<.*>)$', '', tick.strip())
        if not is_code_identifier(token):
            continue
        if token.lower() not in seen:
            seen.add(token.lower())
            out.append(token)
    return out


FRONTMATTER = re.compile(r'---\n.*?\n---(?:\n|$)', re.S)


def body_of(text: str) -> str:
    head = FRONTMATTER.match(text)
    return text[head.end():] if head else text


def has_text(page: str) -> bool:
    """Whether a page holds anything below its frontmatter. A page cut off inside its
    frontmatter has no closing `---`, and so nothing below it."""
    lines = page.splitlines()
    if lines and lines[0].rstrip() == "---":
        ends = [i for i, line in enumerate(lines[1:], 1) if line.rstrip() == "---"]
        lines = lines[ends[0] + 1:] if ends else []
    return any(line.strip() for line in lines)


def lost_pages(wiki: Path, catalog: Path) -> list[tuple[str, str]]:
    """(path relative to wiki/, why) for each page with nothing left to read: no body, or
    named by a catalog row and not there.

    The buckets compare sources and never open a page. In a consumer vault two pages were
    cut to 0 bytes, and the run read "in sync" while the catalog still described both.
    """
    out = {p.relative_to(wiki).as_posix(): "no body" for p in sorted(wiki.rglob("*.md"))
           if not has_text(p.read_text(encoding="utf-8-sig"))}
    lines = catalog.read_text(encoding="utf-8").splitlines() if catalog.is_file() else []
    for line in lines:
        if not line.strip():
            continue
        row = json.loads(line)
        path = row.get("path")
        # A row without a path names its page by id, as `unreconciled` finds it.
        note = row.get("id")
        named = path if isinstance(path, str) and path else f"{note}.md"
        found = (wiki / named).is_file() if named == path else any(wiki.rglob(named))
        if not found:
            out[named] = f"missing, but the catalog row `{note}` names it"
    return sorted(out.items())


def refresh_identifier_aliases(wiki: Path, catalog: Path) -> tuple[int, int]:
    """Append each row's note's code identifiers to its `aliases`; return (added, rows).

    Append-only, so the row's own aliases (copied from its source note) stay first and
    unchanged, and a second run changes nothing. It runs on every `--update` because a
    recompile rewrites a row's aliases from its source note and would drop them. Only the
    rows that change are rewritten, each in its own JSON style, so the catalog's diff is
    those rows.
    """
    if not catalog.is_file():
        return 0, 0
    # newline='' keeps each line's own ending, so an untouched CRLF row stays CRLF.
    with catalog.open(encoding='utf-8', newline='') as fh:
        lines = fh.readlines()
    added = rows = 0
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        row = json.loads(line)
        # The row's own style, read from what it decodes to rather than from its text,
        # which a value holding `": ` or a literal backslash-u would mislead.
        ascii_only = line.isascii() and not json.dumps(row, ensure_ascii=False).isascii()
        compact = line.rstrip('\r\n') == json.dumps(row, separators=(',', ':'), ensure_ascii=ascii_only)
        path = row.get('path')
        note = wiki / path if isinstance(path, str) and path else None
        if note is None or not note.is_file():
            continue
        aliases = row.get('aliases') or []
        if isinstance(aliases, str):
            aliases = [aliases]
        if not isinstance(aliases, list) or not all(isinstance(a, str) for a in aliases):
            continue
        have = {a.lower() for a in aliases}
        note_id = str(row.get('id', '')).lower()
        new = [t for t in code_identifiers(body_of(note.read_text(encoding='utf-8')))
               if t.lower() not in have and t.lower() not in note_id]
        if not new:
            continue
        row['aliases'] = aliases + new
        text = json.dumps(row, ensure_ascii=ascii_only,
                          separators=(',', ':') if compact else None)
        lines[i] = text + line[len(line.rstrip('\r\n')):]
        added += len(new)
        rows += 1
    if rows:
        with catalog.open('w', encoding='utf-8', newline='') as fh:
            fh.write(''.join(lines))
    return added, rows


def main(argv: list[str] | None = None, vault: Vault | None = None) -> int:
    vault = vault or Vault.default()
    source = vault.source
    catalog = vault.wiki / CATALOG_NAME
    manifest_path = vault.wiki / MANIFEST_NAME
    ap = argparse.ArgumentParser(
        # No abbreviations: `--up` must not silently become `--update`.
        # inspector-scope.py allowlists the flags a reviewer may pass, and argparse
        # accepting a prefix would let one through a reviewer never typed.
        allow_abbrev=False, description="Check vault sources against the compiled wiki.")
    ap.add_argument("-u", "--update", action="store_true",
                    help="Re-snapshot the manifest to the current vault state (new baseline), and append "
                         "each note's code identifiers to its catalog row's aliases.")
    ap.add_argument("--force", action="store_true",
                    help="With --update: baseline even while NEW sources no wiki note cites, or NOT "
                         "RECONCILED sources, or LOST pages, remain (e.g. calendar notes "
                         "deliberately left uncovered).")
    ap.add_argument("-q", "--quiet", action="store_true", help="Print only the summary line.")
    args = ap.parse_args(argv)

    current = scan_sources(source)
    manifest = load_manifest(manifest_path)
    cover = load_catalog_coverage(catalog)

    cur_keys, man_keys = set(current), set(manifest)
    new = sorted(cur_keys - man_keys)
    deleted = sorted(man_keys - cur_keys)
    same = {k for k in (cur_keys & man_keys)
            if same_source(source / k, current[k]["sha256"], manifest[k]["sha256"])}
    changed = sorted((cur_keys & man_keys) - same)
    unchanged = sorted(same)
    # Sources present on disk that no wiki note cites (regardless of manifest state).
    uncovered = sorted(k for k in cur_keys if not notes_for(k, cover))

    lost = lost_pages(vault.wiki, catalog)

    first_run = not manifest_path.exists()

    if args.update:
        # The baseline means "this is compiled". A NEW source that no wiki note cites was
        # never compiled, and a NOT RECONCILED one was not re-read; baselining either hides
        # it from every later run. Seen in a consumer repo: the report still listed
        # "NEW (needs a wiki note) (30)" and --update ran anyway. The first run is exempt —
        # it has nothing to baseline against.
        if not first_run and not args.force:
            new_uncited = [k for k in new if not notes_for(k, cover)]
            stale = unreconciled(changed, cover, catalog, source)
            if new_uncited or stale or lost:
                if new_uncited or stale:
                    print("✗ Refusing --update: the wiki does not reflect these sources yet.")
                else:
                    print("✗ Refusing --update: the wiki has pages with no text.")
                for k in new_uncited:
                    print(f"  NEW, no wiki note cites it: {k}")
                for src, note in stale:
                    print(f"  NOT RECONCILED: {src} → {note}")
                for rel, why in lost:
                    print(f"  LOST: {rel} ({why})")
                if new_uncited or stale:
                    print("  Compile them (a new wiki page also needs its catalog row: coverage comes only\n"
                          "  from the catalog's sources[]), or pass --force if leaving them uncovered is deliberate.")
                if lost:
                    print("  Restore each LOST page, or pass --force to baseline without it.")
                return 1
        added, rows = refresh_identifier_aliases(vault.wiki, catalog)
        if added:
            print(f"✓ Added {added} code identifiers to the aliases of {rows} catalog rows")
        manifest_path.write_text(json.dumps(
            {"generated": datetime.date.today().isoformat(), "files": current},
            indent=2, sort_keys=True) + "\n")
        print(f"✓ Snapshotted {len(current)} source files → {manifest_path}")
        return 0

    drift = bool(new or changed or deleted)

    if not args.quiet:
        print(f"Wiki ↔ vault sync   ({source})\n")
        if first_run:
            print("⚠ No manifest yet — 'NEW/CHANGED/DELETED' can't be computed.")
            print("  Run with `--update` to create the baseline.\n")

        def block(title: str, items: list[str], show_notes: bool):
            if not items:
                return
            print(f"{title} ({len(items)})")
            for k in items:
                print(f"  {k}")
                if show_notes:
                    n = notes_for(k, cover)
                    print(f"      affects: {', '.join(n) if n else '(no wiki note — needs compiling)'}")
            print()

        if not first_run:
            block("＋ NEW (needs a wiki note)", new, show_notes=False)
            block("～ CHANGED (wiki note may be stale)", changed, show_notes=True)
            block("－ DELETED (wiki note orphaned)", deleted, show_notes=True)
        block("• UNCOVERED (no wiki note cites this source)", uncovered, show_notes=False)
        if not first_run:
            stale = unreconciled(changed, cover, catalog, source)
            if stale:
                print(f"✗ NOT RECONCILED ({len(stale)})")
                for src, note in stale:
                    print(f"  {src}")
                    print(f"      {note}")
                print("  The source moved and its summary did not. Re-read the note end to "
                      "end before --update, or the rest of it is baselined as current.\n")
            long = long_notes(vault.wiki)
            if long:
                print(f"⚠ LONG (wiki note over {LONG_NOTE_CHARS} characters: split it) ({len(long)})")
                for rel, size in long:
                    print(f"  {rel}  {size}")
                print()
            print(f"  unchanged: {len(unchanged)}")
        if lost:
            print(f"\n✗ LOST (wiki page with no text: restore or recompile it) ({len(lost)})")
            for rel, why in lost:
                print(f"  {rel}  {why}")

    # Counted again here rather than passed down, so the summary cannot drift from the
    # block above it. It belongs on this line because this is the line a caller piping
    # through `tail` actually sees — a report printed only further up is a report that
    # gets run past.
    stale_now = unreconciled(changed, cover, catalog, source) if not first_run else []
    alarm = (f", ⚠ {len(stale_now)} NOT RECONCILED" if stale_now else "")
    alarm += (f", ✗ {len(lost)} LOST" if lost else "")
    long_now = long_notes(vault.wiki) if not first_run else []
    alarm += (f", ⚠ {len(long_now)} long" if long_now else "")
    print(f"\nSummary: {len(new)} new, {len(changed)} changed, {len(deleted)} deleted, "
          f"{len(uncovered)} uncovered{alarm}"
          + (".  Run with --update after reconciling the wiki." if drift
             else ".  Restore the LOST pages." if lost else ".  Wiki is in sync."))

    return 1 if lost or (drift and not first_run) else 0

