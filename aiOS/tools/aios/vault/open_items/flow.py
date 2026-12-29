"""Wayfinder's view of one effort: its frontier, backbone coverage and task flow."""
from __future__ import annotations

import datetime as dt
import html
import http.server
import json
import re
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from aios.vault.open_items import graph, layout
from aios.vault.open_items.claims import claims_dir, read_claims
from aios.vault.open_items.skill_tree import PAGE
from aios.vault.open_items.items import (Item, approved, blockers_done, efforts_done, item_id, is_view, scan,
                                        scoped_out, seen_by, sort_key, ticket_of)


def carriers(items) -> dict[str, list[Item]]:
    """Each ticket's vault items: every item whose `Tracked as` names it.

    Several items can track one ticket (a story and a follow-up raised against it), so
    each ticket keeps all of them, in scan order.
    """
    out: dict[str, list[Item]] = {}
    for i in items:
        if ticket_of(i.desc):
            out.setdefault(ticket_of(i.desc), []).append(i)
    return out


def tickets_done(it: Item, items) -> bool:
    """Every `blocked-by::` ticket is carried by vault items that are all done.

    A ticket no vault item carries is not done: offline there is no board to ask, and
    reading it as merged would offer a story whose blocker may still be open. Nor is one
    whose carriers disagree, whichever of them the scan meets last. A carrier on an effort
    branch is read as the waiter's branch sees it (`seen_by`).
    """
    by_ticket = carriers(items)
    return all(by_ticket.get(t) and all(seen_by(it, c) == "done" for c in by_ticket[t])
               for t in it.blocked_by)


def frontier(items, effort: str, claims: dict[str, str], today: dt.date, *,
             self_handle: str) -> list[Item]:
    """What can be taken next in one effort: open, every `after::` and `blocked-by::`
    done, unclaimed.

    [effort] is the owning note's basename. `blocked` is left out — it waits on a
    person, so nobody at the keyboard can take it.
    """
    picked = [i for i in items
              if i.owner == effort and i.status == "open"
              and item_id(i.desc) not in claims and blockers_done(i, items)
              and tickets_done(i, items) and efforts_done(i)]
    picked.sort(key=lambda i: sort_key(i, today, self_handle=self_handle))
    return picked


STEP_LINE_RE = re.compile(r"^\s*\d+\.\s+(.*)$")
STEP_FIELD_RE = re.compile(r"\[step::\s*([^\]]*)\]")
STORY_LINK_RE = re.compile(r"\[#(\d+)\]\(")
WAIVED_RE = re.compile(r"waived:\s*(.+)$")


class Step:
    __slots__ = ("slug", "title", "stories", "waived")

    def __init__(self, slug, title, stories, waived):
        self.slug, self.title, self.stories, self.waived = slug, title, stories, waived


def backbone_steps(note_text: str) -> list[Step]:
    """The `## Backbone` section's numbered lines, in order (fog_question.md).

    One step per line: what the user does, `[step:: <slug>]`, then story links or
    `waived: <reason>`.
    """
    steps: list[Step] = []
    inside = False
    for line in note_text.splitlines():
        if line.startswith("## "):
            inside = line[3:].strip().lower() == "backbone"
            continue
        m = STEP_LINE_RE.match(line) if inside else None
        if not m:
            continue
        body = m.group(1)
        slug = STEP_FIELD_RE.search(body)
        head, _, tail = body.partition("—")
        waived = WAIVED_RE.search(tail)
        steps.append(Step(
            slug=slug.group(1).strip() if slug else "",
            title=STEP_FIELD_RE.sub("", head).strip(),
            stories=STORY_LINK_RE.findall(tail),
            waived=waived.group(1).strip() if waived else "",
        ))
    return steps


# The renderer names the grilling type in full; every other `needs::` value is its own.
NEEDS_TO_TYPE = {"grill": "grilling"}


BOLD_LEAD_RE = re.compile(r"\*\*(.+?)\*\*")
CLAUSE_END_RE = re.compile(r"(?<=[.:;—])\s")


def short_title(it: Item, words: int = 8) -> str:
    """The task-flow label: `title::` when written, else the description's first clause
    cut at [words] words. A node showing the whole description is unreadable."""
    if it.title:
        return it.title
    bold = BOLD_LEAD_RE.match(it.desc)
    clause = bold.group(1) if bold else CLAUSE_END_RE.split(it.desc, maxsplit=1)[0]
    cut = clause.replace("`", "").replace("*", "").rstrip(".:;— ").split()
    return " ".join(cut[:words]) + ("…" if len(cut) > words else "")


def openable(items) -> set[str]:
    """The efforts the live panel can draw a wheel for: every note that owns an item, and
    every effort note an item waits on, which may own none. A calendar note is a view."""
    return ({i.owner for i in items if i.owner and not is_view(i.src)}
            | {name for i in items for name, status in i.efforts if status is not None})


def effort_state(items, name: str, status: str | None) -> str:
    """Where a waited-on effort stands, by its note's [status] and its open items."""
    if status == "shipped":
        return "✓ shipped"
    if status is None:
        return "no effort note"
    n_open = sum(1 for c in items if c.owner == name and c.status in ("open", "blocked"))
    return f"{status or 'no status'} · {n_open} open"


def waits_on(it: Item, items) -> list[str]:
    """What still holds [it], each by name: the `after::` items, `blocked-by::` tickets and
    efforts that are not done, then a person when the item is marked blocked or is a plan
    nobody approved. The names behind `blockers_done`, `tickets_done` and `efforts_done`."""
    by_id, by_ticket = {item_id(i.desc): i for i in items}, carriers(items)

    def name(c: Item) -> str:
        # An item on another map is named with it, and one that reads done says why it holds.
        why = "" if c.status != "done" else (
            " · done on its branch" if approved(c) else " · not approved")
        return (f"{c.owner} · " if c.owner != it.owner else "") + short_title(c) + why

    out, named = [], []
    for ref in it.after:
        found = by_id.get(ref)
        if found is None:
            out.append(f"{ref} · not in the vault")
        elif seen_by(it, found) != "done" or not approved(found):
            out.append(name(found))
            named.append(found)
    for t in it.blocked_by:
        ticket = f"#{t}" if t.isdigit() else t      # an unreadable value stays as written
        found = by_ticket.get(t, [])
        held = [c for c in found if seen_by(it, c) != "done"]
        if not found:
            out.append(f"{ticket} · not in the vault")
        elif held == [it]:
            out.append(f"{ticket} · its own ticket")
        # The ticket waits for every item that tracks it; `after::` may have named one.
        out += [f"{ticket} {name(c)}" for c in held if c is not it and c not in named]
    out += [f"{effort} · {effort_state(items, effort, status)}"
            for effort, status in it.efforts if status != "shipped"]
    if it.status == "blocked" or it.status == "done" and not approved(it):
        out.append("a person")
    return list(dict.fromkeys(out))


def effort_node(name: str) -> str:
    """An effort's node id: its name, made one mermaid can take."""
    return re.sub(r"\W", "_", name)


def flow_model(items, effort: str, claims: dict[str, str], *, cut: bool = False,
               shown=()) -> dict:
    """One effort's fog questions as the task-flow model `graph.render` draws.

    Fill is the `needs::` type, the state is where the item stands: done, claimed,
    frontier, or blocked — on a person (`status:: blocked`), or on an `after::` or a
    `blocked-by::` ticket still open. Edges are drawn blocker → waiting item: an
    `after::` from the item it names, a `blocked-by::` from the item carrying that
    ticket. A ticket carried outside this effort, or by no item at all, is drawn as an
    `outside` node, and so is an `after::` item on another map, named with its effort.

    An effort blocker (`[blocked-by:: [[effort]]]`) is an `outside` node too, showing that
    effort's status and open count. The other side is drawn as well: each open item on
    another map that waits on this effort is an `outside` node the map box `holds`.

    With [cut], an item closed as scoped out (`items.scoped_out`) is `removed` rather than
    done. Only the live panel asks for it: the committed task flow keeps drawing it done,
    so no note's graph block changes until the panel's reading is chosen for it too.

    Each `outside` node names the `effort` it belongs to, "" when no other effort is behind
    it (a ticket no item carries, an effort with no note). [shown] names the other efforts
    drawn beside this one: a blocker there is a `bridges` entry, (source, item, done), its
    source the real item or `layout.centre(effort)`, and no longer an outside node. Each
    link is listed once, by the effort that waits.
    """
    shown = set(shown) - {effort}
    can_open = openable(items) - {effort}
    bridges: dict[tuple[str, str], bool] = {}
    mine = [i for i in items if i.owner == effort]
    by_ticket = carriers(items)

    def kind(i: Item) -> str:
        if cut and scoped_out(i):
            return "removed"
        if i.status == "done":
            # A plan done without a person's approval still waits on that person.
            return "done" if approved(i) else "blocked"
        if item_id(i.desc) in claims:
            return "claimed"
        if (i.status == "blocked" or not blockers_done(i, items)
                or not tickets_done(i, items) or not efforts_done(i)):
            return "blocked"
        return "frontier"

    glyph = {k: v[0] for k, v in graph.GRAPH_STATES.items()}

    def elsewhere_node(i: Item) -> dict:
        # An item on another map: its effort and state, since this map shows neither.
        return {"id": item_id(i.desc), "kind": "outside",
                "type": NEEDS_TO_TYPE.get(i.needs, i.needs or "?"),
                "title": f"{i.owner} · {short_title(i)} {glyph[kind(i)]}",
                "effort": i.owner if i.owner in can_open else ""}

    def bridge(source: Item, waiter: Item) -> None:
        bridges[item_id(source.desc), item_id(waiter.desc)] = (
            kind(source) == "done" and kind(waiter) == "done")

    outside: dict[str, dict] = {}
    # Only a ref that names an item is drawn: a raw `after::` value (a typo, a sentence)
    # would be a mermaid node id with spaces, and break the diagram the note embeds. The
    # ledger already reports a dangling ref.
    known = {item_id(i.desc): i for i in items}
    edges = [(ref, item_id(i.desc), "blocks") for i in mine for ref in i.after
             if ref in known and known[ref].owner not in shown]
    for i in mine:
        for ref in i.after:
            if ref not in known or known[ref].owner == effort:
                continue
            if known[ref].owner in shown:
                bridge(known[ref], i)
            else:
                outside.setdefault(ref, elsewhere_node(known[ref]))
        for t in i.blocked_by:
            found = by_ticket.get(t, [])
            here = [c for c in found if c.owner == effort and c is not i]
            edges += [(item_id(c.desc), item_id(i.desc), "blocks") for c in here]
            beside = [c for c in found if c.owner in shown]
            for c in beside:
                bridge(c, i)
            found = [c for c in found if c.owner not in shown]
            elsewhere = [c for c in found if c.owner != effort and c.status != "done"]
            if (here or beside) and not elsewhere:
                continue
            # An open carrier outside the effort holds the story too, so the drawing has
            # to show it. Digits only: a raw unreadable value cannot be a mermaid node id.
            source = t if t.isdigit() else "unread"
            label = elsewhere or found
            outside.setdefault(source, {
                "id": source, "kind": "outside", "type": "story",
                "title": short_title(label[0]) if label else f"#{t} — not in the vault",
                "effort": next((c.owner for c in label if c.owner in can_open), "")})
            edges.append((source, item_id(i.desc), "blocks"))
        for name, status in i.efforts:
            if name in shown:
                bridges[layout.centre(name), item_id(i.desc)] = (
                    status == "shipped" and kind(i) == "done")
                continue
            source = effort_node(name)
            outside.setdefault(source, {"id": source, "kind": "outside", "type": "effort",
                                        "title": effort_state(items, name, status),
                                        "effort": name if name in can_open else ""})
            edges.append((source, item_id(i.desc), "blocks"))

    for w in items:
        if (w.owner == effort or w.owner in shown or w.status == "done"
                or effort not in (n for n, _ in w.efforts)):
            continue
        wid = item_id(w.desc)
        outside.setdefault(wid, elsewhere_node(w))
        edges.append((graph.MAP_ID, wid, "holds"))

    return {
        "map_id": effort, "title": effort, "heading": effort,
        "outside": list(outside.values()),
        "nodes": [{"id": item_id(i.desc), "title": short_title(i), "desc": i.desc,
                   "kind": kind(i),
                   "type": NEEDS_TO_TYPE.get(i.needs, i.needs or "?")} for i in mine],
        # A story often names a sibling both ways, `after::` and `blocked-by::`: one arrow.
        "edges": list(dict.fromkeys(edges)),
        "bridges": [(a, b, done) for (a, b), done in bridges.items()],
    }


TICKET_LINK_RE = re.compile(r"Tracked as \[#(\d+)\]\(([^)\s]+)\)")


def parse_open(query: str) -> list[dict]:
    """The wheels the page asks for beside the starting one, from `/flow.json`'s query:
    `open` is a JSON list of `{"effort", "x", "y"}`, a wheel already on screen and where its
    centre is, or `{"effort", "from", "node"}`, one to place towards the outside node it was
    opened from. An entry that is neither is dropped, and so is a repeat."""
    try:
        asked = json.loads(parse_qs(query).get("open", ["[]"])[0])
    except (ValueError, RecursionError):
        return []
    out: dict[str, dict] = {}
    for w in asked if isinstance(asked, list) else []:
        if not isinstance(w, dict) or not isinstance(w.get("effort"), str):
            continue
        at = [w.get("x"), w.get("y")]
        if all(type(v) in (int, float) and abs(v) < 1e7 for v in at):
            out.setdefault(w["effort"], {"effort": w["effort"], "at": tuple(at)})
        elif isinstance(w.get("from"), str) and isinstance(w.get("node"), str):
            out.setdefault(w["effort"], {"effort": w["effort"],
                                         "towards": (w["from"], w["node"])})
    return list(out.values())


def flow_json(effort: str, source: Path, *, self_handle: str,
              base: str | None = None, opened=()) -> dict:
    """A fresh scan of one effort as the side panel draws it: each node with its place on
    the wheel (`layout.place`) and what the drawer shows, the edges, and the frontier;
    [base] is the branch efforts merge into, as `scan` takes it.

    [opened] are the wheels beside it (`parse_open`), returned under `wheels` with the
    `bridges` between any two, all in one frame whose origin is the starting wheel's
    centre. A name the scan does not know as an effort is dropped, never looked up.

    Read-only, like the server: nothing here writes.
    """
    today = dt.date.today()
    items, claims = scan(today, source, base=base), read_claims(today)
    can_open = openable(items) - {effort}
    asked = [{"effort": effort}] + [w for w in opened if w["effort"] in can_open]
    names = [w["effort"] for w in asked]
    # Each wheel is laid out as if it stood alone, so its nodes hold their place, and it
    # its size, whichever others are open: the ones a bridge replaces are only not drawn.
    placed = [{**layout.place(flow_model(items, w["effort"], claims, cut=True)),
               "name": w["effort"], **{k: w[k] for k in ("at", "towards") if k in w}}
              for w in asked]
    models = [flow_model(items, n, claims, cut=True, shown=names) for n in names]
    lit = {(a, b): done for m in models for a, b, done in m["bridges"]}
    laid = layout.arrange(placed, list(lit))
    drawn = [_wheel_json(items, claims, m, wheel, at["cx"], at["cy"])
             for m, wheel, at in zip(models, placed, laid["wheels"])]
    removed = {n["id"] for m in models for n in m["nodes"] if n["kind"] == "removed"}

    return {
        **drawn[0],
        "wheels": drawn[1:],
        "bridges": [{"a": a, "b": b, "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                     "state": "cut" if removed & {a, b} else "lit" if lit[a, b] else ""}
                    for a, b, x1, y1, x2, y2 in laid["bridges"]],
        "map_id": graph.MAP_ID,
        "types": {t: {"live": v[0], "dim": v[1], "stroke": v[2]}
                  for t, v in graph.TYPE_STYLES.items()},
        "states": {k: {"glyph": v[0], "words": v[1]} for k, v in graph.GRAPH_STATES.items()},
        "frontier": [{"id": item_id(i.desc), "desc": i.desc, "needs": i.needs,
                      "assignee": i.assignee}
                     for i in frontier(items, effort, claims, today,
                                       self_handle=self_handle)],
    }


def _wheel_json(items, claims, model: dict, wheel: dict, cx: float, cy: float) -> dict:
    """One wheel of `flow_json`, moved to its centre (cx, cy)."""
    by_id = {item_id(i.desc): i for i in items if i.owner == model["map_id"]}
    efforts = {effort_node(name): name for i in by_id.values() for name, _ in i.efforts}

    def moved(at: dict) -> dict:
        return {"x": round(at["x"] + cx, 1), "y": round(at["y"] + cy, 1)}

    def node(n: dict) -> dict:
        i, at = by_id[n["id"]], wheel["nodes"][n["id"]]
        link = TICKET_LINK_RE.search(i.desc)
        # A blocked item waits on a person when it says so, or is a plan nobody approved.
        person = n["kind"] == "blocked" and (i.status == "blocked" or i.status == "done")
        return {"id": n["id"], "title": n["title"], "desc": i.desc, "kind": n["kind"],
                "type": n["type"], "assignee": i.assignee, "claimed_by": claims.get(n["id"], ""),
                "waits": waits_on(i, items) if n["kind"] in ("blocked", "claimed") else [],
                "person": person, "src": i.src, "trail": i.trail,
                "ticket": ticket_of(i.desc), "ticket_url": link.group(2) if link else "",
                **moved(at), "depth": at["depth"], "chain": at["chain"],
                "starter": at["starter"], "label": at["label"]}

    def outside(o: dict) -> dict:
        # The committed drawing prints an effort's name from its id; the panel shows titles.
        # The type alone does not tell: an item elsewhere can be written `needs:: effort`.
        known = o["type"] == "effort" and o["id"] in efforts
        title = f"{efforts[o['id']]} · {o['title']}" if known else o["title"]
        return {**o, "title": title, **moved(wheel["outside"][o["id"]])}

    return {
        "effort": model["map_id"], "centre": layout.centre(model["map_id"]),
        "cx": cx, "cy": cy,
        "done": sum(1 for n in model["nodes"] if n["kind"] == "done"),
        # A scoped-out item leaves the total too, as the morning summary's rings count it.
        "total": sum(1 for n in model["nodes"] if n["kind"] != "removed"),
        "inner": wheel["inner"], "outer": wheel["outer"], "radius": wheel["radius"],
        "nodes": [node(n) for n in model["nodes"]],
        "outside": [outside(o) for o in model["outside"]],
        "edges": [list(e) for e in model["edges"]],
    }


# The side-panel page: the skill tree, drawn from `/flow.json` (skill_tree.py).
FLOW_PAGE = PAGE


def make_server(effort: str, port: int, source: Path, *, self_handle: str,
                base: str | None = None) -> http.server.ThreadingHTTPServer:
    """The live task flow for an editor's side panel: `/` is the page, `/flow.json` a fresh scan,
    with `?open=` the wheels the page holds open beside it (`parse_open`).

    Loopback only and read-only — it re-scans the vault per request and writes nothing.
    """
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            # Loopback by bind, and by name too: a page on another origin that rebinds its
            # DNS to 127.0.0.1 reaches the socket, but sends its own Host.
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            if host not in ("127.0.0.1", "localhost"):
                self.send_error(403)
                return
            if self.path == "/":
                body = FLOW_PAGE.replace("{{effort}}", html.escape(effort))
                kind = "text/html"
            elif self.path == "/alive":
                # `--panel`'s liveness check: names the effort, and is not a poll, so it
                # never keeps a server with no tab open from idling out.
                body, kind = json.dumps({"effort": effort}), "application/json"
            elif urlsplit(self.path).path == "/flow.json":
                self.server.last_poll = time.monotonic()
                opened = parse_open(urlsplit(self.path).query)
                body, kind = json.dumps(flow_json(effort, source, self_handle=self_handle,
                                                  base=base, opened=opened),
                                        ensure_ascii=False), "application/json"
            else:
                self.send_error(404)
                return
            data = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    return http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)


#: Seconds without a `/flow.json` poll before `--serve` exits. The page polls every 3 s,
#: so silence this long means the panel, or the thread that opened it, is gone.
IDLE_SECONDS = 600


def serve_until_idle(server: http.server.ThreadingHTTPServer, idle: float) -> None:
    """Serve until `idle` seconds pass with no poll of the flow."""
    server.last_poll = time.monotonic()

    def watch():
        while time.monotonic() - server.last_poll < idle:
            time.sleep(min(1.0, idle / 4))
        server.shutdown()

    threading.Thread(target=watch, daemon=True).start()
    server.serve_forever()


def panel_file(worktree: Path, effort: str) -> Path:
    """Where a running `--serve` records its port: one file per worktree and effort.

    Per worktree because the server scans the vault of the checkout it started in, so a
    sibling thread's server would show that thread's edits rather than this one's.
    """
    slug = re.sub(r"[^A-Za-z0-9]", "-", str(worktree))

    return claims_dir() / "panels" / f"{slug}--{effort}.json"


def panel(items, key: str, worktree: Path, out=print, *, spawn, wait: float = 5.0) -> int:
    """Make sure the claimed item's task flow is being served; print its URL if it is new.

    Silent when the item is no fog question (no `needs::`) or a server from this
    worktree already serves its effort: its tab is open, and naming the page again would
    stack a second one. Exit 1 only when a spawned server never came up.
    """
    match = next((i for i in items if item_id(i.desc) == key), None)
    if match is None or not match.needs:
        return 0
    if live_port(panel_file(worktree, match.owner), match.owner):
        return 0

    return _start(match.owner, worktree, out, spawn=spawn, wait=wait)


def show(items, effort: str, worktree: Path, out=print, *, spawn, wait: float = 5.0) -> int:
    """Name the URL of an effort's task flow, serving it first when nothing here does.

    `--panel` stays silent on a live server because its tab is already open; a developer
    asking to see the map may have closed that tab, so this names the page every time.
    """
    if not any(i.owner == effort for i in items):
        out(f"no item is owned by `{effort}` — check the note's basename")
        return 1
    port = live_port(panel_file(worktree, effort), effort)
    if port:
        out(f"http://127.0.0.1:{port}/")
        return 0

    return _start(effort, worktree, out, spawn=spawn, wait=wait)


def _start(effort: str, worktree: Path, out, *, spawn, wait: float) -> int:
    """Spawn a server for `effort` and print its URL once it answers; exit 1 if it never does."""
    path = panel_file(worktree, effort)
    spawn(effort)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        port = live_port(path, effort)
        if port:
            out(f"http://127.0.0.1:{port}/")

            return 0
        time.sleep(0.1)
    out(f"the task-flow server for {effort} did not start within {wait:g} s")

    return 1


def live_port(path: Path, effort: str) -> int | None:
    """The port recorded at `path`, if a server there answers `/alive` for `effort`; else None.

    Asked over HTTP rather than by pid: a pid outlives nothing useful once the OS reuses
    it, and a port may since belong to another process.
    """
    import urllib.request
    try:
        port = int(json.loads(path.read_text(encoding="utf-8"))["port"])
        url = f"http://127.0.0.1:{port}/alive"
        # No proxy: a loopback check sent through HTTP_PROXY never reaches the server.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url, timeout=2) as r:
            answered = json.loads(r.read().decode("utf-8")).get("effort")
    except (OSError, ValueError, KeyError, TypeError):
        return None

    return port if answered == effort else None


def effort_note(effort: str, source: Path) -> Path | None:
    """The note an effort's items live in, by basename — unique across the vault."""
    notes = sorted(source.rglob(f"{effort}.md"))
    return notes[0] if notes else None


def render_coverage(items, effort: str, source: Path) -> tuple[int, str]:
    """`--coverage`: (exit code, text). Exit 1 on an uncovered step or a duplicated
    slug — and on a missing note or backbone, which must not read as fully covered."""
    note = effort_note(effort, source)
    if note is None:
        return 1, f"no note named `{effort}.md` — check the effort's basename"
    steps = backbone_steps(note.read_text(encoding="utf-8"))
    if not steps:
        return 1, f"`{effort}` has no ## Backbone section, or it lists no steps"
    held = {}
    for i in items:
        if i.owner == effort and i.step and i.status != "done":
            held.setdefault(i.step, []).append(i)
    seen: set[str] = set()
    failed = False
    lines = [f"🧭 {effort}: {len(steps)} step(s)"]
    for n, st in enumerate(steps, 1):
        if not st.slug:
            state, failed = "no [step::] slug", True
        elif st.slug in seen:
            state, failed = "repeated slug", True
        elif st.stories:
            state = ", ".join(f"#{s}" for s in st.stories)
        elif st.waived:
            state = f"waived: {st.waived}"
        else:
            state, failed = "uncovered", True
        seen.add(st.slug)
        lines.append(f"  {n}. {st.title} [{st.slug}] — {state}")
        for i in held.get(st.slug, []):
            lines.append(f"       · [{item_id(i.desc)}] {i.desc}")
    return (1 if failed else 0), "\n".join(lines)


def render_flow(items, effort: str, write: bool, source: Path) -> tuple[int, str]:
    """`--flow`: (exit code, text). Prints the effort's task flow as mermaid; with
    [write], splices it into the effort note's `## Task flow` between its markers and
    leaves every other line of the note alone.

    Claims are left out: they are machine-local and expire tonight, so a committed note
    that said *claimed* would be stale by tomorrow. The live panel shows them instead.
    """
    note = effort_note(effort, source)
    if note is None or not any(i.owner == effort for i in items):
        return 1, f"no note or item for `{effort}` — check the note's basename"
    block = graph.render(flow_model(items, effort, {}))
    if not write:
        return 0, block
    branch = next((i.branch for i in items if i.owner == effort and i.away), "")
    if branch:
        return 1, (f"{note.relative_to(source).as_posix()}: nothing written — it belongs "
                   f"to {branch} while the effort runs; redraw it there")
    try:
        done = graph.write(note, block)
    except graph.GraphError as exc:
        return 1, f"{note.relative_to(source).as_posix()}: nothing written — {exc}"
    return 0, f"{note.relative_to(source).as_posix()}: {done}"


def redraw_graphs(items, source: Path, today: dt.date) -> list[str]:
    """Rewrite every effort note's committed task flow whose drawing changed, and return
    the notes rewritten, vault-relative.

    Run by the ledger, the command everyone runs after a status change, so a change lands
    in the same PR as every graph it moves — the other map of an effort blocker included.
    Only a note that already carries the graph markers is touched: drawing a first graph
    is charting's call (`--flow --write`). Nor one marked with an effort branch this
    checkout does not build on: its task flow is redrawn there, even when the branch
    could not be read here. Claims are left out, as in `render_flow`.
    A rewritten note's frontmatter `updated:` becomes [today], or a check
    that every changed note carries today's date would fail the change that merely ran
    the ledger.
    """
    written = []
    for rel in sorted({i.src for i in items if i.src.startswith("efforts/")
                       and not i.away}):
        note = source / rel
        try:
            text = note.read_text(encoding="utf-8")
        except OSError:
            continue
        if graph.GRAPH_OPEN not in text or graph.GRAPH_CLOSE not in text:
            continue
        block = graph.render(flow_model(items, Path(rel).stem, {}))
        current = text.split(graph.GRAPH_OPEN, 1)[1].split(graph.GRAPH_CLOSE, 1)[0]
        if current.strip("\n") != block.strip("\n"):
            graph.write(note, block)
            text = note.read_text(encoding="utf-8")
            if text.startswith("---\n"):
                head, sep, body = text.partition("\n---")
                head = re.sub(r"^updated:.*$", f"updated: {today.isoformat()}", head,
                              count=1, flags=re.M)
                note.write_text(head + sep + body, encoding="utf-8")
            written.append(rel)
    return written


def render_frontier(items, effort: str, today: dt.date, as_json: bool, *,
                    self_handle: str) -> tuple[int, str]:
    """`--frontier`: (exit code, text). An effort that owns no item exits 1 — a typo in
    the name must not read as an empty frontier, which looks like nothing left to do."""
    if not any(i.owner == effort for i in items):
        return 1, f"no item is owned by `{effort}` — check the note's basename"
    picked = frontier(items, effort, read_claims(today), today, self_handle=self_handle)
    if as_json:
        return 0, json.dumps({"effort": effort, "items": [{
            "id": item_id(i.desc), "desc": i.desc, "needs": i.needs,
            "assignee": i.assignee, "step": i.step, "src": i.src,
        } for i in picked]}, ensure_ascii=False, indent=2)
    lines = [f"🧭 {effort}: {len(picked)} on the frontier"]
    for n, i in enumerate(picked, 1):
        tags = " · ".join(t for t in (f"needs:: {i.needs}" if i.needs else "",
                                      i.assignee) if t)
        lines.append(f"  {n}. [{item_id(i.desc)}] {i.desc}" + (f" — {tags}" if tags else ""))
    return 0, "\n".join(lines)
