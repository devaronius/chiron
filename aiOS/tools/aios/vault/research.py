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
import importlib.util
import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path, PurePosixPath

from aios.core.git import Git, GitError
from aios.vault.open_items import edit
from aios.vault.open_items.items import item_id, notes_at, scan, scan_notes
from aios.vault.vault_lib import Vault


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


# Where a project joins its tracker, relative to the aiOS directory. `local/` is the
# project's own folder: the installer ships nothing there and never touches it.
PUBLISH_JOIN = Path('tools') / 'vault' / 'local' / 'research_publish.py'


def project_publish(aios_dir: Path) -> Callable[..., None] | None:
    """The project's own `publish`, from `aiOS/tools/vault/local/research_publish.py`, or
    None when the project has no such file.

    A file that is there but does not load, or defines no `publish`, raises: falling back
    to "no tracker" would tell the researcher to publish by hand in a project that has
    wired a tracker and broken it."""
    path = aios_dir / PUBLISH_JOIN
    if not path.is_file():
        return None
    try:
        spec = importlib.util.spec_from_file_location('research_publish', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception as exc:
        raise ResearchError(f'{PUBLISH_JOIN.as_posix()} did not load '
                            f'({type(exc).__name__}: {exc}); nothing is published') from None
    publish = getattr(module, 'publish', None)
    if not callable(publish):
        raise ResearchError(f'{PUBLISH_JOIN.as_posix()} defines no `publish` function; '
                            'nothing is published')
    return publish


def main(argv: list[str] | None = None, *,
         publish: Callable[..., None] | None = None, vault: Vault | None = None) -> int:
    """`publish` joins this to the project's tracker: a vault module imports no tracker.
    It comes from the project's `local/research_publish.py` (see `project_publish`),
    unless a caller hands one in. It is called with the parsed arguments and `edits`, the
    function that turns the base branch at a commit into the item edits. Without one,
    `publish` refuses and `show` works as ever."""
    vault = vault or Vault.default()
    source_rel = vault.rel('vault')
    parser = argparse.ArgumentParser(
        prog='research.py', description='The researcher\'s verbs on an open research item.')
    verbs = parser.add_subparsers(dest='verb', required=True)
    shown = verbs.add_parser('show', help='the item, its effort note and its review')
    shown.add_argument('--item', required=True, help='the research item id (8 hex)')
    pub = verbs.add_parser('publish', help='the note on its own branch, the item closed, a PR')
    pub.add_argument('--item', required=True, help='the research item id')
    pub.add_argument('--review', required=True, help='the review item waiting on it')
    pub.add_argument('--slug', required=True, help='kebab-case; the branch is research/<item>-<slug>')
    pub.add_argument('--note', required=True, help=f'the findings note, under {source_rel}/')
    pub.add_argument('--title', required=True, help='the PR title after "research findings for"')
    pub.add_argument('--description', help='the PR description')
    args = parser.parse_args(argv)
    if args.verb == 'publish' and publish is None:
        try:
            publish = project_publish(vault.aios_dir)
        except ResearchError as exc:
            print(f'research.py: {exc}', file=sys.stderr)
            return 1
    if args.verb == 'publish' and publish is None:
        # Refused before anything is fetched or read: there is nowhere to publish to.
        print('research.py: publish needs a tracker to open its pull request on, and this '
              'project has joined none. Commit the note and close the item by hand, or '
              f'define `publish` in aiOS/{PUBLISH_JOIN.as_posix()}.', file=sys.stderr)
        return 1

    # Read from the base branch as committed, never the working tree: the dispatcher may be
    # mid-edit on the effort note, and a publish builds on the base branch too.
    prefix = f'{source_rel}/'
    try:
        Git(vault.repo_root).run('fetch', '--quiet', 'origin', vault.base_branch)
        if args.verb == 'show':
            print(show(scan(date.today(), vault.source, ref=vault.base_ref), args.item))
            return 0
        note = PurePosixPath(args.note).as_posix().removeprefix(prefix)

        def edits(parent: str) -> dict[str, str]:
            planned = plan(notes_at(vault.source, parent), args.item, args.review, note,
                           date.today().isoformat())
            return {f'{prefix}{path}': text for path, text in planned.items()}

        publish(item=args.item, slug=args.slug, note=args.note, title=args.title,
                description=args.description, edits=edits)
    except (ResearchError, GitError) as exc:
        print(f'research.py: {exc}', file=sys.stderr)
        return 1
    return 0
