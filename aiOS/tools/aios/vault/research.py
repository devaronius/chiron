"""research — the researcher's two verbs on an open `research` item.

A `research` item is worked by an agent nobody watches, so its findings arrive unjudged
and go to the paired `review` item rather than into the effort (fog_question.md,
*The code*). The researcher ends its run by publishing: its one note on a
`research/<item>-<slug>` branch, and, in the same commit, its own item closed and
`→ <date> findings: [[note]]` added under the review. Both item edits are made here by
script, so the review's words, and with them its id, cannot change.
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from datetime import date
from pathlib import PurePosixPath

from aios.core.config import REPO_ROOT
from aios.core.git import Git
from aios.vault.open_items import edit
from aios.vault.open_items.items import item_id, notes_at, scan, scan_notes


class ResearchError(Exception):
    """The research item, or its review, is not what a publish needs."""


def plan(notes: list[tuple[str, str]], research: str, review: str, note: str,
         when: str) -> dict[str, str]:
    """The effort notes a publish rewrites, as {vault-relative path: new text}.

    `notes` is the vault as committed on the base branch, `note` the vault-relative path
    of the findings note. Refuses unless `research` is an open `needs:: research` item and
    `review` an open `needs:: review` item whose `after::` names it.
    """
    items = {item_id(it.desc): it for it in scan_notes(notes)}
    found = _item(items, research, 'research')
    waiting = _item(items, review, 'review')
    if research not in waiting.after:
        raise ResearchError(f'review {review} does not wait on {research}: its `after::` '
                            'must name the research it reviews')
    link = f'[[{PurePosixPath(note).stem}]]'
    texts = dict(notes)
    out = {found.src: edit.close(texts[found.src], research, when, f'done: findings in {link}')}
    text = out.get(waiting.src, texts[waiting.src])
    out[waiting.src] = edit.append(text, review, when, f'findings: {link}')
    return out


def _item(items: dict, ref: str, needs: str):
    """The open `needs:: <needs>` item with id `ref`."""
    it = items.get(ref)
    if it is None:
        raise ResearchError(f'{ref} names no open item in the vault')
    if it.needs != needs:
        raise ResearchError(f'{ref} is not a `needs:: {needs}` item (it is '
                            f'`{it.needs or "untyped"}`)')
    if it.status == 'done':
        raise ResearchError(f'{ref} is already done')
    return it


def show(items: list, research: str) -> str:
    """The research item as the researcher needs it: its question, its effort note, and
    the review items waiting on it (one of them is the `--review` it publishes to)."""
    by_id = {item_id(it.desc): it for it in items}
    it = by_id.get(research)
    if it is None:
        raise ResearchError(f'{research} names no open item in the vault')
    lines = [f'{research}  {it.desc}',
             f'  needs:: {it.needs or "untyped"}   status:: {it.status}   effort: {it.src}']
    lines += [f'  review: {ref}  {other.desc}' for ref, other in by_id.items()
              if research in other.after and other.needs == 'review']
    return '\n'.join(lines)


def main(argv: list[str] | None = None, *,
         publish: Callable[..., None] | None = None) -> int:
    """`publish` is handed in by the entry script, which joins this to the board side:
    a vault module does not import `aios.ado`. It is called with the parsed arguments and
    `edits`, the function that turns development at a commit into the item edits."""
    parser = argparse.ArgumentParser(
        prog='research.py', description='The researcher\'s verbs on an open research item.')
    verbs = parser.add_subparsers(dest='verb', required=True)
    shown = verbs.add_parser('show', help='the item, its effort note and its review')
    shown.add_argument('--item', required=True, help='the research item id (8 hex)')
    pub = verbs.add_parser('publish', help='the note on its own branch, the item closed, a PR')
    pub.add_argument('--item', required=True, help='the research item id')
    pub.add_argument('--review', required=True, help='the review item waiting on it')
    pub.add_argument('--slug', required=True, help='kebab-case; the branch is research/<item>-<slug>')
    pub.add_argument('--note', required=True, help='the findings note, under docs/vault/')
    pub.add_argument('--title', required=True, help='the PR title after "research findings for"')
    pub.add_argument('--description', help='the PR description')
    args = parser.parse_args(argv)

    # Read from development as committed, never the working tree: the dispatcher may be
    # mid-edit on the effort note, and a publish builds on development too.
    Git(REPO_ROOT).run('fetch', '--quiet', 'origin', 'development')
    vault = REPO_ROOT / 'docs' / 'vault'
    try:
        if args.verb == 'show':
            print(show(scan(date.today(), vault, ref='origin/development'), args.item))
            return 0
        note = PurePosixPath(args.note).as_posix().removeprefix('docs/vault/')

        def edits(parent: str) -> dict[str, str]:
            planned = plan(notes_at(vault, parent), args.item, args.review, note,
                           date.today().isoformat())
            return {f'docs/vault/{path}': text for path, text in planned.items()}

        publish(item=args.item, slug=args.slug, note=args.note, title=args.title,
                description=args.description, edits=edits)
    except ResearchError as exc:
        print(f'research.py: {exc}', file=sys.stderr)
        return 1
    return 0
