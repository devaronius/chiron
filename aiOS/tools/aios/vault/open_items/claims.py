"""Claims: this machine's same-day markers that a session has taken an item."""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

from aios.core.git import Git
from aios.vault.open_items.items import item_id, lane_of


def _git(args: list[str]) -> str:
    return Git(None).try_run(*args, timeout=10)


def claims_dir() -> Path:
    """Where this machine's claims live — beside the handoffs, never committed.

    Derived from the **main** checkout's path (as a session-handoff tool would find its
    handoffs, where a project has one): every agent session may run in its own worktree, and a folder
    named after the worktree is one no sibling thread ever looks in.
    `--git-common-dir` is what points at the main repository from inside one.
    """
    common = _git(["rev-parse", "--path-format=absolute", "--git-common-dir"])
    slug = re.sub(r"[^A-Za-z0-9]", "-", str(Path(common).parent))

    return Path.home() / ".claude" / "projects" / slug / "claims"


def read_claims(today: dt.date) -> dict[str, str]:
    """Item id → the branch of the session holding it. Same-day claims only.

    Never raises. This runs under the SessionStart hook, whose one defining property
    is that it always exits 0 — a corrupt claim file must cost a suppression, never a
    session. The directory being absent is the ordinary first-run state, not an error.
    """
    held: dict[str, str] = {}
    directory = claims_dir()
    if not directory.is_dir():
        return held
    stamp = today.isoformat()
    for f in sorted(directory.glob("*.json")):
        try:
            claim = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(claim, dict) and claim.get("claimed_on") == stamp:
            held[f.stem] = str(claim.get("branch", ""))

    return held


def write_claim(item_key: str, desc: str, branch: str, today: dt.date) -> Path:
    """Record that this session has taken the item.

    The branch, not the worktree directory: worktree names are opaque
    (`t3code-036c4c58`), branch names are legible, and the branch is what the digest
    shows. `desc` rides along so a stray claim can be read by a human.
    """
    directory = claims_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{item_key}.json"
    path.write_text(json.dumps({
        "id": item_key, "desc": desc, "branch": branch,
        "claimed_on": today.isoformat(),
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    return path


def release_claims(items, today: dt.date, *, self_handle: str) -> list[str]:
    """Drop every claim that no longer holds anything. Returns the ids dropped.

    Two reasons to drop: the item has left the human lane — closed, reassigned, done —
    or the claim is not today's. A deferral is deliberately *not* one: it leaves the
    item open, and the claim expires tonight anyway.

    Sweeping rather than ignoring the expired ones, because `read_claims` already
    ignores them and a directory nothing ever deletes from grows forever.
    """
    directory = claims_dir()
    if not directory.is_dir():
        return []

    live = {item_id(i.desc) for i in items
            if lane_of(i, self_handle=self_handle) in ("mine", "unrouted")}
    stamp = today.isoformat()
    dropped: list[str] = []
    for f in sorted(directory.glob("*.json")):
        try:
            claim = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            claim = None
        current = isinstance(claim, dict) and claim.get("claimed_on") == stamp
        if current and f.stem in live:
            continue
        try:
            f.unlink()
        except OSError:
            continue
        dropped.append(f.stem)

    return dropped


def claim(items, key: str, today: dt.date, out=print, *, self_handle: str,
          me: str | None = None) -> int:
    """Take an item for this session. Exit 0 on success, 1 on a refusal.

    Refusing loudly rather than writing the claim anyway: a claim naming no item
    suppresses nothing, so the mistake would surface only as the same question being
    asked again tomorrow — by which time nobody connects the two.
    """
    match = next((i for i in items if item_id(i.desc) == key), None)
    if match is None:
        out(f"No open item has id {key}. Run --lane to see the ids.")

        return 1
    lane = lane_of(match, self_handle=self_handle, me=me)
    if lane not in ("mine", "unrouted"):
        out(f"{key} is in the {lane} lane. A claim only withholds a question from "
            f"the human digest, so it is for the human lanes alone.")

        return 1

    branch = _git(["rev-parse", "--abbrev-ref", "HEAD"]) or "(detached)"
    write_claim(key, match.desc, branch, today)
    out(f"claimed {key} on {branch} — held until end of day, or until the next "
        f"ledger run finds the item no longer open.")

    return 0


def release(key: str, today: dt.date, out=print) -> int:
    """Hand an item back early. Exit 0 if a claim was dropped, 1 if none was held.

    Releases the claim whoever made it, and **names the branch that held it**. The
    realistic use is clearing a claim whose session is gone, which is by definition
    another branch's — refusing that would refuse the case the command exists for.
    Naming the holder is what keeps taking a live session's claim visible rather than
    silent, which is as far as an advisory marker should go.

    The item is not touched. A claim answers no question, so dropping one cannot
    either; the disposition the project's instruction file asks for is still owed
    afterwards.
    """
    path = claims_dir() / f"{key}.json"
    try:
        held = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        held = None
    if not isinstance(held, dict):
        # An unreadable file still holds the id, so it is still dropped — but the
        # branch is unknown and saying so beats inventing one.
        if not path.exists():
            out(f"No claim on {key} is held here. Run --lane --all to see what is.")

            return 1
        held = {}
    path.unlink()
    where = held.get("branch") or "an unreadable claim"
    out(f"released {key}, held on {where}. The item is back in the digest and still "
        f"owes a disposition.")

    return 0
