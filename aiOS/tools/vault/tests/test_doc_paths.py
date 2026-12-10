"""Every repo-root path named in `aiOS/` and `.claude/` prose must exist.

The cheap check a hand audit keeps missing. A sweep for stale *tooling* — scripts,
skills, config keys — does not catch a pointer at a missing *document*, because that
reads as prose rather than as a call.

Scope: `aiOS/**/*.md`, `.claude/**/*.md` and the repo's own instruction file — the
surface an agent reads and acts on. A vault path is *checked* when one of those files
names it, but the vault is not itself scanned: a note recording a fix must be free to
name a file precisely because it no longer exists. Code directories are skipped for the
same reason — a map may legitimately describe a package that has not landed yet.
"""
from __future__ import annotations

import json
import pathlib
import re
import tomllib
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[4]

def _config() -> dict:
    """This install's config: `aios.config.toml`, or the `aios.config.json` of a vault
    whose conversion is still held. Empty when neither can be read."""
    aios = REPO_ROOT / 'aiOS'
    for name, decode in (('aios.config.toml', tomllib.loads), ('aios.config.json', json.loads)):
        try:
            cfg = decode((aios / name).read_text(encoding='utf-8'))
        except OSError:
            continue
        except ValueError:
            return {}
        return cfg if isinstance(cfg, dict) else {}
    return {}


def _vault_prefix() -> str:
    """The vault directory as it appears in a path, from the config."""
    cfg = _config()
    return '' if cfg.get('vaultAtRepoRoot') else f"{cfg.get('vaultDir', 'docs')}/"


#: Only root-anchored prefixes. A bare `open-items.py` in a runbook is relative to the
#: directory that runbook is talking about, and resolving those needs context this
#: check does not have.
PREFIXES = tuple(p for p in ('aiOS/', _vault_prefix(), '.claude/') if p)

#: `{vault}` in ALLOWED stands for the vault prefix, so a root-mode vault and a
#: `docs/` one both resolve the same entries.
_VAULT = _vault_prefix()

TOKEN = re.compile(r'`([^`\n]+)`')

#: Paths that are correctly absent, each with the reason. An entry here is a claim that
#: the reference is right and the file's absence is expected — not a way to silence a
#: failure. If you add one, say why. These are chiron's own; a project lists its own
#: under `docPaths.absent` in the config (see `project_absent`), not in this file, which
#: an upgrade replaces.
ALLOWED = {
    # A multi-megabyte mermaid bundle, fetched on first use and gitignored.
    '.claude/skills/pdf-builder/.mermaid.min.js',
    # A harness convention: the directory appears with the repo's first command.
    '.claude/commands/',
}

#: Paths a tool *generates*. Absent before the first run and present after, so neither
#: state says anything about the prose that names them — and unlike an ALLOWED entry,
#: one of these is not dead once the file appears. Kept separate for exactly that
#: reason: the allowlist's own freshness check would otherwise fail the moment a
#: generator ran, which is the opposite of what it is for.
GENERATED = {
    '{vault}open-items.local.md',
    '{vault}vault-report.md',
}


#: Paths chiron renamed, old → new. A seeded doc (the maps, the vault's CLAUDE.md) is the
#: consumer's and an upgrade never rewrites it, so one written before the rename still
#: names the old path; it resolves while the new one exists. The upgrade reports the seed
#: as REVIEW, which is where the wording gets fixed — not by failing this suite.
RENAMED = {
    # 4.0.0: the config became TOML, and an upgrade converts it in place. Either name
    # stands for the other: an old seeded map names the JSON after the conversion, and
    # the new docs name the TOML while a conversion is still held (UNCONVERTED).
    'aiOS/aios.config.json': 'aiOS/aios.config.toml',
    'aiOS/aios.config.toml': 'aiOS/aios.config.json',
}


def project_absent(config: dict) -> set[str]:
    """The paths a project declares correctly absent: `docPaths.absent` in its config,
    written as they appear in the prose. A file made at run time and a branch name that
    looks like a path are the usual two. Held to the allowlist's own rule: an entry no
    prose names, or whose file now exists, fails `test_allowlist_has_no_dead_entries`."""
    absent = (config.get('docPaths') or {}).get('absent') or []
    return {path for path in absent if isinstance(path, str)}


def allowed(config: dict | None = None) -> set[str]:
    """ALLOWED with `{vault}` resolved for this install's vault directory, and the
    project's own absent paths beside it."""
    built_in = {path.replace('{vault}', _VAULT) for path in ALLOWED}
    return built_in | project_absent(_config() if config is None else config)


def generated() -> set[str]:
    """GENERATED with `{vault}` resolved for this install's vault directory."""
    return {path.replace('{vault}', _VAULT) for path in GENERATED}


def documents():
    for pattern in ('aiOS/**/*.md', '.claude/**/*.md'):
        for path in REPO_ROOT.glob(pattern):
            if '__pycache__' not in path.parts:
                yield path
    # The repo's own instruction file, under whichever name this harness reads.
    for name in ('AGENTS.md', 'CLAUDE.md'):
        if (REPO_ROOT / name).is_file():
            yield REPO_ROOT / name


def referenced_paths(text: str):
    """Backticked tokens that are unambiguously repo-root paths."""
    for raw in TOKEN.findall(text):
        token = raw.strip()
        if not token or ' ' in token:
            continue
        # Globs, placeholders and shell fragments are patterns, not paths.
        if any(ch in token for ch in '*<>{}…|$()'):
            continue
        if not token.startswith(PREFIXES):
            continue
        # Trailing `:23` line numbers, `#anchors` and sentence punctuation.
        yield re.sub(r'[:#].*$', '', token).rstrip('.,;')


#: chiron's own source tree, marked by its installer, which is never itself installed.
#: The prose names installed paths — `.claude/agents/`, `aiOS/aios.config.toml`,
#: `aiOS/maps/` — that the source tree carries only as seeds, so the two checks that
#: resolve them run in a vault, and in `tools/selftest.sh`'s installed one, instead.
SOURCE_TREE = (REPO_ROOT / 'tools' / 'chiron-install.py').is_file()
SOURCE_SKIP = ("chiron's source tree carries these paths only as seeds; "
               'tools/selftest.sh checks them inside an installed vault')


class TestReferencedPathsExist(unittest.TestCase):
    @unittest.skipIf(SOURCE_TREE, SOURCE_SKIP)
    def test_no_prose_points_at_a_file_that_does_not_exist(self):
        missing = {}
        absent = allowed() | generated()
        for doc in documents():
            for path in referenced_paths(doc.read_text(encoding='utf-8')):
                if (path in absent or (REPO_ROOT / path).exists()
                        or (REPO_ROOT / RENAMED.get(path, path)).exists()):
                    continue
                missing.setdefault(path, []).append(
                    str(doc.relative_to(REPO_ROOT)))

        self.assertEqual(missing, {}, '\n'.join(
            [''] + [f'  {p}  <- {", ".join(sorted(set(where)))}'
                    for p, where in sorted(missing.items())]))

    def test_the_check_has_something_to_check(self):
        # A regex that silently stops matching would make the test above pass by
        # finding nothing at all — the exact failure mode this whole file exists for.
        found = sum(len(list(referenced_paths(d.read_text(encoding='utf-8'))))
                    for d in documents())
        # A floor, not a census: the number grows with the project, and pinning it to
        # one vault's size turns every new note into a failing test somewhere else.
        self.assertGreater(found, 20, 'the extractor matched almost nothing')

    @unittest.skipIf(SOURCE_TREE, SOURCE_SKIP)
    def test_allowlist_has_no_dead_entries(self):
        # An allowlisted path that now exists, or is no longer referenced anywhere, is
        # a claim nobody is checking. Drop it rather than leaving it to rot.
        referenced = set()
        for doc in documents():
            referenced.update(referenced_paths(doc.read_text(encoding='utf-8')))
        for path in sorted(allowed()):
            with self.subTest(path=path):
                self.assertIn(path, referenced,
                              'allowlisted but no longer referenced — remove it')
                self.assertFalse((REPO_ROOT / path).exists(),
                                 'allowlisted but now exists — remove it')


class TestAProjectsAbsentPaths(unittest.TestCase):
    def test_a_path_the_config_declares_absent_joins_the_allowlist(self):
        config = {'docPaths': {'absent': ['aiOS/.stop-flag']}}
        self.assertIn('aiOS/.stop-flag', allowed(config))
        self.assertNotIn('aiOS/.stop-flag', allowed({}))

    def test_the_built_in_entries_stay_when_a_project_adds_its_own(self):
        config = {'docPaths': {'absent': ['aiOS/.stop-flag']}}
        self.assertLess(allowed({}), allowed(config))

    def test_a_config_without_the_key_or_with_a_wrong_shape_adds_nothing(self):
        for config in ({}, {'docPaths': {}}, {'docPaths': {'absent': None}},
                       {'docPaths': {'absent': [7, None]}}, {'docPaths': None}):
            with self.subTest(config=config):
                self.assertEqual(allowed(config), allowed({}))


if __name__ == '__main__':
    unittest.main()
