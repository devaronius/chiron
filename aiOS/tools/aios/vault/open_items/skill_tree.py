"""The side panel's page: an effort's task flow drawn as a skill tree.

Plain SVG and vanilla JS, nothing fetched but `/flow.json` from the server that served
it, so it draws offline. The server puts each node's place (`layout.place`, and
`layout.arrange` once several wheels are open) in the JSON; this page only draws it, and
redraws only when the flow changed, keeping the reader's pan, zoom and pinned drawer
across the 3 s polls.

A double-click on an outside node opens its effort's wheel beside this one, and one on
that wheel's centre closes it. Which wheels are open, and where, is held here and sent
with every poll, so the server keeps no state and a reload starts over.

Read-only like the server: the drawer's one action copies a `--claim` command for the
reader to run in their own session.
"""

#: `{{effort}}` is replaced, HTML-escaped, with the effort's basename.
PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{effort}} · skill tree</title>
<style>
  :root { --bg: #120f0c; --bg2: #2a2118; --ink: #e6ded2; --muted: #9a8f80;
          --gold: #e8c46a; --rust: #c0693c; --line: #4d4436; --card: #1e1912f2;
          --edge: #3a3026; }
  * { box-sizing: border-box; }
  html, body { height: 100%; margin: 0; }
  body { font: 13px -apple-system, system-ui, "Segoe UI", sans-serif; color: var(--ink);
         background: radial-gradient(circle at 50% 45%, var(--bg2) 0%, var(--bg) 75%);
         background-color: var(--bg); display: flex; flex-direction: column;
         overflow: hidden; }
  header { padding: 10px 16px 6px; display: flex; flex-wrap: wrap; gap: 4px 12px;
           align-items: baseline; }
  h1 { font-size: 15px; margin: 0; color: var(--gold); font-weight: 600; }
  #stamp { color: var(--muted); font-size: 11px; }
  #tools { margin-left: auto; display: flex; gap: 4px; }
  button { font: inherit; background: #2a241d; color: var(--ink); border: 1px solid #5a4a36;
           border-radius: 4px; padding: 2px 8px; cursor: pointer; }
  button:hover { background: #3a3026; }
  #key { padding: 0 16px 6px; font-size: 11px; color: var(--muted); line-height: 1.6; }
  #key span { margin-right: 10px; white-space: nowrap; }
  #key[hidden] { display: none; }
  #left { margin: 0 8px 6px; flex: none; border: 1px solid #5a4a36; border-radius: 6px;
          background: var(--card); overflow: hidden; }
  #left[hidden] { display: none; }
  #left h2 { margin: 0; padding: 7px 12px 5px; font-size: 13px; color: var(--gold);
             font-weight: 600; }
  /* Five rows, and half of the next so it is plain that the list goes on. */
  #rows { --row: 28px; max-height: calc(var(--row) * 5.5); overflow-y: auto; }
  #rows.fits { max-height: none; }
  #rows button { display: flex; align-items: center; gap: 12px; width: 100%;
                 height: var(--row); text-align: left; background: none; border: 0;
                 border-top: 1px solid var(--edge); border-radius: 0; padding: 0 12px; }
  #rows button:hover, #rows button:focus-visible { background: #3a3026; }
  #rows button > * { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  #rows .t { flex: 1 1 0; min-width: 50%; }
  #rows .m { flex: 0 1 auto; color: var(--muted); font-size: 12px; }
  #rows .ready .m { color: var(--gold); }
  #stage { flex: 1; min-height: 0; position: relative; }
  svg#map { width: 100%; height: 100%; display: block; cursor: grab; touch-action: none;
            user-select: none; -webkit-user-select: none; }
  svg#map.drag { cursor: grabbing; }
  .ring { fill: none; stroke: #8a6f4533; stroke-width: 1.2; }
  .e { stroke: var(--line); stroke-width: 1.2; fill: none; }
  .e.lit { stroke: var(--gold); stroke-width: 2.4; filter: url(#glow); }
  .e.cut { stroke: var(--rust); stroke-width: 1.6; stroke-dasharray: 5 4; opacity: .75; }
  .e.out { stroke: #8a8a8a; stroke-dasharray: 4 3; }
  .e.bridge { stroke: #8f7f66; stroke-width: 1.8; }
  .e.bridge.lit { stroke: var(--gold); stroke-width: 2.4; }
  .e.bridge.cut { stroke: var(--rust); stroke-width: 1.6; }
  .e.trunk { stroke: #6b5a3e; stroke-width: 1; stroke-dasharray: 2 4; opacity: .7; }
  .e.trunk.lit { stroke: #b8995a; }
  .e.hi { stroke: #fff3c4; stroke-width: 2.6; opacity: 1; }
  .e.trunk.hi { stroke: #fff3c4; stroke-width: 1.4; }
  .e.bridge.hi { stroke: #fff3c4; stroke-width: 2.6; }
  .e.cut.hi { stroke: var(--rust); opacity: 1; }
  .origin.shut { cursor: pointer; }
  .n { cursor: pointer; }
  .n text { text-anchor: middle; dominant-baseline: central; pointer-events: none; }
  .n .icon { font-size: 10px; fill: #fff; }
  .n .label { font-size: 10px; fill: var(--gold); paint-order: stroke;
              stroke: var(--bg); stroke-width: 3px; }
  .n.removed { opacity: .38; }
  .n.blocked .body { opacity: .85; }
  .n.pinned .body { stroke: #fff !important; stroke-width: 2.6 !important; }
  .dim { opacity: .14 !important; }
  .pulse { fill: none; stroke: #fff; stroke-width: 1.6; transform-box: fill-box;
           transform-origin: center; animation: pulse 1.6s ease-out infinite; }
  @keyframes pulse { from { transform: scale(1); opacity: .9; }
                     to { transform: scale(1.9); opacity: 0; } }
  @media (prefers-reduced-motion: reduce) { .pulse { animation: none; opacity: .7; } }
  #card { position: fixed; pointer-events: none; background: var(--card);
          border: 1px solid #8a6f45; border-radius: 4px; padding: 6px 9px; max-width: 260px;
          font-size: 12px; display: none; z-index: 3; }
  #card .t { color: var(--gold); font-weight: 600; margin-bottom: 2px; }
  #card .m { color: var(--muted); }
  #drawer { position: absolute; left: 8px; right: 8px; bottom: 8px; max-height: 58%;
            overflow: auto; background: var(--card); border: 1px solid #5a4a36;
            border-radius: 6px; padding: 12px 14px; z-index: 2; }
  #drawer[hidden] { display: none; }
  /* The drawer can open over the node just clicked: the second click of a double-click
     has to reach the node, not the drawer. */
  #drawer.through { pointer-events: none; }
  #drawer h2 { margin: 0 28px 4px 0; font-size: 14px; color: var(--gold); }
  #drawer .close { position: absolute; right: 8px; top: 8px; }
  #drawer .meta { color: var(--muted); font-size: 12px; margin-bottom: 8px; }
  #drawer .desc { white-space: pre-wrap; line-height: 1.45; margin: 8px 0; }
  #drawer dl { margin: 8px 0; display: grid; grid-template-columns: max-content 1fr;
               gap: 3px 10px; font-size: 12px; }
  #drawer dt { color: var(--muted); }
  #drawer dd { margin: 0; overflow-wrap: anywhere; }
  #drawer ul { margin: 4px 0 8px; padding-left: 18px; font-size: 12px; }
  #drawer li { margin: 2px 0; }
  #drawer h3 { font-size: 12px; color: var(--muted); margin: 10px 0 2px;
               font-weight: 600; }
  #drawer a { color: #8ecae6; }
  code { color: #8ecae6; font-family: ui-monospace, Menlo, monospace; font-size: 12px; }
  .chip { background: none; border: 0; padding: 0; color: #8ecae6; cursor: pointer;
          text-align: left; }
  .chip:hover { text-decoration: underline; background: none; }
  .claim { display: flex; gap: 8px; align-items: center; margin-top: 10px;
           flex-wrap: wrap; }
  .claim code { background: #0006; padding: 3px 6px; border-radius: 3px;
                overflow-wrap: anywhere; }
  #empty[hidden] { display: none; }
  #empty { position: absolute; inset: 0; display: flex; align-items: center;
           justify-content: center; color: var(--muted); pointer-events: none; }
</style></head>
<body>
<header>
  <h1>{{effort}}</h1><span id="stamp">loading…</span>
  <span id="tools">
    <button id="zin" title="Zoom in">+</button><button id="zout" title="Zoom out">−</button>
    <button id="fit" title="Fit every open wheel">fit</button>
    <button id="leftb" title="Show or hide what is left to do">left</button>
    <button id="keyb" title="Show or hide the key">key</button>
  </span>
</header>
<div id="key" hidden></div>
<section id="left" aria-label="left to do"><h2 id="count"></h2><div id="rows"></div></section>
<div id="stage">
  <svg id="map" preserveAspectRatio="xMidYMid meet" aria-label="skill tree">
    <defs>
      <filter id="glow" x="-50%" y="-50%" width="200%" height="200%">
        <feGaussianBlur stdDeviation="2.2" result="b"/>
        <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
      </filter>
    </defs>
    <g id="rings"></g><g id="edges"></g><g id="nodes"></g>
  </svg>
  <div id="empty" hidden>no items in this effort</div>
  <aside id="drawer" hidden></aside>
</div>
<div id="card"></div>
<script>
"use strict";
const NS = "http://www.w3.org/2000/svg";
// A small glyph per `needs::` type; colour comes from the server (graph.TYPE_STYLES).
const ICON = { grilling: "?", research: "◎", plan: "☰", prototype: "✦", task: "◆",
               build: "⚒", review: "✎", story: "#", effort: "◈", "?": "·" };
const CLAIM = "python3 aiOS/tools/vault/open-items.py --claim ";
const $ = id => document.getElementById(id);
const svg = $("map");
let flow = null, last = "", view = null, pinned = null, pinnedSig = "", hovered = null;
let G = null;            // the graph of the current draw
// The wheels opened beside the starting one, in order: {effort, x, y} once the server has
// placed it, {effort, from, node} until then.
let opened = [], fitNext = false;

function el(tag, attrs, parent) {
  const e = document.createElementNS(NS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(e);
  return e;
}
function h(tag, text, cls) {
  const e = document.createElement(tag);
  if (text != null) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}
function style(type) { return flow.types[type] || flow.types["?"]; }
function words(kind) { return (flow.states[kind] || { words: kind }).words; }

// One outside node can hang on two wheels, so its key carries the wheel; an item's is its id.
function keyOn(w, id) { return w.items.has(id) ? id : w.effort + "/" + id; }

function graph(f) {
  const wheels = [f, ...f.wheels], mine = new Map(), out = new Map(), whole = new Map();
  const par = new Map(), kid = new Map();
  for (const w of wheels) {
    w.items = new Set(w.nodes.map(n => n.id));
    whole.set(w.centre, { title: "all of " + w.effort, effort: w.effort });
    for (const n of w.nodes) { n.wheel = w.effort; mine.set(n.id, n); }
    for (const n of w.outside) { n.wheel = w.effort; out.set(keyOn(w, n.id), n); }
  }
  for (const id of [...mine.keys(), ...out.keys(), ...whole.keys()]) { par.set(id, []); kid.set(id, []); }
  const join = (a, b) => { if (par.has(a) && par.has(b)) { par.get(b).push(a); kid.get(a).push(b); } };
  for (const w of wheels) for (const [a, b] of w.edges)
    if (a !== f.map_id) join(keyOn(w, a), keyOn(w, b));
  for (const l of f.bridges) join(l.a, l.b);
  return { wheels, mine, out, whole, par, kid, get: id => mine.get(id) || out.get(id) || whole.get(id) };
}

function draw(f) {
  flow = f; G = graph(f);
  const rings = $("rings"), edges = $("edges"), nodes = $("nodes");
  rings.replaceChildren(); edges.replaceChildren(); nodes.replaceChildren();
  $("empty").hidden = f.nodes.length > 0 || f.wheels.length > 0;
  G.lines = []; G.els = new Map(); G.origins = new Map();
  for (const l of f.bridges)
    G.lines.push({ a: l.a, b: l.b,
      el: el("line", { x1: l.x1, y1: l.y1, x2: l.x2, y2: l.y2, class: `e bridge ${l.state}` }, edges) });
  for (const w of G.wheels) wheel(w, w !== f, rings, edges, nodes);
  key(); left();
  if (pinned && !G.get(pinned)) pinned = null;
  if (!pinned) $("drawer").hidden = true;
  else if (pinSig(pinned) === pinnedSig) mark(pinned);
  else pin(pinned);
  if (hovered && G.get(hovered)) {
    const shown = $("card").style.display === "block";
    trace(hovered);
    if (shown) card(hovered);  // a poll that changed its state or claim shows at once
  } else { hovered = null; $("card").style.display = "none"; }
}

function wheel(f, shuts, rings, edges, nodes) {
  const { cx, cy } = f;
  el("circle", { cx, cy, r: f.inner, class: "ring" }, rings);
  if (f.outside.length) el("circle", { cx, cy, r: f.outer, class: "ring" }, rings);

  const map = flow.map_id;
  const at = id => id === map ? { x: cx, y: cy } : G.get(keyOn(f, id));
  const kindOf = id => (G.mine.get(id) || {}).kind;
  // The origin reaches each chain through its named starters; a loose item needs no trunk.
  for (const n of f.nodes) if (n.starter && n.label) {
    const look = n.kind === "removed" ? "cut" : n.kind === "done" ? "trunk lit" : "trunk";
    G.lines.push({ a: null, b: n.id,
      el: el("line", { x1: cx, y1: cy, x2: n.x, y2: n.y, class: "e " + look }, edges) });
  }
  for (const [a, b] of f.edges) {
    const p = at(a), q = at(b);
    if (!p || !q) continue;
    let cls = "e";
    if (kindOf(a) === "removed" || kindOf(b) === "removed") cls += " cut";
    else if (f.items.has(a) && f.items.has(b)) { if (kindOf(a) === "done" && kindOf(b) === "done") cls += " lit"; }
    else cls += " out";
    G.lines.push({ a: a === map ? null : keyOn(f, a), b: keyOn(f, b),
      el: el("line", { x1: p.x, y1: p.y, x2: q.x, y2: q.y, class: cls }, edges) });
  }

  // The origin: the effort, and how much of it is done.
  const o = el("g", { class: "origin" + (shuts ? " shut" : ""), transform: `translate(${cx},${cy})` }, nodes);
  if (shuts) o.addEventListener("dblclick", () => shut(f.effort));
  G.origins.set(f.effort, o);
  el("circle", { r: 34, fill: "#1e1912", stroke: "#8a6f45", "stroke-width": 2 }, o);
  const fr = f.total ? f.done / f.total : 0, ar = 29;
  if (fr >= 1) el("circle", { r: ar, fill: "none", stroke: "var(--gold)", "stroke-width": 3 }, o);
  else if (fr > 0) el("path", { d: `M0 ${-ar} A${ar} ${ar} 0 ${fr > .5 ? 1 : 0} 1 ` +
      `${ar * Math.sin(2 * Math.PI * fr)} ${-ar * Math.cos(2 * Math.PI * fr)}`,
      fill: "none", stroke: "var(--gold)", "stroke-width": 3 }, o);
  const name = f.effort.length > 14 ? f.effort.slice(0, 13) + "…" : f.effort;
  const t1 = el("text", { y: -5, "text-anchor": "middle", "font-size": 9, fill: "var(--gold)" }, o);
  t1.textContent = name;
  const t2 = el("text", { y: 9, "text-anchor": "middle", "font-size": 11, fill: "#ddd" }, o);
  t2.textContent = `${f.done}/${f.total}`;
  el("title", {}, o).textContent = `${f.effort}: ${f.done} of ${f.total} done` +
                                   (shuts ? " · double-click to close" : "");

  for (const n of f.nodes) G.els.set(n.id, item(n, nodes));
  for (const n of f.outside) G.els.set(keyOn(f, n.id), outside(n, keyOn(f, n.id), nodes));
}

// Open the effort an outside node belongs to, or close one opened before. The next flow
// says where the new wheel landed; every other one keeps the centre it was given.
function expand(n) {
  if (!n.effort || n.effort === flow.effort || opened.some(w => w.effort === n.effort)) return;
  opened.push({ effort: n.effort, from: n.wheel, node: n.id });
  fitNext = true; refresh();
}
function shut(effort) { opened = opened.filter(w => w.effort !== effort); refresh(); }

function wire(g, id) {
  g.addEventListener("pointerenter", ev => { hovered = id; trace(id); card(id, ev); });
  g.addEventListener("pointermove", ev => move(ev));
  g.addEventListener("pointerleave", () => { hovered = null; untrace(); });
  g.addEventListener("click", ev => { if (!moved) { ev.stopPropagation(); pin(id); } });
}

function item(n, parent) {
  const s = style(n.type);
  const g = el("g", { class: `n ${n.kind}` + (n.id === pinned ? " pinned" : ""),
                      transform: `translate(${n.x},${n.y})` }, parent);
  const live = n.kind === "done" || n.kind === "frontier" || n.kind === "claimed";
  const fill = live ? s.live : s.dim;
  const stroke = { done: s.stroke, frontier: "#fff", claimed: "#ffd166",
                   blocked: "#d08a4a", removed: "var(--rust)" }[n.kind] || s.stroke;
  const attrs = { fill, stroke, "stroke-width": n.kind === "frontier" || n.kind === "blocked" ? 2 : 1.4,
                  class: "body" };
  if (n.kind === "done") attrs.filter = "url(#glow)";
  if (n.kind === "removed") attrs["stroke-dasharray"] = "3 2";
  if (n.kind === "claimed") attrs["fill-opacity"] = .55;
  const big = !!n.label, r = big ? 12 : 9;
  if (n.kind === "frontier") el("circle", { r: r + 2, class: "pulse" }, g);
  if (big) el("rect", { ...attrs, x: -10, y: -10, width: 20, height: 20, transform: "rotate(45)",
                        stroke: n.kind === "frontier" || n.kind === "blocked" ? stroke : "var(--gold)",
                        "stroke-width": 2 }, g);
  else el("circle", { ...attrs, r }, g);
  if (n.kind === "claimed")    // half-lit: a half ring marks the session holding it
    el("path", { d: `M0 ${-r - 3} A${r + 3} ${r + 3} 0 0 1 0 ${r + 3}`, fill: "none",
                 stroke: "#ffd166", "stroke-width": 2 }, g);
  const glyph = n.kind === "removed" ? "✗" : n.kind === "blocked" ? (n.person ? "👤" : "🔒")
              : (ICON[n.type] || ICON["?"]);
  const ic = el("text", { class: "icon" }, g);
  ic.textContent = glyph;
  if (n.kind === "blocked") ic.setAttribute("font-size", 8);
  if (big) { const lb = el("text", { class: "label", y: 23 }, g); lb.textContent = n.label; }
  wire(g, n.id);
  return g;
}

function outside(n, id, parent) {
  const g = el("g", { class: "n outside", transform: `translate(${n.x},${n.y})` }, parent);
  el("circle", { r: 9, fill: "#17130f", stroke: "#b9a7d0", "stroke-width": 1.5,
                 "stroke-dasharray": "3 2", class: "body" }, g);
  const ic = el("text", { class: "icon" }, g);
  ic.textContent = ICON[n.type] || ICON["?"];
  wire(g, id);
  if (n.effort) {
    let timer;
    g.addEventListener("click", () => {
      $("drawer").classList.add("through"); clearTimeout(timer);
      timer = setTimeout(() => $("drawer").classList.remove("through"), 500);
    });
    g.addEventListener("dblclick", () => expand(n));
  }
  return g;
}

// Everything the node waits on, back to the centre, and everything it unblocks.
function lineage(id) {
  const up = new Set([id]), down = new Set([id]);
  const go = (x, next, into) => { for (const y of next.get(x) || []) if (!into.has(y)) { into.add(y); go(y, next, into); } };
  go(id, G.par, up); go(id, G.kid, down);
  return { all: new Set([...up, ...down]), up, down };
}
function trace(id) {
  const { all, up, down } = lineage(id);
  for (const [k, g] of G.els) g.classList.toggle("dim", !all.has(k));
  for (const l of G.lines) {
    const on = l.a === null ? up.has(l.b)
             : (up.has(l.a) && up.has(l.b)) || (down.has(l.a) && down.has(l.b));
    l.el.classList.toggle("dim", !on);
    l.el.classList.toggle("hi", on);
  }
  const touched = new Set([...all].map(k => G.get(k)).map(n => n.wheel || n.effort));
  for (const [effort, o] of G.origins) o.classList.toggle("dim", !touched.has(effort));
}
function untrace() {
  for (const g of [...G.els.values(), ...G.origins.values()]) g.classList.remove("dim");
  for (const l of G.lines) l.el.classList.remove("dim", "hi");
  $("card").style.display = "none";
}
function card(id, ev) {
  const n = G.get(id), c = $("card");
  c.replaceChildren(h("div", n.title, "t"));
  const bits = [n.type === "?" ? "untyped" : n.type, words(n.kind)];
  if (G.mine.has(id)) bits.push(n.assignee || "unassigned");
  if (n.claimed_by) bits.push("claimed by " + n.claimed_by);
  if (n.effort) bits.push("double-click opens " + n.effort);
  c.append(h("div", bits.join(" · "), "m"));
  c.style.display = "block"; if (ev) move(ev);
}
function move(ev) {
  const c = $("card"), w = c.offsetWidth, hh = c.offsetHeight;
  c.style.left = Math.min(ev.clientX + 14, innerWidth - w - 8) + "px";
  c.style.top = Math.min(ev.clientY + 12, innerHeight - hh - 8) + "px";
}

// What the drawer shows for [id]: rebuilt only when this changes, so a poll that changed
// some other item keeps the drawer's scroll and its "Copied" label.
function pinSig(id) {
  const names = ids => (ids || []).map(x => [x, (G.get(x) || {}).title]);
  return JSON.stringify([G.get(id), names(G.par.get(id)), names(G.kid.get(id))]);
}
function mark(id) { for (const [k, g] of G.els) g.classList.toggle("pinned", k === id); }
function pin(id) {
  pinned = id; pinnedSig = pinSig(id);
  mark(id);
  const n = G.get(id), d = $("drawer");
  d.replaceChildren();
  const x = h("button", "×", "close"); x.title = "Close"; x.onclick = unpin; d.append(x);
  d.append(h("h2", n.title));
  const inside = G.mine.has(id);
  const meta = [n.type === "?" ? "untyped" : n.type, words(n.kind)];
  if (inside) meta.push(n.assignee || "unassigned");
  if (n.claimed_by) meta.push("claimed by " + n.claimed_by);
  if (n.effort) meta.push("double-click the node to open " + n.effort);
  d.append(h("div", meta.join(" · "), "meta"));
  if (inside) {
    d.append(h("div", n.desc, "desc"));
    const dl = h("dl");
    const row = (k, v) => { dl.append(h("dt", k)); const dd = h("dd"); dd.append(v); dl.append(dd); };
    row("id", h("code", n.id));
    row("note", h("code", n.src));
    if (n.ticket) {
      let v = document.createTextNode("#" + n.ticket);
      if (/^https?:\/\//.test(n.ticket_url)) {
        v = h("a", "#" + n.ticket); v.href = n.ticket_url; v.target = "_blank"; v.rel = "noopener";
      }
      row("ticket", v);
    }
    d.append(dl);
    if (n.trail.length) { d.append(h("h3", "History")); const ul = h("ul"); for (const t of n.trail) ul.append(h("li", t)); d.append(ul); }
  }
  const list = (title, ids) => {
    if (!ids.length) return;
    d.append(h("h3", title)); const ul = h("ul");
    for (const o of ids) {
      if (G.whole.has(o)) { ul.append(h("li", G.get(o).title)); continue; }
      const li = h("li"), b = h("button", (G.get(o) || { title: o }).title, "chip");
      b.onclick = () => pin(o); li.append(b); ul.append(li);
    }
    d.append(ul);
  };
  list("Waits on", G.par.get(id) || []);
  list("Unblocks", G.kid.get(id) || []);
  if (inside) {
    const box = h("div", null, "claim"), cmd = CLAIM + id;
    const b = h("button", "Copy claim command");
    b.onclick = () => copy(cmd).then(ok => { b.textContent = ok ? "Copied" : "Copy failed"; setTimeout(() => b.textContent = "Copy claim command", 1500); });
    box.append(b, h("code", cmd)); d.append(box);
  }
  d.hidden = false;
}
function unpin() {
  pinned = null; $("drawer").hidden = true;
  if (G) for (const g of G.els.values()) g.classList.remove("pinned");
}
async function copy(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch (e) {}
  const t = h("textarea"); t.value = text; document.body.append(t); t.select();
  let ok = false; try { ok = document.execCommand("copy"); } catch (e) {}
  t.remove(); return ok;
}

function key() {
  const k = $("key"); k.replaceChildren();
  const present = new Set(G.wheels.flatMap(w => [...w.nodes, ...w.outside]).map(n => n.type));
  for (const t of Object.keys(ICON)) if (present.has(t)) {
    const s = h("span"), b = h("b", ICON[t]); b.style.color = style(t).stroke;
    s.append(b, " " + (t === "?" ? "untyped" : t)); k.append(s);
  }
  k.append(h("span", "◆ named diamond = starter · gold = done path · rust dashes = cut (scoped out)"),
           h("span", "pulsing ring = frontier · half ring = claimed · 🔒 blocked · 👤 waits on a person · ✗ scoped out · dashed ring = outside"),
           h("span", "double-click a dashed ring = open its effort · double-click an opened centre = close it · double-click a row of the list = centre it"));
}

// What is left to do, in words: a finished node glows, so on the tree alone the few still
// open are the hardest to see. What can start comes first, then by depth.
let onRow = false;       // the hover came from the list, not from the tree
function left() {
  const box = $("rows"), order = { frontier: 0, claimed: 1, blocked: 2 };
  const todo = G.wheels.flatMap(w => w.nodes).filter(n => n.kind in order)
    .sort((a, b) => order[a.kind] - order[b.kind] || a.depth - b.depth);
  const total = G.wheels.reduce((s, w) => s + w.total, 0);
  $("count").textContent = todo.length ? `Left to do: ${todo.length} of ${total}` : "Nothing left to do";
  box.classList.toggle("fits", todo.length <= 5);
  const focused = (document.activeElement && document.activeElement.dataset || {}).row;
  const scrolled = box.scrollTop;
  let refocus = null;
  // The row under the pointer is about to go, and a node that goes never sees it leave.
  if (onRow) { onRow = false; hovered = null; }
  box.replaceChildren();
  for (const n of todo) {
    const b = h("button", null, n.kind === "frontier" ? "ready" : "");
    const glyph = n.kind === "frontier" ? "▶" : n.kind === "claimed" ? "◐" : n.person ? "👤" : "🔒";
    const name = n.title + (n.ticket ? ` #${n.ticket}` : "") + (G.wheels.length > 1 ? ` · ${n.wheel}` : "");
    const waits = n.waits.length ? "waits on " + n.waits.join(", ") : "";
    const state = n.kind === "frontier" ? "ready · " + (n.assignee || "unassigned")
                : n.kind === "claimed" ? ["claimed by " + n.claimed_by, waits].filter(Boolean).join(" · ")
                : waits;
    b.append(h("span", `${glyph} ${name}`, "t"), h("span", state, "m"));
    // A narrow panel cuts either half short, so the tooltip carries both whole.
    b.title = `${name}\n${state}\nDouble-click to centre it on the map`;
    b.onclick = () => pin(n.id);
    b.ondblclick = () => centre(n.id);
    b.onpointerenter = () => { onRow = true; hovered = n.id; trace(n.id); };
    b.onpointerleave = () => { onRow = false; hovered = null; untrace(); };
    b.dataset.row = n.id;
    box.append(b);
    if (focused === n.id) refocus = b;
  }
  if (refocus) refocus.focus({ preventScroll: true });
  box.scrollTop = scrolled;
}

// Pan and zoom, by moving the viewBox. Kept across redraws.
function setView() { svg.setAttribute("viewBox", view.join(" ")); }
// The box around every open wheel.
function extent() {
  const ws = G ? G.wheels : [{ cx: 0, cy: 0, radius: 200 }];
  const x = Math.min(...ws.map(w => w.cx - w.radius)), y = Math.min(...ws.map(w => w.cy - w.radius));
  return [x, y, Math.max(...ws.map(w => w.cx + w.radius)) - x, Math.max(...ws.map(w => w.cy + w.radius)) - y];
}
function fit() { halt(); view = extent(); setView(); }
// Glide to a node, close enough to read its neighbours, in the middle of what the drawer
// leaves uncovered. Any pan or zoom of the reader's own stops it.
let gliding = 0;
function halt() { cancelAnimationFrame(gliding); }
function centre(id) {
  const n = G.get(id); if (!n || !view) return;
  halt();
  const box = $("stage").getBoundingClientRect(), d = $("drawer");
  const hidden = d.hidden ? 0 : box.bottom - d.getBoundingClientRect().top;
  if (box.height <= hidden) return;      // too low a panel to show it anywhere
  // What the stage shows now, which is more than the viewBox when their shapes differ.
  const wide = Math.max(view[2], view[3] * box.width / box.height), tall = box.height / box.width;
  const from = [view[0] - (wide - view[2]) / 2, view[1] - (wide * tall - view[3]) / 2, wide, wide * tall];
  // Never so close that the rings on either side (`layout.RING_STEP`, 52) fall outside.
  const near = 160 * box.width / Math.min(box.width, box.height - hidden);
  const w = Math.min(wide, Math.max(flow.radius * 0.7, near)), hh = w * tall;
  const covered = hidden * w / box.width;
  const to = [n.x - w / 2, n.y - (hh - covered) / 2, w, hh];
  const ms = matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 450;
  const start = performance.now();
  const step = now => {
    const t = ms ? Math.min(Math.max((now - start) / ms, 0), 1) : 1, e = t * t * (3 - 2 * t);
    view = from.map((v, i) => v + (to[i] - v) * e); setView();
    if (t < 1) gliding = requestAnimationFrame(step);
  };
  gliding = requestAnimationFrame(step);
}
function zoom(k, cx, cy) {
  halt();
  const [, , w, hh] = extent(), R = flow ? flow.radius : 200;
  k = Math.min(Math.max(view[2] * k, R * 0.15), Math.max(w, hh) * 3) / view[2];
  if (cx == null) { cx = view[0] + view[2] / 2; cy = view[1] + view[3] / 2; }
  view = [cx - (cx - view[0]) * k, cy - (cy - view[1]) * k, view[2] * k, view[3] * k]; setView();
}
function toMap(ev) {
  const m = svg.getScreenCTM(); if (!m) return [0, 0];
  const p = new DOMPoint(ev.clientX, ev.clientY).matrixTransform(m.inverse());
  return [p.x, p.y];
}
svg.addEventListener("wheel", ev => {
  ev.preventDefault(); if (!view) return;
  const [x, y] = toMap(ev);
  zoom(Math.exp(ev.deltaY * (ev.ctrlKey ? 0.01 : 0.0015)), x, y);
}, { passive: false });
let drag = null, moved = false;
svg.addEventListener("pointerdown", ev => {
  if (!view) return;
  halt();
  drag = { x: ev.clientX, y: ev.clientY, v: view.slice(), m: svg.getScreenCTM() }; moved = false;
});
addEventListener("pointermove", ev => {
  if (!drag) return;
  const dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
  if (!moved && Math.hypot(dx, dy) < 4) return;
  if (!moved) { moved = true; svg.classList.add("drag"); untrace(); }
  const s = drag.m ? drag.m.a : 1;
  view = [drag.v[0] - dx / s, drag.v[1] - dy / s, drag.v[2], drag.v[3]]; setView();
});
addEventListener("pointerup", () => { drag = null; svg.classList.remove("drag"); setTimeout(() => moved = false); });
svg.addEventListener("click", ev => { if (!moved && ev.target === svg) unpin(); });
addEventListener("keydown", ev => { if (ev.key === "Escape") unpin(); });
$("zin").onclick = () => view && zoom(1 / 1.25);
$("zout").onclick = () => view && zoom(1.25);
$("fit").onclick = fit;
$("leftb").onclick = () => { $("left").hidden = !$("left").hidden; };
$("keyb").onclick = () => { $("key").hidden = !$("key").hidden; };

function query() { return opened.length ? "?open=" + encodeURIComponent(JSON.stringify(opened)) : ""; }

async function refresh() {
  const asked = query();
  try {
    const f = await (await fetch("/flow.json" + asked, { cache: "no-store" })).json();
    if (asked !== query()) return;  // a wheel opened, closed or landed since: a newer answer is due
    opened = f.wheels.map(w => ({ effort: w.effort, x: w.cx, y: w.cy }));
    $("stamp").textContent = "updated " + new Date().toLocaleTimeString();
    const opening = fitNext; fitNext = false;
    const k = JSON.stringify([f.nodes, f.outside, f.edges, f.done, f.total, f.wheels, f.bridges]);
    if (k === last) return;
    last = k;
    draw(f);
    if (!view || opening) fit();
  } catch (e) {
    $("stamp").textContent = "server unreachable: " + e;
  }
}
refresh();
setInterval(refresh, 3000);
</script>
</body></html>
"""
