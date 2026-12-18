"""Wayfinder's view of one effort: its frontier, backbone coverage and task flow."""
from __future__ import annotations

import datetime as dt
import http.server
import json
import re
import threading
import time
from pathlib import Path

from aios.vault.open_items import graph
from aios.vault.open_items.claims import claims_dir, read_claims
from aios.vault.open_items.items import (Item, approved, blockers_done, efforts_done, item_id, scan,
                                        seen_by, sort_key, ticket_of)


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


def flow_model(items, effort: str, claims: dict[str, str]) -> dict:
    """One effort's fog questions as the task-flow model `graph.render` draws.

    Fill is the `needs::` type, the state is where the item stands: done, claimed,
    frontier, or blocked — on a person (`status:: blocked`), or on an `after::` or a
    `blocked-by::` ticket still open. Edges are drawn blocker → waiting item: an
    `after::` from the item it names, a `blocked-by::` from the item carrying that
    ticket. A ticket carried outside this effort, or by no item at all, is drawn as an
    `outside` node.

    An effort blocker (`[blocked-by:: [[effort]]]`) is an `outside` node too, showing that
    effort's status and open count. The other side is drawn as well: each open item on
    another map that waits on this effort is an `outside` node the map box `holds`.
    """
    mine = [i for i in items if i.owner == effort]
    by_ticket = carriers(items)

    def kind(i: Item) -> str:
        if i.status == "done":
            # A plan done without a person's approval still waits on that person.
            return "done" if approved(i) else "blocked"
        if item_id(i.desc) in claims:
            return "claimed"
        if (i.status == "blocked" or not blockers_done(i, items)
                or not tickets_done(i, items) or not efforts_done(i)):
            return "blocked"
        return "frontier"

    outside: dict[str, dict] = {}
    # Only a ref that names an item is drawn: a raw `after::` value (a typo, a sentence)
    # would be a mermaid node id with spaces, and break the diagram the note embeds. The
    # ledger already reports a dangling ref.
    known = {item_id(i.desc) for i in items}
    edges = [(ref, item_id(i.desc), "blocks") for i in mine for ref in i.after if ref in known]
    for i in mine:
        for t in i.blocked_by:
            found = by_ticket.get(t, [])
            here = [c for c in found if c.owner == effort and c is not i]
            edges += [(item_id(c.desc), item_id(i.desc), "blocks") for c in here]
            elsewhere = [c for c in found if c.owner != effort and c.status != "done"]
            if here and not elsewhere:
                continue
            # An open carrier outside the effort holds the story too, so the drawing has
            # to show it. Digits only: a raw unreadable value cannot be a mermaid node id.
            source = t if t.isdigit() else "unread"
            label = elsewhere or found
            outside.setdefault(source, {
                "id": source, "kind": "outside", "type": "story",
                "title": short_title(label[0]) if label else f"#{t} — not in the vault"})
            edges.append((source, item_id(i.desc), "blocks"))
        for name, status in i.efforts:
            source = re.sub(r"\W", "_", name)   # a mermaid node id
            if status == "shipped":
                label = "✓ shipped"
            elif status is None:
                label = "no effort note"
            else:
                n_open = sum(1 for c in items
                             if c.owner == name and c.status in ("open", "blocked"))
                label = f"{status or 'no status'} · {n_open} open"
            outside.setdefault(source, {"id": source, "kind": "outside", "type": "effort",
                                        "title": label})
            edges.append((source, item_id(i.desc), "blocks"))

    glyph = {k: v[0] for k, v in graph.GRAPH_STATES.items()}
    for w in items:
        if w.owner == effort or w.status == "done" or effort not in (n for n, _ in w.efforts):
            continue
        wid = item_id(w.desc)
        outside.setdefault(wid, {"id": wid, "kind": "outside",
                                 "type": NEEDS_TO_TYPE.get(w.needs, w.needs or "?"),
                                 "title": f"{w.owner} · {short_title(w)} {glyph[kind(w)]}"})
        edges.append((graph.MAP_ID, wid, "holds"))

    return {
        "map_id": effort, "title": effort, "heading": effort,
        "outside": list(outside.values()),
        "nodes": [{"id": item_id(i.desc), "title": short_title(i), "desc": i.desc,
                   "kind": kind(i),
                   "type": NEEDS_TO_TYPE.get(i.needs, i.needs or "?")} for i in mine],
        # A story often names a sibling both ways, `after::` and `blocked-by::`: one arrow.
        "edges": list(dict.fromkeys(edges)),
    }


def flow_json(effort: str, source: Path, *, self_handle: str,
              base: str | None = None) -> dict:
    """A fresh scan of one effort: the mermaid source, its legend and the frontier;
    [base] is the branch efforts merge into, as `scan` takes it."""
    today = dt.date.today()
    items, claims = scan(today, source, base=base), read_claims(today)
    model = flow_model(items, effort, claims)
    text = graph.render(model)
    fenced, _, legend = text.partition("```\n")
    return {
        "effort": effort,
        "nodes": [{"id": n["id"], "title": n["title"], "desc": n["desc"]}
                  for n in model["nodes"]],
        "mermaid": fenced.removeprefix("```mermaid\n"),
        "legend": legend.strip(),
        "frontier": [{"id": item_id(i.desc), "desc": i.desc, "needs": i.needs,
                      "assignee": i.assignee}
                     for i in frontier(items, effort, claims, today,
                                       self_handle=self_handle)],
    }


# The side-panel page. It polls and redraws only when the flow changed, so the panel
# does not flicker every few seconds while nothing moves.
FLOW_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>{{effort}} · task flow</title>
<style>
  body { font: 14px -apple-system, system-ui, sans-serif; margin: 16px;
         background: #1e1e1e; color: #ddd; }
  h1 { font-size: 16px; margin: 0 0 8px; }
  #stamp, #legend { color: #999; font-size: 12px; }
  #flow { margin: 12px 0; }
  li { margin: 4px 0; }
  dt { margin-top: 8px; color: #8ecae6; font-family: ui-monospace, monospace; }
  dd { margin: 2px 0 0 0; color: #bbb; }
  code { color: #8ecae6; }
</style></head>
<body>
<h1>{{effort}}</h1>
<div id="stamp">loading…</div>
<div id="flow"></div>
<div id="legend"></div>
<h1>Frontier</h1>
<ol id="frontier"></ol>
<h1>All items</h1>
<dl id="items"></dl>
<script type="module">
import mermaid from "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs";
mermaid.initialize({ startOnLoad: false, theme: "dark" });
let last = "";
async function refresh() {
  try {
    const flow = await (await fetch("/flow.json", { cache: "no-store" })).json();
    document.getElementById("stamp").textContent =
      "updated " + new Date().toLocaleTimeString();
    const key = JSON.stringify([flow.mermaid, flow.frontier, flow.nodes]);
    if (key === last) return;
    last = key;
    const { svg } = await mermaid.render("g" + Date.now(), flow.mermaid);
    document.getElementById("flow").innerHTML = svg;
    // A node shows its short title; hovering it shows the whole description.
    const descs = Object.fromEntries(flow.nodes.map(n => [n.id, n.desc]));
    for (const g of document.querySelectorAll("#flow g.node")) {
      const id = (g.id.match(/N([0-9a-f]{8})/) || [])[1];
      if (!descs[id]) continue;
      const tip = document.createElementNS("http://www.w3.org/2000/svg", "title");
      tip.textContent = descs[id];
      g.prepend(tip);
    }
    document.getElementById("items").replaceChildren(...flow.nodes.flatMap(n => {
      const dt = document.createElement("dt"), dd = document.createElement("dd");
      dt.textContent = n.id + " · " + n.title;
      dd.textContent = n.desc;
      return [dt, dd];
    }));
    document.getElementById("legend").textContent = flow.legend;
    const list = document.getElementById("frontier");
    list.replaceChildren(...flow.frontier.map(i => {
      const li = document.createElement("li");
      li.innerHTML = "<code>" + i.id + "</code> ";
      li.append(i.desc + (i.needs ? " — needs:: " + i.needs : ""));
      return li;
    }));
  } catch (e) {
    document.getElementById("stamp").textContent = "server unreachable: " + e;
  }
}
refresh();
setInterval(refresh, 3000);
</script>
</body></html>
"""


def make_server(effort: str, port: int, source: Path, *, self_handle: str,
                base: str | None = None) -> http.server.ThreadingHTTPServer:
    """The live task flow for an editor's side panel: `/` is the page, `/flow.json` a fresh scan.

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
                body, kind = FLOW_PAGE.replace("{{effort}}", effort), "text/html"
            elif self.path == "/alive":
                # `--panel`'s liveness check: names the effort, and is not a poll, so it
                # never keeps a server with no tab open from idling out.
                body, kind = json.dumps({"effort": effort}), "application/json"
            elif self.path == "/flow.json":
                self.server.last_poll = time.monotonic()
                body, kind = json.dumps(flow_json(effort, source, self_handle=self_handle,
                                                  base=base),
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
