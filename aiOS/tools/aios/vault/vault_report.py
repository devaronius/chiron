"""
vault-report — roll the aiOS analysis tools up into vault-report.md.

This is an **aggregator**. Every finding in sections 1-4 comes from vault-lint,
coverage-gap, contradiction-check or wiki-sync, imported and called directly. It
re-implements none of their checks: the division of labour between those four is
deliberate, and overlapping tools disagree (see efforts/works/vault_tooling.md).

The one thing it owns is section 5, the aiOS invariants — facts the maps and
schedules assert about themselves that nothing else verifies:

  * every skill under .claude/skills/ has a row in the skill-map
  * the map's Invoke column matches each skill's `disable-model-invocation`
  * absolute paths written into the agent-read documents actually exist
  * a user-only skill's description is human-facing, a document past the sprawl line
    is flagged, and — where the config retires commands (`agentDocs.commandsRetired`)
    — no file sits under .claude/commands/ (the writing-for-agents rules)

Section 6 is left empty for the librarian agent to fill with judgment the
scripts can't supply. Every run rewrites the whole file.

The entry script is aiOS/tools/vault/vault-report.py; this module is its logic.

Usage:
  python3 aiOS/tools/vault/vault-report.py            # write vault-report.md
  python3 aiOS/tools/vault/vault-report.py --stdout   # print instead of writing

Exit codes:
  0 — report written (always, regardless of what it found)
  1 — a tool failed to run
"""
from __future__ import annotations

import argparse
import datetime
import importlib
import re
import sys
from pathlib import Path

from aios.vault.vault_lib import Vault, parse_frontmatter

# The writing-for-agents rules a tool can hold. A user-only skill's description is read
# by a human, so a trigger list there is the model-facing kind written by reflex. A
# project that has retired commands in favour of user-only skills says so in config
# (`agentDocs.commandsRetired`), and then no file may go back under .claude/commands/;
# a project still using commands is not told off for them. Sprawl is a signal, not a
# failure — attention thins past this many lines.
USER_ONLY_DESCRIPTION_MAX = 160
SPRAWL_LINES = 300

# Absolute home-dir paths hardcoded into agent-read prose. Globs and placeholders are
# not paths — skip anything containing * or <. The lookbehind keeps `feats/home/x.py`
# from reading as a `/home/` root.
ABS_PATH_RE = re.compile(r"(?<![\w./\-])/(?:Users|home)/[A-Za-z0-9._\-/]+")

# Markdown links written vault-root-relative, e.g. [skill-map](/aiOS/maps/skill-map.md).
# These resolve against the vault root, not the filesystem root — so a link into a
# sibling of the vault (`/.claude/...`) is silently dead, which is how two of them
# survived unnoticed in vault-map.md.
VAULT_LINK_RE = re.compile(r"\]\((/[A-Za-z0-9._\-/]+)\)")


def load_script(stem: str, vault: Vault, required: bool = True):
    """Import a sibling tool's module from `aios.vault` by its script stem
    (`vault-lint` → `aios.vault.vault_lint`).

    Returns None for an absent optional tool. Not every vault installs every tool —
    the code-aware ones only make sense where there is code to scan — and a missing
    optional tool must cost its section, not the whole report.
    """
    # Whether a vault has an optional tool is read off its entry script, which is what a
    # vault opts out by deleting: the module behind it ships with the package either way.
    if not required and not any(vault.aios_dir.glob(f"tools/*/{stem}.py")):
        return None
    name = f"aios.vault.{stem.replace('-', '_')}"
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as exc:
        if required or exc.name != name:
            raise
        return None


# ── Section 5: aiOS invariants (this script's own checks) ──────

def check_skill_map(vault: Vault) -> list[str]:
    """The skill-map's own maintenance contract, which nothing else enforces."""
    SKILL_MAP = vault.aios_dir / "maps" / "skill-map.md"
    SKILLS_DIR = vault.repo_root / ".claude" / "skills"
    if not SKILL_MAP.exists() or not SKILLS_DIR.is_dir():
        return []

    text = SKILL_MAP.read_text(encoding="utf-8")
    rows = [ln for ln in text.splitlines() if ln.lstrip().startswith("|")]
    issues: list[str] = []

    for skill_dir in sorted(p for p in SKILLS_DIR.iterdir() if p.is_dir()):
        name = skill_dir.name
        # A leading underscore marks a shared library imported by sibling skills, not an
        # invocable skill. It has no SKILL.md by design, so a skill-map row would
        # misrepresent it — and then trip the next check.
        if name.startswith("_"):
            continue
        manifest = skill_dir / "SKILL.md"
        pattern = re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])")
        matches = [r for r in rows if pattern.search(r)]

        if not matches:
            issues.append(f"[MAP] skill '{name}' has no row in skill-map.md")
            continue
        if not manifest.exists():
            issues.append(f"[MAP] skill '{name}' has no SKILL.md")
            continue

        fm, _ = parse_frontmatter(manifest.read_text(encoding="utf-8"))
        user_only = str(fm.get("disable-model-invocation", "")).lower() == "true"
        marked = any("user only" in r.lower() for r in matches)
        if user_only and not marked:
            issues.append(
                f"[MAP] skill '{name}' sets disable-model-invocation but its row "
                f"does not say 'user only'"
            )
        elif marked and not user_only:
            issues.append(
                f"[MAP] skill '{name}' is marked 'user only' but does not set "
                f"disable-model-invocation"
            )
    return issues


def agent_documents(vault: Vault) -> list[Path]:
    """Everything an agent reads that is not a vault note: the steering file, aiOS/
    and .claude/ markdown. The scope of the writing-for-agents checks below."""
    SKILLS_DIR = vault.repo_root / ".claude" / "skills"
    STEERING_FILE = vault.repo_root / "AGENTS.md"
    docs = [p for root in (vault.aios_dir, SKILLS_DIR.parent)
            for p in root.rglob("*.md") if "__pycache__" not in p.parts]
    if STEERING_FILE.exists():
        docs.append(STEERING_FILE)
    return sorted(docs)


def check_aios_paths(vault: Vault) -> list[str]:
    """Paths written into agent-read prose that don't resolve — two flavours.

    Machine-absolute (`/Users/...`) is a dead repo root. Vault-root-relative
    (`](/aiOS/...)`) is a dead link: it resolves against the vault root, so a link
    aimed at a sibling of the vault never existed in the first place.

    Walks `.claude/**/*.md` and AGENTS.md as well as aiOS/ since 2026-10-13: seven
    of the fourteen strandings in the steering-file rename sat in skills. (Backticked
    repo-relative paths are tests/test_doc_paths.py's job; this is the other two.)
    """
    issues: list[str] = []
    for md in agent_documents(vault):
        text = md.read_text(encoding="utf-8")
        # Repo-root relative: aiOS sits beside the vault, not inside it, so the vault root
        # is no longer an ancestor of these files.
        rel = md.relative_to(vault.repo_root).as_posix()

        for raw in ABS_PATH_RE.findall(text):
            path = raw.rstrip(".,;:)`\"'")
            if "*" in path or "<" in path or Path(path).exists():
                continue
            issues.append(f"[PATH] {rel}: '{path}' does not exist")

        for link in VAULT_LINK_RE.findall(text):
            target = link.split("#", 1)[0]
            if "*" in target or "<" in target or not target.strip("/"):
                continue
            # Obsidian resolves a leading-slash link from the vault root, which here is
            # the repo root (.obsidian sits there) — and aiOS/ is a sibling of the notes
            # rather than inside them, so both roots are legitimate anchors.
            bare = target.lstrip("/")
            if (vault.root / bare).exists() or (vault.repo_root / bare).exists():
                continue
            issues.append(f"[PATH] {rel}: link '{target}' resolves from neither the vault nor the repo root")
    return sorted(set(issues))


def check_agent_docs(vault: Vault) -> list[str]:
    """The mechanical rules of the writing-for-agents skill; the rest is read, not checked."""
    SKILLS_DIR = vault.repo_root / ".claude" / "skills"
    COMMANDS_DIR = vault.repo_root / ".claude" / "commands"
    issues: list[str] = []

    if SKILLS_DIR.is_dir():
        for manifest in sorted(SKILLS_DIR.glob("*/SKILL.md")):
            fm, _ = parse_frontmatter(manifest.read_text(encoding="utf-8"))
            if str(fm.get("disable-model-invocation", "")).lower() != "true":
                continue
            length = len(str(fm.get("description", "")))
            if length > USER_ONLY_DESCRIPTION_MAX:
                rel = manifest.relative_to(vault.repo_root).as_posix()
                issues.append(
                    f"[DOC] {rel}: user-only skill's description is {length} chars — it is "
                    f"read by a human, not the model; one line, trigger list stripped "
                    f"(max {USER_ONLY_DESCRIPTION_MAX})"
                )

    retired = bool((vault.config.get("agentDocs") or {}).get("commandsRetired"))
    if retired and COMMANDS_DIR.is_dir():
        for cmd in sorted(COMMANDS_DIR.glob("*.md")):
            rel = cmd.relative_to(vault.repo_root).as_posix()
            issues.append(
                f"[DOC] {rel}: commands are gone — a human-triggered recipe is a "
                f"user-only skill"
            )

    for md in agent_documents(vault):
        lines = md.read_text(encoding="utf-8").count("\n")
        if lines > SPRAWL_LINES:
            rel = md.relative_to(vault.repo_root).as_posix()
            issues.append(
                f"[INFO] SPRAWL {rel}: {lines} lines — climb the ladder: disclose "
                f"reference behind a pointer, or split by branch or sequence"
            )
    return issues


# ── Rendering ──────────────────────────────────────────────────

def bullets(items: list[str], empty: str) -> list[str]:
    return [f"- {i}" for i in items] if items else [f"_{empty}_"]


def render_lint(lint, notes, vault: Vault) -> tuple[list[str], dict[str, int]]:
    issues = lint.run_checks(notes, vault, with_wiki=False)
    buckets: dict[str, list[str]] = {}
    for i in issues:
        tag = i.split("]")[0].lstrip("[") if i.startswith("[") else "OTHER"
        buckets.setdefault(tag, []).append(i.split("] ", 1)[-1])

    counts = {k: len(v) for k, v in buckets.items()}
    lines = ["## 1. Structure — `vault-lint`", ""]
    lines.append("Tier 1: broken links, missing frontmatter and missing `sources:` are "
                 "mechanically fixable. Orphans and duplicates are **not** — naming is a judgment "
                 "call, and a rename can silently open a coverage gap.")
    lines.append("")
    for tag in ("FATAL", "BROKEN", "DUPE", "ORPHAN", "EMPTY", "INFO"):
        found = buckets.get(tag, [])
        if not found:
            continue
        lines.append(f"### {tag} ({len(found)})")
        lines += [f"- {f}" for f in found]
        lines.append("")
    if not issues:
        lines += ["_Vault structure is clean._", ""]
    return lines, counts


def render_wiki(sync, vault: Vault) -> tuple[list[str], dict[str, int]]:
    current = sync.scan_sources(vault.source)
    manifest = sync.load_manifest(vault.wiki / sync.MANIFEST_NAME)
    cover = sync.load_catalog_coverage(vault.wiki / sync.CATALOG_NAME)

    cur, man = set(current), set(manifest)
    new = sorted(cur - man)
    deleted = sorted(man - cur)
    changed = sorted(k for k in (cur & man)
                     if not sync.same_source(vault.source / k, current[k]["sha256"],
                                             manifest[k]["sha256"]))
    uncovered = sorted(k for k in cur if not sync.notes_for(k, cover))

    counts = {"new": len(new), "changed": len(changed),
              "deleted": len(deleted), "uncovered": len(uncovered)}
    lost = sync.lost_pages(vault.wiki, vault.wiki / sync.CATALOG_NAME)
    counts["lost"] = len(lost)

    lines = ["## 2. Wiki sync — `wiki-sync`", ""]
    lines.append("Tier 1: compiling these is the sweep's own job. Reconcile per the "
                 f"`{vault.config['wikiSkillName']}` skill, then re-snapshot — but **never** "
                 "`--update` while drift outside the reconciled set remains, or it is "
                 "silently baselined.")
    lines.append("")
    for title, items, show in (
        ("NEW — needs a wiki note", new, False),
        ("CHANGED — affected notes may be stale", changed, True),
        ("DELETED — wiki note orphaned", deleted, True),
        ("UNCOVERED — no wiki note cites this source", uncovered, False),
    ):
        if not items:
            continue
        lines.append(f"### {title} ({len(items)})")
        for k in items:
            affects = sync.notes_for(k, cover) if show else []
            suffix = f" — affects: {', '.join(affects)}" if affects else ""
            lines.append(f"- `{k}`{suffix}")
        lines.append("")
    if lost:
        lines.append(f"### LOST — wiki page with no text, restore or recompile it ({len(lost)})")
        lines += [f"- `{rel}` — {why}" for rel, why in lost]
        lines.append("")
    if not any(counts.values()):
        lines += ["_Wiki is in sync._", ""]
    # Not drift, so not counted: a long note is in sync and still costs a reader the whole
    # file. Tier 1: the wiki-sync skill splits it as part of the compile.
    long = sync.long_notes(vault.wiki)
    if long:
        lines.append(f"### LONG — over {sync.LONG_NOTE_CHARS} characters, split it ({len(long)})")
        lines += [f"- `{rel}` — {size} characters" for rel, size in long]
        lines.append("")
    return lines, counts


def render_coverage(cov, vault: Vault) -> tuple[list[str], int]:
    if cov is None:
        return ["## 3. Coverage — `coverage-gap`", "",
                "_`coverage-gap.py` is not installed in this vault — section skipped._", ""], 0
    gaps = cov.collect(want_code=True, want_calendar=True, vault=vault)
    lines = ["## 3. Coverage — `coverage-gap`", ""]
    lines.append("Tier 2 throughout: a gap is a note that does not exist, and the librarian "
                 "does not author notes. Reported for a human to write.")
    lines.append("")
    grouped: dict[str, list[dict]] = {}
    for g in gaps:
        grouped.setdefault(cov.GROUPS.get(g["type"], g["type"]), []).append(g)
    for group in sorted(grouped):
        lines.append(f"### {group} ({len(grouped[group])})")
        for g in grouped[group]:
            lines.append(f"- **{g['item']}** ({g['severity']}) — {g['detail']}")
        lines.append("")
    if not gaps:
        lines += ["_No coverage gaps._", ""]
    return lines, len(gaps)


def render_contradictions(con, vault: Vault) -> tuple[list[str], int]:
    res = con.run(set(con.DETECTORS), vault)
    lines = ["## 4. Contradictions — `contradiction-check`", ""]
    lines.append("Tier 2: resolving a contradiction means deciding which side is right. "
                 "The code is the final authority; fix in the owning note, then re-run "
                 "`open-items.py` so the ledger clears.")
    lines.append("")
    for key, (label, _) in con.DETECTORS.items():
        items = res["findings"].get(key) or []
        if not items:
            continue
        lines.append(f"### {label} ({len(items)})")
        for f in sorted(items, key=lambda x: con.SEV_ORDER.get(x["severity"], 9)):
            mark = "**critical**" if f["severity"] == "critical" else "warning"
            lines.append(f"- [{mark}] **{f['item']}** — {f['detail']}")
            for e in f["evidence"][:4]:
                lines.append(f"  - {e}")
        lines.append("")
    if not res["total"]:
        lines += ["_No contradictions found._", ""]
    return lines, res["total"]


SCHEDULE_CAPS = {"browser-control"}  # plus the open "mcp:<server>" family


def check_schedule_capabilities(vault: Vault) -> list[str]:
    """Every schedule declares the harness capabilities it needs, and what happens without.

    A schedule is the only file in the vendor-neutral ring allowed to name a concrete
    harness. Undeclared, that dependency is invisible until a run under a harness that
    lacks it silently produces an empty section — which is how a stale Crashlytics table
    comes to read as a fresh one.

    The `## Without` match is anchored to a heading: a step that merely *mentions*
    `## Without browser-control` in backticks must not satisfy the check.
    """
    SCHEDULES_DIR = vault.aios_dir / "schedules"
    issues: list[str] = []
    for md in sorted(SCHEDULES_DIR.glob("*.md")):
        rel = md.relative_to(vault.repo_root).as_posix()
        fm, body = parse_frontmatter(md.read_text(encoding="utf-8"))
        if "requires" not in fm:
            issues.append(f"[SCHED] {rel}: no `requires:` — declare `[]` if any harness can run it")
            continue
        for cap in fm["requires"]:
            if cap not in SCHEDULE_CAPS and not cap.startswith("mcp:"):
                issues.append(f"[SCHED] {rel}: unknown capability '{cap}'")
            elif not re.search(rf"^## Without {re.escape(cap)}\s*$", body, re.M):
                issues.append(f"[SCHED] {rel}: requires '{cap}' but has no `## Without {cap}` section")

    # `schedules.off` switches a schedule off without editing its file. A name with no
    # file, or a file that never reads the switch, is a routine that runs anyway.
    for name in (vault.config.get("schedules") or {}).get("off") or []:
        md = SCHEDULES_DIR / f"{name}.md"
        if not md.is_file():
            issues.append(f"[SCHED] schedules.off names '{name}' but no "
                          f"{md.relative_to(vault.repo_root).as_posix()} exists")
        elif not reads_the_off_switch(md.read_text(encoding="utf-8"), name):
            issues.append(f"[SCHED] {md.relative_to(vault.repo_root).as_posix()}: switched off in "
                          f"`schedules.off`, but its prompt never reads `schedules.off` — it runs anyway")
    return issues


def reads_the_off_switch(text: str, name: str) -> bool:
    """Whether a schedule's prompt stops when `schedules.off` lists it by name."""
    _, body = parse_frontmatter(text)
    return any("`schedules.off`" in line and f"`{name}`" in line for line in body.splitlines())


def render_invariants(vault: Vault) -> tuple[list[str], int]:
    issues = (check_skill_map(vault) + check_aios_paths(vault) + check_schedule_capabilities(vault)
              + check_agent_docs(vault))
    lines = ["## 5. aiOS invariants", ""]
    lines.append("Contracts the maps, schedules and skills assert about themselves. Tier 1 — the "
                 "librarian may write `aiOS/{maps,schedules,templates}/`. It may **not** write "
                 "`aiOS/tools/vault/` or `aiOS/runbooks/`; findings there are proposals only. "
                 "`[DOC]` and `[INFO] SPRAWL` are the writing-for-agents rules.")
    lines.append("")
    lines += bullets(issues, "All aiOS invariants hold.")
    lines.append("")
    return lines, len(issues)


def build(vault: Vault) -> tuple[str, str]:
    lint = load_script("vault-lint", vault)
    sync = load_script("wiki-sync", vault)
    cov = load_script("coverage-gap", vault, required=False)
    con = load_script("contradiction-check", vault)

    notes = vault.load_notes()
    today = datetime.date.today().isoformat()

    lint_lines, lint_counts = render_lint(lint, notes, vault)
    wiki_lines, wiki_counts = render_wiki(sync, vault)
    cov_lines, cov_total = render_coverage(cov, vault)
    con_lines, con_total = render_contradictions(con, vault)
    inv_lines, inv_total = render_invariants(vault)

    drift = sum(wiki_counts[k] for k in ("new", "changed", "deleted", "lost"))
    headline = (
        f"_As of **{today}** — {len(notes)} notes · "
        f"{lint_counts.get('FATAL', 0)} fatal · "
        f"{lint_counts.get('BROKEN', 0)} broken · "
        f"{drift} wiki drift · {cov_total} coverage gaps · "
        f"{con_total} contradictions · {inv_total} invariant breaks_"
    )

    head = [
        "---",
        "generated: true",
        f"generated_on: {today}",
        "tags: [vault-report, librarian, generated]",
        "---",
        "",
        "> [!warning] Generated file — do not edit by hand.",
        "> Sections 1-5 are compiled by `aiOS/tools/vault/vault-report.py`, "
        "which aggregates",
        "> `vault-lint`, `coverage-gap`, `contradiction-check` and `wiki-sync`. Section 6 is",
        "> written by the librarian agent. Every run rewrites the whole file — fix findings in",
        "> their owning note, never here.",
        "",
        "# Vault report",
        "",
        headline,
        "",
    ]
    tail = [
        "## 6. Proposals — librarian judgment",
        "",
        "<!-- LIBRARIAN:PROPOSALS -->",
        "",
        "_No proposals written this run._",
        "",
    ]

    body = "\n".join(head + lint_lines + wiki_lines + cov_lines
                     + con_lines + inv_lines + tail)
    summary = (
        f"{len(notes)} notes · {lint_counts.get('BROKEN', 0)} broken · {drift} wiki drift · "
        f"{cov_total} coverage · {con_total} contradictions · {inv_total} invariants"
    )
    return body, summary


def main(argv: list[str] | None = None, vault: Vault | None = None) -> int:
    vault = vault or Vault.default()
    ap = argparse.ArgumentParser(description="Aggregate the aiOS tools into vault-report.md.")
    ap.add_argument("--stdout", action="store_true", help="Print the report instead of writing it.")
    args = ap.parse_args(argv)

    try:
        body, summary = build(vault)
    except Exception as exc:  # a tool failing must not leave a half-written report
        print(f"✗ vault-report failed: {exc}", file=sys.stderr)
        return 1

    if args.stdout:
        print(body)
    else:
        REPORT = vault.root / "vault-report.md"
        REPORT.write_text(body, encoding="utf-8")
        print(f"✓ {REPORT.relative_to(vault.repo_root)} — {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
