"""Items — the parsing and routing core: Item, scan, lanes, ripeness and order."""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from aios.vault import vault_lib as V

# Layout comes from vault_lib — one definition of where the vault is, so a move like
# aiOS/ going to the repo root is a one-file change rather than a hunt.
VAULT_DIR = V.VAULT_DIR
SOURCE_DIR = V.SOURCE_DIR

CALLOUT_RE = re.compile(r"^\s*(?:>\s?)+")            # strip callout '>' prefixes
FENCE_RE = re.compile(r"^\s*(?:>\s?)*```")           # code-fence toggle
TASK_RE = re.compile(r"^\s*[-*]\s*\[( |x|X)\]\s*(.*)$")
FIELD_RE = re.compile(r"\[(status|due|raised|owner|assignee|completed)::\s*([^\]]*)\]")
GLYPH_RE = re.compile(r"^(?:[✅\U0001F534⏳\U0001F4C5⚠️]\s*)+")
GLYPH = {"blocked": "🔴", "open": "⏳", "done": "✅"}

# `agent` is a reserved literal, deliberately not configurable — the routing table names
# it directly, and a vault that could rename it would need every runbook reworded too.
AGENT = "agent"
SELF = str(V.CONFIG["assignees"].get("self", "")).strip().lower()

# Sorts after every real ISO date, so undated items fall to the end of a due-ordered list.
NO_DUE = "9999-12-31"


class Item:
    __slots__ = ("desc", "status", "due", "raised", "owner", "assignee", "src")

    def __init__(self, desc, status, due, raised, owner, src, assignee=""):
        self.desc, self.status, self.due = desc, status, due
        self.raised, self.owner, self.src = raised, owner, src
        self.assignee = assignee

    def age(self, today: dt.date):
        if not self.raised:
            return None
        try:
            return (today - dt.date.fromisoformat(self.raised)).days
        except ValueError:
            return None

    def due_date(self):
        try:
            return dt.date.fromisoformat(self.due) if self.due else None
        except ValueError:
            return None            # a malformed date is treated as no date, not a crash

    def due_malformed(self) -> bool:
        """A `due::` that is present but unreadable — a typo, not an absent date.

        The two must stay distinguishable, because `due_date()` collapses them to None
        and the queue reads None as *ready now*. `[due:: 2026-10-32]` is a plausible
        slip, and without this it makes the queue run today the item somebody
        deliberately deferred to next week — walking straight around the regression
        test that parks a future-dated agent item.
        """
        if not self.due:
            return False
        try:
            dt.date.fromisoformat(self.due)
        except ValueError:
            return True
        return False


def lane_of(it: Item) -> str:
    """Which lane an item routes to: mine · agent · other · unrouted (· done).

    `blocked` outranks the assignee on purpose: unblocking is a human act, so a blocked
    item is the human's to act on whoever it is assigned to. Absence is never read as
    `agent` — an agent must not infer it may start work nobody delegated.
    """
    if it.status == "done":
        return "done"
    if it.status == "blocked":
        return "mine"
    who = it.assignee.strip().lower()
    if not who:
        return "unrouted"
    if who == AGENT:
        return "agent"
    if SELF and who == SELF:
        return "mine"
    return "other"


def is_ripe(it: Item, today: dt.date) -> bool:
    """Ripe = a disposition is owed today. Unrouted always is; otherwise due today or past.

    An undated item is deliberately never ripe — that is what keeps the session-start
    prompt short enough to answer instead of scroll past.
    """
    if lane_of(it) == "unrouted":
        return True
    if it.due_malformed():
        # A repair owed, not a quiet park — but never in the `other` lane, which stays
        # silent whatever is wrong with the item. It is not yours to fix.
        return lane_of(it) != "other"
    due = it.due_date()
    return due is not None and due <= today


def is_ready(it: Item, today: dt.date) -> bool:
    """Agent lane: may the queue pick this up now?

    Deliberately *not* is_ripe(). For a human, an undated item is not ripe — nagging
    about it every session is what turns the prompt into wallpaper. For the queue an
    undated item is ready immediately; what parks it is a future `due::`, because that
    is the ask-again date for every lane, not only the human's. Without this, a
    re-check deliberately deferred to next week is executed the day it is written.

    The two predicates disagree in *opposite* directions on an unreadable `due::`, and
    both deliberately: the human is shown it so the typo gets fixed, the queue refuses
    it so a slip of the keyboard can never be what authorises unattended work.
    """
    if it.due_malformed():
        return False
    due = it.due_date()
    return due is None or due <= today


def is_view(rel_path: str) -> bool:
    """A time-boxed calendar note mentions items that belong somewhere else.

    Days, briefings, meetings and sprints are views. `calendar/research/` is not:
    a research note is the durable origin of the items it raises, and nothing
    else carries them until they are distilled into an atlas note.
    """
    parts = Path(rel_path).parts
    return "calendar" in parts and "research" not in parts


def owner_of(rel_path: str) -> tuple[str, bool]:
    """(owner label, is_view). Views are printed unlinked and lose a dedupe tie."""
    p = Path(rel_path)
    if is_view(rel_path):
        return f"day:{p.stem}", True
    return p.stem, False


# Derived from the description, never new inline fields. open_item.md rules a `ticket::`
# field out: the mapping is one line of prose and a field buys nothing the description
# does not already carry. (It used to be justified by this file being chiron-vendored
# and liable to upgrade conflicts — `aiOS/` forked and is no longer installer-managed,
# so that cost is gone and the rule rests on the field being unnecessary.) Parsing the
# `Tracked as [#NNNNN](url)` convention that already exists adds no syntax at all.
#
# They exist because the agent queue's three eligibility gates — a code item needs a
# ticket, a denied deliverable is not eligible, code items are capped — were all stated
# as rules for the agent to apply by reading prose about its own job. The first
# supervised run (2026-10-02) found nothing in `--json` to apply them to. That is the
# same shape as the failure which put the denylist pre-check in the schedule: two items
# were picked up, worked, refused at the guard and handed back, every run, unnoticed.
TICKET_RE = re.compile(r"Tracked as \[#(\d+)\]")
BACKTICKED = re.compile(r"`([^`\n]+)`")
# Conservative on purpose, and conservative in the safe direction: a token that is not a
# path costs a denylist lookup that misses, while a path that is not recognised costs
# the pre-check. Rejects `_intlSystemNotBuilt` (no dot, no slash) and `'…'.t(`
# (characters a path cannot hold).
PATHISH = re.compile(r"^[A-Za-z0-9._*/-]+$")


def ticket_of(desc: str) -> str:
    m = TICKET_RE.search(desc)
    return m.group(1) if m else ""


def paths_in(desc: str) -> list[str]:
    """Repo-relative paths the item's description names, in order, de-duplicated."""
    out: list[str] = []
    for token in BACKTICKED.findall(desc):
        t = token.strip().rstrip(",;:.")
        if PATHISH.match(t) and ("/" in t or "." in t) and t not in out:
            out.append(t)
    return out


def clean_desc(text: str) -> str:
    text = FIELD_RE.sub("", text)
    text = GLYPH_RE.sub("", text)
    text = re.sub(r"\s{2,}", " ", text).strip(" .")
    return text


def scan(today: dt.date) -> list[Item]:
    found: list[Item] = []
    for f in sorted(SOURCE_DIR.rglob("*.md")):
        rel = f.relative_to(SOURCE_DIR).as_posix()
        owner, _ = owner_of(rel)
        in_fence = False
        for line in f.read_text(encoding="utf-8").splitlines():
            if FENCE_RE.match(line):
                in_fence = not in_fence
                continue
            if in_fence:
                continue                       # ignore code examples
            line = CALLOUT_RE.sub("", line)    # unwrap callout items
            m = TASK_RE.match(line)
            if not m:
                continue
            fields = {k: v.strip() for k, v in FIELD_RE.findall(line)}
            if "status" not in fields:
                continue
            status = fields["status"].lower()
            if m.group(1).lower() == "x" and status != "done":
                status = "done"  # checked box wins
            found.append(Item(
                desc=clean_desc(m.group(2)),
                status=status,
                due=fields.get("due") or "",
                raised=fields.get("raised") or "",
                owner=fields.get("owner") or owner,
                assignee=fields.get("assignee") or "",
                src=rel,
            ))
    return dedupe(found)


def dedupe(items: list[Item]) -> list[Item]:
    """Same description in several notes → keep the one with a real owner."""
    best: dict[str, Item] = {}
    for it in items:
        key = it.desc.lower()
        cur = best.get(key)
        if cur is None:
            best[key] = it
            continue
        if is_view(cur.src) and not is_view(it.src):
            best[key] = it  # prefer the owning note over a view
    return list(best.values())


def sort_key(it: Item, today: dt.date):
    """The one ordering rule, used by every view: blocked-and-ripe → overdue → due
    soonest → oldest `raised::`. Declared priority stays deliberately out of the schema,
    so this derivation is the only thing that says what to look at first."""
    age = it.age(today)
    return (
        1 if it.status == "done" else 0,          # done last, when shown at all
        0 if (it.status == "blocked" and is_ripe(it, today)) else 1,
        it.due or NO_DUE,
        -(age if age is not None else -1),
    )


def why_ripe(it: Item, today: dt.date) -> str:
    """The one-line reason a disposition is owed — what you answer against."""
    if lane_of(it) == "unrouted":
        return "unrouted — needs an assignee"
    if it.due_malformed():
        return f"unreadable due date (`{it.due}`) — fix it"
    due = it.due_date()
    if due is None:
        return ""
    days = (today - due).days
    if days > 0:
        return f"overdue {days}d (due {it.due})"
    if days == 0:
        return f"due today ({it.due})"
    return f"due in {-days}d ({it.due})"


def lane_items(items, lane: str, today: dt.date, show_all: bool):
    """Items in one lane, in derived order. Without --all, only the ripe ones."""
    picked = [i for i in items if lane_of(i) == lane]
    if not show_all:
        ready = is_ready if lane == "agent" else is_ripe
        picked = [i for i in picked if ready(i, today)]
    picked.sort(key=lambda i: sort_key(i, today))
    return picked


def malformed_due_items(items):
    """Items whose `due::` is present but unreadable, in any lane.

    Reported across lanes rather than inside one, because an unreadable date makes an
    item fall out of *both*: the agent lane draws on is_ready, which now refuses it, and
    the human lane only ever shows `mine` and `unrouted`. Without this it would be
    refused by the queue and invisible to everyone — the quietest possible failure.
    """
    return [i for i in items if i.status != "done" and i.due_malformed()]
