#!/usr/bin/env python3
"""
chiron-release — cut a chiron release: bump VERSION, refresh the shipped-hash history, pin
the plugin marketplace to the same number, and check that the CHANGELOG documents it.

Not payload. Lives in `tools/`, never copied into a consumer vault.

`.chiron-hashes.json` maps each payload path to every hash chiron has ever shipped for it:

    { "aiOS/tools/wiki/wiki-sync.py": { "0.9.0": "abc…", "1.0.0": "f01…" } }

It accumulates — each release adds one entry per payload file and never drops an old one.
That history is what lets `chiron-install.py` adopt a vault with no manifest: a file whose
hash appears anywhere in it was shipped by us and is therefore safe to overwrite, while a
hash that appears nowhere is the user's own work and must be left alone. Dropping old
entries to keep the file small would silently reclassify every older install's untouched
files as conflicts.

It is committed rather than derived from git tags at install time, so a `--depth 1` clone
adopts just as correctly as a full one.

`.chiron-seed-rules.json` does the same for a rule-merged seed (the inspector's severity
rules): each release records every rule the seed ships, as a hash of what it says. That
is how an upgrade tells a rule new to a vault, which it adds, from one the vault deleted,
which it must not add back. Versions before it was kept (3.0.0–3.1.0) were filled in once
from their tags.

A release's CHANGELOG entries are written under `## [Unreleased]` as the work merges;
`--bump`/`--set` renames that heading to `## [X.Y.Z] — <today>`, and refuses when it is
missing or empty. A `## [X.Y.Z]` section written by hand is kept as written.

Usage:
  chiron-release.py --bump patch|minor|major
  chiron-release.py --set 1.2.0
  chiron-release.py --check                 # verify hashes are current for this VERSION
  chiron-release.py --seed LABEL --from DIR # record a historical generation (see below)

`--seed` records the hashes of a directory tree as a named generation without touching
VERSION. Used once, to teach the history what pre-chiron installs look like so they can be
adopted rather than reported as one giant conflict.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

CHIRON_ROOT = Path(__file__).resolve().parents[1]
HASHES_PATH = CHIRON_ROOT / ".chiron-hashes.json"
RULES_HISTORY_PATH = CHIRON_ROOT / ".chiron-seed-rules.json"
VERSION_PATH = CHIRON_ROOT / "VERSION"
CHANGELOG_PATH = CHIRON_ROOT / "CHANGELOG.md"
MARKETPLACE_PATH = CHIRON_ROOT / ".claude-plugin" / "marketplace.json"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import importlib.util  # noqa: E402

# `SourceFileLoader.load_module()` is gone in Python 3.15; a spec is the supported route.
_spec = importlib.util.spec_from_file_location(
    "chiron_install", Path(__file__).resolve().parent / "chiron-install.py")
_installer = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_installer)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_version() -> str:
    return VERSION_PATH.read_text(encoding="utf-8").strip()


def payload_paths() -> list[str]:
    """Every payload file, as a path relative to the chiron root.

    Reuses the installer's own walk so the two can never disagree about what ships.
    """
    out = []
    for name in ("aiOS", "seeds", "hooks", "modules"):
        d = CHIRON_ROOT / name
        if d.is_dir():
            out += [p.relative_to(CHIRON_ROOT).as_posix() for p in _installer.walk(d)]
    for sd in _installer.skill_dirs():
        out += [p.relative_to(CHIRON_ROOT).as_posix() for p in _installer.walk(sd)]
    return sorted(out)


def record(label: str, root: Path, rel_paths: list[str] | None = None) -> tuple[int, int]:
    history = _installer.read_json(HASHES_PATH, {})
    added = skipped = 0
    for rel in (rel_paths if rel_paths is not None else payload_paths()):
        p = root / rel
        if not p.is_file():
            skipped += 1
            continue
        history.setdefault(rel, {})[label] = sha(p.read_bytes())
        added += 1
    HASHES_PATH.write_text(json.dumps(history, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return added, skipped


def current_rules() -> dict[str, dict[str, str]]:
    """Each rule-merged seed's rules as this checkout ships them, by name → hash."""
    out = {}
    for src in sorted(_installer.RULE_SEEDS):
        tables = _installer.rule_tables((CHIRON_ROOT / src).read_bytes()) or {}
        out[src] = {name: _installer.rule_sha(t) for name, t in sorted(tables.items())}
    return out


def record_rules(v: str) -> None:
    history = _installer.read_json(RULES_HISTORY_PATH, {})
    for src, rules in current_rules().items():
        history.setdefault(src, {})[v] = rules
    RULES_HISTORY_PATH.write_text(json.dumps(history, indent=2, sort_keys=True) + "\n",
                                  encoding="utf-8")


def marketplace_versions(v: str) -> list[str]:
    """Pin every marketplace plugin entry to `v`; returns the names that moved.

    A plugin entry's `version` is what decides whether an installed plugin sees an update at
    all, so a stale one silently strands every user on the version they first installed. It
    is the same release, so it carries the same number: chiron is versioned as one unit.
    """
    if not MARKETPLACE_PATH.is_file():
        return []
    data = _installer.read_json(MARKETPLACE_PATH, {})
    moved = []
    for entry in data.get("plugins", []):
        if entry.get("version") != v:
            entry["version"] = v
            moved.append(entry.get("name", "?"))
    if moved:
        MARKETPLACE_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return moved


def check(v: str) -> int:
    history = _installer.read_json(HASHES_PATH, {})
    stale = []
    for rel in payload_paths():
        want = sha((CHIRON_ROOT / rel).read_bytes())
        if history.get(rel, {}).get(v) != want:
            stale.append(rel)
    unpinned = [e.get("name", "?") for e in
                _installer.read_json(MARKETPLACE_PATH, {}).get("plugins", [])
                if e.get("version") != v]
    if unpinned:
        print(f"✗ marketplace plugin(s) not at {v}: {', '.join(unpinned)}")
        print("   run: chiron-release.py --set " + v)
        return 1
    rules = _installer.read_json(RULES_HISTORY_PATH, {})
    stale += [f"{src} (its rules)" for src, want in current_rules().items()
              if rules.get(src, {}).get(v) != want]
    if stale:
        print(f"✗ {len(stale)} payload file(s) not recorded at {v}:")
        for s in stale[:20]:
            print(f"   {s}")
        print("   run: chiron-release.py --set " + v)
        return 1
    print(f"✓ hash history is current for {v} ({len(payload_paths())} payload files)")
    return 0


UNRELEASED_RE = re.compile(r"^## \[Unreleased\][^\n]*$", re.M)


def cut_changelog(text: str, new: str, today: dt.date) -> tuple[str | None, str]:
    """(the CHANGELOG with `## [Unreleased]` renamed to `## [new] — today`, or None; why not).

    A `## [new]` section already written is kept as written. Otherwise `[Unreleased]` must
    hold an entry, a line that is neither blank nor a `###` heading: a release that cut an
    empty section would ship with nothing said about it.
    """
    if re.search(rf"^## \[{re.escape(new)}\]", text, re.M):
        return text, ""
    m = UNRELEASED_RE.search(text)
    if not m:
        return None, f"CHANGELOG.md has no `## [Unreleased]` or `## [{new}]` section"
    nxt = re.search(r"^## ", text[m.end():], re.M)
    body = text[m.end():m.end() + nxt.start()] if nxt else text[m.end():]
    if not any(line.strip() and not line.startswith("#") for line in body.splitlines()):
        return None, "CHANGELOG.md's `## [Unreleased]` section holds no entry"
    return text[:m.start()] + f"## [{new}] — {today.isoformat()}" + text[m.end():], ""


def bump(v: str, part: str) -> str:
    major, minor, patch = (list(map(int, re.findall(r"\d+", v))) + [0, 0, 0])[:3]
    if part == "major":
        return f"{major + 1}.0.0"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def main() -> int:
    ap = argparse.ArgumentParser(description="Cut a chiron release.")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--bump", choices=["major", "minor", "patch"])
    g.add_argument("--set", dest="set_to")
    g.add_argument("--check", action="store_true")
    g.add_argument("--seed", metavar="LABEL")
    ap.add_argument("--from", dest="from_dir", help="directory tree to hash (with --seed)")
    args = ap.parse_args()

    if args.check:
        return check(read_version())

    if args.seed:
        if not args.from_dir:
            print("✗ --seed needs --from DIR", file=sys.stderr)
            return 2
        root = Path(args.from_dir).expanduser().resolve()
        added, skipped = record(args.seed, root)
        print(f"✓ recorded generation {args.seed} from {root}: {added} file(s), {skipped} absent")
        return 0

    new = args.set_to or bump(read_version(), args.bump)
    if not re.fullmatch(r"\d+\.\d+\.\d+", new):
        print(f"✗ not a semver: {new}", file=sys.stderr)
        return 2

    changelog = CHANGELOG_PATH.read_text(encoding="utf-8") if CHANGELOG_PATH.exists() else ""
    cut, why = cut_changelog(changelog, new, dt.date.today())
    if cut is None:
        print(f"✗ {why} — write the release's entries under `## [Unreleased]` first.",
              file=sys.stderr)
        return 1

    if cut != changelog:
        CHANGELOG_PATH.write_text(cut, encoding="utf-8")
    VERSION_PATH.write_text(new + "\n", encoding="utf-8")
    pinned = marketplace_versions(new)
    added, _ = record(new, CHIRON_ROOT)
    record_rules(new)
    print(f"✓ VERSION → {new}; recorded {added} payload file(s) in .chiron-hashes.json")
    if pinned:
        print(f"  pinned marketplace plugin(s) to {new}: {', '.join(pinned)}")
    print(f"  next: chiron-release.py --check, then on main:\n"
          f"        git commit -am 'chore: release {new}' && git tag v{new}\n"
          f"        git push origin main v{new}\n"
          f"  then each consumer upgrades with bootstrap-vault (chiron-install.py --apply)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
