"""The parsing and routing core: what an open item is, how the vault is scanned for
them, and which lane each one routes to."""
from __future__ import annotations

import datetime as dt
import functools
import hashlib
import re
import sys
from pathlib import Path, PurePosixPath

from aios.core.git import Git, GitError
from aios.vault.vault_lib import parse_frontmatter

CALLOUT_RE = re.compile(r"^\s*(?:>\s?)+")            # strip callout '>' prefixes
FENCE_RE = re.compile(r"^\s*(?:>\s?)*```")           # code-fence toggle
TASK_RE = re.compile(r"^\s*[-*]\s*\[( |x|X)\]\s*(.*)$")
FIELD_RE = re.compile(
    r"\[(status|due|raised|owner|assignee|completed|needs|after|blocked-by|step|title|flow|release)::\s*((?:\[\[[^\]]*\]\]|[^\]])*)\]")
# A template's `[assignee:: <who>]` nobody filled in: it names no one, so it reads as absent.
UNFILLED_RE = re.compile(r"^<.*>\??$")
# A value may hold a wikilink: `[blocked-by:: [[effort]]]` names an effort.
WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")
GLYPH_RE = re.compile(r"^(?:[✅\U0001F534⏳\U0001F4C5⚠️]\s*)+")
GLYPH = {"blocked": "🔴", "open": "⏳", "done": "✅"}
# An effort note's mark that its effort runs on its own branch: `[branch:: effort/<slug>]`.
BRANCH_RE = re.compile(r"\[branch::\s*([^\]\s]+)\s*\]")
# A person's approval of a `needs:: plan` item, on an indented line under it:
# `→ <date> approved: <person>`. Only a plan reads it; the build waits on it (#150).
APPROVAL_RE = re.compile(r"^\s+→\s*\S+\s+approved:\s*\**([\w.-]+)")
# Any dated line under an item, `→ <date> <what happened>`: its history, as the side
# panel's drawer lists it.
TRAIL_RE = re.compile(r"^\s+(→.*\S)\s*$")
# An item closed as scoped out: `→ <date> scoped out: …` under it (wayfinder's
# *Propagation*), read as the morning summary's `maps.py` reads it.
SCOPED_OUT_RE = re.compile(r"^→\s*\S+\s+scoped out\b[^:]*:")

# `agent` is a reserved literal, deliberately not configurable — the routing table names
# it directly, and a vault that could rename it would need every runbook reworded too.
AGENT = "agent"

# Sorts after every real ISO date, so undated items fall to the end of a due-ordered list.
NO_DUE = "9999-12-31"


class Item:
    __slots__ = ("desc", "status", "due", "raised", "owner", "assignee", "src",
                 "needs", "after", "step", "title", "blocked_by", "completed", "efforts",
                 "branch", "read_from", "away", "home", "approved", "trail", "flows", "release")

    def __init__(self, desc, status, due, raised, owner, src, assignee="",
                 needs="", after=(), step="", title="", blocked_by=(), completed="",
                 efforts=(), branch="", read_from="", away=False, home=None, approved="",
                 trail=(), flows=(), release=""):
        self.desc, self.status, self.due = desc, status, due
        self.raised, self.owner, self.src = raised, owner, src
        self.assignee = assignee
        # A fog question's shape (fog_question.md): what kind of work answers it, which
        # items must be done first (by id, repeatable), and which backbone step it holds.
        self.needs, self.after, self.step = needs, list(after), step
        self.title = title          # optional short label for the task flow
        # Tickets (`#NNNNN`, kept as digits) the item waits on. Where `after::` names an
        # item, this names a ticket; whether it has merged is a board read, so the queue
        # decides (`queue-select.py`), never `is_ready`. The task flow resolves it offline
        # against the vault item carrying the ticket (`flow.tickets_done`).
        self.blocked_by = list(blocked_by)
        self.completed = completed  # `completed::`, the date a done item was closed
        # Efforts the item waits on (`[blocked-by:: [[effort]]]`), as (basename, the
        # `status:` of that effort's note, or None when no note under efforts/ has the
        # name). Resolved at scan time, so every predicate stays a function of the items.
        self.efforts = list(efforts)
        # The effort branch the owning note is marked with (`[branch:: …]`) in the
        # checkout's copy, the ref its text was read from when that was not the checkout
        # ("" when it was), whether the note belongs to a branch the checkout does not
        # build on (so it is not this checkout's to write, even when the branch could not
        # be read), and its status as the checkout's copy reads (None when that copy lacks
        # the item). A waiter outside the effort sees `home`: the work it waits on is
        # reachable from its branch only once that copy reads done (`seen_by`).
        self.branch, self.read_from, self.away = branch, read_from, away
        self.home = status if home is None and not read_from else home
        # Who approved a plan, from the `→ <date> approved: <person>` line under it.
        self.approved = approved
        # The dated `→` lines under the item, in order, as written.
        self.trail = list(trail)
        # The recorded flows a ticket belongs to (`flow::`, repeatable), and the release point
        # that follows it (`release::`), as `build.plan` reads them.
        self.flows, self.release = list(flows), release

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


def assignee_for(email: str, people: dict[str, str]) -> str:
    """The handle [email] maps to in `assignees.people`; empty for someone unmapped."""
    wanted = email.strip().lower()
    for address, handle in people.items():
        if wanted and address.strip().lower() == wanted:
            return handle.strip().lower()
    return ""


# The vault's owner (`self_handle`, from `assignees.self`): holds blocked items no person
# is assigned to, and is whose lane the ledger table is computed as, so it reads the same
# whoever regenerates it.
# Whose `mine` lane this run computes (`me`). None means the owner's; `--lane`, `--claim`,
# `--dispatch` and the ledger run's claim sweep set it to the person at the keyboard (see
# assignee_for), so a colleague's digest, claims and dispatch are their own —
# unless `assignees.people` maps nobody, when the vault is one person's (cli `_me`).
def lane_of(it: Item, *, self_handle: str, me: str | None = None) -> str:
    """Which lane an item routes to: mine · agent · other · unrouted (· done).

    `blocked` routes to a person on purpose: unblocking is a human act, so a blocked
    item is its assignee's, or the owner's when the agent or nobody holds it. Absence is
    never read as `agent` — an agent must not infer it may start work nobody delegated.
    """
    me = self_handle if me is None else me
    if it.status == "done":
        return "done"
    who = it.assignee.strip().lower()
    if it.status == "blocked" and who in ("", AGENT):
        # With no owner configured (the seeded default) there is nobody to hand it to,
        # and `other` would hide it from every digest: it is owed a person, so unrouted.
        if not self_handle:
            return "unrouted"
        who = self_handle
    elif not who:
        return "unrouted"
    elif who == AGENT:
        return "agent"
    if me and who == me:
        return "mine"
    return "other"


def is_ripe(it: Item, today: dt.date, *, self_handle: str, me: str | None = None) -> bool:
    """Ripe = a disposition is owed today. Unrouted always is; otherwise due today or past.

    An undated item is deliberately never ripe — that is what keeps the session-start
    prompt short enough to answer instead of scroll past.
    """
    if lane_of(it, self_handle=self_handle, me=me) == "unrouted":
        return True
    if it.due_malformed():
        # A repair owed, not a quiet park — but never in the `other` lane, which stays
        # silent whatever is wrong with the item. It is not yours to fix.
        return lane_of(it, self_handle=self_handle, me=me) != "other"
    due = it.due_date()
    return due is not None and due <= today


def seen_by(waiter: Item, blocker: Item) -> str | None:
    """[blocker]'s status as [waiter]'s branch reads it.

    A blocker read from its effort branch is done for a waiter in the same effort at its
    merge there; for any other waiter only once the checkout's copy of its note reads
    done, which is when the effort's work is reachable from that waiter's branch.
    """
    if not blocker.read_from or (waiter.branch and waiter.branch == blocker.branch):
        return blocker.status
    return blocker.home


def scoped_out(it: Item) -> bool:
    """Closed as scoped out: done, with a `→ <date> scoped out: …` line under it."""
    return it.status == "done" and any(SCOPED_OUT_RE.match(t) for t in it.trail)


def is_plan(it: Item) -> bool:
    """`needs:: plan`, in any case."""
    return it.needs.strip().lower() == "plan"


def approved(it: Item) -> bool:
    """A plan counts as done for its build only once a person approved it: `agent`
    writes plans and never approves one. Every other type needs no approval."""
    return not is_plan(it) or (bool(it.approved) and it.approved.lower() != AGENT)


def blockers_done(it: Item, items) -> bool:
    """Every `after::` names an item that is done, and a plan approved by a person. A
    dangling id is not done."""
    if not it.after:
        return True
    by_id = {item_id(i.desc): i for i in items}
    return all(ref in by_id and seen_by(it, by_id[ref]) == "done" and approved(by_id[ref])
               for ref in it.after)


def unapproved_plans(items) -> list[Item]:
    """Every plan marked done without a person's approval line: its builds stay held,
    so the ledger names it."""
    return [it for it in items if it.status == "done" and not approved(it)]


def efforts_done(it: Item) -> bool:
    """Every effort the item waits on has shipped (`status: shipped` in its note).

    Not "no open items left": between an effort's last grill and its handoff it has
    none, and the waiting story would reach the queue before anything was built.
    """
    return all(status == "shipped" for _, status in it.efforts)


def unknown_efforts(items) -> list[tuple[Item, str]]:
    """Every `[blocked-by:: [[name]]]` on an open item that names no effort note, as
    (the item, the name). It holds the item, like a dangling `after::`."""
    return [(it, name) for it in items if it.status != "done"
            for name, status in it.efforts if status is None]


def is_ready(it: Item, today: dt.date, items) -> bool:
    """Agent lane: may the queue pick this up now?

    Deliberately *not* is_ripe(). For a human, an undated item is not ripe — nagging
    about it every session is what turns the prompt into wallpaper. For the queue an
    undated item is ready immediately; what parks it is a future `due::`, because that
    is the ask-again date for every lane, not only the human's. Without this, a
    re-check deliberately deferred to next week is executed the day it is written.

    The two predicates disagree in *opposite* directions on an unreadable `due::`, and
    both deliberately: the human is shown it so the typo gets fixed, the queue refuses
    it so a slip of the keyboard can never be what authorises unattended work.

    [items] is required, not defaulted: an item waits on its `after::` blockers, and an
    empty default would read every blocker as satisfied.
    """
    if it.due_malformed():
        return False
    if not blockers_done(it, items) or not efforts_done(it):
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
# does not already carry. Parsing the `Tracked as [#NNNNN](url)` convention that already
# exists adds no syntax at all.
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


# A bare path counts too, but only under a known top-level repo folder (`path_roots`):
# items are typed straight into Obsidian, and a gate that needs backticks is one plain
# text slips past. Anchoring on the folder keeps prose like `and/or` or `index.md` out.
@functools.lru_cache(maxsize=None)
def bare_path_re(roots: tuple[str, ...]) -> re.Pattern | None:
    """The pattern for a bare path under one of [roots]; None when there are none."""
    if not roots:
        return None
    folders = "|".join(re.escape(r) for r in sorted(set(roots), key=len, reverse=True))
    return re.compile(rf"(?<![\w`/.-])((?:{folders})/[A-Za-z0-9._*/-]+)")


def path_roots(vault) -> tuple[str, ...]:
    """The top-level repo folders a bare path in an item may start with.

    The vault's own (its directory, or `vault` and `wiki` when it is the repo root), the
    aiOS directory, `.claude`, and whatever `pathRoots` adds for the project's code — the
    framework cannot know where a project keeps its source, so it only reads what it is
    told.
    """
    def top(path: Path) -> list[str]:
        try:
            return list(path.relative_to(vault.repo_root).parts[:1])
        except ValueError:
            return []           # outside the repo: no repo-relative path starts there

    own = (top(vault.source) + top(vault.wiki) if vault.config["vaultAtRepoRoot"]
           else top(vault.root))
    extra = [str(r).strip("/") for r in vault.config.get("pathRoots") or []]
    return tuple(dict.fromkeys(r for r in [*own, *top(vault.aios_dir), ".claude", *extra] if r))


def ticket_of(desc: str) -> str:
    m = TICKET_RE.search(desc)
    return m.group(1) if m else ""


# A path named only as behaviour or a condition is not a deliverable: "accept test paths
# under `.claude/hooks/tests`" is something the tool must do, "once `launcher.py` is
# rebuilt" a condition, "Leave `.github/**` alone" an instruction not to touch it,
# "a test under `x` is refused" an observation. Reading them as deliverables once refused
# an item as a denied deliverable. `under` alone is NOT a marker: "Add a test under `x`"
# edits `x`, and dropping it would let the queue start an item the guard then refuses,
# every run. So the markers are narrow phrases, and an unknown phrasing still counts as a
# path, which is the safe side of the comment above PATHISH. Add one with the item that
# needs it.
MENTION_BEFORE = re.compile(
    r"(?:\bonce|\bleave|\brefus(?:e|es|ed)|\brows?"
    # `accept … under` reaches at most two words ("accept test paths under `x`"). A cap by
    # word count, not a list of clause-break words: that list is open-ended.
    r"|\baccepts?\s+(?:[\w'-]+\s+){0,2}under)\s+(?:(?:the|a|an)\s+)?$",
    re.IGNORECASE)
MENTION_AFTER = re.compile(r"\s*(?:is|are|was|were)\s+refused\b", re.IGNORECASE)


def _mentioned(desc: str, start: int, end: int) -> bool:
    return (MENTION_BEFORE.search(desc, 0, start) is not None
            or MENTION_AFTER.match(desc, end) is not None)


def paths_in(desc: str, roots: tuple[str, ...] = ()) -> list[str]:
    """Repo-relative paths the item's description names as deliverables, in order,
    de-duplicated. A path only mentioned (see `MENTION_BEFORE`) is left out.

    Backticked paths are read whatever folder they start with; a bare one only under
    [roots] (`path_roots`), and not at all when there are none."""
    out: list[str] = []
    for m in BACKTICKED.finditer(desc):
        t = m.group(1).strip().rstrip(",;:.")
        if (PATHISH.match(t) and ("/" in t or "." in t) and t not in out
                and not _mentioned(desc, m.start(), m.end())):
            out.append(t)
    bare = bare_path_re(tuple(roots))
    if bare is None:
        return out
    # Same-length blanks keep each bare match's offset in `desc`.
    blanked = BACKTICKED.sub(lambda m: " " * len(m.group()), desc)
    for m in bare.finditer(blanked):
        t = m.group(1).rstrip(",;:.")
        if t not in out and not _mentioned(desc, m.start(1), m.end(1)):
            out.append(t)
    return out


def clean_desc(text: str) -> str:
    text = FIELD_RE.sub("", text)
    text = GLYPH_RE.sub("", text)
    text = re.sub(r"\s{2,}", " ", text).strip(" .")
    return text


def blockers(pairs) -> list[str]:
    """The tickets every `blocked-by::` names, as digits: `#12, #34` is two.

    A value is read only when every token is a clean `#NNNNN` (or `NNNNN`, four or more
    digits). Anything else keeps the raw value as a blocker beside the tickets that did read,
    and since no board knows it, the queue reports it as *state unknown* and holds the item.
    A lenient reader lost a ticket in a new way on each review (a spaced range, a link, a
    thousands separator, a typo), and every loss released an item the author meant to hold.
    """
    found: list[str] = []
    for key, value in pairs:
        if key == "blocked-by":
            value = WIKILINK_RE.sub(" ", value)     # an effort, read by effort_blockers
            if not value.strip():
                continue
            tokens = [t for t in re.split(r"[\s,;]+", value.strip()) if t]
            clean = [t for t in tokens if re.fullmatch(r"#?\d{4,}", t)]
            found.extend(t.lstrip("#") for t in clean)
            if len(clean) != len(tokens) or not tokens:
                if value.strip():
                    found.append(value.strip())
    return found


def effort_blockers(pairs) -> list[str]:
    """The efforts every `blocked-by::` names as `[[basename]]`, in order."""
    return [m.group(1).strip() for key, value in pairs if key == "blocked-by"
            for m in WIKILINK_RE.finditer(value)]


def effort_statuses(notes) -> dict[str, str]:
    """Each effort note's basename → its frontmatter `status:` ("" when it has none).
    Only notes under `efforts/` count: a concept note sharing the name is no effort."""
    out: dict[str, str] = {}
    for rel, text in notes:
        if rel.startswith("efforts/"):
            status = parse_frontmatter(text)[0].get("status") or ""
            out[PurePosixPath(rel).stem] = str(status).strip().lower()
    return out


def item_id(desc: str) -> str:
    """An item's address: the first 8 hex of `sha256` over its lowercased description.

    `clean_desc` has already stripped every inline field, so re-dating, re-routing or
    appending a deferral reason leave the id identical; only a reword orphans a claim.
    The two failure directions are asymmetric and this picks the safe one: a drifted
    key surfaces the item again, which is today's behaviour, while a collision would
    silently suppress one. Eight hex over a few dozen items makes the second
    effectively impossible.
    """
    return hashlib.sha256(desc.lower().encode('utf-8')).hexdigest()[:8]


def dangling_after(items) -> list[tuple[Item, str]]:
    """Every `after::` that names no item, as (the waiting item, the missing id).

    An id is the hash of a description, so rewording the blocker orphans the edge. A
    dangling edge must refuse rather than pass: read as satisfied, it would release work
    whose blocker is still open under its new wording.
    """
    known = {item_id(it.desc) for it in items}
    return [(it, ref) for it in items for ref in it.after if ref not in known]


def untethered_stories(items) -> list[tuple[Item, list[str]]]:
    """Open ticketed items of a wayfinder effort the task flow cannot place, with the
    fields they lack.

    A story handed off from an effort draws untyped (`needs::`), clipped (`title::`) and,
    with no `after::` or `blocked-by::`, as a root dotted from the origin — as if no
    decision came before it. Nothing else fails on that, so the ledger says it. A
    wayfinder effort is one where some item carries `needs::`; an effort that never drew
    a task flow has nothing to place its tickets in.
    """
    wayfinding = {it.owner for it in items if it.needs}
    out = []
    for it in items:
        if (it.status != "open" or it.owner not in wayfinding or not it.src.startswith("efforts/")
                or not ticket_of(it.desc)):
            continue
        missing = [f for f, ok in (("needs::", it.needs), ("title::", it.title),
                                   ("after:: or blocked-by::", it.after or it.blocked_by)) if not ok]
        if missing:
            out.append((it, missing))
    return out


def notes_at(source: Path, ref: str) -> list[tuple[str, str]]:
    """(vault-relative path, text) of every note as committed at `ref`.

    Raises `GitError` when git does not know the ref: an empty vault would read as
    nothing being due.
    """
    git = Git(source)
    # Run inside the vault, ls-tree lists only the vault, with paths relative to it.
    listing = git.run("ls-tree", "-r", "-z", ref)
    blobs = []
    for entry in filter(None, listing.split("\0")):
        meta, rel = entry.split("\t", 1)
        if rel.endswith(".md") and meta.split()[1] == "blob":
            blobs.append((rel, meta.split()[2]))
    blobs.sort(key=lambda b: PurePosixPath(b[0]))  # the order rglob gives the disk scan
    return [(rel, git.run("cat-file", "blob", oid)) for rel, oid in blobs]


def branch_of(rel: str, text: str) -> str:
    """The effort branch an effort note is marked with, or "".

    Only a note under `efforts/` is marked, and only by a marker outside code: a note that
    writes about `[branch:: …]` in backticks or a fence runs on no branch.
    """
    if not rel.startswith("efforts/"):
        return ""
    in_fence = False
    for line in text.splitlines():
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        m = None if in_fence else BRANCH_RE.search(BACKTICKED.sub("", line))
        if m:
            return m.group(1)
    return ""


def builds_on(git: Git, at: str, tip: str, base: str | None) -> bool:
    """Does the checkout or ref [at] build on the effort branch at [tip]?

    Yes when they share a commit the base branch lacks: a ticket branch cut from the
    effort still builds on it after the effort moved on. Without a base, only when it
    carries the whole effort.

    An effort with no commit of its own shares only base commits, so nothing builds on
    it: git cannot tell its ticket branches from any branch of the base. An effort
    branch therefore starts with a commit of its own, an empty one if need be (#140), made
    before its first push: a branch that takes only pull requests refuses it later (#146).
    """
    if base and git.try_run("rev-parse", "--verify", "--quiet", f"{base}^{{commit}}"):
        fork = git.try_run("merge-base", at, tip)
        return bool(fork) and not _is_ancestor(git, fork, base)
    return _is_ancestor(git, tip, at)


def _is_ancestor(git: Git, older: str, newer: str) -> bool:
    try:
        git.run("merge-base", "--is-ancestor", older, newer)
    except GitError:
        return False
    return True


def branch_tip(git: Git, branch: str, pushed: bool = False) -> str:
    """The ref to read [branch] at: the remote one, unless the local one is ahead of it
    (commits not pushed yet) or is all git knows; "" when git knows neither. [pushed]
    reads only the remote one."""
    known = [r for r in (f"origin/{branch}", *([] if pushed else [branch]))
             if git.try_run("rev-parse", "--verify", "--quiet", f"{r}^{{commit}}")]
    if len(known) == 2 and _is_ancestor(git, known[0], known[1]):
        return branch
    return known[0] if known else ""


def from_branches(notes: list[tuple[str, str]], source: Path, at: str, base: str | None,
                  pushed: bool = False
                  ) -> tuple[list[tuple[str, str]], dict[str, tuple[str, str, bool]]]:
    """[notes] with each marked note's text taken from its effort branch, unless [at]
    builds on that branch; and each marked note's (branch, ref read from, away).

    The marker is the checkout's: the branch copy may have dropped it at the effort's
    end, or not have taken it in yet. A note whose branch git does not know, or that
    is missing on it, keeps the checkout's copy, said on stderr; it is still away, so no
    writer here touches it.
    """
    git, out, marks = Git(source), [], {}
    for rel, text in notes:
        branch = branch_of(rel, text)
        if branch:
            tip = branch_tip(git, branch, pushed)
            read, away = "", not (tip and builds_on(git, at, tip, base))
            if not tip:
                print(f"open-items: {rel} is marked {branch}, which git does not know; "
                      "read from the checkout", file=sys.stderr)
            elif away:
                try:
                    text, read = git.run("show", f"{tip}:./{rel}"), tip
                except GitError:
                    print(f"open-items: {rel} is missing on {tip}; read from the checkout",
                          file=sys.stderr)
            if tip and base and _is_ancestor(git, tip, base):
                # A fresh effort and one merged into the base look alike: both tips are
                # base commits (#148). So the warning names both cases.
                print(f"open-items: {rel} is marked {branch}, but {branch} has no commit of "
                      f"its own, so its ticket branches read the note from it. If the effort "
                      f"is new, give its branch a commit before its first push: git commit "
                      f"--allow-empty -m 'start {branch}'. A pushed branch gets one with the "
                      f"first ticket pull request merged into it; ticket branches cut before "
                      f"that read their own copy once rebased onto it. If the effort has "
                      f"merged into the base, remove its [branch::] marker from {rel}",
                      file=sys.stderr)
            marks[rel] = (branch, read, away)
        out.append((rel, text))
    return out, marks


def scan(today: dt.date, source: Path, ref: str | None = None,
         base: str | None = None, pushed: bool = False) -> list[Item]:
    """Every open item in the vault — the working tree, or as committed at `ref`.

    A note marked with its effort branch is read from that branch, unless the checkout
    or `ref` builds on it (`from_branches`); [base] is the branch efforts merge into.
    [pushed] leaves out what a local effort branch has not pushed.
    """
    if ref:
        notes = notes_at(source, ref)
    else:
        notes = [(f.relative_to(source).as_posix(), f.read_text(encoding="utf-8"))
                 for f in sorted(source.rglob("*.md"))]
    if not any(branch_of(rel, text) for rel, text in notes):
        return scan_notes(notes)
    read, marks = from_branches(notes, source, ref or "HEAD", base, pushed)
    items = scan_notes(read, marks)
    home = {(i.src, i.desc.lower()): i.status
            for i in scan_notes([n for n in notes if marks.get(n[0], ("", ""))[1]])}
    for i in items:
        if i.read_from:
            i.home = home.get((i.src, i.desc.lower()))
    return items


def scan_notes(notes: list[tuple[str, str]],
               marks: dict[str, tuple[str, str, bool]] | None = None) -> list[Item]:
    """Every open item in `notes`, given as (vault-relative path, text) pairs; [marks]
    gives a marked note's (branch, ref read from, away), as `from_branches` found them."""
    found: list[Item] = []
    statuses = effort_statuses(notes)
    marks = marks or {}
    for rel, text in notes:
        owner, _ = owner_of(rel)
        branch, read_from, away = marks.get(rel) or (branch_of(rel, text), "", False)
        in_fence = False
        last = None                            # the item an indented `→` line belongs to
        for line in text.splitlines():
            if FENCE_RE.match(line):
                in_fence = not in_fence
                last = None
                continue
            if in_fence:
                continue                       # ignore code examples
            line = CALLOUT_RE.sub("", line)    # unwrap callout items
            m = TASK_RE.match(line)
            if not m:
                approval = APPROVAL_RE.match(line)
                if approval and last is not None:
                    last.approved = approval.group(1)
                trail = TRAIL_RE.match(line)
                if trail and last is not None:
                    last.trail.append(trail.group(1))
                elif not line.strip() or not line[0].isspace():
                    last = None                # a blank or unindented line ends the item
                continue
            last = None
            pairs = FIELD_RE.findall(line)
            fields = {k: v.strip() for k, v in pairs}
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
                assignee=UNFILLED_RE.sub("", fields.get("assignee") or ""),
                src=rel,
                needs=fields.get("needs") or "",
                after=[v.strip() for k, v in pairs if k == "after"],  # repeats; the dict keeps one
                step=fields.get("step") or "",
                title=fields.get("title") or "",
                blocked_by=blockers(pairs),
                completed=fields.get("completed") or "",
                efforts=[(n, statuses.get(n)) for n in effort_blockers(pairs)],
                branch=branch,
                read_from=read_from,
                away=away,
                flows=[" ".join(v.split()) for k, v in pairs if k == "flow" and v.strip()],
                release=fields.get("release") or "",
            ))
            last = found[-1]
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


def sort_key(it: Item, today: dt.date, *, self_handle: str, me: str | None = None):
    """The one ordering rule, used by every view: blocked-and-ripe → overdue → due
    soonest → oldest `raised::`. Declared priority stays deliberately out of the schema,
    so this derivation is the only thing that says what to look at first."""
    age = it.age(today)
    return (
        1 if it.status == "done" else 0,          # done last, when shown at all
        0 if (it.status == "blocked"
              and is_ripe(it, today, self_handle=self_handle, me=me)) else 1,
        it.due or NO_DUE,
        -(age if age is not None else -1),
    )


def why_ripe(it: Item, today: dt.date, *, self_handle: str, me: str | None = None) -> str:
    """The one-line reason a disposition is owed — what you answer against."""
    if lane_of(it, self_handle=self_handle, me=me) == "unrouted":
        if it.status != "blocked":
            return "unrouted — needs an assignee"
        # Blocked with nobody to hand it to: say so, and keep the date it is late against.
        when = _due_text(it, today)
        return "blocked, no owner configured" + (f" — {when}" if when else "")
    return _due_text(it, today)


def _due_text(it: Item, today: dt.date) -> str:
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


def lane_items(items, lane: str, today: dt.date, show_all: bool, *, self_handle: str,
               me: str | None = None):
    """Items in one lane, in derived order. Without --all, only the ripe ones."""
    who = {"self_handle": self_handle, "me": me}
    picked = [i for i in items if lane_of(i, **who) == lane]
    if not show_all:
        if lane == "agent":
            picked = [i for i in picked if is_ready(i, today, items)]
        else:
            picked = [i for i in picked if is_ripe(i, today, **who)]
    picked.sort(key=lambda i: sort_key(i, today, **who))
    return picked


def malformed_due_items(items):
    """Items whose `due::` is present but unreadable, in any lane.

    Reported across lanes rather than inside one, because an unreadable date makes an
    item fall out of *both*: the agent lane draws on is_ready, which now refuses it, and
    the human lane only ever shows `mine` and `unrouted`. Without this it would be
    refused by the queue and invisible to everyone — the quietest possible failure.
    """
    return [i for i in items if i.status != "done" and i.due_malformed()]
