"""finish_research — the librarian's finish for a researcher's branch.

A researcher writes exactly one note and never compiles the wiki (researcher runbook,
rules 3 and 9). So its branch always arrives with two CI failures: the note is an orphan,
because nothing links to it yet, and the wiki has no entry for it. The librarian finishes
the branch in its own worktree, and CI stays strict:

  list                      the research branches whose note is not yet on the base branch
  prepare BRANCH DIR        check the branch out at DIR, detached, merge the base branch
                            in if the branch conflicts with it, and link each new research
                            note from the effort its `up:` names
  publish BRANCH DIR        refuse unless vault-lint and wiki-sync pass at DIR, then
                            commit the vault and push it to the branch as a fast-forward

The base branch is `origin/<baseBranch>` (aios.config.json). Between `prepare` and
`publish` the librarian compiles the wiki entry by hand, per the wiki skill
(`wikiSkillName`). In that worktree every drift comes from the branch or from a base
already baselined, so its all-or-nothing `--update` cannot hide anything else.

The base is merged in only when the branch conflicts with it, so a quiet night pushes
nothing. Where it conflicts, the base wins only on what the finish itself wrote, the
efforts the notes name and the compiled wiki, and the finish is redone; any other
conflict is a branch's own edit, and is refused rather than dropped.

The backlink is the only edit this script makes to a note, and it adds no knowledge: the
research note already says which effort it serves, and the effort only points back.
A note whose `up:` names no effort is refused rather than linked from a guess.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

from aios.vault.vault_lib import RESEARCH_DIR, WIKILINK_RE, Vault, parse_frontmatter

# `research/<ticket>-<slug>`, or `research/<item>-<slug>` for an open item.
BRANCH_RE = re.compile(r'^research/(\d+|[0-9a-f]{8})-')
ITEM_RE = re.compile(r'^[0-9a-f]{8}$')
RELATED_RE = re.compile(r'^related:[ \t]*\[(.*)\][ \t]*$', re.M)
UPDATED_RE = re.compile(r'^updated:.*$', re.M)
CHECKS = ('aiOS/tools/vault/vault-lint.py', 'aiOS/tools/wiki/wiki-sync.py')


class FinishError(Exception):
    """A branch the script cannot finish without a human's judgement."""


def ticket(branch: str) -> str:
    """The work item a research branch belongs to, from `research/<ticket>-<slug>`, or ''
    for `research/<item>-<slug>`: an open item's branch writes only the vault and has none."""
    found = BRANCH_RE.match(branch)
    if not found:
        raise FinishError(f'{branch} is not a research/<ticket>-<slug> branch')
    return '' if ITEM_RE.match(found.group(1)) else found.group(1)


def _targets(field) -> list[str]:
    items = field if isinstance(field, list) else [field] if field else []
    return [m.group(1).strip() for item in items for m in WIKILINK_RE.finditer(str(item))]


def backlink(note: Path, vault: Vault, today: date) -> list[Path]:
    """Link `note` from each effort its `up:` names; return the efforts changed."""
    name = note.stem
    frontmatter, _ = parse_frontmatter(note.read_text(encoding='utf-8'))
    efforts = _targets(frontmatter.get('up'))
    if not efforts:
        raise FinishError(f'{note.name} names no effort in `up:`; set it to the map\'s '
                          'work note the research serves')
    changed = []
    for effort in efforts:
        found = sorted(vault.source.rglob(f'{effort}.md'))
        if not found:
            raise FinishError(f"{note.name}: up: '{effort}' is not a note in the vault")
        path = found[0]
        text = path.read_text(encoding='utf-8')
        if any(m.group(1).strip() == name for m in WIKILINK_RE.finditer(text)):
            continue
        related = RELATED_RE.search(text.split('\n---', 1)[0])
        if not related:
            raise FinishError(f'{path.name} has no one-line `related:` list to add '
                              f'[[{name}]] to; link it by hand')
        inner = related.group(1).strip()
        entry = f'"[[{name}]]"'
        line = f'related: [{inner}, {entry}]' if inner else f'related: [{entry}]'
        text = text[:related.start()] + line + text[related.end():]
        text = UPDATED_RE.sub(f'updated: {today.isoformat()}', text, count=1)
        path.write_text(text, encoding='utf-8')
        changed.append(path)
    return changed


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(['git', '-C', str(cwd), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def _research_dir(vault: Vault) -> str:
    """Where research notes live, repo-relative: what `git diff` is limited to."""
    return f"{vault.rel('vault')}/{RESEARCH_DIR}"


def _vault_dirs(vault: Vault) -> tuple[str, ...]:
    """The repo-relative folders the finish may write: the vault's directory, or, for a
    vault at the repo root, its notes and its wiki — never the rest of the repo."""
    if vault.config['vaultAtRepoRoot']:
        return (f"{vault.rel('vault')}/", f"{vault.rel('wiki')}/")
    return (vault.rel(),)


def _added_notes(cwd: Path, ref: str, vault: Vault) -> list[str]:
    return _git(cwd, 'diff', '--name-only', '--diff-filter=A', f'{vault.base_ref}...{ref}',
                '--', _research_dir(vault)).splitlines()


def _on_base(cwd: Path, rel: str, vault: Vault) -> bool:
    return subprocess.run(['git', '-C', str(cwd), 'cat-file', '-e', f'{vault.base_ref}:{rel}'],
                          capture_output=True).returncode == 0


def open_branches(repo: Path, *, vault: Vault,
                  prefix: str = 'refs/remotes/origin/') -> list[str]:
    """Research branches under `prefix` whose new note is not yet on the base branch.

    Judged by the note, not the commit: a squash-merged branch's tip is never an
    ancestor of the base.
    """
    _git(repo, 'fetch', '-q', '--prune', 'origin')
    refs = _git(repo, 'for-each-ref', '--format=%(refname)', f'{prefix}research/')
    return [ref.removeprefix(prefix) for ref in refs.splitlines()
            if not all(_on_base(repo, rel, vault)
                       for rel in _added_notes(repo, ref, vault))]


def _vault_at(worktree: Path, vault: Vault) -> Vault:
    """`vault`, as checked out at `worktree`."""
    try:
        aios_dir = worktree / vault.aios_dir.relative_to(vault.repo_root)
    except ValueError:
        aios_dir = worktree / 'aiOS'
    return Vault(vault.config, repo_root=worktree, aios_dir=aios_dir)


def _drop_worktree(repo: Path, worktree: Path) -> None:
    subprocess.run(['git', '-C', str(repo), 'worktree', 'remove', '--force', str(worktree)],
                   capture_output=True)


def _merge_base(worktree: Path, number: str, efforts: set[str], vault: Vault) -> None:
    """Merge the base branch in if the branch conflicts with it; the base wins only on the
    efforts and the wiki, which the finish rewrites next."""
    base = vault.base_ref
    if subprocess.run(['git', '-C', str(worktree), 'merge-tree', '--write-tree', 'HEAD',
                       base], capture_output=True).returncode == 0:
        return
    message = (f'chore{f"({number})" if number else ""}: merge {vault.base_branch} into the '
               'research branch')
    if subprocess.run(['git', '-C', str(worktree), 'merge', '-q', '--no-edit', '-m',
                       message, base], capture_output=True).returncode == 0:
        return
    conflicted = _git(worktree, 'diff', '--name-only', '--diff-filter=U').splitlines()
    wiki = f"{vault.rel('wiki')}/"
    theirs = [p for p in conflicted
              if p.startswith(wiki) or Path(p).stem in efforts]
    kept = sorted(set(conflicted) - set(theirs))
    if kept:
        _git(worktree, 'merge', '--abort')
        raise FinishError(f'the branch and {vault.base_branch} both changed {kept}; '
                          'a human merges those')
    _git(worktree, 'checkout', '--theirs', '--', *theirs)
    _git(worktree, 'add', '--', *theirs)
    _git(worktree, 'commit', '-q', '--no-edit')


def prepare(repo: Path, branch: str, worktree: Path, today: date, *,
            vault: Vault) -> list[Path]:
    """Check `branch` out at `worktree`, bring the base in if needed, add the backlinks.

    A worktree an earlier run left at the same place is replaced, and a refusal removes
    the one it made, so a failed night never blocks the next.
    """
    number = ticket(branch)
    _git(repo, 'fetch', '-q', '--prune', 'origin')
    _drop_worktree(repo, worktree)
    # -f, not `worktree prune`: it overrides a stale registration of this one path (a
    # folder deleted by hand), where prune drops every missing worktree's record.
    _git(repo, 'worktree', 'add', '-q', '-f', '--detach', str(worktree), f'origin/{branch}')
    try:
        added = _added_notes(worktree, 'HEAD', vault)
        if not added:
            raise FinishError(f'{branch} adds no note under {_research_dir(vault)}')
        if all(_on_base(worktree, rel, vault) for rel in added):
            raise FinishError(f'{branch}: its note is already on {vault.base_ref}; '
                              'nothing to finish')
        efforts = set()
        for rel in added:
            frontmatter, _ = parse_frontmatter((worktree / rel).read_text(encoding='utf-8'))
            efforts |= set(_targets(frontmatter.get('up')))
        _merge_base(worktree, number, efforts, vault)
        here = _vault_at(worktree, vault)
        changed = []
        for rel in added:
            changed += backlink(worktree / rel, here, today)
        return changed
    except (FinishError, subprocess.CalledProcessError):
        _drop_worktree(repo, worktree)
        raise


def publish(branch: str, worktree: Path, checks: tuple[str, ...] = CHECKS, *,
            vault: Vault) -> str:
    """Push the finished branch, only if its checks pass and only the vault changed.

    A refusal removes the worktree, so the next night's `prepare` starts clean.
    """
    number = ticket(branch)
    repo = Path(_git(worktree, 'rev-parse', '--path-format=absolute',
                     '--git-common-dir')).parent
    try:
        for check in checks:
            if subprocess.run([sys.executable, check], cwd=worktree,
                              capture_output=True).returncode != 0:
                raise FinishError(f'{check} fails at {worktree}; nothing pushed')
        status = subprocess.run(['git', '-C', str(worktree), 'status', '--porcelain'],
                                check=True, capture_output=True,
                                text=True).stdout.splitlines()
        dirs = _vault_dirs(vault)
        stray = [line for line in status if not line[3:].startswith(dirs)]
        if stray:
            raise FinishError(f'changes outside {", ".join(dirs)}: {stray}; nothing pushed')
        if status:
            # Everything: the check above has already refused any change outside them.
            _git(worktree, 'add', '-A')
            _git(worktree, 'commit', '-q', '-m', f'docs{f"({number})" if number else ""}: link the research from '
                 'its effort and compile its wiki entry')
        _git(worktree, 'push', '-q', 'origin', f'HEAD:refs/heads/{branch}')
    except (FinishError, subprocess.CalledProcessError):
        _drop_worktree(repo, worktree)
        raise
    return _git(worktree, 'rev-parse', '--short', 'HEAD')


def main(argv: list[str] | None = None, vault: Vault | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = ap.add_subparsers(dest='verb', required=True)
    sub.add_parser('list')
    for verb in ('prepare', 'publish'):
        p = sub.add_parser(verb)
        p.add_argument('branch')
        p.add_argument('worktree', type=Path)
    args = ap.parse_args(argv)
    vault = vault or Vault.default()
    repo = vault.repo_root
    try:
        if args.verb == 'list':
            print('\n'.join(open_branches(repo, vault=vault)) or 'no open research branches')
        elif args.verb == 'prepare':
            changed = prepare(repo, args.branch, args.worktree.resolve(), date.today(),
                              vault=vault)
            print(f'{args.worktree}: linked from {[p.name for p in changed] or "nothing new"}'
                  '. Now compile the wiki entry there, per the '
                  f'{vault.config["wikiSkillName"]} skill.')
        else:
            sha = publish(args.branch, args.worktree.resolve(), vault=vault)
            _git(repo, 'worktree', 'remove', str(args.worktree.resolve()))
            print(f'{args.branch}: pushed {sha}')
    except (FinishError, subprocess.CalledProcessError) as e:
        print(f'finish-research: {getattr(e, "stderr", None) or e}', file=sys.stderr)
        return 1
    return 0
