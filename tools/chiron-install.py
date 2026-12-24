#!/usr/bin/env python3
"""
chiron-install — install, adopt, upgrade or verify a chiron vault in a target repo.

This is chiron's own machinery, not payload: it lives in `tools/` and is never copied into
a consumer vault. The `bootstrap-vault` skill runs it from a chiron checkout.

Four modes, detected from the target rather than passed in:

  install   no vault           → write everything, record a manifest
  adopt     vault, no manifest → classify each file against the shipped-hash history,
                                 add what's missing, upgrade what is provably pristine,
                                 report what the user changed, then record a manifest
  upgrade   manifest older     → apply migrations, then the same three-way diff
  verify    manifest current   → report drift; --apply writes only repairs that lose
                                 nothing (CHMOD, a due directory move, the manifest)

The three-way decision is the whole point. For each file we know: what is on disk, what
chiron ships now, and what chiron shipped when this vault was installed. Without that
third fact, "the user customised it" and "upstream moved on" look identical, and an
upgrade either destroys local work or can never update anything. `.chiron-hashes.json`
supplies the third fact even with no manifest, by recording every hash chiron has ever
shipped for a path.

Two file classes, distinguished structurally by which payload directory they come from:

  managed   aiOS/**, skills/**,    — no install tokens, so hashes compare directly upstream
            hooks/**                 to disk and the file upgrades automatically while
                                     untouched. `skills/<category>/<skill>/` installs flat as
                                     `.claude/skills/<skill>/`; `hooks/<file>` as
                                     `.claude/hooks/<file>`.
  seeded    seeds/**               — rendered once from project facts, then yours; never
                                     overwritten again, only reported when upstream moves

Two roots, not one. `aiOS/` installs at the **repo root** — it is the operating layer, and it
runs over the repo as much as over the notes. The vault (`vault/`, `wiki/`, the briefing,
the ledgers) installs under the vault prefix, which is the repo root itself or a subdirectory
such as `docs/`. The manifest lives with `aiOS/`, because that is the part that never moves.

Migrations carry three kinds of step. `renames` move one payload file, `retires` delete one
that is pristine, and `moves` rename a whole directory that may hold the consumer's own files
— the notes folder, `aiOS/tools/<group>/local/`. A move is judged by what is on disk, not by
version: it runs when the old directory exists and the new one holds no file, and when both
hold files it is BLOCKED and nothing in either is touched.

Usage:
  chiron-install.py --target DIR --plan
  chiron-install.py --target DIR --apply
  chiron-install.py --target DIR --plan --json
  chiron-install.py --target DIR --apply --vault-root docs \
      --project-name "Acme Checkout" --project-domain "..." --roles "Dev,QA"
  chiron-install.py --target DIR --apply --at-repo-root
  chiron-install.py --target DIR --plan \
      --map skills/knowledge/wiki-sync=.claude/skills/cca-wiki-sync

Exit codes:
  0 — plan/apply completed with nothing needing a human
  1 — completed, but conflicts, reviews or a write the filesystem refused need attention
  2 — refused (bad arguments, or a target that cannot be resolved)
"""
from __future__ import annotations

import argparse
import errno
import hashlib
import json
import re
import os
import shlex
import shutil
import stat
import subprocess
import sys

# chiron's tools read TOML with the standard library's parser, which arrived in 3.11. An
# older interpreter would otherwise stop at the import below with a bare
# ModuleNotFoundError that names a module, not the fix. Kept above that import, and the
# file in syntax 3.7 still parses (`from __future__ import annotations` is its floor), so
# this is the error an older python3 reaches; keep newer syntax out of this file.
MIN_PYTHON = (3, 11)
if sys.version_info < MIN_PYTHON:
    sys.stderr.write("✗ chiron needs Python %d.%d or newer; this is %d.%d.%d at %s. Run it with "
                     "a newer python3 (e.g. `python3.12 chiron-install.py …`).\n" % (
                         MIN_PYTHON + tuple(sys.version_info[:3]) + (sys.executable,)))
    sys.exit(2)                                   # 2: refused, as for bad arguments

import tomllib  # noqa: E402
from urllib.parse import unquote
from datetime import date
from pathlib import Path

CHIRON_ROOT = Path(__file__).resolve().parents[1]
HASHES_PATH = CHIRON_ROOT / ".chiron-hashes.json"
RULES_HISTORY_PATH = CHIRON_ROOT / ".chiron-seed-rules.json"
MIGRATIONS_PATH = CHIRON_ROOT / "migrations.json"
# Optional modules: `modules/<name>/` mirrors the payload layout (aiOS/, seeds/) plus a
# module.json with a description and the extra scaffold directories. A repo opts in with
# --module <name>; the choice is stored in the manifest so upgrades keep it.
MODULES_DIR = CHIRON_ROOT / "modules"
VERSION_PATH = CHIRON_ROOT / "VERSION"

MANIFEST_REL = "aiOS/.chiron-install.json"      # relative to the repo root
LEGACY_MANIFEST_DIRS = ("docs/",)               # where <2.0.0 kept it, under the vault
LEGACY_SOURCE_DIRS = ("ideaVerse",)             # the notes folder's name before 3.0.0


def manifest_kind(target: Path, folder: str) -> tuple[str, Path | None, str]:
    """What `<folder>/aiOS/.chiron-install.json` is, as (kind, path, why):

    - "none": there is no such file, or it cannot be reached.
    - "vault": a 1.x manifest of this folder's vault. The path is given under the folder
      its vaultRoot names, so a symlinked alias of the vault resolves to the vault.
    - "other": a chiron install of its own — from 2.0.0 on, or a 1.x one at a package's
      root (vaultRoot `.`), as a monorepo package has. Neither a vault to upgrade here nor
      a config to hold.
    - "moved": a 1.x manifest naming a folder that holds no vault now — gone, or reused
      for something else: the vault was moved after 1.x installed it. `why` says so.
    - "copy": a 1.x manifest naming another folder that still holds a vault, of whatever
      version it has been upgraded to since — this folder is a backup of it. `why` says
      so.
    - "unreadable": not a manifest this chiron can read."""
    path = target / folder / MANIFEST_REL
    try:
        if not path.is_file():
            return "none", None, ""
    except OSError:
        return "none", None, ""
    m = read_json(path, None)
    if not isinstance(m, dict):
        return "unreadable", path, ""
    if isinstance(m.get("chironVersion"), str) and semver(m["chironVersion"]) >= (2, 0, 0):
        return "other", path, ""
    named = m.get("vaultRoot")
    if m.get("vaultAtRepoRoot") is True or (isinstance(named, str) and named.strip()
                                             and os.path.normpath(named) == "."):
        return "other", path, ""
    if not _inside(named):
        return "unreadable", path, ""
    named = os.path.normpath(named)
    try:
        same = os.path.samefile(target / folder, target / named)
    except OSError:
        same = os.path.normpath(folder) == named
    try:
        # Or its own manifest says it is one: atlas/'s only file is a seed the consumer
        # may have deleted, and a clone keeps no empty folder.
        theirs = read_json(target / named / MANIFEST_REL, None)
        named_is_vault = holds_vault(target / named) or (
            isinstance(theirs, dict) and isinstance(theirs.get("vaultRoot"), str)
            and os.path.normpath(theirs["vaultRoot"]) == named)
    except OSError:
        named_is_vault = True
    if not same and named_is_vault:
        return "copy", path, (f"⚠ {folder}/ looks like a copy of the 1.x vault in {named}/ "
                              f"(its manifest names {named}/), so it is left as it is.")
    if not same:
        return "moved", path, (f"{folder}/{MANIFEST_REL} says its vault is {named}/, not "
                               f"{folder}/, and {named}/ holds no vault — it was moved "
                               f"after it was installed. Move it back to {named}/ (moving "
                               f"aside whatever is there now) and run again; or, if "
                               f"{folder}/ is an old copy kept for reference, delete its "
                               f"{MANIFEST_REL}")
    return "vault", target / named / MANIFEST_REL, ""


def legacy_manifest(target: Path, vault_root: str | None) -> Path | None:
    """The 1.x manifest to upgrade from, or None. 1.x kept it under the vault, at
    `<vault>/aiOS/.chiron-install.json`, wherever --vault-root put the vault.

    Without --vault-root, every top-level folder is looked in, symlinked ones too (1.x
    followed a symlinked vault), so a vault installed as `--vault-root notes` upgrades
    without the consumer remembering the flag. What counts is manifest_kind's "vault";
    an alias of one vault is the same vault. One that cannot be read counts only in
    `docs/`, where it always has (the run then warns that it adopts); anywhere else it
    is passed over with a warning.

    Given --vault-root, that folder's manifest is the one. When it has none, a 1.x vault
    elsewhere is not quietly passed over: the run would install a second vault beside it.

    Refused (ValueError) rather than guessed: two 1.x vaults and no flag; a flag naming a
    folder with no 1.x vault while another holds one; and a "moved" manifest, since
    upgrading it would recreate the old folder. A folder that cannot be read is passed
    over, not a crash."""
    def look(folder: str, explicit: bool, quiet: bool = False):
        """(path, None) for a 1.x manifest to upgrade from, (None, why) for a refusal,
        or (None, None) for none."""
        kind, path, why = manifest_kind(target, folder)
        if kind == "vault":
            return path, None
        if kind == "moved":
            return None, why
        if kind == "copy" and not quiet:
            print(why, file=sys.stderr)
        if kind == "unreadable":
            if explicit:
                return path, None
            if not quiet:
                print(f"⚠ {folder}/{MANIFEST_REL} is not a manifest this chiron can read, so "
                      f"{folder}/ is not taken for a 1.x vault; pass --vault-root {folder} "
                      f"if it is one.", file=sys.stderr)
        return None, None

    def real(path: Path):
        """The file itself — an alias, or another spelling on a case-insensitive disk,
        is the same file."""
        try:
            st = os.stat(path)
            return st.st_dev, st.st_ino
        except OSError:
            return str(path)

    def scan(skip: str | None = None):
        found, refused, seen = [], [], set()
        if skip:
            seen.add(real(target / skip / MANIFEST_REL))
        try:
            children = sorted(c.name for c in target.iterdir())
        except OSError:
            children = []
        for name in children:
            path, why = look(name, explicit=not skip and f"{name}/" in LEGACY_MANIFEST_DIRS,
                             quiet=bool(skip))
            if path and real(path) not in seen:
                seen.add(real(path))
                found.append(path)
            elif why:
                refused.append(why)
        return found, refused

    def names(paths):
        return ", ".join(p.parent.parent.relative_to(target).as_posix() + "/" for p in paths)

    if vault_root:
        folder = os.path.normpath(vault_root.strip("/"))
        path, why = look(folder, explicit=True)
        if why:
            raise ValueError(why)
        others, _ = scan(skip=folder)
        if not path and others:
            raise ValueError(f"--vault-root {folder} names no 1.x vault, but "
                             f"{'one is in' if len(others) == 1 else 'there are some in'} "
                             f"{names(others)}; pass --vault-root naming it to upgrade it")
        if path and others:
            print(f"⚠ only {folder}/ is upgraded: the 1.x vault in {names(others)} is left "
                  f"as it is, and once this run writes {MANIFEST_REL}, no later run looks "
                  f"for it.", file=sys.stderr)
        return path
    found, refused = scan()
    if refused:
        raise ValueError("\n  ".join(refused))
    if len(found) > 1:
        raise ValueError(f"more than one 1.x vault in this repo ({names(found)}); pass "
                         f"--vault-root to say which one to upgrade")
    return found[0] if found else None


def is_vault_config(target: Path, path: Path) -> bool:
    """Whether `path` (`<dir>/aiOS/aios.config.json`) is a 1.x vault's config: a file
    in a folder that holds_vault, not some other tool's file that shares the name, nor
    a package's own chiron install: one with a manifest of its own (manifest_kind
    "other"), or with a `.claude/skills/` of its own — where chiron puts its skills,
    and 1.x only ever at the repo root (a `.claude/` with only Claude Code's local settings
    in it is just where someone ran Claude Code). Nor a copy of a vault (manifest_kind "copy"): its config is a backup's, and
    converting it would bring back whatever it held then. A path that cannot be read
    is not one."""
    vault = path.parent.parent
    try:
        return (path.is_file() and holds_vault(vault)
                and not (vault / ".claude" / "skills").is_dir()
                and manifest_kind(target, vault.relative_to(target).as_posix())[0]
                not in ("other", "copy"))
    except OSError:
        return False


def holds_vault(folder: Path) -> bool:
    """Whether `folder` holds a chiron vault of any version: a notes folder's `atlas/`,
    which every version ships a file in. Not has_notes_folder: that also wants
    `efforts/`, which a new vault leaves empty — and git does not keep an empty folder,
    so every clone of one lacks it. Not `aiOS/` either: another tool's
    `aiOS/aios.config.json` has one too."""
    return any((folder / d / "atlas").is_dir() for d in ("vault", *LEGACY_SOURCE_DIRS))


def has_notes_folder(parent: Path) -> bool:
    """Whether `parent` holds a chiron notes folder, under its current or a former name.

    Recognised by its ACE layout, not its name: `vault/` is a common directory for other
    things (HashiCorp, Ansible), and taking one of those for a vault would install into it.
    """
    return any((parent / d / "atlas").is_dir() and (parent / d / "efforts").is_dir()
               for d in ("vault", *LEGACY_SOURCE_DIRS))
SKILLS_DEST = ".claude/skills"
AGENTS_DEST = ".claude/agents"
HOOKS_DEST = ".claude/hooks"

# The installer itself is user-level (`~/.claude/skills/`), one copy for every repo — a
# per-repo copy is what let the old skill drift from its own payload. Matched on the skill's
# own directory name, not its category path.
SKILLS_NOT_INSTALLED = {"bootstrap-vault"}

# Never treated as payload: generated at runtime beside the file that generates it.
PAYLOAD_EXCLUDE = {".chiron-install.json", ".DS_Store", ".mermaid.min.js"}
PAYLOAD_EXCLUDE_DIRS = {"__pycache__", "local"}

# The ACE skeleton. Created empty so a new note has an obvious home rather than requiring
# the author to guess and invent a folder. Git will not track an empty directory, which is
# fine — the first note in one recreates it.
AIOS_SCAFFOLD_DIRS = ["aiOS/schedules", "aiOS/tools/vault/local"]

SCAFFOLD_DIRS = [
    "vault/atlas/apis", "vault/atlas/concepts", "vault/atlas/documents",
    "vault/atlas/personas",
    "vault/calendar/days", "vault/calendar/briefings", "vault/calendar/meetings",
    "vault/calendar/research", "vault/calendar/releases", "vault/calendar/sprints",
    "vault/efforts/projects", "vault/efforts/works", "vault/efforts/referrals",
    "vault/+",
    "wiki/topics", "wiki/concepts", "wiki/entities", "wiki/projects",
]


# ── helpers ────────────────────────────────────────────────────

def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# What reading a JSON file can raise when the file is not what it should be: a missing or
# unreadable file, text that is not JSON (or not UTF-8), and nesting deeper than the
# parser's stack. A consumer's file can hold anything, and none of these may end a run.
JSON_UNREADABLE = (OSError, ValueError, RecursionError)


# The fields of a file record, each a string as `apply_plan` writes it. `converted` is the
# hash of a config chiron rewrote from JSON: the team's values, not chiron's bytes.
RECORD_FIELDS = ("sha256", "shipped", "cls", "src", "installedAs", "converted")


def _inside(rel) -> bool:
    """A non-empty relative path that stays inside the repo: no root, no `..` part, and no
    NUL, which no filesystem call accepts. (`.` is the repo itself: fine for a vault; an
    installedAs naming any folder is dropped where the manifest is read.)"""
    if not isinstance(rel, str) or not rel.strip() or "\0" in rel:
        return False
    path = Path(rel)
    return not path.is_absolute() and ".." not in path.parts


def normalize_manifest(m) -> dict | None:
    """A parsed manifest made safe to read, or None when it cannot be.

    A manifest is chiron's file, but it sits in the consumer's repo and can be hand-edited.
    It is refused only where nothing sound is left to read: not an object, a layout that
    names no vault inside the repo (an empty, absolute or `..` vaultRoot would write outside
    it), or a container of the wrong kind. Everything else is kept and cleaned: a field
    the installer would index is kept only as a string, a record keeps only its own string
    fields and the names in a rule-merged seed's `rules` and `pending` lists (so an odd
    value can neither crash a read nor overflow the manifest's re-write),
    and an `installedAs` outside the repo is dropped, judging that file at its default
    path. A field nothing reads (`upgradedAt`) is no reason to refuse the manifest."""
    if not isinstance(m, dict):
        return None
    # Only a real `true` puts the vault at the root: the string "false" is truthy.
    at_root = m.get("vaultAtRepoRoot") is True
    if not at_root and not _inside(m.get("vaultRoot")):
        return None
    tokens, modules, files = m.get("tokens", {}), m.get("modules", []), m.get("files", {})
    if not (isinstance(tokens, dict) and isinstance(modules, list) and isinstance(files, dict)
            and all(isinstance(rec, dict) for rec in files.values())):
        return None
    out = {"vaultRoot": m["vaultRoot"] if isinstance(m.get("vaultRoot"), str) else ".",
           "vaultAtRepoRoot": at_root,
           "tokens": {k: v for k, v in tokens.items() if isinstance(v, str)},
           "modules": [v for v in modules if isinstance(v, str)],
           "files": {}}
    for key in ("chironVersion", "installedAt", "upgradedAt"):
        if isinstance(m.get(key), str):
            out[key] = m[key]
    for dest, rec in files.items():
        kept = {k: rec[k] for k in RECORD_FIELDS if isinstance(rec.get(k), str)}
        if "installedAs" in kept and not _inside(kept["installedAs"]):
            del kept["installedAs"]
        for key in ("rules", "pending"):                # a rule-merged seed's, see apply_plan
            if isinstance(rec.get(key), list):
                kept[key] = [r for r in rec[key] if isinstance(r, str)]
        out["files"][dest] = kept
    return out


def read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except JSON_UNREADABLE:
        return default


def version() -> str:
    try:
        return VERSION_PATH.read_text(encoding="utf-8").strip()
    except OSError:
        return "0.0.0"


def semver(v: str) -> tuple:
    parts = re.findall(r"\d+", v or "0")
    return tuple(int(x) for x in (parts + ["0", "0", "0"])[:3])


def render(text: str, tokens: dict, as_data: bool = False) -> str:
    """Fill `{{TOKEN}}`s. In a JSON or TOML seed, a token standing as a whole string value
    — `"{{TOKEN}}"` — is written as a quoted string, escaped, so a `"` in a briefing-note
    or skill name cannot break the file; tokens that carry a value themselves (a list,
    `true`, a TOML table) stand unquoted and are pasted as they are. One escaping serves
    both formats: `toml_str` is also a valid JSON string."""
    if as_data:
        text = re.sub(r'"\{\{(\w+)\}\}"',
                      lambda m: toml_str(str(tokens[m.group(1)]))
                      if m.group(1) in tokens else m.group(0), text)
    for k, v in tokens.items():
        text = text.replace("{{%s}}" % k, str(v))
    return text


def available_modules() -> dict:
    out = {}
    if MODULES_DIR.is_dir():
        for d in sorted(MODULES_DIR.iterdir()):
            meta = read_json(d / "module.json", None)
            if meta:
                out[d.name] = meta
    return out


TRACKERS = ("github", "ado")
PR_CLIENT = "aiOS/tools/inspector/pr.py"


# Azure DevOps remotes, most specific first. The org never contains `@`: in an https URL
# whatever precedes `@` is the user name, not the org.
ADO_REMOTES = (
    r"(?:ssh\.dev\.azure\.com|vs-ssh\.visualstudio\.com):v3/([^/]+)/([^/]+)/([^/]+?)(?:\.git)?/?$",
    r"dev\.azure\.com/([^/]+)/([^/]+)/_git/([^/]+?)(?:\.git)?/?$",
    r"([^/.@:]+)\.visualstudio\.com/(?:DefaultCollection/)?([^/]+)/_git/([^/]+?)(?:\.git)?/?$",
)


def tracker_from_remote(url: str) -> dict:
    """What a remote URL says about the tracker: {} for none, else tracker and (ado) board.

    The parts are percent-decoded — an https remote spells a project with a space as
    `My%20Project`, and the ADO client encodes the name itself, so passing it on encoded
    names a project that does not exist.
    """
    if "github.com" in url:
        return {"tracker": "github"}
    for pattern in ADO_REMOTES:
        m = re.search(pattern, url)
        if m:
            org, project, repo = (unquote(g) for g in m.groups())
            return {"tracker": "ado", "org": org, "project": project, "repo": repo}
    return {}


def tracker_flags(found: dict) -> str:
    if found.get("tracker") == "ado":
        return ("--tracker ado --ado-org " + shlex.quote(found["org"]) +
                " --ado-project " + shlex.quote(found["project"]) +
                " --ado-repo " + shlex.quote(found["repo"]))
    return f"--tracker {found['tracker']}" if found else ""


def tracker_config(found: dict, config_rel: str = "aiOS/aios.config.toml") -> str:
    """The config keys that turn the tracker on, for a config already seeded — in the
    syntax of the file the tools read (`config_rel`): a vault whose JSON config is not
    yet converted is told JSON, since a TOML file made by hand would hide the JSON."""
    if config_rel.endswith(".json"):
        keys = (f'agents.inspector.tracker = "{found["tracker"]}", '
                f'agents.inspector.scripts = ["{PR_CLIENT}"]')
        if found.get("tracker") == "ado":
            keys += ", " + json.dumps({"ado": {"org": found["org"], "project": found["project"],
                                               "repoName": found["repo"]}})
        return keys
    keys = (f'tracker = "{found["tracker"]}" and scripts = ["{PR_CLIENT}"] under '
            f'[agents.inspector]')
    if found.get("tracker") == "ado":
        keys += (", and " + "; ".join(f"{k} = {toml_str(v)}" for k, v in
                                      (("org", found["org"]), ("project", found["project"]),
                                       ("repoName", found["repo"])))
                 + " under [ado]")
    return keys


def default_base_branch(target: Path) -> tuple[str, str]:
    """(branch, where it came from) for the branch work merges into, as the repo already
    says: what `origin/HEAD` names; else a local `main` or `master`; else `main`. Never the
    branch checked out — an install often runs on a feature branch, and that is the one
    branch work does not merge into. Shown in the plan, to confirm or correct."""
    def git(*args: str) -> str:
        try:
            return subprocess.run(["git", "-C", str(target), *args], capture_output=True,
                                  text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    head = git("symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if head.startswith("origin/"):
        return head[len("origin/"):], "origin/HEAD"
    for name in ("main", "master"):
        if git("rev-parse", "--verify", "--quiet", f"refs/heads/{name}"):
            return name, f"the local `{name}` branch"
    return "main", "the default"


# A branch name lands in JSON and in `origin/<it>` refs: reject what breaks either.
BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]+$")


def clean_branch(name: str) -> str:
    """`origin/main` → `main`; refuse a name the config or a ref cannot carry."""
    name = name.strip().removeprefix("origin/")
    if not BRANCH_RE.match(name) or name.startswith(("-", "/")) or ".." in name:
        raise ValueError(f"{name!r} is not a branch name chiron accepts (letters, digits and "
                         f"`._/-`, no `..`) — git may allow it, but the config and refs here "
                         f"must hold it plainly")
    return name


# ── the project config ─────────────────────────────────────────
#
# `aiOS/aios.config.toml` since 4.0.0; JSON before. An upgrade converts a vault's JSON
# config in place (CONVERT): every value carried over, checked by reading the TOML back,
# and only then the JSON removed. One TOML cannot hold — a `null` — stays JSON
# (UNCONVERTED), and the tools read it until a person fixes the key named.

CONFIG_REL = "aiOS/aios.config.toml"
LEGACY_CONFIG_REL = "aiOS/aios.config.json"
CONFIG_SEED = "seeds/aios.config.toml"
CONVERTED_HEADER = ("# Converted from aios.config.json by chiron {version}: every value carried "
                    "over.\n# What each key does: the comments in chiron's seeds/aios.config.toml"
                    ".\n\n")
CONVERTED_RE = re.compile(r"\A# Converted from aios\.config\.json by chiron [^\n:]*: every value "
                          r"carried over\.\n# What each key does:[^\n]*\n\n")
BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")


def toml_str(value: str) -> str:
    """`value` as a TOML basic string. JSON's escaping is TOML's, bar DEL, which TOML
    refuses raw; the result is a valid JSON string too."""
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def toml_key(key: str) -> str:
    return key if BARE_KEY.fullmatch(key) else toml_str(key)


def toml_value(value, where: str) -> str:
    """`value` as a TOML value; a table inside an array is written inline. Raises
    ValueError naming `where` for what TOML has no way to write."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        if not -2**63 <= value < 2**63:
            raise ValueError(f"`{where}` is {value}, past the 64-bit integers TOML holds — "
                             f"write it as a string")
        return str(value)
    if isinstance(value, float):
        if value != value:
            return "nan"
        return {float("inf"): "inf", float("-inf"): "-inf"}.get(value, repr(value))
    if isinstance(value, str):
        return toml_str(value)
    if isinstance(value, list):
        return "[" + ", ".join(toml_value(v, f"{where}[{i}]") for i, v in enumerate(value)) + "]"
    if isinstance(value, dict):
        return ("{ " + ", ".join(f"{toml_key(k)} = {toml_value(v, f'{where}.{k}')}"
                                 for k, v in value.items()) + " }") if value else "{}"
    if value is None:
        raise ValueError(f"`{where}` is null, which TOML has no way to write — remove the key "
                         f"or give it a value")
    raise ValueError(f"`{where}` holds a {type(value).__name__}, which TOML cannot write")


def to_toml(data: dict) -> str:
    """`data` as a TOML document: each object a `[table]`, plain values first.

    A table holding only tables gets no header of its own — `[agents.inspector]` implies
    `agents` — and an empty one gets a bare header, so it survives the round trip."""
    lines: list[str] = []

    def table(d: dict, path: list[str]) -> None:
        plain = [(k, v) for k, v in d.items() if not isinstance(v, dict)]
        subs = [(k, v) for k, v in d.items() if isinstance(v, dict)]
        if path and (plain or not subs):
            if lines:
                lines.append("")
            lines.append("[" + ".".join(map(toml_key, path)) + "]")
        for k, v in plain:
            lines.append(f"{toml_key(k)} = {toml_value(v, '.'.join([*path, k]))}")
        for k, v in subs:
            table(v, [*path, k])

    table(data, [])
    return "\n".join(lines) + "\n"


def converted_config(legacy: bytes) -> str:
    """A JSON config's bytes as the TOML that replaces it, or ValueError saying why it
    cannot be: unreadable, not an object, or holding what TOML cannot write. The TOML is
    read back and must equal the JSON before it is offered — the JSON is deleted after."""
    data = json.loads(legacy.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("it is not a JSON object")
    text = CONVERTED_HEADER.format(version=version()) + to_toml(data)
    if tomllib.loads(text) != data:
        raise ValueError("its values do not read back the same from TOML")
    text.encode("utf-8")        # a lone surrogate from a `\ud800` escape: refused here, at
    return text                 # plan time, not half way through the write


def looks_converted(raw: bytes) -> bool:
    """Whether a config is exactly what a conversion wrote: the header, then `to_toml` of
    its own values. Recognised by content, so a conversion whose manifest write failed is
    still known for one, not a REVIEW on every run after."""
    try:
        text = raw.decode("utf-8")
        found = CONVERTED_RE.match(text)
        return bool(found) and text[found.end():] == to_toml(tomllib.loads(text))
    except (UnicodeError, ValueError, RecursionError):
        return False


def config_file(target: Path, vault_prefix: str = "") -> Path | None:
    """The config the vault's tools read — the TOML one, else a not-yet-converted JSON
    one, else a 1.x one still under the vault (`<vault>/aiOS/`, which an upgrade's rename
    brings to the root) — or None when there is none."""
    for rel in (CONFIG_REL, LEGACY_CONFIG_REL, f"{vault_prefix}{LEGACY_CONFIG_REL}"):
        if (target / rel).is_file():
            return target / rel
    return None


def config_in_use(target: Path, vault_prefix: str = "") -> str:
    """The config file the vault's tools read, relative to the repo — the one a person is
    told to edit. While a JSON config awaits conversion that is the JSON: a TOML file
    created by hand beside it would be read instead, and every value in the JSON lost."""
    found = config_file(target, vault_prefix)
    return found.relative_to(target).as_posix() if found else CONFIG_REL


def read_config(path: Path):
    """The config at `path`, decoded by its suffix. Raises what JSON_UNREADABLE covers."""
    if path.suffix == ".json":
        return json.loads(path.read_text(encoding="utf-8"))
    return tomllib.loads(path.read_text(encoding="utf-8"))


# What each `[agents.testbench]` key is for. A config without the section is asked about it
# whole; one that has it is asked about each key it lacks, so a key added later is announced
# to a project already running the testbench (chiron#204).
TESTBENCH_KEY_HELP = {
    "tracker": "where it attaches evidence, `github` or `ado`",
    "scripts": "the client the hook lets it run",
    "buildCommands": "the command prefixes that build the app (`flutter build`)",
    "deviceCli": "the device CLI verbs that drive a phone or simulator, each a prefix",
    "setupScripts": "whole command lines after `python3`, run exactly as written",
    "wipeSerials": "the adb serials of test phones it may uninstall the app from",
    "appIds": "the app ids an uninstall on such a phone may name",
    "scratchFiles": "the globs of throwaway render tests it may write in its worktree "
                    "(a test it wrote then runs unchecked by the hook: see the README)",
    "exactOptions": "long options every build tool takes as spelled, not as an "
                    "abbreviation of one the hook refuses (`--project` for firebase)",
    "localRules": "true when the project keeps rules in "
                  "`.claude/hooks/local/testbench_toolchain.py`, so a missing file refuses "
                  "build and device commands",
}

# What each `aios.config.toml` key is for, said where an upgrade lists the keys a vault's
# config lacks — so the agent running it can put each one to the user with its meaning,
# rather than leaving the default to decide by silence. Keyed by dotted path.
CONFIG_KEY_HELP = {
    "baseBranch": "the branch work merges into; research and dispatch read `origin/<it>`",
    "assignees.people": "git email → handle, so the session digest is the lane of whoever "
                        "is at the keyboard",
    "calendar.cadence": "calendar notes expected every working day (`days`, `briefings`); "
                        "`[]` if day notes are scratch — that also turns on [DAY-CITE]",
    "pathRoots": "folders whose bare paths in an open item count as deliverables, beyond the "
                 "vault, aiOS/ and .claude/ (e.g. apps, packages)",
    "clientOnlyMarkers": "phrases that mark an API field as client-side only, for the "
                         "contradiction check",
    "agentDocs": "agent-doc checks; `commandsRetired: true` if .claude/commands/ is retired "
                 "in favour of skills",
    "agents.inspector.acHeadings": "the headings a ticket's acceptance criteria sit under, "
                                   "matched at level 2 or 3 in any case (e.g. `Done when`); "
                                   "the list replaces the default",
    "agents.inspector.localRules": "`true` when the project keeps rules in "
                                   "`.claude/hooks/local/inspector_toolchain.py`, so a missing "
                                   "file refuses its build commands",
    "agents.inspector.shard": "the sharded review over the cap: `capFiles`/`capLines` the cap, "
                              "`packageMarkers` the manifests that make a directory a package, "
                              "`exempt` the generated files no shard reads, `seams` the files "
                              "the seam inspector reads; each list replaces its default",
    "agents.testbench": "the testbench agent: "
                        + ", ".join(f"`{key}` {what}" for key, what in TESTBENCH_KEY_HELP.items()),
    **{f"agents.testbench.{key}": what for key, what in TESTBENCH_KEY_HELP.items()},
    "commits": "commit convention for commit_rules: `types` and a `scope` pattern "
               "(`\\d+` for a ticket number); empty means Conventional Commits, any scope",
}


def missing_config_keys(seed: dict, have: dict, prefix: str = "") -> list[tuple[str, object]]:
    """(dotted path, upstream default) for every key the seed has and `have` lacks. A
    missing key is reported whole, not its children; both dicts recurse."""
    out = []
    for key, value in seed.items():
        path = f"{prefix}{key}"
        if key not in have:
            out.append((path, value))
        elif isinstance(value, dict) and isinstance(have[key], dict):
            out += missing_config_keys(value, have[key], f"{path}.")
    return out


def _tool_default(path: str):
    """What the vault tools use for `path` when the config does not set it (their
    DEFAULT_CONFIG), or None when they have no default for it."""
    import importlib
    tools = str(CHIRON_ROOT / "aiOS" / "tools")
    added = tools not in sys.path
    if added:
        sys.path.insert(0, tools)
    try:
        value = importlib.import_module("aios.vault.vault_lib").DEFAULT_CONFIG
        for part in path.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        return value
    except Exception:              # a broken tools tree must not stop the installer
        return None
    finally:
        if added:
            sys.path.remove(tools)


def new_config_keys(target: Path, tokens: dict,
                    vault_prefix: str = "") -> tuple[list[dict], bool]:
    """(the project-shaped keys the vault's own config does not set, whether the
    config could be read at all).

    The config is seeded — yours once installed, never rewritten — so a key added upstream
    reaches an existing vault only through a person. Only the keys in CONFIG_KEY_HELP are
    listed: those are the project values worth asking about. A framework key a consumer
    deliberately removed is not nagged about on every upgrade; setting a listed key, even
    to its default, clears it. Each entry carries what we recommend for this repo (the
    seed, rendered) and what the tools use while it stays unset — they can differ, as the
    base branch does.
    """
    path = config_file(target, vault_prefix)
    if path is None:
        return [], True
    try:
        have = read_config(path)
    except JSON_UNREADABLE:
        return [], False
    if not isinstance(have, dict):
        return [], False
    # The seed is ours, rendered with every string token escaped: if it still does not
    # parse that is a chiron bug, said as one rather than as the vault's config, and the
    # plan goes on.
    try:
        seed = tomllib.loads(render((CHIRON_ROOT / CONFIG_SEED).read_text(encoding="utf-8"),
                                    tokens, as_data=True))
    except ValueError as exc:
        print(f"⚠ chiron's seeded aios.config.toml does not render to TOML ({exc}); the "
              "config keys were not checked. Report it.", file=sys.stderr)
        return [], True
    return [{"key": key, "recommended": value, "default": _tool_default(key),
             "help": CONFIG_KEY_HELP[key]}
            for key, value in missing_config_keys(seed, have) if key in CONFIG_KEY_HELP], True


def tracker_hint(target: Path) -> dict:
    """What the repo's `origin` suggests for `--tracker`, or {} when it suggests nothing.

    Without a tracker the inspector's PR mode is off, and once `aios.config.toml` is seeded
    the installer never rewrites it — re-running with the flag only reports it under
    REVIEW. So a run that would go ahead with none says what `origin` points at: a hint,
    never a default, since a repo can live on GitHub and still want no PR reviews.
    """
    try:
        url = subprocess.run(["git", "-C", str(target), "remote", "get-url", "origin"],
                             capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return {}
    return tracker_from_remote(url)


def inspector_tokens(tracker: str, ado: dict) -> dict:
    """The seeded config's inspector tokens. The raw answers are kept so an upgrade
    re-renders the same seed; the rendered ones are what `aios.config.toml` carries."""
    section = ""
    if tracker == "ado":
        section = to_toml({"ado": {"org": ado["org"], "project": ado["project"],
                                   "repoName": ado["repo"]}}) + "\n"
    return {
        "INSPECTOR_TRACKER": tracker,
        "ADO_ORG": ado["org"], "ADO_PROJECT": ado["project"], "ADO_REPO": ado["repo"],
        "INSPECTOR_SCRIPTS": json.dumps([PR_CLIENT] if tracker else []),
        "ADO_SECTION": section,
    }


def modules_of(tokens: dict) -> list[str]:
    return [m for m in tokens.get("MODULES", "").split(",") if m]


MODULE_BLOCK = re.compile(r"<!-- module:([\w-]+) -->\n?(.*?)<!-- /module:\1 -->\n?", re.S)


def strip_modules(text: str, modules: list[str]) -> str:
    """Seeded files carry module sections between markers: keep the content of a chosen module
    (without its markers, which would break the Markdown around them), drop the others."""
    return MODULE_BLOCK.sub(lambda m: m.group(2) if m.group(1) in modules else "", text)


def skill_dirs() -> list[Path]:
    """Every skill directory under `skills/`, however deeply it is filed.

    A skill is a directory holding a `SKILL.md`; the directories above it are categories
    (`skills/knowledge/wiki-sync`) that exist for chiron's own filing and are flattened away
    on install — Claude Code discovers skills at `.claude/skills/<name>/SKILL.md`, so the
    category never reaches the consumer.
    """
    root = CHIRON_ROOT / "skills"
    if not root.is_dir():
        return []
    return sorted(p.parent for p in root.rglob("SKILL.md") if p.is_file())


def walk(root: Path) -> list[Path]:
    """Every file under root, skipping caches and the unmanaged escape hatch."""
    out = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        parts = set(p.relative_to(root).parts)
        if parts & PAYLOAD_EXCLUDE_DIRS or p.name in PAYLOAD_EXCLUDE:
            continue
        out.append(p)
    return out


# ── payload mapping ────────────────────────────────────────────

class Item:
    """One payload file and where it lands in the target."""

    def __init__(self, src: str, dest: str, cls: str):
        self.src = src        # path relative to the chiron root
        self.dest = dest      # path relative to the target repo root
        self.cls = cls        # "managed" | "seeded"

    @property
    def abs_src(self) -> Path:
        return CHIRON_ROOT / self.src


def payload(vault_prefix: str, seed_dests: dict, modules: list[str] = ()) -> list[Item]:
    items: list[Item] = []

    # aiOS/ is repo-root, not vault-relative: it operates on the repo as a whole, and the
    # scripts derive both roots from their own location on that assumption.
    for p in walk(CHIRON_ROOT / "aiOS"):
        rel = p.relative_to(CHIRON_ROOT).as_posix()
        items.append(Item(rel, rel, "managed"))

    for d in skill_dirs():
        if d.name in SKILLS_NOT_INSTALLED:
            continue
        for p in walk(d):
            rel = p.relative_to(CHIRON_ROOT).as_posix()
            inner = p.relative_to(d).as_posix()
            items.append(Item(rel, f"{SKILLS_DEST}/{d.name}/{inner}", "managed"))

    for p in walk(CHIRON_ROOT / "hooks"):
        rel = p.relative_to(CHIRON_ROOT).as_posix()
        inner = p.relative_to(CHIRON_ROOT / "hooks").as_posix()
        items.append(Item(rel, f"{HOOKS_DEST}/{inner}", "managed"))

    for p in walk(CHIRON_ROOT / "seeds"):
        rel = p.relative_to(CHIRON_ROOT).as_posix()
        inner = p.relative_to(CHIRON_ROOT / "seeds").as_posix()
        dest = seed_dests.get(inner)
        if dest is None:                                    # seeds/vault/**, seeds/wiki/**
            dest = f"{vault_prefix}{inner}"
        items.append(Item(rel, dest, "seeded"))

    for m in modules:
        mroot = MODULES_DIR / m
        for p in walk(mroot / "aiOS"):
            rel = p.relative_to(CHIRON_ROOT).as_posix()
            items.append(Item(rel, p.relative_to(mroot).as_posix(), "managed"))
        for p in walk(mroot / "seeds"):
            rel = p.relative_to(CHIRON_ROOT).as_posix()
            items.append(Item(rel, f"{vault_prefix}{p.relative_to(mroot / 'seeds').as_posix()}", "seeded"))

    return items


# Seeds merged by line rather than owned whole: a `.gitignore` is the consumer's file, and
# a repo-root vault's is the repo's own. Missing lines are appended, the consumer's stay,
# and nothing is reported once every line is there — so it never comes up for review.
LINE_SEEDS = {"seeds/vault.gitignore"}


def seed_lines(data: bytes) -> list[str]:
    """The lines of a line-merged seed that carry a rule: comments and blanks aside."""
    return [l.strip() for l in data.decode("utf-8").splitlines()
            if l.strip() and not l.lstrip().startswith("#")]


# Seeds merged by rule: a TOML file of named tables, each a rule the consumer may tune.
# The file is theirs, so no rule in it is ever changed. What an upgrade adds is each rule
# new to this vault — one no chiron version up to the vault's own ever shipped — so a
# rule the consumer deleted, having been shipped to them, is never added back.
RULE_SEEDS = {"seeds/inspector-severity-rules.toml"}


def rule_doc(data: bytes) -> dict | None:
    """A TOML seed's top-level keys, as TOML reads them; None when it does not parse."""
    try:
        return tomllib.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError, RecursionError):
        return None


def rule_tables(data: bytes) -> dict | None:
    """The rules a TOML seed holds, by name; None when it does not parse."""
    doc = rule_doc(data)
    return None if doc is None else {n: t for n, t in doc.items() if isinstance(t, dict)}


def rule_sha(table) -> str | None:
    """A rule's identity, by what it says rather than how it is laid out. A value JSON
    cannot hold (a TOML date) gives None: chiron's seed holds none, so such a rule is one
    the vault tuned itself."""
    try:
        return sha(json.dumps(table, sort_keys=True).encode("utf-8"))
    except (TypeError, ValueError, RecursionError):
        return None


def rule_blocks(text: str) -> dict[str, list[str]]:
    """Each `[name]` table's lines as the seed writes them, trailing blanks dropped."""
    blocks: dict[str, list[str]] = {}
    current = None
    for line in text.splitlines():
        m = re.fullmatch(r"\[([A-Za-z0-9_-]+)\]\s*", line)
        if m:
            current = m.group(1)
            blocks[current] = []
        if current is not None:
            blocks[current].append(line)
    for lines in blocks.values():
        while lines and (not lines[-1].strip() or lines[-1].lstrip().startswith("#")):
            lines.pop()
    return blocks


def rules_shipped(src: str, up_to: str | None) -> dict[str, set[str]]:
    """Every version of each rule chiron shipped in `src`, up to and including `up_to`
    (every version when the vault's own is unknown, as on adopt)."""
    shipped: dict[str, set[str]] = {}
    history = read_json(RULES_HISTORY_PATH, {})
    versions = history.get(src) if isinstance(history, dict) else None
    for ver, rules in (versions or {}).items():
        if not isinstance(rules, dict) or (up_to and semver(ver) > semver(up_to)):
            continue
        for name, digest in rules.items():
            shipped.setdefault(name, set()).add(digest)
    return shipped


def plan_rule_seed(dest: Path, dest_rel: str, item, want: bytes,
                   installed_version: str | None, received: list[str],
                   owed: list[str]) -> list[dict]:
    """What an upgrade does to a rule-merged seed: append the rules new to this vault,
    and send the file to REVIEW only for what the consumer has to decide. A rule the
    consumer edited, added or deleted is theirs and goes unmentioned.

    A rule is new when the vault never received it: not in the manifest's record of the
    rules it was given, and in no release up to the vault's own. Both are needed. The
    record knows what an install from an unreleased checkout delivered, which no release
    lists yet; the history covers a vault whose manifest predates the record. On adopt
    neither is known, so a missing rule chiron has released may be one the team deleted:
    it is named for review, never added.

    A rule the vault is `owed` is new whatever the history says: an earlier run planned it
    and could not write it (the filesystem refused, or the merged list would not parse).
    That run still stamped the manifest with its release, whose history lists the rule,
    so without the debt it would read as one the team deleted and never come again.
    """
    have_bytes = dest.read_bytes()
    doc = rule_doc(have_bytes)
    if doc is None:
        return [dict(action="review", dest=dest_rel, src=item.src, cls=item.cls, sha="",
                     note="not readable as TOML, so no rule could be added — merge by hand")]
    have = {n: t for n, t in doc.items() if isinstance(t, dict)}
    ours = rule_tables(want) or {}
    shipped = rules_shipped(item.src, installed_version)
    missing = [n for n in ours if n not in doc and n not in received]
    new = [n for n in missing if n not in shipped or n in owed]
    unsure = [n for n in missing if n in shipped] if installed_version is None else []
    changed = [n for n in ours if n in have and rule_sha(have[n]) != rule_sha(ours[n])
               and rule_sha(have[n]) in shipped.get(n, set())]
    out = []
    if new:
        blocks = rule_blocks(want.decode("utf-8"))
        lines = [l for n in new for l in ["", *blocks[n]]]
        sep = b"" if not have_bytes or have_bytes.endswith(b"\n") else b"\n"
        merged = have_bytes + sep + "".join(l + "\n" for l in lines).encode("utf-8")
        if rule_doc(merged) is None:
            # Never write a list the grader then cannot read.
            out.append(dict(action="review", dest=dest_rel, src=item.src, cls=item.cls,
                            sha="", pending=new,
                            note=f"adding rule(s) {', '.join(new)} would not parse "
                                 "as TOML — add them by hand"))
        else:
            out.append(dict(action="merge", dest=dest_rel, src=item.src, cls=item.cls,
                            sha="", lines=lines, adds=new,
                            note=f"adds rule(s) {', '.join(new)} — yours stay"))
    if unsure:
        out.append(dict(action="review", dest=dest_rel, src=item.src, cls=item.cls, sha="",
                        note=f"lacks rule(s) {', '.join(unsure)}; with no manifest chiron "
                             "cannot tell new from deleted — add them, or leave them out"))
    if changed:
        out.append(dict(action="review", dest=dest_rel, src=item.src, cls=item.cls, sha="",
                        note=f"upstream changed rule(s) {', '.join(changed)}, which you "
                             "never edited — merge by hand"))
    return out


def missing_rules(dest: Path, rules: list[str], target: Path) -> list[str]:
    """The seed rules an existing .gitignore still lacks.

    A rule is not missing when the file already holds it, or when a committed .gitignore
    already decides its path — ignoring it through another rule (`*.local.md`, `/rule`),
    or tracking it on purpose through a negation (`!rule`, `!*.local.md`). Without that,
    every upgrade would append a redundant line or override the consumer's own choice.
    """
    have = {l.strip() for l in dest.read_bytes().decode("utf-8", "replace").splitlines()}
    return [rule for rule in rules if rule not in have
            and _committed_rule_for(target, (dest.parent / rule).relative_to(target)) is None]


def _committed_rule_for(target: Path, path: Path) -> str | None:
    """The pattern of the committed .gitignore rule that decides `path`, negations included,
    or None.

    `.git/info/exclude` and a global `core.excludesFile` live on this machine only: a rule
    there would leave the committed .gitignore without the line, and the file would show
    up untracked in every other clone and in CI. So the global file is switched off and a
    match from anywhere but a .gitignore in the repo does not count.
    """
    try:
        done = subprocess.run(
            ["git", "-C", str(target), "-c", "core.excludesFile=", "check-ignore", "-v",
             "-z", "--non-matching", "--stdin"],
            input=path.as_posix().encode("utf-8") + b"\0", capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    # -z: <source> NUL <line> NUL <pattern> NUL <path> NUL; empty fields when nothing matches.
    fields = done.stdout.decode("utf-8", "replace").split("\0")
    if len(fields) < 4 or not fields[0] or not fields[2]:
        return None
    src = Path(fields[0])
    if src.name != ".gitignore" or src.is_absolute() or ".git" in src.parts:
        return None
    return fields[2]


def seed_destinations(vault_prefix: str, briefing: str) -> dict:
    """Seeds whose destination is not a straight mirror of their payload path."""
    return {
        "project-brief.md": f"{vault_prefix}{briefing}.md",
        "vault-root.CLAUDE.md": f"{vault_prefix}CLAUDE.md",
        # Keeps the generated open-items ledger out of git. Merged by line (LINE_SEEDS): at
        # a repo-root vault this is the repo's own .gitignore.
        "vault.gitignore": f"{vault_prefix}.gitignore",
        "aios.config.toml": CONFIG_REL,
        "claude-agent-librarian.md": f"{AGENTS_DEST}/librarian.md",
        "claude-agent-researcher.md": f"{AGENTS_DEST}/researcher.md",
        "claude-agent-inspector.md": f"{AGENTS_DEST}/inspector.md",
        "claude-agent-testbench.md": f"{AGENTS_DEST}/testbench.md",
        # The inspector's severity floors are a human's decisions about what blocks a
        # merge here, so they are seeded: an upgrade reports a new upstream rule and
        # never overwrites a floor the team has moved.
        "inspector-severity-rules.toml": "aiOS/runbooks/inspector/severity-rules.toml",
        # The maps land in aiOS/ but are seeded, not managed: they carry the project's name
        # and, once installed, the consumer's own routing rules and precedence notes. An
        # upgrade reports that upstream moved and leaves the merge to a human or an agent.
        "maps/vault-map.md": "aiOS/maps/vault-map.md",
        "maps/skill-map.md": "aiOS/maps/skill-map.md",
    }


# ── planning ───────────────────────────────────────────────────

def remap(item: Item, mapping: dict) -> str:
    """Apply a --map override to one payload file.

    Matches a whole directory as well as a single file, because the renames that actually
    happen are directory-level: a consumer renames the skill `skills/knowledge/wiki-sync` to
    `cca-wiki-sync`, not each file inside it. A module file is matched on its path inside the
    module too, so `--map aiOS/tools/vault=…` also moves `modules/<name>/aiOS/tools/vault/…`.
    """
    keys = [item.src]
    mm = re.match(r"modules/[^/]+/(.+)$", item.src)
    if mm:
        keys.append(mm.group(1))
    for src in keys:
        if src in mapping:
            return mapping[src]
    for src in keys:
        for k, v in mapping.items():
            prefix = k.rstrip("/")
            if src.startswith(prefix + "/"):
                return v.rstrip("/") + src[len(prefix):]
    return item.dest


def content_for(item: Item, tokens: dict) -> bytes:
    raw = item.abs_src.read_bytes()
    if item.cls == "seeded":
        text = strip_modules(raw.decode("utf-8"), modules_of(tokens))
        return render(text, tokens,
                      as_data=item.src.endswith((".json", ".toml"))).encode("utf-8")
    return raw


EXEC_BITS = 0o111


def lost_exec(src: Path, dest: Path) -> bool:
    """Whether `dest` is not executable although its payload source is.

    `write_bytes` creates a file with the default mode, so before this check every
    shipped script landed non-executable and `aiOS/tools/run-tests.sh` failed with
    "permission denied". Git records only "executable or not", so the owner's bit is the
    whole question: group and other follow the consumer's umask (0750 under umask 027 is
    a correct install, not drift). A file chiron ships plain is never drift either.
    """
    return bool(src.stat().st_mode & stat.S_IXUSR) and not dest.stat().st_mode & stat.S_IXUSR


def current_umask() -> int:
    mask = os.umask(0)
    os.umask(mask)
    return mask


def copy_exec(src: Path, dest: Path) -> None:
    """Make `dest` executable when its source is, as far as the umask allows — the bits
    a fresh `git checkout` of the same file would get. Never removes a bit."""
    if src.stat().st_mode & stat.S_IXUSR:
        add = (EXEC_BITS & ~current_umask()) | stat.S_IXUSR
        dest.chmod(dest.stat().st_mode | add)


def build_plan(target: Path, vault_prefix: str, tokens: dict, briefing: str,
               manifest: dict, hashes: dict, mapping: dict) -> tuple[list[dict], list[dict]]:
    """Returns (actions, migrations_to_apply)."""
    installed_version = manifest.get("chironVersion")
    files = manifest.get("files", {})

    migrations = []
    if installed_version:
        for m in read_json(MIGRATIONS_PATH, []):
            if semver(m.get("version", "0")) > semver(installed_version):
                migrations.append(m)
        migrations.sort(key=lambda m: semver(m["version"]))

    # A migration rename moves a file that is still at its old path while this plan is being
    # built — apply_plan does the moving afterwards. Judging the new path alone would report
    # every renamed file as missing, and the ADD that follows overwrites the file the rename
    # just carried over, local edits and all. So the plan reads the old path's content and
    # decides there; the physical move still happens first at apply time.
    #
    # Renames chain across releases (a 1.x file moves twice), and a directory move carries
    # every file under it, so the old path is found by walking back through both.
    moves = plan_moves(target, vault_prefix, plan_renames(vault_prefix, migrations))
    incoming_of = origin_resolver(plan_renames(vault_prefix, migrations),
                                  [(m["old"], m["new"]) for m in moves if not m["blocked"]],
                                  found=lambda rel: (target / rel).is_file())
    # The manifest is keyed by destination, so a record written under an old path is
    # found the same way — unconditionally, since a file a consumer renamed with --map is
    # not at the old path and its move never runs.
    key_of = origin_resolver(plan_renames(vault_prefix, migrations), migration_moves(vault_prefix))
    actions: list[dict] = [dict(action="blocked" if m["blocked"] else "move", dest=m["new"],
                                src=m["old"], cls="", sha="", note=m["note"]) for m in moves]
    seed_dests = seed_destinations(vault_prefix, briefing)
    for item in payload(vault_prefix, seed_dests, modules_of(tokens)):
        dest_rel = remap(item, mapping)
        # A consumer rename recorded at install time follows the file forever.
        recorded = (files.get(dest_rel) or files.get(item.dest)
                    or files.get(key_of(item.dest)) or {})
        if recorded.get("installedAs"):
            # ...unless the consumer has since moved it to where this run would put it:
            # nothing at the recorded name and the file at the other. Judged by the disk,
            # as a move is, so a rename back to chiron's own name needs no flag.
            was = recorded["installedAs"]
            if (target / was).exists() or not (target / dest_rel).is_file():
                dest_rel = was

        dest = target / dest_rel
        if not dest.exists():
            incoming = target / incoming_of(dest_rel)
            if incoming.is_file():
                dest = incoming
        want = content_for(item, tokens)
        want_sha = sha(want)
        upstream_sha = sha(item.abs_src.read_bytes())

        if item.src in LINE_SEEDS and dest.exists() and not dest.is_symlink():
            missing = missing_rules(dest, seed_lines(want), target)
            if missing:
                actions.append(dict(action="merge", dest=dest_rel, src=item.src, cls=item.cls,
                                    sha="", lines=missing,
                                    note=f"adds {', '.join(missing)} — your lines stay"))
            continue

        if item.src in RULE_SEEDS and dest.is_file() and not dest.is_symlink():
            received = recorded.get("rules") if isinstance(recorded.get("rules"), list) else []
            owed = recorded.get("pending") if isinstance(recorded.get("pending"), list) else []
            actions += plan_rule_seed(dest, dest_rel, item, want, installed_version, received,
                                      owed)
            continue

        if item.src == CONFIG_SEED and dest.exists() and (target / LEGACY_CONFIG_REL).exists():
            # Both: the TOML is read and the JSON is not — whatever only the JSON holds is
            # silently out of effect. Said on every run until a person merges and deletes it.
            actions.append(dict(action="unconverted", dest=LEGACY_CONFIG_REL, src=item.src,
                                cls=item.cls, sha="",
                                note=f"{CONFIG_REL} exists, so this JSON config is not read — "
                                     f"move any value only it holds into the TOML, then "
                                     f"delete it"))

        if item.src == CONFIG_SEED and not dest.exists():
            # A vault configured in JSON is converted, never seeded afresh: a new TOML
            # file beside it would be read first, and every value the team set would
            # silently go back to the default.
            legacy = target / LEGACY_CONFIG_REL
            if not legacy.is_file():
                legacy = target / incoming_of(LEGACY_CONFIG_REL)
            if legacy.is_file():
                actions.append(plan_convert(legacy, dest_rel, item))
                continue
            # A 1.x config under a vault this run found no manifest for (lost, unreadable,
            # or two vaults and the other one chosen): converting it would be a guess, and
            # seeding beside it would shadow it — the run would look done while every value
            # in it went back to the default. Neither, until a person says which vault.
            stray = sorted(p.relative_to(target).as_posix()
                           for p in target.glob(f"*/{LEGACY_CONFIG_REL}")
                           if is_vault_config(target, p))
            if stray:
                actions.append(dict(
                    action="unconverted", dest=stray[0], src=item.src, cls=item.cls, sha="",
                    note=f"a 1.x vault's config with no manifest this run read, so {CONFIG_REL} is "
                         f"not seeded over it — before any --apply, move it to "
                         f"{LEGACY_CONFIG_REL} and re-run with --vault-root "
                         f"{Path(stray[0]).parts[0]} to convert it, or delete it to take a "
                         f"fresh config"
                         + (f" (also: {', '.join(stray[1:])})" if stray[1:] else "")))
                continue

        if not dest.exists():
            actions.append(dict(action="add", dest=dest_rel, src=item.src, cls=item.cls,
                                sha=want_sha, note=""))
            continue

        have_sha = sha(dest.read_bytes())
        if have_sha == want_sha:
            if lost_exec(item.abs_src, dest):               # right bytes, wrong mode
                actions.append(dict(action="chmod", dest=dest_rel, src=item.src,
                                    cls=item.cls, sha=have_sha,
                                    note="executable upstream — content untouched"))
            continue                                        # already exactly what we ship

        if item.cls == "seeded" and (recorded.get("converted") == have_sha or (
                not recorded.get("converted") and item.src == CONFIG_SEED
                and looks_converted(dest.read_bytes()))):
            # A config converted from JSON and untouched since: it differs from the seed
            # only by the seed's comments and any key CONFIG already lists. Reported as
            # REVIEW, every vault that upgraded would need a human on every run after.
            continue

        if item.cls == "seeded":
            actions.append(dict(action="review", dest=dest_rel, src=item.src, cls=item.cls,
                                sha=have_sha,
                                note="seeded file — yours to own; upstream version differs"))
            continue

        if recorded.get("sha256"):
            pristine = have_sha == recorded["sha256"]
            why = "unchanged since install" if pristine else "edited since install"
        else:
            shipped = set(hashes.get(item.src, {}).values())
            pristine = have_sha in shipped
            why = ("matches a previously shipped version"
                   if pristine else "matches no version chiron ever shipped")

        if not pristine and lost_exec(item.abs_src, dest):
            # Left alone like every conflict, but said: an edited script that will not run
            # is a second, separate surprise.
            why += "; also not executable (chmod u+x to fix)"
        actions.append(dict(
            action="update" if pristine else "conflict",
            dest=dest_rel, src=item.src, cls=item.cls,
            sha=upstream_sha if pristine else have_sha, note=why))

    actions += plan_retires(target, vault_prefix, migrations, files, hashes)
    hold_conversion(target, actions, incoming_of)
    return actions, migrations


def config_literal(name: str) -> re.Pattern:
    """A string literal that is the config file's name or a path ending in it —
    `'aios.config.json'`, `"aiOS/aios.config.json"` — which is how a script opens it. A
    mention in a comment, docstring or message sits inside longer text and does not match."""
    return re.compile(r"""(['"])(?:[\w.-]*/)*%s\1""" % re.escape(name))


JSON_LITERAL, TOML_LITERAL = config_literal("aios.config.json"), config_literal("aios.config.toml")


def reads_only_json_config(path: Path, rel: str | None = None) -> bool:
    """Whether a script opens `aios.config.json` and not `aios.config.toml` — one written
    before 4.0.0, which reads the JSON config and nothing else. Judged by content, not by
    name: earlier releases read the config from files this one no longer ships, and a
    consumer's merge of chiron's change into their edit opens both. A script that only
    mentions the name, and reads the config through vault_lib, does not count; nor does a
    test, which fails loudly on a missing file rather than running on defaults, and may
    write a JSON fixture of its own."""
    # `rel`, the path inside the repo, is what says "a test": a repo that itself sits
    # under a directory called tests/ is not all tests.
    if path.suffix != ".py" or "tests" in Path(rel if rel is not None else path).parts \
            or not path.is_file() or path.is_symlink():
        return False
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return bool(JSON_LITERAL.search(text)) and not TOML_LITERAL.search(text)


def hold_conversion(target: Path, actions: list[dict], incoming_of=lambda rel: rel) -> None:
    """Turn a CONVERT into UNCONVERTED while a script this run leaves in place still reads
    only the JSON config.

    A shipped script the consumer edited is a CONFLICT (or, retired, a KEEP) and keeps
    their copy. If that copy predates 4.0.0 it reads only aios.config.json; converting
    deletes the file, and the script runs on no config at all — a scope hook with no
    `protectedPaths`, a vault_lib with the default vault directory. Once each is merged,
    the conversion runs.

    The plan is built before any MOVE or rename has run, so a file a move will carry is
    still at its old path (`incoming_of`): a 2.x vault's edited tools/ideaVerse/vault_lib.py
    is the CONFLICT on tools/vault/vault_lib.py."""
    def opens_json(rel: str) -> bool:
        here = rel if (target / rel).exists() else incoming_of(rel)
        return reads_only_json_config(target / here, here)
    held = {kind: sorted(a["dest"] for a in actions if a["action"] == kind
                         and opens_json(a["dest"]))
            for kind in ("conflict", "keep")}
    if not any(held.values()):
        return
    why = []
    if held["conflict"]:
        why.append(f"{', '.join(held['conflict'])} (CONFLICT) — take chiron's version into "
                   f"your edit")
    if held["keep"]:
        why.append(f"{', '.join(held['keep'])} (KEEP, retired upstream) — delete it, or make "
                   f"it read aios.config.toml when that exists and the JSON otherwise")
    for a in actions:
        if a["action"] == "convert":
            a.update(action="unconverted", dest=LEGACY_CONFIG_REL,
                     note=f"not converted: your edited copy still opens only aios.config.json: "
                          f"{'; '.join(why)}; then re-run — the tools keep reading the JSON "
                          f"meanwhile")


def plan_convert(legacy: Path, dest_rel: str, item) -> dict:
    """CONVERT for a JSON config TOML can hold every value of, else UNCONVERTED saying
    which value it cannot — and nothing written, so the tools keep reading the JSON."""
    try:
        raw = legacy.read_bytes()
        if not isinstance(json.loads(raw.decode("utf-8")), dict):
            raise ValueError("it is not a JSON object")
    except (*JSON_UNREADABLE, UnicodeError) as exc:
        return dict(action="unconverted", dest=LEGACY_CONFIG_REL, src=item.src, cls=item.cls,
                    sha="", note=f"not converted: it is not readable JSON ({exc}) — the tools "
                                 f"cannot read it either and run on their defaults; fix it, "
                                 f"then re-run")
    try:
        if legacy.is_symlink():
            raise ValueError("it is a symlink, and converting would replace the link with a "
                             "file — convert the file it points to by hand")
        converted_config(raw)
    except (*JSON_UNREADABLE, UnicodeError) as exc:
        return dict(action="unconverted", dest=LEGACY_CONFIG_REL, src=item.src, cls=item.cls,
                    sha="", note=f"not converted: {exc} — the tools keep reading the JSON; "
                                 f"fix that, then re-run")
    return dict(action="convert", dest=dest_rel, src=item.src, cls=item.cls, sha="",
                note=f"from {LEGACY_CONFIG_REL}: every value carried over, then the JSON "
                     f"file removed")


def pending_migrations(target: Path, vault_prefix: str, migrations: list[dict],
                       actions: list[dict]) -> list[dict]:
    """The migrations worth reporting as "to apply".

    A migration ahead of this checkout's own VERSION comes up only between releases, on a
    checkout of main. Applying it never advances the manifest past VERSION, so it would be
    "to apply" on every later run; once nothing on disk is left for it, it is done.
    Released migrations are listed as ever — the manifest moving past them retires them.
    Only the report is filtered: apply_plan still sees every migration, so a rename's
    manifest re-keying (a --map'd file, absent at the old path) is never skipped.
    """
    def pending(m: dict) -> bool:
        if semver(m["version"]) <= semver(version()):
            return True
        tag = f"retired in {m['version']}"
        return (any(a["note"].startswith(tag) for a in actions)
                or any((target / old.replace("{vault}/", vault_prefix)).exists()
                       for old, _ in m.get("renames", []))
                or any(a["action"] in ("move", "blocked") for a in actions
                       for old, new in m.get("moves", [])
                       if a["src"] == old.replace("{vault}/", vault_prefix)))
    return [m for m in migrations if pending(m)]


def plan_retires(target: Path, vault_prefix: str, migrations: list[dict],
                 files: dict, hashes: dict) -> list[dict]:
    """Retirement deletes only a file chiron itself shipped and the user never touched.

    Deleting someone's work because upstream lost interest in a path is not acceptable, so
    a modified file survives its own retirement and says why.
    """
    out = []
    for m in migrations:
        for rel in m.get("retires", []):
            dest_rel = rel.replace("{vault}/", vault_prefix)
            dest = target / dest_rel
            if not dest.exists():
                continue
            have = sha(dest.read_bytes())
            recorded = files.get(dest_rel, {})
            # History is keyed by payload path, so strip the destination's vault prefix.
            shipped = set(hashes.get(rel.replace("{vault}/", ""), {}).values())
            pristine = have == recorded.get("sha256") or have in shipped
            out.append(dict(
                action="retire" if pristine else "keep",
                dest=dest_rel, src="", cls="managed", sha=have,
                note=(f"retired in {m['version']}" if pristine else
                      f"retired in {m['version']} upstream, but you modified it — kept")))
    return out


def migration_moves(vault_prefix: str, after: str = "0") -> list[tuple[str, str]]:
    """Every directory move chiron has shipped since `after`, as (old, new) target paths."""
    return [(old.replace("{vault}/", vault_prefix), new.replace("{vault}/", vault_prefix))
            for m in read_json(MIGRATIONS_PATH, [])
            if semver(m.get("version", "0")) > semver(after)
            for old, new in m.get("moves", [])]


def plan_moves(target: Path, vault_prefix: str,
               renames: list[tuple[str, str]]) -> list[dict]:
    """The directory moves this target still needs.

    Not filtered by version, unlike renames and retires: a directory move holds the
    consumer's own files, so whether it is due is a fact about the disk — the old directory
    is there — and an adopted vault with no manifest needs it as much as an upgrade does.
    A rename that lands inside the old directory counts as being there: renames run first,
    so a 1.x skill that 2.0.0 renames into `ideaverse-*` is in place when 3.0.0 moves it on.
    """
    out = []
    for old, new in migration_moves(vault_prefix):
        src, dst = target / old, target / new
        arriving = any(r_new.startswith(old + "/") and (target / r_old).is_file()
                       for r_old, r_new in renames)
        if not (src.is_dir() or arriving):
            continue
        # A destination holding only empty scaffold directories is not a conflict; one
        # holding a file is, because merging two trees of notes is a human's call.
        blocked = dst.exists() and any(p.is_file() for p in dst.rglob("*"))
        note = (f"both {old}/ and {new}/ hold files — merge them by hand, then re-run"
                if blocked else f"from {old}/ — every file inside moves with it, untouched")
        out.append(dict(old=old, new=new, blocked=blocked, note=note))
    return out


def origin_resolver(renames: list[tuple[str, str]], moves: list[tuple[str, str]],
                    found=None):
    """Map a current path back to where it lived before the given renames and moves.

    With `found`, the walk stops at the first earlier path `found` accepts: a file is
    wherever it stands now, not necessarily where it started. A run that renamed
    skills/note-review/ into ideaverse-note-review/ and was then refused the move on to
    vault-note-review/ leaves it in between, and walked to its 1.x origin it would be read
    as missing — an ADD that overwrites it once the next run's move carries it over."""
    back = {new: old for old, new in renames}

    def origin(rel: str) -> str:
        seen = set()
        while rel not in seen:
            if seen and found and found(rel):
                return rel
            seen.add(rel)
            if rel in back:
                rel = back[rel]
                continue
            for old, new in moves:
                if rel.startswith(new + "/"):
                    rel = old + rel[len(new):]
                    break
            else:
                break
        return rel
    return origin


def plan_renames(vault_prefix: str, migrations: list[dict]) -> list[tuple[str, str]]:
    """The renames the given migrations make, less any a later directory move undoes.

    2.0.0 renames skills/vault-health/SKILL.md into ideaverse-vault-health/, and 3.0.0
    moves that directory back to vault-health/: the file ends where it started. Run, the
    rename empties vault-health/ for the move to refill — so a vault-health/ holding
    anything else of the consumer's BLOCKed every 1.x upgrade, and one moved back by hand
    had its edited SKILL.md overwritten. Dropped, the file is never touched; directory
    moves are not filtered by version, so the move that would undo the rename still runs
    wherever its old directory exists. Only a move from a later release undoes a rename:
    one that came before it is history the rename itself reverses."""
    def undone(old: str, new: str, after: str) -> bool:
        return any(new.startswith(m_old + "/") and m_new + new[len(m_old):] == old
                   for m_old, m_new in migration_moves(vault_prefix, after))
    out = []
    for m in migrations:
        for old, new in m.get("renames", []):
            old, new = (old.replace("{vault}/", vault_prefix),
                        new.replace("{vault}/", vault_prefix))
            if not undone(old, new, m.get("version", "0")):
                out.append((old, new))
    return out


# ── applying ───────────────────────────────────────────────────

def apply_plan(target: Path, vault_prefix: str, tokens: dict, briefing: str,
               actions: list[dict], migrations: list[dict], manifest: dict,
               failed: list[dict], done: list[dict]) -> dict | None:
    # Every write below can be refused by the filesystem for reasons no reading of the
    # path's text predicts — a file standing where a folder must go, a name too long, a
    # permission. One refused write must not abandon the run halfway: the files already
    # written would then have no manifest record, and the next run would read them as the
    # consumer's edits. So each refusal is collected in `failed`, the old record for that
    # path is kept, and the run goes on and reports it as needing a human.
    #
    # Each rename and directory move that lands is collected in `done`: when a refused one
    # stops the apply, those already made are the changes on disk the user has to know of
    # before clearing the path.
    def refused(dest: str, err: OSError) -> None:
        failed.append({"action": "failed", "dest": dest,
                       "note": err.strerror or type(err).__name__})

    # Renames first: without them a moved file looks like "missing at the old path, new at
    # the new one" and the diff would helpfully restore the file you just renamed.
    for old, new in plan_renames(vault_prefix, migrations):
        src, dst = target / old, target / new
        try:
            if src.exists() and not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
                done.append({"action": "renamed", "dest": f"{old} → {new}", "note": ""})
        except OSError as e:
            refused(f"{old} → {new}", e)
            continue
        # A directory the rename emptied is not the consumer's; leaving `aiOS/scripts/`
        # standing with nothing in it reads as "some of the move failed".
        for d in (src.parent, *src.parents):
            if d == target or target not in d.parents:
                break
            try:
                d.rmdir()
            except OSError:
                break

    # A refused rename stops the apply here, as a BLOCKED move does before it starts.
    # Renames are chosen by the manifest's version, so a run that went on would stamp the
    # new one and never offer the rename again — the file it was moving stranded at its
    # old path. Stopped now, nothing but renames has been written: the next run finds the
    # same version, skips each rename whose source is gone, and retries the rest.
    if failed:
        return None

    # Directory moves next, and before the scaffold: creating `vault/atlas/…` first would
    # leave the destination standing, and a destination that exists cannot take a rename.
    for a in actions:
        if a["action"] != "move":
            continue
        src, dst = target / a["src"], target / a["dest"]
        try:
            if dst.exists():
                if any(p.is_file() for p in dst.rglob("*")):   # planned empty; never delete
                    continue                                   # a file to make room
                shutil.rmtree(dst)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            done.append(a)
        except OSError as e:
            refused(a["dest"], e)
            continue
        for d in src.parents:
            if d == target or target not in d.parents:
                break
            try:
                d.rmdir()
            except OSError:
                break

    # A refused move stops here too, for the same reason and one more: going on would write
    # the payload into a half-made destination, and the next run would find both the old
    # directory and the new one holding files — BLOCKED, for the user to merge by hand.
    if failed:
        return None

    mods = available_modules()
    scaffold = SCAFFOLD_DIRS + [x for m in modules_of(tokens)
                                for x in mods.get(m, {}).get("scaffold", [])]
    for d in [*AIOS_SCAFFOLD_DIRS, *(vault_prefix + x for x in scaffold)]:
        try:
            (target / d).mkdir(parents=True, exist_ok=True)
        except OSError as e:
            refused(d, e)

    seed_dests = seed_destinations(vault_prefix, briefing)
    by_src = {i.src: i for i in payload(vault_prefix, seed_dests, modules_of(tokens))}

    files = dict(manifest.get("files", {}))
    # A record written under a path that has since been renamed or moved follows the file,
    # or a --map name recorded under the old key is forgotten and the file added twice.
    key_of = origin_resolver(plan_renames(vault_prefix, migrations), migration_moves(vault_prefix))
    for item in by_src.values():
        old = key_of(item.dest)
        if item.dest not in files and old != item.dest and old in files:
            files[item.dest] = files.pop(old)
    for a in actions:
        dest = target / a["dest"]
        try:
            if a["action"] == "merge":                  # a line-merged seed: append, keep theirs
                item = by_src[a["src"]]
                have = dest.read_bytes()
                eol = b"\r\n" if b"\r\n" in have else b"\n"     # in the file's own line endings
                sep = b"" if not have or have.endswith(b"\n") else eol
                data = have + sep + b"".join(l.encode("utf-8") + eol for l in a["lines"])
                dest.write_bytes(data)
                # In place: a --map name (installedAs) and a rule seed's record of the
                # rules it was given belong to the file, not to this write.
                files.setdefault(item.dest, {}).update(sha256=sha(data), shipped=version(),
                                                       cls=item.cls, src=item.src)
            elif a["action"] in ("add", "update"):
                item = by_src[a["src"]]
                data = content_for(item, tokens)
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                copy_exec(item.abs_src, dest)
                entry = dict(sha256=sha(data), shipped=version(), cls=item.cls, src=item.src)
                if a["dest"] != item.dest:
                    # Record the local name so every later upgrade follows it rather than
                    # re-adding the file under the name chiron ships.
                    entry["installedAs"] = a["dest"]
                files[item.dest] = entry
            elif a["action"] == "convert":
                continue                        # last, below: after every other write
            elif a["action"] == "chmod":
                copy_exec(by_src[a["src"]].abs_src, dest)
            elif a["action"] == "retire":
                dest.unlink(missing_ok=True)
                files.pop(a["dest"], None)
            elif a["action"] in ("conflict", "review") and a["src"] in by_src:
                # We are not writing this file, but the local NAME still has to be remembered:
                # without it the next run looks for the upstream name, finds nothing, and adds a
                # second copy alongside the one the consumer renamed.
                #
                # Deliberately no sha256. Recording the current (edited) hash would make the
                # file read as "unchanged since install" next time, and the upgrade after that
                # would overwrite the very edit this action exists to protect.
                item = by_src[a["src"]]
                if a["dest"] != item.dest:
                    entry = files.setdefault(item.dest, {})
                    entry.update(cls=item.cls, src=item.src, installedAs=a["dest"])
        except OSError as e:
            refused(a["dest"], e)          # the old record for it stays as it was

    # The conversion runs last, and only when every other write landed: a script this run
    # meant to replace and could not is still the old one, reading only the JSON — which
    # the conversion would delete, leaving it on no config at all.
    for a in actions:
        if a["action"] != "convert":
            continue
        if failed:
            failed.append({"action": "failed", "dest": a["dest"],
                           "note": f"not converted, {LEGACY_CONFIG_REL} kept: other writes in "
                                   f"this run were refused — clear them, then run --apply again"})
            continue
        # The plan already held the conversion for a kept JSON reader; asked again now the
        # moves have run and every kept file is where it stays.
        kept = [b["dest"] for b in actions if b["action"] in ("conflict", "keep")
                and reads_only_json_config(target / b["dest"], b["dest"])]
        if kept:
            failed.append({"action": "failed", "dest": a["dest"],
                           "note": f"not converted, {LEGACY_CONFIG_REL} kept: "
                                   f"{', '.join(kept)} still opens only the JSON — reconcile "
                                   f"it, then run --apply again"})
            continue
        # Renames have run, so a 1.x config is at the JSON path by now. Written to a temp
        # file, read back and compared, then linked into place — never a half-written
        # aios.config.toml, which every reader would take over the JSON. The link refuses
        # a TOML file that appeared since the plan.
        dest = target / a["dest"]
        legacy, tmp = target / LEGACY_CONFIG_REL, dest.with_name(dest.name + ".chiron-tmp")
        try:
            text = converted_config(legacy.read_bytes())
            data = text.encode("utf-8")
            tmp.write_bytes(data)
            shutil.copymode(legacy, tmp)  # a config kept private stays private
            if read_config(tmp) != json.loads(legacy.read_text(encoding="utf-8")):
                raise ValueError("the TOML written did not read back as the JSON")
            try:
                os.link(tmp, dest)
            except OSError as exc:
                # A filesystem without hard links (exFAT, some network shares): a rename
                # after checking, which only a TOML created in this instant could beat.
                if exc.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM) \
                        or dest.exists() or dest.is_symlink():
                    raise
                os.rename(tmp, dest)
        except (OSError, ValueError) as exc:
            why = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
            failed.append({"action": "failed", "dest": a["dest"],
                           "note": f"not converted, {LEGACY_CONFIG_REL} kept: {why}"})
            continue
        finally:
            tmp.unlink(missing_ok=True)
        try:
            legacy.unlink()
        except OSError as exc:
            # Converted, and the TOML is what the tools read now; the JSON beside it is
            # reported UNCONVERTED (not read) on every run until it goes.
            failed.append({"action": "failed", "dest": LEGACY_CONFIG_REL,
                           "note": f"converted to {CONFIG_REL}, but this JSON could not be "
                                   f"deleted ({exc.strerror or exc}) — delete it by hand"})
        # The JSON's record, under whatever path it was installed at.
        for key in [k for k, r in files.items()
                    if r.get("src") == "seeds/aios.config.json" or k == LEGACY_CONFIG_REL]:
            files.pop(key)
        # The team's values, not ours: no sha256, as for any seed that differs from what
        # chiron ships, but the converted bytes' hash, so the file is not a REVIEW until
        # someone edits it.
        item = by_src[a["src"]]
        files[item.dest] = dict(cls=item.cls, src=item.src, converted=sha(data))

    # Record every in-sync file too, so the next run has the third fact for all of them.
    #
    # A hash is recorded only for bytes chiron ships — the current payload, as written. A
    # file the plan just left as CONFLICT or REVIEW is new to the manifest too, and its
    # on-disk hash is the consumer's edit: recorded, it reads as "unchanged since install"
    # and the next upstream change overwrites it. Such a file is recorded without a hash
    # (src/cls, as a renamed conflict is), so the next plan falls back to the shipped-hash
    # history, where an edit matches nothing and stays a CONFLICT.
    for item in payload(vault_prefix, seed_dests, modules_of(tokens)):
        rec = files.get(item.dest)
        if (rec and rec.get("installedAs") and not (target / rec["installedAs"]).exists()
                and (target / item.dest).is_file()):
            del rec["installedAs"]          # moved back to the name chiron ships
        d = target / (rec.get("installedAs") if rec and rec.get("installedAs") else item.dest)
        if rec is not None:
            # Where the file came from is chiron's fact, not the consumer's, so refresh it
            # even when the file itself is untouched: a payload path that moved upstream
            # would otherwise sit in the manifest pointing at nothing forever.
            rec["src"] = item.src
        if not d.is_file():
            continue
        want_sha = sha(content_for(item, tokens))
        if sha(d.read_bytes()) != want_sha:
            if rec is None:
                files[item.dest] = dict(cls=item.cls, src=item.src)
            continue
        if rec is None:
            files[item.dest] = dict(sha256=want_sha, shipped=version(),
                                    cls=item.cls, src=item.src)
        elif rec.get("sha256") != want_sha:
            # Already exactly what we ship, but recorded as something else — a stale hash,
            # or none at all after a conflict the consumer has since resolved to ours. Left
            # stale, the next upstream change would read as "edited since install" and stay
            # a CONFLICT for good; recording what is on disk now heals it.
            rec.update(sha256=want_sha, shipped=version(), cls=item.cls)

    # A converted config the manifest never recorded (its write failed after the
    # conversion) is recorded now, and the JSON's record goes once the JSON has.
    rec = files.get(CONFIG_REL)
    toml_path = target / CONFIG_REL
    if rec is not None and not rec.get("converted") and toml_path.is_file():
        raw = toml_path.read_bytes()
        if looks_converted(raw):
            rec["converted"] = sha(raw)
    if toml_path.is_file() and not (target / LEGACY_CONFIG_REL).exists():
        for key in [k for k, r in files.items()
                    if r.get("src") == "seeds/aios.config.json" or k == LEGACY_CONFIG_REL]:
            files.pop(key)

    # A rule-merged seed records the rules this vault has been given, once its list reads:
    # each is now in the file, added by this run, or one the team chose to leave out. It is
    # what tells a rule deleted later from one never delivered, on every later upgrade. A
    # rule the plan could not add (`pending`), or whose write the filesystem refused, is
    # not given yet. It is also kept as owed, in the record's own `pending`, until a run
    # writes it or the list holds it: this run stamps the manifest with its release, whose
    # history lists the rule, and without the debt the next plan would read it as one the
    # team deleted. The plan's actions are matched by `src`, so a list under another name
    # (`--map`) is found whether or not its record says where it is.
    unwritten = {f["dest"] for f in failed}
    pending = {n for a in actions for n in a.get("pending", [])}
    pending |= {n for a in actions if a["dest"] in unwritten for n in a.get("adds", [])}
    for item in payload(vault_prefix, seed_dests, modules_of(tokens)):
        if item.src not in RULE_SEEDS or item.dest not in files:
            continue
        rec = files[item.dest]
        d = target / (rec.get("installedAs") or item.dest)
        doc = rule_doc(d.read_bytes()) if d.is_file() and not d.is_symlink() else None
        if doc is not None:
            ours = rule_tables(content_for(item, tokens)) or {}
            given = rec.get("rules") if isinstance(rec.get("rules"), list) else []
            rec["rules"] = sorted((set(given) | set(ours)) - pending)
        mine = [a for a in actions if a.get("src") == item.src]
        written = {n for a in mine if a["action"] == "merge" and a["dest"] not in unwritten
                   for n in a.get("adds", [])}
        owed = set(rec.get("pending") or []) | {n for a in mine for n in a.get("pending", [])}
        owed |= {n for a in mine if a["dest"] in unwritten for n in a.get("adds", [])}
        owed -= written | set(doc or {})
        owed &= set(rule_tables(content_for(item, tokens)) or {})   # one chiron since dropped
        if owed:
            rec["pending"] = sorted(owed)
        else:
            rec.pop("pending", None)

    return {
        "chironVersion": version(),
        "installedAt": manifest.get("installedAt") or str(date.today()),
        "upgradedAt": str(date.today()),
        "vaultRoot": vault_prefix.rstrip("/") or ".",
        "vaultAtRepoRoot": vault_prefix == "",
        "tokens": tokens,
        "modules": [m for m in tokens.get("MODULES_RECORDED", tokens.get("MODULES", "")).split(",") if m],
        "files": files,
    }


# ── modes & reporting ──────────────────────────────────────────

def detect_mode(target: Path, vault_prefix: str, manifest: dict) -> str:
    vault = target / vault_prefix if vault_prefix else target
    if not manifest:
        # `aiOS/` may still sit inside the vault here: a pre-2.0.0 install has no manifest
        # once it is adopted, and adopting it is exactly what must happen next.
        has_vault = ((target / "aiOS").is_dir() or (vault / "aiOS").is_dir()
                     or has_notes_folder(vault))
        return "adopt" if has_vault else "install"
    if semver(manifest.get("chironVersion", "0")) < semver(version()):
        return "upgrade"
    return "verify"


# The hooks chiron ships, the event each must be registered on, what its matcher must
# select there, and what is lost without it. chiron never writes `.claude/settings.json`
# (the consumer's file), so a hook it installs is inert until someone wires it — and an
# unwired scope hook is worse than a missing one, because the agents' runbooks tell them
# the boundary is enforced. A SessionStart matcher selects a source, not a tool:
# `startup` is the one a new session fires.
HOOK_WIRING = {
    "researcher-scope.py": ("PreToolUse", ("Bash", "Write", "Edit", "NotebookEdit"),
                            "the researcher runs with no write or command boundary"),
    "inspector-scope.py": ("PreToolUse", ("Bash", "Write", "Edit", "NotebookEdit"),
                           "the inspector runs with no write or command boundary"),
    "testbench-scope.py": ("PreToolUse", ("Bash", "Write", "Edit", "NotebookEdit"),
                           "the testbench runs with no write or command boundary"),
    "open-items-lane.py": ("SessionStart", ("startup",),
                           "no open-item digest at session start"),
}
SETTINGS_FILES = (".claude/settings.json", ".claude/settings.local.json")
# A matcher of only these characters is a list of exact names, split on `|` or `,`.
_PLAIN_MATCHER = re.compile(r"[A-Za-z0-9_\- ,|]+")


def _matches(matcher, name: str) -> bool:
    """Whether a hook entry's matcher selects `name`, read as Claude Code reads it: absent,
    empty or `*` selects everything; a matcher of letters, digits, `_`, `-`, spaces, `,`
    and `|` is a list of exact names; anything else is an unanchored regex. Python's regex
    stands in for JavaScript's — the same for every pattern a matcher plausibly holds."""
    if matcher is None or matcher == "" or matcher == "*":
        return True
    if not isinstance(matcher, str):
        return False
    if _PLAIN_MATCHER.fullmatch(matcher):
        return name in {part.strip() for part in re.split(r"[|,]", matcher)}
    try:
        return re.search(matcher, name) is not None
    except re.error:
        return False


def _wired_for(settings, event: str, hook: str) -> set[str] | None:
    """What `hook` is registered for under `event` (the names its matchers select), or
    None when it is not registered there. Any shape Claude Code would reject reads as
    registering nothing, never as a crash: the file is the consumer's, not chiron's."""
    hooks = settings.get("hooks") if isinstance(settings, dict) else None
    entries = hooks.get(event) if isinstance(hooks, dict) else None
    found = None
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        commands = entry.get("hooks")
        commands = commands if isinstance(commands, list) else []
        if not any(isinstance(h, dict) and hook in str(h.get("command", ""))
                   for h in commands):
            continue
        found = found if found is not None else set()
        found |= {n for n in HOOK_WIRING[hook][1] if _matches(entry.get("matcher"), n)}
    return found


def hook_wiring(target: Path, actions: list[dict], manifest: dict) -> list[dict]:
    """Each shipped hook that is, or after this run will be, on disk but is not fully wired.

    Found by name wherever it was installed — the default `.claude/hooks/`, a `--map`ped
    folder, or one the manifest recorded — so a moved hook is still checked. Read from the
    repo's `.claude/settings.json`; `settings.local.json` counts for this machine only and
    is reported as such, since every other clone runs without it. A file that is not a
    JSON object is read as wiring nothing, and said so.
    """
    files = manifest.get("files", {}) if isinstance(manifest, dict) else {}
    files = files if isinstance(files, dict) else {}
    # The manifest keys a file by its default path and records a --map destination as
    # `installedAs`, so the defaults plus those cover every place a hook can be.
    dests = ([f"{HOOKS_DEST}/{h}" for h in HOOK_WIRING]
             + [r.get("installedAs") for r in files.values()
                if isinstance(r, dict) and isinstance(r.get("installedAs"), str)])
    added = {a["dest"] for a in actions if a["action"] == "add"}
    dests += sorted(added)
    present = {}                                     # hook name -> where it sits
    for d in dests:
        name = Path(d).name
        if name in HOOK_WIRING and ((target / d).is_file() or d in added):
            # A mapped or recorded location beats the default the list starts with.
            if name not in present or d != f"{HOOKS_DEST}/{name}":
                present[name] = d
    settings, unreadable = {}, []
    for rel in SETTINGS_FILES:
        path = target / rel
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except JSON_UNREADABLE:
            data = None
        if isinstance(data, dict):
            settings[rel] = data
        else:
            unreadable.append(rel)
    out = []
    for hook, (event, names, without) in HOOK_WIRING.items():
        if hook not in present:
            continue
        shared = _wired_for(settings.get(SETTINGS_FILES[0]), event, hook)
        local = _wired_for(settings.get(SETTINGS_FILES[1]), event, hook)
        if shared is not None and set(names) <= shared:
            continue
        either = (shared or set()) | (local or set())
        if local is not None and set(names) <= either:
            state = "local only"
        elif shared is None and local is None:
            state = "not wired"
        else:
            state = "missing " + "|".join(n for n in names if n not in either)
        out.append({"hook": hook, "path": present[hook], "event": event,
                    "matcher": "|".join(names), "state": state, "without": without,
                    "unreadable": unreadable})
    return out


def report_hooks(unwired: list[dict]) -> None:
    if not unwired:
        return
    print(f"HOOKS     (shipped, but .claude/settings.json does not wire them — chiron never "
          f"writes that file) — {len(unwired)}")
    for h in unwired:
        if h["state"] == "not wired":
            then = f"until then, {h['without']}"
        elif h["state"] == "local only":
            then = "every other clone runs without it"
        elif h["event"] == "SessionStart":
            then = "it does not run when a session starts"
        else:
            then = "those tools run unchecked"
        print(f"  {h['path']}  — {h['state']} ({h['event']}, matcher {h['matcher']}): {then}")
    if unwired[0]["unreadable"]:
        print(f"  ⚠ not readable as a JSON object, so read as wiring nothing: "
              f"{', '.join(unwired[0]['unreadable'])}")
    print("  The entries to merge in: chiron's README § Wiring the hooks, or the bootstrap-vault "
          "skill.\n")


def report(mode: str, actions: list[dict], migrations: list[dict], applied: bool,
           new_keys: list[dict] = (), base: tuple[str, str] | None = None,
           config_readable: bool = True, config_rel: str = CONFIG_REL) -> int:
    order = ["renamed", "move", "blocked", "failed", "add", "update", "convert", "merge", "chmod",
             "conflict", "review", "unconverted", "retire", "keep"]
    groups = {k: [a for a in actions if a["action"] == k] for k in order}

    verb = "Applied" if applied else "Plan"
    print(f"chiron {version()} — mode: {mode} — {verb.lower()}\n")
    if base and mode in ("install", "adopt"):
        # Written into the seeded config on install; confirm it, or re-run with the flag.
        print(f"base branch: {base[0]}  (from {base[1]}; --base-branch to change)\n")
    if not config_readable:
        print("⚠ the vault's aios.config is not a readable table, so its keys were not "
              "checked against what this chiron reads.\n")

    if migrations:
        print("Migrations to apply:")
        for m in migrations:
            bits = []
            if m.get("renames"):
                bits.append(f"{len(m['renames'])} rename(s)")
            if m.get("retires"):
                bits.append(f"{len(m['retires'])} retire(s)")
            if m.get("moves"):
                bits.append(f"{len(m['moves'])} directory move(s)")
            print(f"  {m['version']}: {', '.join(bits) or 'notes only'}")
            if m.get("note"):
                print(f"      note: {m['note']}")
        print()

    labels = {
        "renamed": "RENAMED   (moved by a migration before the apply stopped — contents untouched)",
        "move": "MOVE      (directory renamed — contents untouched)",
        "blocked": "BLOCKED   (old and new directory both hold files — not moved)",
        "failed": "NOT WRITTEN (the filesystem refused it — fix the path and run --apply again)",
        "add": "ADD       (missing here)",
        "update": "UPDATE    (pristine — safe to overwrite)",
        "convert": "CONVERT   (your JSON config, rewritten as TOML — every value kept)",
        "merge": "MERGE     (yours — the missing lines appended, nothing else touched)",
        "chmod": "CHMOD     (executable bit missing — mode only)",
        "conflict": "CONFLICT  (you edited it — left alone)",
        "review": "REVIEW    (seeded — yours; upstream differs)",
        "unconverted": "UNCONVERTED (your JSON config, left as it is — the note says why)",
        "retire": "RETIRE    (deleted upstream, pristine here)",
        "keep": "KEEP      (retired upstream, modified here)",
    }
    for k in order:
        if not groups[k]:
            continue
        print(f"{labels[k]} — {len(groups[k])}")
        for a in groups[k]:
            note = f"  — {a['note']}" if a["note"] else ""
            print(f"  {a['dest']}{note}")
        print()

    if new_keys:
        as_json = config_rel.endswith(".json")
        fmt = ((lambda v, key: json.dumps(v)) if as_json else toml_value)
        print(f"CONFIG    (project values your {config_rel} does not set — "
              f"recommended value shown; unset, the tools use their own default) — "
              f"{len(new_keys)}")
        for k in new_keys:
            unset = ("" if k["default"] is None or k["default"] == k["recommended"]
                     else f" (unset: {fmt(k['default'], k['key'])})")
            print(f"  {k['key']} = {fmt(k['recommended'], k['key'])}{unset}  — "
                  f"{k['help']}")
        where = ("at its dotted path — it stays JSON until an upgrade converts it, so do not "
                 "create aios.config.toml by hand" if as_json else
                 "under the table its path names (`agents.inspector.acHeadings` is "
                 "`acHeadings` in [agents.inspector]; a key with no table in its path, such as "
                 "`baseBranch`, goes above the first [table])")
        print(f"  Ask the user for each, then add it to {config_rel}, {where} — "
              "set to the default, it stops being listed.\n")

    if not actions and not migrations:
        print("Nothing to do — this vault matches chiron " + version() + ".")

    needs_human = (groups["conflict"] or groups["review"] or groups["keep"]
                   or groups["unconverted"]
                   or groups["blocked"] or groups["failed"])
    if needs_human and not applied:
        print("Conflicts and reviews are NOT written by --apply. Merge them yourself, or")
        print("let the agent merge the seeded ones semantically.")
    return 1 if needs_human else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Install, adopt, upgrade or verify a chiron vault.")
    ap.add_argument("--target", required=True, help="repo to install into")
    ap.add_argument("--vault-root", default=None, help="vault directory name (default: docs)")
    ap.add_argument("--at-repo-root", action="store_true", help="vault IS the repo root")
    ap.add_argument("--project-name", default=None)
    ap.add_argument("--project-domain", default="")
    ap.add_argument("--roles", default="", help="comma-separated; empty means solo")
    ap.add_argument("--briefing-note", default=None, help="basename of the briefing note")
    ap.add_argument("--wiki-skill", default=None, help="the wiki skill's name (default: vault-wiki-sync)")
    ap.add_argument("--base-branch", default=None,
                    help="the branch work merges into (default: what origin/HEAD names)")
    ap.add_argument("--module", action="append", default=[], metavar="NAME",
                    help="opt into an optional module (repeatable); kept on upgrade. "
                         "Available: " + ", ".join(available_modules()))
    ap.add_argument("--tracker", choices=TRACKERS, default=None,
                    help="where pull requests live; turns on the inspector's PR client "
                         "(github: through `gh`; ado: needs the three --ado-* flags)")
    ap.add_argument("--ado-org", default=None, help="Azure DevOps organisation (--tracker ado)")
    ap.add_argument("--ado-project", default=None, help="Azure DevOps project (--tracker ado)")
    ap.add_argument("--ado-repo", default=None, help="Azure DevOps repository name (--tracker ado)")
    ap.add_argument("--map", action="append", default=[], metavar="SRC=DEST",
                    help="install a payload path to a non-default destination")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--plan", action="store_true")
    g.add_argument("--apply", action="store_true")
    ap.add_argument("--json", action="store_true", help="machine-readable plan")
    args = ap.parse_args()

    target = Path(args.target).expanduser().resolve()
    if not target.is_dir():
        print(f"✗ target is not a directory: {target}", file=sys.stderr)
        return 2
    if args.at_repo_root and args.vault_root:
        print("✗ --at-repo-root and --vault-root are mutually exclusive", file=sys.stderr)
        return 2
    # The vault and every payload file live inside the repo (README § What gets
    # installed): a manifest naming a place outside it is refused when read, so the flags
    # that would write one are refused here, before anything is written.
    if args.vault_root is not None and not _inside(args.vault_root):
        print(f"✗ --vault-root must be a folder inside the repo, got: {args.vault_root}",
              file=sys.stderr)
        return 2
    for spec in args.map:
        dest = spec.split("=", 1)[1].strip() if "=" in spec else ""
        if not _inside(dest):
            print(f"✗ --map takes SRC=DEST with DEST inside the repo, got: {spec}", file=sys.stderr)
            return 2

    # An existing install decides its own layout; only a fresh one takes it from flags.
    # The manifest lives beside `aiOS/` at the repo root. Before 2.0.0 it lived under the
    # vault, so a vault that has not been migrated yet is still found and still upgrades.
    # A manifest with nothing sound to read is read as none — the vault adopts, judging
    # each file against every hash chiron has shipped, which is the path a lost manifest
    # has always taken — and said so, since the next --apply writes a new one over it.
    # One that is merely untidy is cleaned and read (normalize_manifest).
    def _manifest(path: Path) -> dict:
        found = normalize_manifest(read_json(path, None))
        # An installedAs naming a folder (`aiOS`) would be read and written as the file.
        for rec in (found or {}).get("files", {}).values():
            if "installedAs" in rec and (target / rec["installedAs"]).is_dir():
                del rec["installedAs"]
        if path.exists() and found is None:
            print(f"⚠ {path.relative_to(target)} is not a manifest this chiron can read (not "
                  f"JSON, or naming no vault inside the repo), so this run treats the vault "
                  f"as having none: each file is judged against chiron's hash history, and "
                  f"--apply writes a new manifest.", file=sys.stderr)
        return found or {}

    manifest, manifest_path = _manifest(target / MANIFEST_REL), target / MANIFEST_REL
    if not manifest:
        try:
            # --at-repo-root too: an existing install decides its own layout.
            legacy = legacy_manifest(target, args.vault_root)
        except ValueError as e:
            print(f"✗ {e}", file=sys.stderr)
            return 2
        if legacy:
            manifest, manifest_path = _manifest(legacy), legacy

    # With no manifest, an explicit flag wins; only without one is the layout guessed.
    vault_prefix = None
    if not manifest and not (args.vault_root or args.at_repo_root):
        for cand in ("docs/", ""):
            probe = target / cand
            if (probe / "aiOS").is_dir() or has_notes_folder(probe):
                vault_prefix = cand
                break
    if vault_prefix is None:
        vault_prefix = "" if args.at_repo_root else f"{args.vault_root or 'docs'}/"
    if manifest:
        vault_prefix = "" if manifest.get("vaultAtRepoRoot") else f"{manifest['vaultRoot']}/"

    stored = manifest.get("tokens", {})
    project = args.project_name or stored.get("PROJECT_NAME") or target.name
    briefing = (args.briefing_note or stored.get("BRIEFING_NOTE") or "project-brief")
    roles = [r.strip() for r in args.roles.split(",") if r.strip()]
    roles_section = ""
    if roles:
        roles_section = "## Roles — who you work with\n\n" + "\n".join(f"- **{r}**" for r in roles) + "\n"

    tokens = {
        "PROJECT_NAME": project,
        "PROJECT_DOMAIN": args.project_domain or stored.get("PROJECT_DOMAIN", ""),
        "ROLES_SECTION": roles_section or stored.get("ROLES_SECTION", ""),
        "VAULT_ROOT": vault_prefix.rstrip("/") or ".",
        "VAULT_PREFIX": vault_prefix,
        # The directory the scripts look in for the notes. Only consulted when the vault is
        # not the repo root, so a root-mode install still records a usable default rather
        # than `.`, which reads as "no vault directory" the moment the mode is switched.
        "VAULT_DIR_NAME": vault_prefix.rstrip("/") or "docs",
        "BRIEFING_NOTE": briefing,
        "WIKI_SKILL": args.wiki_skill or stored.get("WIKI_SKILL", "vault-wiki-sync"),
        "VAULT_AT_REPO_ROOT": "true" if vault_prefix == "" else "false",
        "date": str(date.today()),
    }
    # The base branch: the flag, else what this vault was installed with, else what the
    # repo says. Where it came from is shown in the plan, so a guess is confirmed, not kept.
    if args.base_branch:
        try:
            base, base_from = clean_branch(args.base_branch), "--base-branch"
        except ValueError as e:
            print(f"✗ --base-branch: {e}", file=sys.stderr)
            return 2
    else:
        # A config that already names it (adopt, upgrade) is the truth: it is seeded and
        # never rewritten, so proposing anything else would name a branch that never
        # applies. Then what the manifest recorded, then what the repo says — each checked,
        # since a manifest can be hand-edited and an origin/HEAD can name anything.
        where = config_file(target, vault_prefix)
        try:
            have = read_config(where) if where else None
            configured = have.get("baseBranch") if isinstance(have, dict) else None
        except JSON_UNREADABLE:
            configured = None
        config_rel = where.relative_to(target).as_posix() if where else CONFIG_REL
        candidates = [(configured, config_rel),
                      (stored.get("BASE_BRANCH"), "the manifest"),
                      default_base_branch(target)]
        base, base_from = "main", "the default"
        for name, source in candidates:
            if not isinstance(name, str) or not name:
                continue
            try:
                base, base_from = clean_branch(name), source
                break
            except ValueError:
                continue
        if configured is not None and base_from != config_rel:
            # The config names one chiron cannot use; the tools still read it. Say so, and
            # name what the plan uses instead — in every mode, since only install and adopt
            # print the base-branch line.
            print(f"⚠ {config_rel} sets baseBranch to {json.dumps(configured, default=str)}, which "
                  f"chiron cannot use (the tools still read it); using {base!r} from "
                  f"{base_from}.", file=sys.stderr)
    tokens["BASE_BRANCH"] = base
    tracker = args.tracker or stored.get("INSPECTOR_TRACKER", "")
    ado = {key: getattr(args, f"ado_{key}") or stored.get(f"ADO_{key.upper()}", "")
           for key in ("org", "project", "repo")}
    if tracker == "ado" and not all(ado.values()):
        print("✗ --tracker ado needs --ado-org, --ado-project and --ado-repo", file=sys.stderr)
        return 2
    tokens.update(inspector_tokens(tracker, ado))

    known = available_modules()
    unknown = [m for m in args.module if m not in known]
    if unknown:
        print(f"✗ unknown module(s): {', '.join(unknown)}; available: {', '.join(known) or 'none'}",
              file=sys.stderr)
        return 2
    modules = sorted(set(manifest.get("modules", [])) | set(args.module))
    gone = [m for m in modules if m not in known]
    if gone:
        print(f"⚠ module(s) recorded in the manifest but no longer shipped by chiron: {', '.join(gone)}; "
              "their files are left in place and are no longer managed", file=sys.stderr)
    # The manifest keeps the repo's choice, gone modules included, so it survives until chiron
    # ships the module again or a human edits the manifest; only shipped ones are installed.
    tokens["MODULES_RECORDED"] = ",".join(modules)
    tokens["MODULES"] = ",".join(m for m in modules if m in known)

    mapping = {}
    for spec in args.map:
        if "=" not in spec:
            print(f"✗ --map needs SRC=DEST, got: {spec}", file=sys.stderr)
            return 2
        k, v = spec.split("=", 1)
        mapping[k.strip()] = v.strip()

    hashes = read_json(HASHES_PATH, {})
    mode = detect_mode(target, vault_prefix, manifest)
    # Opting into a module on an up-to-date install is an upgrade of that install: its files
    # are new, not "present upstream, missing here".
    if mode == "verify" and set(args.module) - set(manifest.get("modules", [])):
        mode = "upgrade"
    actions, migrations = build_plan(target, vault_prefix, tokens, briefing,
                                     manifest, hashes, mapping)

    # A missing file the manifest recorded is the user's deletion, and stays a report:
    # on verify, and across an upgrade too, or a file a project declined comes back with
    # every release. One it never recorded is new upstream and is added: verify still
    # writes UPDATEs, and a checkout between releases can ship an updated file that needs
    # a new one, as the aios shims need aiOS/tools/aios/. Withholding only the ADD broke
    # them. To take a deleted file again, remove its record from the manifest.
    if mode in ("verify", "upgrade"):
        files = manifest.get("files", {})
        recorded = set(files) | {r["installedAs"] for r in files.values() if r.get("installedAs")}
        actions = [a if a["action"] != "add" or a["dest"] not in recorded else
                   dict(a, action="conflict", note="present upstream, missing here")
                   for a in actions]

    shown = pending_migrations(target, vault_prefix, migrations, actions)
    unwired = hook_wiring(target, actions, manifest)
    new_keys, config_readable = new_config_keys(target, tokens, vault_prefix)

    # Not on verify: a current install has already had this choice put to it once.
    found = tracker_hint(target) if not tracker and mode != "verify" else {}
    hint = tracker_flags(found)
    # The flag only reaches a config this run is about to ADD; once one is seeded, an
    # upgrade reports it under REVIEW and never writes it, so a re-run turns nothing on.
    seeding = any(a["action"] == "add" and a["dest"] == CONFIG_REL
                  for a in actions)
    # --json returns before anything is applied, so `--apply --json` is still a plan.
    applying = args.apply and not args.json
    via = "" if not found else ("flag" if seeding and not applying else "config")

    def hint_text() -> str:
        """Built when it is printed: an apply that just converted the config changes
        which file, and which syntax, the keys belong in."""
        if not found:
            return ""
        rel = config_in_use(target, vault_prefix)
        how = (f"Add {hint} to this run to turn PR reviews on"
               if via == "flag" else
               f"{rel} is seeded, so a re-run will not write it. Set "
               f"{tracker_config(found, rel)} there to turn PR reviews on")
        return (f"⚠ no tracker chosen, so the inspector's PR mode stays off. origin "
                f"suggests: {hint}\n  {how}, or ignore this to keep session-only reviews.")

    if args.json:
        print(json.dumps({"chironVersion": version(), "mode": mode, "trackerHint": hint,
                          # "flag": pass trackerHint on this run. "config": the config is
                          # already seeded, so set trackerHintConfig in it instead.
                          "trackerHintVia": via,
                          "trackerHintConfig": (tracker_config(found, config_in_use(target, vault_prefix))
                                                if via == "config" else ""),
                          "vaultRoot": vault_prefix.rstrip("/") or ".",
                          "tokens": tokens, "baseBranchFrom": base_from, "migrations": shown,
                          "newConfigKeys": new_keys, "configReadable": config_readable,
                          "unwiredHooks": unwired, "actions": actions}, indent=2))
        return 1 if any(a["action"] in ("conflict", "review", "keep", "blocked", "unconverted")
                        for a in actions) else 0

    # A blocked directory move refuses the whole apply. Going ahead would write the new
    # seeds into the destination, re-key the manifest and stamp the new version — after
    # which the migration, and its after-upgrade note, never runs again.
    if args.apply and any(a["action"] == "blocked" for a in actions):
        report(mode, actions, shown, applied=False, new_keys=new_keys,
                    base=(base, base_from), config_readable=config_readable,
                    config_rel=config_in_use(target, vault_prefix))
        print("✗ nothing written: a directory move is BLOCKED. Merge the two directories "
              "named above, then run --apply again.")
        return 1

    # No verify-mode short-circuit. Verify can still write: a directory move is judged by
    # the disk, not the version, so one can be due here; and recomputing the manifest is
    # sometimes exactly the repair needed — a --map given on a run whose file came out
    # CONFLICT has no other way to be recorded.
    if args.apply:
        failed: list[dict] = []
        done: list[dict] = []
        new_manifest = apply_plan(target, vault_prefix, tokens, briefing,
                                  actions, migrations, manifest, failed, done)
        if new_manifest is None:
            report(mode, done + failed, shown, applied=True, new_keys=new_keys,
                   base=(base, base_from), config_readable=config_readable,
                    config_rel=config_in_use(target, vault_prefix))
            print("✗ stopped: a migration rename or directory move was refused. The renames "
                  "and moves listed above are done and nothing else was written; clear the "
                  "NOT WRITTEN paths, then run --apply again.")
            return 1
        # A refused write is listed under the path chiron meant to write; the action that
        # meant to write it is dropped from the report, or it would also read as done.
        refused = {f["dest"] for f in failed}
        actions = [a for a in actions if a["dest"] not in refused] + failed
        mpath = target / MANIFEST_REL
        try:
            mpath.parent.mkdir(parents=True, exist_ok=True)
            mpath.write_text(json.dumps(new_manifest, indent=2) + "\n", encoding="utf-8")
        except OSError as e:
            report(mode, actions, shown, applied=True, new_keys=new_keys,
                   base=(base, base_from), config_readable=config_readable,
                    config_rel=config_in_use(target, vault_prefix))
            print(f"✗ manifest not written: {MANIFEST_REL} — {e.strerror or e}. The files "
                  "above were; the next run reads them against the old manifest.")
            return 1
        # One manifest, or the next run reads a stale layout as current: the 1.x one this
        # run read, wherever its vault was. Only that one — another 1.x vault's manifest
        # is how that vault is ever upgraded.
        if manifest_path != mpath:
            manifest_path.unlink(missing_ok=True)
        rc = report(mode, actions, shown, applied=True, new_keys=new_keys,
                    base=(base, base_from), config_readable=config_readable,
                    config_rel=config_in_use(target, vault_prefix))
        print(f"✓ manifest written: {mpath.relative_to(target)}")
        report_hooks(unwired)
        if hint_text():
            print(hint_text())
        return rc

    rc = report(mode, actions, shown, applied=False, new_keys=new_keys,
                    base=(base, base_from), config_readable=config_readable,
                    config_rel=config_in_use(target, vault_prefix))
    report_hooks(unwired)
    if hint_text():
        print(hint_text())
    return rc


if __name__ == "__main__":
    sys.exit(main())
