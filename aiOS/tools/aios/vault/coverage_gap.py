"""
coverage-gap — find what the vault does not yet document.

Two independent gap classes, deliberately kept separate because they fail for
different reasons and are fixed by different work:

  CODE-ANCHORED — the vault drifting behind the repo.
    * every package in modules/ and app in apps/ should have an entity note
    * an entity note naming a package that no longer exists is a STALE note
    * every API class (extends ManagementApi) should have a documented contract
    * every feature dir (modules/*/lib/feats/*) should be named somewhere in the vault
    AGENTS.md is explicit that "the code is the final authority", so code without a
    note is the drift that matters.

  CALENDAR-COMPLETENESS — holes in the framework's own cadence.
    A missing day note or briefing is NOT a gap: day notes are optional scratch and
    the briefing is retired (2026-10-22); the sprint note is built from durable records.
    * every sprint referenced by a day note actually exists (day notes parent to their
      sprint note; the ISO week-note tier was retired 2026-07-29 — a sprint spans exactly
      two aligned ISO weeks, so a week note was half a sprint note on the same boundaries)

Explicitly NOT checked: whether vault notes are compiled into docs/wiki/.
wiki-sync.py owns that; duplicating it would give two tools that can disagree.

The entry script is aiOS/tools/vault/coverage-gap.py; this module is its logic.

Usage:
  python3 aiOS/tools/vault/coverage-gap.py
  python3 aiOS/tools/vault/coverage-gap.py --json        # machine-readable
  python3 aiOS/tools/vault/coverage-gap.py --code        # code-anchored gaps only
  python3 aiOS/tools/vault/coverage-gap.py --calendar    # calendar gaps only

Exit codes:
  0 — no gaps
  1 — gaps found
"""
from __future__ import annotations

import argparse
import json
import re

from aios.vault.vault_lib import Vault


def code_layout(vault: Vault) -> dict:
    """The project-shaped values of `vault`'s `code` config, with their defaults."""
    # Project-shaped values come from aios.config.json rather than being repeated here.
    # They were declared there and duplicated as literals in this file, so the config was
    # dead and the literals were the truth — a config that cannot change behaviour is worse
    # than no config, because it reads as though it can.
    code = vault.config["code"]
    return {
        "source_ext": code.get("sourceExt", ".dart"),
        "test_suffix": code.get("testSuffix", "_test.dart"),
        "api_class_marker": code.get("apiClassMarker", ""),
        "feature_dir": code.get("featureDir", "lib/feats"),
        "modules_dir": vault.repo_root / code.get("packageDir", "modules"),
        "apps_dir": vault.repo_root / code.get("appDir", "apps"),
        # An app package maps to an entity note with an "-app" suffix by convention
        # (apps/chaincargo -> chaincargo-app).
        "app_note_suffix": code.get("appNoteSuffix", "-app"),
    }


# API classes that are test doubles / the base class itself, not real contracts.
API_CLASS_EXCLUDE = {"management_api", "management_api_test"}


# ── Inventory helpers ──────────────────────────────────────────

def repo_packages(code: dict) -> tuple[set[str], set[str]]:
    """(module package names, app package names) actually present in the repo."""
    modules_dir, apps_dir = code["modules_dir"], code["apps_dir"]
    mods = {p.name for p in modules_dir.iterdir() if p.is_dir()} if modules_dir.is_dir() else set()
    apps = {p.name for p in apps_dir.iterdir() if p.is_dir()} if apps_dir.is_dir() else set()
    return mods, apps


def api_classes(code: dict) -> set[str]:
    """Basenames of files declaring a `extends ManagementApi` class."""
    marker = code["api_class_marker"]
    found = set()
    for root in (code["modules_dir"], code["apps_dir"]):
        if not root.is_dir():
            continue
        for p in root.rglob(f"*{code['source_ext']}"):
            if p.name.endswith(code["test_suffix"]):
                continue
            try:
                if marker and marker in p.read_text(encoding="utf-8", errors="ignore"):
                    found.add(p.stem)
            except OSError:
                continue
    return found - API_CLASS_EXCLUDE


def feature_dirs(code: dict) -> set[tuple[str, str]]:
    """(module, feature) for every modules/*/<featureDir>/<feature>/."""
    feats = set()
    modules_dir = code["modules_dir"]
    if not modules_dir.is_dir():
        return feats
    for mod in modules_dir.iterdir():
        fd = mod / code["feature_dir"]
        if fd.is_dir():
            feats |= {(mod.name, f.name) for f in fd.iterdir() if f.is_dir()}
    return feats


def vault_corpus(notes: list[dict], vault: Vault) -> str:
    """All vault + wiki text, lowercased, for 'is this named anywhere?' checks."""
    parts = [n["body"] for n in notes] + [n["basename"] for n in notes]
    for p in vault.wiki.rglob("*.md"):
        try:
            parts.append(p.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            continue
    return "\n".join(parts).lower()


def entity_basenames(vault: Vault) -> set[str]:
    """Basenames of the notes that describe one package: atlas/modules/ and wiki/entities/."""
    return {p.stem for d in (vault.source / "atlas" / "modules", vault.wiki / "entities")
            if d.is_dir() for p in d.rglob("*.md")}


def documented_basenames(vault: Vault) -> set[str]:
    """Every note basename across docs/ — the set an entity note can live in."""
    return vault.resolvable_basenames()


# ── Code-anchored gaps ─────────────────────────────────────────

def check_packages(names: set[str], entity_names: set[str] | None = None, *,
                   code: dict) -> list[dict]:
    """Packages without an entity note, and entity notes for absent packages."""
    gaps = []
    mods, apps = repo_packages(code)
    app_note_suffix = code["app_note_suffix"]

    for m in sorted(mods):
        if m not in names:
            gaps.append({
                "type": "module-note-missing", "item": m, "severity": "high",
                "detail": f"modules/{m}/ has no entity note",
            })
    for a in sorted(apps):
        if a + app_note_suffix not in names and a not in names:
            gaps.append({
                "type": "app-note-missing", "item": a, "severity": "high",
                "detail": f"apps/{a}/ has no entity note (expected '{a}{app_note_suffix}')",
            })

    # Reverse direction: a cca_* entity note whose package is gone. Only notes in the
    # entity folders count — a research note or referral may start `cca_` too.
    for n in sorted(names if entity_names is None else entity_names):
        if re.fullmatch(r"cca_[a-z_]+", n) and n not in mods:
            gaps.append({
                "type": "note-stale-package", "item": n, "severity": "medium",
                "detail": f"entity note '{n}' names a package absent from modules/",
            })
    return gaps


def check_api_contracts(notes: list[dict], corpus: str, code: dict) -> list[dict]:
    """API classes with no documented contract anywhere in the vault."""
    clippings = {n["basename"] for n in notes if n["path"].startswith("atlas/apis/")}
    gaps = []
    for cls in sorted(api_classes(code)):
        # e.g. warehouse_management_api -> a clipping named *warehouseintegration_api*
        # won't match by name, so fall back to "is the class named in the vault at all".
        service = cls.replace("_management_api", "").replace("_api", "")
        named = cls in corpus or any(service and service in c for c in clippings)
        if not named:
            gaps.append({
                "type": "api-undocumented", "item": cls, "severity": "medium",
                "detail": f"{cls}{code['source_ext']} matches '{code['api_class_marker']}' but is never named in the vault",
            })
    return gaps


def check_features(corpus: str, code: dict) -> list[dict]:
    """Feature dirs never mentioned in the vault."""
    gaps = []
    for mod, feat in sorted(feature_dirs(code)):
        if feat.lower() not in corpus:
            gaps.append({
                "type": "feature-undocumented", "item": f"{mod}/{feat}", "severity": "low",
                "detail": f"modules/{mod}/lib/feats/{feat}/ is not named anywhere in the vault",
            })
    return gaps


# ── Calendar-completeness gaps ─────────────────────────────────

SPRINT_LINK_RE = re.compile(r"\[\[([^\]|]*?sprint\s*\d+)(?:\|[^\]]+)?\]\]", re.IGNORECASE)


def check_sprint_parents(vault: Vault) -> list[dict]:
    """Sprint notes that day notes/briefings link to as their parent but which don't exist.

    Day notes parent to their sprint note (the ISO week-note tier was retired 2026-07-29).
    A sprint stub should exist from sprint start so the link resolves mid-sprint.
    """
    known = vault.resolvable_basenames()
    wanted: dict[str, list[str]] = {}
    calendar = vault.source / "calendar"
    for d in (calendar / "days", calendar / "briefings"):
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.md")):
            for m in SPRINT_LINK_RE.finditer(p.read_text(encoding="utf-8", errors="ignore")):
                target = m.group(1).strip()
                if target not in known:
                    wanted.setdefault(target, []).append(p.name)
    return [
        {
            "type": "sprint-note-missing", "item": target, "severity": "high",
            "detail": f"{len(srcs)} day/briefing note(s) link [[{target}]] but it does not exist",
        }
        for target, srcs in sorted(wanted.items())
    ]


# ── Report ─────────────────────────────────────────────────────

SEV_ORDER = {"high": 0, "medium": 1, "low": 2}
GROUPS = {
    "module-note-missing": "Code-anchored — packages",
    "app-note-missing": "Code-anchored — packages",
    "note-stale-package": "Code-anchored — packages",
    "api-undocumented": "Code-anchored — API contracts",
    "feature-undocumented": "Code-anchored — features",
    "sprint-note-missing": "Calendar — sprint parents",
}


def collect(want_code: bool, want_calendar: bool, vault: Vault) -> list[dict]:
    notes = vault.load_notes()
    gaps: list[dict] = []
    if want_code:
        code = code_layout(vault)
        names = documented_basenames(vault)
        corpus = vault_corpus(notes, vault)
        gaps += check_packages(names, entity_basenames(vault), code=code)
        gaps += check_api_contracts(notes, corpus, code)
        gaps += check_features(corpus, code)
    if want_calendar:
        gaps += check_sprint_parents(vault)
    return sorted(gaps, key=lambda g: (SEV_ORDER.get(g["severity"], 3), g["type"], g["item"]))


def vacuous_lines(code: dict) -> list[str]:
    """Say which configured detectors matched nothing.

    A check that finds no input reports success, which is indistinguishable from a
    check that passed — that is how `kanban-sync.py` reconciled a board this repo never
    had, from three call sites, for months. So a marker that matches zero files says so
    out loud rather than folding silently into a COMPLETE verdict.
    """
    out = []
    marker = code["api_class_marker"]
    if marker and not api_classes(code):
        out.append(f"  · apiClassMarker {marker!r} matched 0 files — "
                   "that check inspected nothing")
    if not feature_dirs(code):
        out.append(f"  · no module has a {code['feature_dir']}/ directory — "
                   "the feature check inspected nothing")
    return ["Detectors that matched nothing (not a gap — a blind spot):", *out, ""] if out else []


def format_report(gaps: list[dict], note_count: int, code: dict) -> str:
    lines = [f"Coverage Analysis — {note_count} notes scanned"]
    if not gaps:
        lines.append("Health: COMPLETE\n")
        lines += vacuous_lines(code)
        lines.append("✓ No coverage gaps found.")
        return "\n".join(lines)

    high = sum(1 for g in gaps if g["severity"] == "high")
    lines.append(f"Health: {'NEEDS ATTENTION' if high else 'MINOR GAPS'}")
    lines.append(f"Total gaps: {len(gaps)}\n")
    lines += vacuous_lines(code)

    seen_groups: dict[str, list[dict]] = {}
    for g in gaps:
        seen_groups.setdefault(GROUPS.get(g["type"], "Other"), []).append(g)

    for group in sorted(seen_groups):
        items = seen_groups[group]
        lines.append(f"{group}: {len(items)}")
        for g in items:
            mark = {"high": "!!", "medium": " !", "low": "  "}[g["severity"]]
            lines.append(f"  {mark} {g['item']} — {g['detail']}")
        lines.append("")

    lines.append("Fix order: high severity first (code the vault does not describe at all),")
    lines.append("then calendar holes, then low-severity naming gaps.")
    return "\n".join(lines)


def main(argv: list[str] | None = None, vault: Vault | None = None) -> int:
    vault = vault or Vault.default()
    ap = argparse.ArgumentParser(description="Find undocumented code and calendar holes.")
    ap.add_argument("--json", action="store_true", help="Machine-readable output.")
    ap.add_argument("--code", action="store_true", help="Code-anchored gaps only.")
    ap.add_argument("--calendar", action="store_true", help="Calendar gaps only.")
    args = ap.parse_args(argv)

    want_code = args.code or not args.calendar
    want_calendar = args.calendar or not args.code

    gaps = collect(want_code, want_calendar, vault)
    note_count = len(vault.load_notes())

    if args.json:
        print(json.dumps({"total": len(gaps), "gaps": gaps}, indent=2))
    else:
        print(format_report(gaps, note_count, code_layout(vault)))
    return 1 if gaps else 0
