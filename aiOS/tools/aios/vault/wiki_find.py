"""
wiki-find — search the wiki catalog by what a note is about.

A raw `grep` over wiki.catalog.jsonl also hits the `related` and `sources` ids, so most
of what it returns is a note that only links to the term. This matches a regex,
case-insensitively, against `id`, `title`, `aliases` and `desc` only, and prints one
line per hit with the note's length, so a long note can be grepped instead of read whole:

  id · type · path · N lines · title — desc (first 140 characters)

Concepts and entities come first, topic hubs last. `-i` is accepted and changes nothing,
since the search is always case-insensitive. Exits 1 when nothing matches, naming on
stderr what was searched; exits naming the path when the wiki has no catalog.

The entry script is aiOS/tools/wiki/wiki-find.py; this module is its logic.

Usage:
  python3 aiOS/tools/wiki/wiki-find.py 'connectivity|offline'
"""
from __future__ import annotations

import argparse
import json
import re
import sys

from aios.vault.vault_lib import Vault
from aios.vault.wiki_sync import CATALOG_NAME

TYPE_ORDER = {'concept': 0, 'entity': 1, 'project': 2, 'topic': 3}
DESC_CHARS = 140


def matches(row: dict, pattern: re.Pattern) -> bool:
    fields = [row.get('id', ''), row.get('title', ''), row.get('desc', ''), *row.get('aliases', [])]
    return any(pattern.search(field) for field in fields)


def line_count(path) -> str:
    try:
        return str(len(path.read_text(encoding='utf-8').splitlines()))
    except OSError:
        return '?'


def main(argv: list[str] | None = None, vault: Vault | None = None) -> int:
    vault = vault or Vault.default()
    ap = argparse.ArgumentParser(allow_abbrev=False, description='Search the wiki catalog.')
    ap.add_argument('pattern', help='regex, matched case-insensitively against id, title, aliases, desc')
    ap.add_argument('-i', action='store_true', help='accepted for grep habit; matching is always case-insensitive')
    args = ap.parse_args(argv)
    pattern = re.compile(args.pattern, re.I)

    catalog = vault.wiki / CATALOG_NAME
    if not catalog.is_file():
        sys.exit(f"wiki catalog not found at {catalog}")
    rows = [json.loads(line) for line in catalog.read_text(encoding='utf-8').splitlines() if line.strip()]
    hits = [row for row in rows if matches(row, pattern)]
    hits.sort(key=lambda row: TYPE_ORDER.get(row.get('type'), len(TYPE_ORDER)))

    for row in hits:
        print(f"{row['id']} · {row.get('type', '?')} · {row.get('path', '?')} · "
              f"{line_count(vault.wiki / row.get('path', ''))} lines · "
              f"{row.get('title', '')} — {row.get('desc', '')[:DESC_CHARS]}")
    if not hits:
        print(f"no match for '{args.pattern}' in id, title, aliases or desc (case-insensitive)",
              file=sys.stderr)
        return 1
    return 0
