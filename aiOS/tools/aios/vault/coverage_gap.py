"""
coverage-gap — find what the vault does not yet document.

Two independent gap classes, deliberately kept separate because they fail for
different reasons and are fixed by different work:

  CODE-ANCHORED — the vault drifting behind the repo. Every check here is driven by
  the `code` block in aios.config.toml and is skipped when the key it needs is unset,
  so a vault over a repo this does not describe reports nothing rather than nonsense.
    * every package in <packageDir>/ and app in <appDir>/ should have an entity note
    * an entity note matching `packagePattern` whose package is gone is a STALE note
    * every API class (a file containing `apiClassMarker`) should have a documented contract
    * every feature dir (<packageDir>/*/<featureDir>/*) should be named in the vault
  The code is the final authority over the vault, so code without a note is the drift
  that matters.

  CALENDAR-COMPLETENESS — holes in the framework's own cadence.
    * every working day (Mon–Fri) since the first day note has a day note, and every
      working day since the first briefing has a briefing — for each kind named in
      `calendar.cadence`. A project that keeps day notes as optional scratch, or has
      retired the briefing, drops that kind from the list: a missing note it never
      meant to write is not a gap.
    A day inside a declared absence (`calendar.absences` in aios.config.toml) is not
    a working day and is not reported — nobody was there to keep the record. The
    ranges and the day counts they removed are printed with the report, so the check
    can be seen to have been narrowed rather than quietly weakened.
    * every sprint referenced by a day note actually exists (day notes parent to their
      sprint note; the ISO week-note tier was retired 2026-07-29 — a sprint spans exactly
      two aligned ISO weeks, so a week note was half a sprint note on the same boundaries)

  The cadence checks are bounded by the EARLIEST existing note of each kind, so the
  script reports holes in the period actually being kept — never "you are missing 2019".

Explicitly NOT checked: whether vault notes are compiled into the wiki.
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
from datetime import date, datetime, timedelta
from pathlib import Path

from aios.vault.vault_lib import DEFAULT_CONFIG, Vault, today


def code_layout(vault: Vault) -> dict:
    """The project-shaped values of `vault`'s `code` config.

    Project-shaped values come from aios.config.toml rather than being repeated here.
    They were declared there and duplicated as literals in this file, so the config was
    dead and the literals were the truth — a config that cannot change behaviour is worse
    than no config, because it reads as though it can.

    No language defaults: an unset key means "this repo is not shaped that way", and a
    check that cannot be configured off reports every file in the repo as a gap.
    """
    code = vault.config.get("code") or {}
    package_dir = code.get("packageDir", "")
    app_dir = code.get("appDir", "")
    return {
        "source_ext": code.get("sourceExt", ""),
        "test_suffix": code.get("testSuffix", ""),
        "api_class_marker": code.get("apiClassMarker", ""),
        # API classes that are the base class itself or a test double, not a contract.
        "api_class_exclude": set(code.get("apiClassExclude", [])),
        "feature_dir": code.get("featureDir", ""),
        # Basenames an entity note may carry for a package that must exist — the
        # stale-note direction of the package check. Unset means the check is off:
        # without a pattern every note in the vault looks like it might name a package.
        "package_pattern": code.get("packagePattern", ""),
        "package_dir": package_dir,
        "app_dir": app_dir,
        "modules_dir": vault.repo_root / package_dir if package_dir else None,
        "apps_dir": vault.repo_root / app_dir if app_dir else None,
        # An app package maps to an entity note with this suffix by convention
        # (<appDir>/shop -> shop-app).
        "app_note_suffix": code.get("appNoteSuffix", "-app"),
    }


# ── Inventory helpers ──────────────────────────────────────────

def _subdirs(d: Path | None) -> set[str]:
    return {p.name for p in d.iterdir() if p.is_dir()} if d and d.is_dir() else set()


def repo_packages(code: dict) -> tuple[set[str], set[str]]:
    """(module package names, app package names) actually present in the repo."""
    return _subdirs(code["modules_dir"]), _subdirs(code["apps_dir"])


def api_classes(code: dict) -> set[str]:
    """Basenames of source files containing the configured API-class marker."""
    marker, ext, test_suffix = code["api_class_marker"], code["source_ext"], code["test_suffix"]
    found: set[str] = set()
    if not (marker and ext):
        return found
    for root in (code["modules_dir"], code["apps_dir"]):
        if not (root and root.is_dir()):
            continue
        for p in root.rglob(f"*{ext}"):
            if test_suffix and p.name.endswith(test_suffix):
                continue
            try:
                if marker in p.read_text(encoding="utf-8", errors="ignore"):
                    found.add(p.stem)
            except OSError:
                continue
    return found - code["api_class_exclude"]


def feature_dirs(code: dict) -> set[tuple[str, str]]:
    """(package, feature) for every <packageDir>/*/<featureDir>/<feature>/."""
    feats: set[tuple[str, str]] = set()
    modules_dir, feature_dir = code["modules_dir"], code["feature_dir"]
    if not (feature_dir and modules_dir and modules_dir.is_dir()):
        return feats
    for mod in modules_dir.iterdir():
        fd = mod / feature_dir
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
    """Every note basename in the vault — the set an entity note can live in."""
    return vault.resolvable_basenames()


# ── Code-anchored gaps ─────────────────────────────────────────

def check_packages(names: set[str], entity_names: set[str] | None = None, *,
                   code: dict) -> list[dict]:
    """Packages without an entity note, and entity notes for absent packages."""
    gaps = []
    mods, apps = repo_packages(code)
    package_dir, app_dir = code["package_dir"], code["app_dir"]
    app_note_suffix = code["app_note_suffix"]

    for m in sorted(mods):
        if m not in names:
            gaps.append({
                "type": "module-note-missing", "item": m, "severity": "high",
                "detail": f"{package_dir}/{m}/ has no entity note",
            })
    for a in sorted(apps):
        if a + app_note_suffix not in names and a not in names:
            gaps.append({
                "type": "app-note-missing", "item": a, "severity": "high",
                "detail": f"{app_dir}/{a}/ has no entity note (expected '{a}{app_note_suffix}')",
            })

    # Reverse direction: an entity note shaped like a package name whose package is gone.
    # Only notes in the entity folders count — a research note or a referral may carry a
    # package-shaped name too, and it is not a note *for* that package.
    pattern = code["package_pattern"]
    for n in sorted(names if entity_names is None else entity_names) if pattern else []:
        if re.fullmatch(pattern, n) and n not in mods:
            gaps.append({
                "type": "note-stale-package", "item": n, "severity": "medium",
                "detail": f"entity note '{n}' names a package absent from {package_dir}/",
            })
    return gaps


def api_service(cls: str, code: dict) -> str:
    """The service an API class is for: the name its clipping is usually filed under.

    A class named `<service>_<base>`, where `<base>` is the base class it extends (listed
    in `apiClassExclude`), loses the base name; otherwise a trailing `_api` goes, so
    `billing_api` also matches a clipping named `billing`.
    """
    for base in sorted(code["api_class_exclude"], key=len, reverse=True):
        if cls.endswith("_" + base):
            return cls[:-len(base) - 1]
    return re.sub(r"_api$", "", cls)


def check_api_contracts(notes: list[dict], corpus: str, code: dict) -> list[dict]:
    """API classes with no documented contract anywhere in the vault."""
    clippings = {n["basename"] for n in notes if n["path"].startswith("atlas/apis/")}
    gaps = []
    for cls in sorted(api_classes(code)):
        # A clipping may be filed under a name the class does not share, so fall back
        # to "is the class named in the vault at all".
        service = api_service(cls, code)
        named = cls in corpus or any(service and service in c for c in clippings)
        if not named:
            gaps.append({
                "type": "api-undocumented", "item": cls, "severity": "medium",
                "detail": f"{cls}{code['source_ext']} matches '{code['api_class_marker']}' "
                          "but is never named in the vault",
            })
    return gaps


def check_features(corpus: str, code: dict) -> list[dict]:
    """Feature dirs never mentioned in the vault."""
    gaps = []
    for mod, feat in sorted(feature_dirs(code)):
        if feat.lower() not in corpus:
            gaps.append({
                "type": "feature-undocumented", "item": f"{mod}/{feat}", "severity": "low",
                "detail": f"{code['package_dir']}/{mod}/{code['feature_dir']}/{feat}/ "
                          "is not named anywhere in the vault",
            })
    return gaps


# ── Calendar-completeness gaps ─────────────────────────────────

DATE_NAME_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")

# The calendar note kinds the cadence check can expect for every working day, by folder
# under calendar/: (gap type, severity). `calendar.cadence` picks which are expected.
CADENCE_KINDS = {
    "days": ("day-note-missing", "medium"),
    "briefings": ("briefing-missing", "low"),
}


def calendar_config(vault: Vault) -> dict:
    """`calendar`, with any key the vault's own block leaves out taken from the defaults.

    The config loader merges top-level keys only, so a vault declaring
    `"calendar": {"absences": [...]}` would otherwise lose every other default under it.
    """
    return {**DEFAULT_CONFIG["calendar"], **(vault.config.get("calendar") or {})}


def cadence(vault: Vault) -> list[str]:
    """The calendar note kinds expected for every working day (`calendar.cadence`)."""
    return [k for k in calendar_config(vault).get("cadence") or [] if k in CADENCE_KINDS]


def existing_dates(d: Path) -> list[date]:
    if not d.is_dir():
        return []
    out = []
    for p in d.glob("*.md"):
        m = DATE_NAME_RE.match(p.stem)
        if m:
            out.append(date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
    return sorted(out)


def absences(vault: Vault) -> list[tuple[date, date, str]]:
    """Declared absence ranges from `calendar.absences`, both ends inclusive.

    A malformed entry is dropped rather than raised on: a typo in the config must
    not take the whole coverage check offline, and a dropped range simply shows up
    as the gaps it would have hidden.
    """
    def day(value) -> date:
        # TOML writes a bare `2026-12-24` as a date; a quoted one, or JSON, as a string.
        if isinstance(value, date) and not isinstance(value, datetime):
            return value
        return date.fromisoformat(value)

    out = []
    for e in calendar_config(vault).get("absences") or []:
        try:
            out.append((day(e["from"]), day(e["to"]), str(e.get("why", "")).strip()))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return out


def working_days_raw(start: date, end: date) -> list[date]:
    """Mon–Fri between the bounds, both inclusive, with no absence filtering."""
    out, cur = [], start
    while cur <= end:
        if cur.weekday() < 5:
            out.append(cur)
        cur += timedelta(days=1)
    return out


def working_days(start: date, end: date, away: list[tuple[date, date, str]]) -> list[date]:
    """Mon–Fri between the bounds, minus any day inside a declared absence.

    A day nobody worked is not a hole in the record. The absence has to be declared
    in `aios.config.toml` — the check is never silently narrowed, and `format_report`
    says how many days each range removed.
    """
    return [d for d in working_days_raw(start, end)
            if not any(a <= d <= b for a, b, _ in away)]


def check_cadence(vault: Vault, kind: str, on: date) -> list[dict]:
    """Working days from the first note of `kind` through `on` with no note of that kind."""
    gap_type, severity = CADENCE_KINDS[kind]
    have = existing_dates(vault.source / "calendar" / kind)
    if not have:
        return []
    present = set(have)
    return [
        {
            "type": gap_type, "item": d.isoformat(), "severity": severity,
            "detail": f"no calendar/{kind}/{d.isoformat()}.md for this working day",
        }
        for d in working_days(have[0], on, absences(vault)) if d not in present
    ]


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
    "day-note-missing": "Calendar — day notes",
    "briefing-missing": "Calendar — briefings",
    "sprint-note-missing": "Calendar — sprint parents",
}


def collect(want_code: bool, want_calendar: bool, vault: Vault,
            on: date | None = None) -> list[dict]:
    """Every gap, most severe first. `on` is the last day the cadence checks cover."""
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
        for kind in cadence(vault):
            gaps += check_cadence(vault, kind, on or today())
        gaps += check_sprint_parents(vault)
    return sorted(gaps, key=lambda g: (SEV_ORDER.get(g["severity"], 3), g["type"], g["item"]))


def absence_lines(vault: Vault) -> list[str]:
    """Say what the calendar checks skipped. Silent suppression is the failure mode."""
    away = absences(vault)
    if not away:
        return []
    out = ["Calendar absences honoured (declared in aios.config.toml):"]
    for a, b, why in away:
        days = len(working_days_raw(a, b))
        out.append(f"  {a} → {b} — {days} working day(s) skipped"
                   + (f" · {why}" if why else ""))
    out.append("")
    return out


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
    # A detector with no config is switched off, not blind: saying it "inspected nothing"
    # would report an unconfigured vault as a problem on every run.
    if code["feature_dir"] and not feature_dirs(code):
        out.append(f"  · no package has a {code['feature_dir']}/ directory — "
                   "the feature check inspected nothing")
    return ["Detectors that matched nothing (not a gap — a blind spot):", *out, ""] if out else []


def format_report(gaps: list[dict], note_count: int, code: dict,
                  vault: Vault | None = None) -> str:
    """The human report. Given `vault`, it also names the declared absences it skipped."""
    preamble = (absence_lines(vault) if vault else []) + vacuous_lines(code)
    lines = [f"Coverage Analysis — {note_count} notes scanned"]
    if not gaps:
        lines.append("Health: COMPLETE\n")
        lines += preamble
        lines.append("✓ No coverage gaps found.")
        return "\n".join(lines)

    high = sum(1 for g in gaps if g["severity"] == "high")
    lines.append(f"Health: {'NEEDS ATTENTION' if high else 'MINOR GAPS'}")
    lines.append(f"Total gaps: {len(gaps)}\n")
    lines += preamble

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
        print(format_report(gaps, note_count, code_layout(vault), vault))
    return 1 if gaps else 0
