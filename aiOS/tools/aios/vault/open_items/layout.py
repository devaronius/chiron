"""
layout — where the live side panel draws each node of an effort's skill tree.

The pure half of the panel, beside `graph.py`: a function of the task-flow model
`flow.flow_model` builds, with no scan and no I/O, so it is tested without a vault. The
committed mermaid (`graph.render`) does not read it.

Wheel-first. `place(model)` lays one effort's radial wheel around its own origin;
`arrange(wheels, bridges)` places whole wheels: a neighbouring effort's opens beyond the
outer ring, towards the outside node it was opened from, and one already open stays put.

The wheel (option B2 of the 2026-12-23 grilling, fog_question.md):

  * The **origin** is the centre: the effort's name and its done and total counts.
  * Each **chain** — items joined by in-map edges, an edge-less item being a chain of
    one — owns a **wedge**, its angle sized by the chain's item count.
  * A chain's **starters**, its items nothing in the map points at, sit on the innermost
    ring. A starter of a chain of several is drawn as a diamond with its title shown, cut
    at `LABEL_CHARS`, so the inner ring is sized to fit those labels side by side.
  * Every other item sits further out the longer its chain of blockers is: distance
    from the centre is depth.
  * **Outside** nodes (tickets carried elsewhere, effort blockers, waiters on other maps)
    sit on an outer ring, facing what they point at.

Positions are a function of the graph alone — ids and edges, never a node's state or
the order of the note's lines — so a node keeps its place across the panel's polls
unless its own branch changed: ticking an item done, or moving its line to another
section of the note, moves nothing. Two exceptions, both rare:

  * An outside node can shift when a close neighbour on the outer ring leaves (see
    `_outer_ring`).
  * When one ticket is carried by two items in the effort, the waiter's edges come in
    scan order, so swapping those two lines can change which branch it hangs under.
"""
from __future__ import annotations

import hashlib
import math

from aios.vault.open_items.graph import MAP_ID

#: A starter's label is cut to this many characters, ellipsis included.
LABEL_CHARS = 24
#: The width a starter label takes per character, at the panel's 10 px label font.
CHAR_PX = 5.8
#: The room a node with no label needs along its ring.
NODE_PX = 30.0
#: The innermost ring's smallest radius: room for the origin disc.
MIN_INNER = 90.0
#: Between one depth's ring and the next.
RING_STEP = 52.0
#: Between two rows of one depth, when a wedge is too narrow to hold it in one.
ROW_STEP = 30.0
#: The outer ring of outside nodes, beyond the outermost item.
OUTER_GAP = 70.0
#: The angle left empty between two wedges, in radians.
WEDGE_GAP = 0.04
#: Between two wheels, so that rounding a centre never makes them touch.
WHEEL_GAP = 40.0
#: Barycentre passes that reorder siblings to cut edge crossings.
PASSES = 4
#: Where the first wedge starts: twelve o'clock.
START = -math.pi / 2


def label(title: str, n: int = LABEL_CHARS) -> str:
    """A starter's title as the panel shows it: cut at [n] characters, an ellipsis last."""
    title = " ".join(title.split())
    return title if len(title) <= n else title[:n - 1].rstrip() + "…"


def _label_px(title: str) -> float:
    return max(NODE_PX, len(label(title)) * CHAR_PX + 12)


def chains(model: dict) -> list[list[str]]:
    """The map's items grouped by in-map edges, each chain's ids sorted, in wheel order.

    Wheel order: chains of several first, the largest first, then the edge-less ones; a
    tie goes to the smallest id. Sorting on ids, not the note's line order, is what keeps
    a chain in its wedge when an item's line moves.
    """
    ids = [n["id"] for n in model["nodes"]]
    parent = {i: i for i in ids}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in _inner(model):
        parent[find(a)] = find(b)
    groups: dict[str, list[str]] = {}
    for i in ids:
        groups.setdefault(find(i), []).append(i)
    out = [sorted(g) for g in groups.values()]
    out.sort(key=lambda g: (len(g) == 1, -len(g), g[0]))
    return out


def _inner(model: dict) -> list[tuple[str, str]]:
    """In-map edges, blocker → waiter, without repeats or self-loops."""
    inside = {n["id"] for n in model["nodes"]}
    seen = dict.fromkeys((a, b) for a, b, _ in model["edges"]
                         if a in inside and b in inside and a != b)
    return list(seen)


def _parents(model: dict) -> dict[str, list[str]]:
    """Each item's in-map blockers, in the order the model's edges name them — the
    `after::` order of its line."""
    par: dict[str, list[str]] = {n["id"]: [] for n in model["nodes"]}
    for a, b in _inner(model):
        par[b].append(a)
    return par


def starters(model: dict) -> list[str]:
    """Items nothing in the map points at, sorted. A chain that is all cycle (bad data:
    every item waits on another) gets its smallest id, so it still has a way in."""
    par = _parents(model)
    out = {i for i, ps in par.items() if not ps}
    for chain in chains(model):
        if not out.intersection(chain):
            out.add(chain[0])
    return sorted(out)


def depths(model: dict) -> dict[str, int]:
    """The longest run of in-map blockers above each item: a starter is 0.

    An item caught in a cycle (bad data) is placed one beyond its deepest blocker
    that is not, so it still gets a ring.
    """
    par = _parents(model)
    roots = set(starters(model))
    kids: dict[str, list[str]] = {i: [] for i in par}
    for b, ps in par.items():
        for a in ps:
            kids[a].append(b)
    depth = {i: 0 for i in roots}
    waiting = {i: len(ps) for i, ps in par.items() if i not in roots}
    ready = sorted(roots)
    while ready:
        a = ready.pop(0)
        for b in sorted(kids[a]):
            if b in roots:
                continue
            depth[b] = max(depth.get(b, 0), depth[a] + 1)
            waiting[b] -= 1
            if waiting[b] == 0:
                ready.append(b)
    for i in sorted(par):
        if i not in depth:
            known = [depth[p] for p in par[i] if p in depth]
            depth[i] = (max(known) + 1) if known else 1
    return depth


def _circular_mean(angles: list[float]) -> float:
    return math.atan2(sum(math.sin(a) for a in angles), sum(math.cos(a) for a in angles))


def place(model: dict) -> dict:
    """One effort's wheel, centred on its origin at (0, 0).

    Returns `{'nodes': {id: {'x', 'y', 'angle', 'depth', 'chain', 'starter', 'label'}},
    'outside': {id: {'x', 'y', 'angle'}}, 'wedges': [{'chain', 'start', 'span', 'size'}],
    'inner': r, 'outer': r, 'radius': r}`, angles in radians, where
    `label` is the cut title a named starter shows ("" for every other node), `inner` the
    starters' ring, `outer` the outside nodes' ring and `radius` what the wheel covers.
    """
    by_id = {n["id"]: n for n in model["nodes"]}
    groups = chains(model)
    par = _parents(model)
    depth = depths(model)
    roots = set(starters(model))
    named = {i for g in groups if len(g) > 1 for i in g if i in roots}
    total = sum(len(g) for g in groups)
    # A gap after each wedge that borders a chain of several; edge-less items, a run of
    # single spokes, sit side by side, or forty of them would leave a third of the wheel
    # empty.
    gaps = [WEDGE_GAP if len(groups) > 1 and (len(g) > 1 or len(groups[(k + 1) % len(groups)]) > 1)
            else 0.0 for k, g in enumerate(groups)]
    free = 2 * math.pi - sum(gaps)
    spans = [free * len(g) / total for g in groups] if total else []
    # The inner ring fits each wedge's starters side by side, and all of them around it.
    widths = {i: _label_px(by_id[i]["title"]) if i in named else NODE_PX for i in roots}
    need = [sum(widths[i] for i in g if i in roots) for g in groups]
    inner = max([MIN_INNER, sum(need) / (2 * math.pi)]
                + [n / s for n, s in zip(need, spans) if s > 0])

    nodes: dict[str, dict] = {}
    wedges = []
    a0 = START
    for c, (g, span, gap) in enumerate(zip(groups, spans, gaps)):
        wedges.append({"chain": c, "start": round(a0, 6), "span": round(span, 6),
                       "size": len(g)})
        _wedge(g, a0, span, inner, par, depth, roots, widths, nodes)
        for i in g:
            nodes[i].update(chain=c, starter=i in roots,
                            label=label(by_id[i]["title"]) if i in named else "")
        a0 += span + gap

    reach = max([inner] + [math.hypot(p["x"], p["y"]) for p in nodes.values()])
    # A crowded ring grows until every outside node has its gap (it is never crowded
    # in practice: the largest real map has two outside nodes).
    outer = max(reach + OUTER_GAP,
                len(model["outside"]) * NODE_PX * 1.4 / (2 * math.pi))
    outside = _outer_ring(model, nodes, outer)
    return {"nodes": nodes, "outside": outside, "wedges": wedges, "inner": round(inner, 1),
            "outer": round(outer, 1) if outside else round(reach, 1),
            "radius": round((outer if outside else reach) + 40, 1)}


def _wedge(ids, a0, span, inner, par, depth, roots, widths, out) -> None:
    """Lay one chain into the wedge [a0, a0 + span].

    A radial tree: each item hangs under one blocker — its deepest, the first of those
    in its line's `after::` order — and every subtree gets a slice of the wedge sized by
    how many items it holds, so a branch fans out from what it waits on. Items sit at
    the middle of their slice, nudged apart along their ring where they would touch:
    starters on the inner ring, kept a label's width apart, every deeper level on a ring
    of its own.
    """
    near: dict[str, list[str]] = {i: list(par[i]) for i in ids}
    for i in ids:
        for p in par[i]:
            near[p].append(i)
    edges = [(p, i) for i in ids for p in par[i]]
    key, best = None, None
    for _ in range(PASSES):
        placed: dict[str, dict] = {}
        _lay(ids, _sectors(ids, span, par, depth, roots, key), inner, a0, span, depth,
             roots, widths, placed)
        crossed = crossings(edges, placed)
        if best is None or crossed < best[0]:
            best = (crossed, placed)
        # Order each set of siblings by where its neighbours landed, and lay the wedge
        # again; the pass with the fewest crossings wins, the earliest on a tie.
        off = {i: (placed[i]["angle"] - a0) % (2 * math.pi) for i in ids}
        key = {i: sum(off[j] for j in [i, *near[i]]) / (1 + len(near[i])) for i in ids}
    out.update(best[1])


def crossings(edges, at) -> int:
    """How many pairs of [edges], drawn straight between their ends in [at], cross.
    Edges sharing an end do not count."""
    def side(a, b, c):
        return (c[1] - a[1]) * (b[0] - a[0]) - (b[1] - a[1]) * (c[0] - a[0]) > 0

    segs = [(s, t, (at[s]["x"], at[s]["y"]), (at[t]["x"], at[t]["y"])) for s, t in edges]
    n = 0
    for k, (s1, t1, p1, p2) in enumerate(segs):
        for s2, t2, p3, p4 in segs[k + 1:]:
            if {s1, t1} & {s2, t2}:
                continue
            n += side(p1, p2, p3) != side(p1, p2, p4) and side(p3, p4, p1) != side(p3, p4, p2)
    return n


def _lay(ids, want, inner, a0, span, depth, roots, widths, out) -> None:
    first = sorted((i for i in ids if i in roots), key=lambda i: (want[i], i))
    _ring(first, [want[i] for i in first], [widths[i] for i in first], inner, a0, span,
          0, out)
    levels: dict[int, list[str]] = {}
    for i in ids:
        if i not in roots:
            levels.setdefault(depth[i], []).append(i)
    r = inner
    for d in sorted(levels):
        r += RING_STEP
        row = sorted(levels[d], key=lambda i: (want[i], i))
        while row:
            fit = max(1, int(span * r // NODE_PX))
            chunk, row = row[:fit], row[fit:]
            _ring(chunk, [want[i] for i in chunk], [NODE_PX] * len(chunk), r, a0, span,
                  d, out)
            if row:
                r += ROW_STEP


def _sectors(ids, span, par, depth, roots, key=None) -> dict[str, float]:
    """Each item's wanted offset into the wedge: the middle of its subtree's slice.
    Siblings share their parent's slice in [key] order, else in id order."""
    primary: dict[str, str] = {}
    for i in ids:
        if i in roots:
            continue
        above = [p for p in par[i] if depth[p] < depth[i]]
        if above:
            deepest = max(depth[p] for p in above)
            primary[i] = next(p for p in above if depth[p] == deepest)
    kids: dict[str, list[str]] = {i: [] for i in ids}
    for i, p in primary.items():
        kids[p].append(i)
    weight: dict[str, int] = {}

    def size(i):
        if i not in weight:
            weight[i] = 1 + sum(size(k) for k in kids[i])
        return weight[i]

    order = (lambda g: sorted(g, key=lambda i: (round(key[i], 6), i))) if key else sorted
    tops = order(i for i in ids if i not in primary)
    want: dict[str, float] = {}

    def share(group, lo, width):
        total = sum(size(i) for i in group)
        for i in group:
            part = width * size(i) / total
            want[i] = lo + part / 2
            if kids[i]:
                share(order(kids[i]), lo, part)
            lo += part

    share(tops, 0.0, span)
    return want


def _ring(row, want, widths, r, a0, span, d, out) -> None:
    """Put [row] on the ring of radius [r] at offsets near [want] into the wedge."""
    for i, a in zip(row, _spread(want, [w / r for w in widths], span)):
        out[i] = {"x": round(r * math.cos(a0 + a), 1), "y": round(r * math.sin(a0 + a), 1),
                  "angle": a0 + a, "depth": d}


def _spread(want: list[float], sizes: list[float], span: float) -> list[float]:
    """Offsets in [0, span] as near [want] (sorted) as keeping each its angular [sizes]
    from its neighbours allows. A row that cannot fit is spread evenly instead."""
    if sum(sizes) > span + 1e-9:
        return [span * (k + 0.5) / len(want) for k in range(len(want))]
    lo, hi = sizes[0] / 2, span - sizes[-1] / 2
    at = [min(max(w, lo), hi) for w in want]
    for k in range(1, len(at)):
        at[k] = max(at[k], at[k - 1] + (sizes[k - 1] + sizes[k]) / 2)
    if at[-1] > hi:
        at[-1] = hi
        for k in range(len(at) - 2, -1, -1):
            at[k] = min(at[k], at[k + 1] - (sizes[k] + sizes[k + 1]) / 2)
    return at


def _unit(key: str) -> float:
    """A fixed fraction in [0, 1) for [key]: its first 8 hex of sha1."""
    return int(hashlib.sha1(key.encode("utf-8")).hexdigest()[:8], 16) / 2 ** 32


def _outer_ring(model: dict, nodes: dict, r: float) -> dict:
    """Each outside node on a ring of radius [r], facing the items it points at. One that
    only waits on the whole effort (`holds`) takes an angle from its id alone, not from
    how many others there are. Neighbours too close are pushed apart along the ring, in
    angle order then id, and the last is kept clear of the first.

    So another outside node coming or going moves a node only when the two were close
    enough that one pushed the other, and then by at most that push. The exception is a
    ring crowded enough to grow (about 24 nodes or more; no real map comes close), where
    any arrival or departure changes the radius and so moves them all."""
    targets: dict[str, list[float]] = {o["id"]: [] for o in model["outside"]}
    for a, b, _ in model["edges"]:
        if a in targets and b in nodes:
            targets[a].append(nodes[b]["angle"])
        elif b in targets and a in nodes:
            targets[b].append(nodes[a]["angle"])
    ids = sorted(targets)
    loose = [o for o in ids if not targets[o]]
    want = {o: _circular_mean(targets[o]) for o in ids if targets[o]}
    for o in loose:
        want[o] = START + 2 * math.pi * _unit(o)
    order = sorted(ids, key=lambda o: (want[o] % (2 * math.pi), o))
    gap = min(NODE_PX * 1.4 / r, 2 * math.pi / max(1, len(order)))
    placed: list[float] = []
    for o in order:
        a = want[o] % (2 * math.pi)
        if placed and a - placed[-1] < gap:
            a = placed[-1] + gap
        placed.append(a)
    if len(placed) > 1 and placed[-1] > placed[0] + 2 * math.pi - gap:
        placed[-1] = placed[0] + 2 * math.pi - gap
        for k in range(len(placed) - 2, 0, -1):
            placed[k] = min(placed[k], placed[k + 1] - gap)
    return {o: {"x": round(r * math.cos(a), 1), "y": round(r * math.sin(a), 1), "angle": a}
            for o, a in zip(order, placed)}


def centre(name: str) -> str:
    """The id a bridge to the whole effort [name] ends at: its wheel's centre."""
    return f"{MAP_ID}:{name}"


def arrange(wheels: list[dict], bridges: list[tuple[str, str]] = ()) -> dict:
    """Place whole wheels in one frame and resolve each bridge to its two ends.

    [wheels] are `place` results, each with a `name`. The first is the starting wheel, at
    the origin. Any other says where it goes: `at`, the (x, y) its centre already has,
    which is kept as it is, or `towards`, the (wheel name, outside node id) it was opened
    from. A wheel with neither, or whose source is gone, opens to the right of the first.
    [bridges] are (node id, node id) pairs across wheels; `centre(name)` ends one at a
    wheel's centre.

    Returns `{'wheels': [{'name', 'cx', 'cy', 'radius'}], 'nodes': {id: {'x', 'y'}},
    'bridges': [(id, id, x1, y1, x2, y2)]}`, every position in that one frame.
    """
    spots: dict[int, tuple[float, float]] = {
        k: (0.0, 0.0) if k == 0 else w["at"] for k, w in enumerate(wheels)
        if k == 0 or "at" in w}
    named = {w.get("name"): k for k, w in reversed(list(enumerate(wheels)))}
    for k, w in enumerate(wheels):
        if k in spots:
            continue
        name, node = w.get("towards", ("", ""))
        source = named.get(name)
        if source not in spots:
            source, node = 0, ""
        toward = wheels[source]["outside"].get(node, {"angle": 0.0})["angle"]
        spots[k] = _land([(*spots[o], wheels[o]["radius"]) for o in spots],
                         (*spots[source], wheels[source]["radius"]), toward, w["radius"])

    nodes: dict[str, dict] = {}
    # Items first: one that is also an outside node elsewhere is where its own wheel has it.
    for part in ("nodes", "outside"):
        for k, w in enumerate(wheels):
            cx, cy = spots[k]
            for i, p in w[part].items():
                nodes.setdefault(i, {"x": round(p["x"] + cx, 1), "y": round(p["y"] + cy, 1)})
    for k, w in enumerate(wheels):
        nodes[centre(w.get("name", ""))] = dict(zip("xy", spots[k]))
    return {"wheels": [{"name": w.get("name", ""), "cx": spots[k][0], "cy": spots[k][1],
                        "radius": w["radius"]} for k, w in enumerate(wheels)],
            "nodes": nodes,
            "bridges": [(a, b, nodes[a]["x"], nodes[a]["y"], nodes[b]["x"], nodes[b]["y"])
                        for a, b in bridges if a in nodes and b in nodes]}


def _land(taken, source, toward: float, r: float) -> tuple[float, float]:
    """The centre of a new wheel of radius [r], just beyond [source] at the angle nearest
    [toward] where it touches none of [taken]; wheels are (x, y, radius).

    Each other wheel blocks one arc of the circle the new centre can lie on, so the nearest
    free angle is [toward] itself or an end of an arc. Ringed in at that distance, it tries
    a wheel's gap further out."""
    sx, sy, sr = source
    reach = sr + r + WHEEL_GAP
    while True:
        arcs = []
        for x, y, other in taken:
            away, need = math.hypot(x - sx, y - sy), other + r + WHEEL_GAP
            if away == 0 or reach >= away + need or reach <= away - need:
                continue                       # the source itself, or out of reach all round
            cos = (reach ** 2 + away ** 2 - need ** 2) / (2 * reach * away)
            arcs.append((math.atan2(y - sy, x - sx), math.acos(max(-1.0, cos))))
        ends = [mid + side * (half + 1e-6) for mid, half in arcs for side in (1, -1)]
        free = [a for a in [toward, *ends]
                if all(_apart(a, mid) >= half for mid, half in arcs)]
        if free:
            a = min(free, key=lambda a: _apart(a, toward))
            return round(sx + reach * math.cos(a), 1), round(sy + reach * math.sin(a), 1)
        reach += WHEEL_GAP


def _apart(a: float, b: float) -> float:
    """The angle between two directions, 0 to pi."""
    return abs((a - b + math.pi) % (2 * math.pi) - math.pi)


__all__ = ["LABEL_CHARS", "arrange", "centre", "chains", "crossings", "depths", "label", "place",
           "starters"]
