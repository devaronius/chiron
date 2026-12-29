#!/usr/bin/env python3
"""Tests for the live panel's page: what it draws, and hover, click and double-click.

The page's own script runs in node over a small stand-in for the DOM, against the real
server, so a gesture goes the whole way: event → query → `flow_json` → redraw. The stand-in
has no layout and no paint, so a test reads classes, positions and text, not looks.

Run: python3 -m unittest discover -s aiOS/tools/aios/vault/tests -p test_open_items_panel.py
"""
from __future__ import annotations

import itertools
import json
import pathlib
import shutil
import subprocess
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))   # aiOS/tools

from aios.vault.open_items import flow, layout, skill_tree  # noqa: E402
from aios.vault.open_items.items import scan_notes  # noqa: E402
from test_open_items_connected import A1, A2, A3, A4, B1, C1, ident, line, note, vault  # noqa: E402

SCRIPT = skill_tree.PAGE.split('<script>', 1)[1].split('</script>', 1)[0]

#: The part of the DOM the page uses. Events bubble, so `stopPropagation` counts.
DOM = r'''
class El {
  constructor(tag) { this.tag = tag; this.attrs = {}; this.kids = []; this.on = {};
    this.dataset = {}; this.style = {}; this.parent = null; this.own = ""; this.names = new Set();
    this.offsetWidth = this.offsetHeight = 10;
    const names = this.names;
    this.classList = { add: (...c) => c.forEach(x => names.add(x)),
      remove: (...c) => c.forEach(x => names.delete(x)), contains: c => names.has(c),
      toggle: (c, on) => { on ? names.add(c) : names.delete(c); } }; }
  set className(v) { this.names.clear(); v.split(/\s+/).filter(Boolean).forEach(c => this.names.add(c)); }
  setAttribute(k, v) { if (k === "class") this.className = v; else this.attrs[k] = String(v); }
  append(...xs) { for (const x of xs) { if (x instanceof El) x.parent = this; this.kids.push(x); } }
  appendChild(x) { this.append(x); return x; }
  replaceChildren(...xs) { this.scrollTop = 0; this.kids = []; this.own = ""; this.append(...xs); }
  set textContent(v) { this.kids = []; this.own = String(v); }
  get textContent() { return this.own + this.kids.map(k => k instanceof El ? k.textContent : k).join("|"); }
  addEventListener(type, f) { (this.on[type] = this.on[type] || []).push(f); }
  getScreenCTM() { return null; }
  focus() { document.activeElement = this; }
  // The one bit of layout: the tree's stage, and the drawer over its lower 200 px.
  getBoundingClientRect() {
    const top = this === byId.drawer ? 600 : 200;
    return { top, bottom: 800, width: stageWidth, height: flat ? 0 : 800 - top };
  }
}
const byId = {}, windowOn = new El("window");
const document = { createElement: t => new El(t), createElementNS: (_, t) => new El(t),
  createTextNode: t => { const e = new El("#text"); e.textContent = t; return e; },
  getElementById: id => byId[id] || (byId[id] = new El(id)) };
document.getElementById("drawer").hidden = true;
const addEventListener = (type, f) => windowOn.addEventListener(type, f);
const innerWidth = 1000, innerHeight = 800, polls = [], setInterval = f => polls.push(f);
// A frame every 5 ms, and a reader who asked for less motion when a test says so.
let calm = false, frames = 0, stageWidth = 600, flat = false;
const requestAnimationFrame = f => setTimeout(() => { frames++; f(performance.now()); }, 5);
const cancelAnimationFrame = clearTimeout, matchMedia = () => ({ matches: calm });
const realFetch = globalThis.fetch, asked = [], copied = [];
const navigator = { clipboard: { writeText: async t => { copied.push(t); } } };
let answered = Promise.resolve();
const fetch = url => {   // answers land in the order they were asked for
  asked.push(url);
  const mine = realFetch(BASE + url).then(async r => { const f = await r.json(); return { json: async () => f }; });
  return answered = answered.then(() => mine);
};
function fire(target, type, more = {}) {
  let stopped = false;
  const ev = { target, clientX: 5, clientY: 5, stopPropagation() { stopped = true; }, ...more };
  const bubbles = !/enter|leave/.test(type);
  for (let e = target; e; e = bubbles && !stopped ? e.parent : null)
    for (const f of e.on[type] || []) f(ev);
  if (bubbles && !stopped) for (const f of windowOn.on[type] || []) f(ev);
}
'''

#: After the page's script, in its scope: what a test drives it with and reads back.
DRIVE = r'''
for (const id of ["rings", "edges", "nodes"]) svg.append($(id));
const until = async (what, f) => {
  for (let i = 0; i < 500; i++) { if (f()) return; await new Promise(r => setTimeout(r, 10)); }
  throw new Error("timed out waiting for " + what);
};
const node = id => G.els.get(id), titles = ids => ids.map(id => G.get(id).title).sort();
const dimmed = () => titles([...G.els.keys()].filter(id => node(id).classList.contains("dim")));
const lines = c => G.lines.filter(l => l.el.classList.contains(c)).length;
const wheels = () => G.wheels.map(w => w.effort);
const cardShown = () => $("card").style.display === "block";
const all = (e, tag) => [...(e.tag === tag ? [e] : []),
  ...e.kids.flatMap(k => k instanceof El ? all(k, tag) : [])];
const spots = () => Object.fromEntries([...G.els, ...G.origins].map(([k, g]) => [k, g.attrs.transform]));
const ends = l => ["x1", "y1", "x2", "y2"].map(k => Number(l.el.attrs[k]));
const spot = g => g.attrs.transform.slice(10, -1).split(",").map(Number);
const place = id => spot(node(id) || G.origins.get(G.get(id).effort));
const row = title => all($("rows"), "button").find(b => b.textContent.includes(title));
const pressTwice = b => { b.onclick(); b.onclick(); b.ondblclick(); };
const box = () => svg.attrs.viewBox.split(" ").map(Number);
// Where [id] is on the stage, in px from its top left.
const seen = id => { const [x, y, w] = box(), n = G.get(id), px = stageWidth / w;
  return [(n.x - x) * px, (n.y - y) * px].map(Math.round); };
const twice = target => { fire(target, "click"); fire(target, "click"); fire(target, "dblclick"); };
(async () => {
  await until("the first draw", () => G);
  const out = await (async () => { STEPS })();
  console.log(JSON.stringify(out)); process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
'''


def modern_node():
    if not shutil.which('node'):
        return False
    done = subprocess.run(['node', '-p', 'typeof fetch'], capture_output=True, text=True)
    return done.stdout.strip() == 'function'


class Page(unittest.TestCase):
    def run_page(self, steps, items=None, later=None, claims=None):
        """What [steps], the body of an async function, returns on the panel of `trips`.
        With [later], every answer after the second is drawn from those items."""
        first, scans = items or vault(), itertools.count(1)
        for name, value in (
                ('scan', lambda *a, **k: first if later is None or next(scans) < 3 else later),
                ('read_claims', lambda d: claims or {})):
            patcher = mock.patch.object(flow, name, side_effect=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        server = flow.make_server('trips', 0, pathlib.Path('/nowhere'), self_handle='me')
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.shutdown)
        ids = json.dumps({'A1': A1, 'A4': A4, 'B1': B1})
        script = (f'"use strict"; const BASE = "http://127.0.0.1:{server.server_address[1]}", '
                  f'{{A1, A4, B1}} = {ids}, OUT = "trips/" + B1;\n'
                  + DOM + SCRIPT + DRIVE.replace('STEPS', steps))
        done = subprocess.run(['node', '-'], input=script, capture_output=True, text=True,
                              timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)


@unittest.skipUnless(modern_node(), 'node 18 or newer is not installed')
class Gestures(Page):
    def test_hovering_lights_what_the_item_hangs_on_and_dims_the_rest(self):
        got = self.run_page('''
          fire(node(A1), "pointerenter");
          const over = [dimmed(), lines("hi"), cardShown(), $("card").textContent];
          fire(node(A1), "pointerleave");
          return { over, after: [dimmed(), lines("hi"), lines("dim"), cardShown()] };''')
        dim, lit, shown, card = got['over']
        self.assertNotIn('A one', dim)
        self.assertNotIn('B one', dim)
        self.assertIn('A two', dim)
        self.assertIn('#50999 — not in the vault', dim)
        self.assertGreater(lit, 0)
        self.assertTrue(shown)
        self.assertIn('A one', card)
        self.assertEqual(got['after'], [[], 0, 0, False])

    def test_a_click_opens_the_drawer_and_a_click_beside_it_closes_it(self):
        got = self.run_page('''
          fire(node(A1), "click");
          const open = [$("drawer").hidden, node(A1).classList.contains("pinned"), $("drawer").textContent];
          fire(svg, "click");
          const beside = [$("drawer").hidden, node(A1).classList.contains("pinned")];
          fire(node(A1), "click"); fire(svg, "keydown", { key: "Escape" });
          return { open, beside, escape: $("drawer").hidden };''')
        hidden, pinned, text = got['open']
        self.assertEqual((hidden, pinned), (False, True))
        self.assertIn('A one', text)
        self.assertRegex(text, r'Waits on\|agents · B one')
        self.assertIn(f'open-items.py --claim {A1}', text)
        self.assertEqual(got['beside'], [True, False])
        self.assertTrue(got['escape'])

    def test_a_drag_that_ends_on_a_node_does_not_click_it(self):
        self.assertTrue(self.run_page('''
          fire(node(A1), "pointerdown");
          fire(node(A1), "pointermove", { clientX: 60 });
          fire(node(A1), "pointerup"); fire(node(A1), "click");
          return $("drawer").hidden;'''))

    def test_a_double_click_opens_the_effort_and_one_on_its_centre_closes_it(self):
        got = self.run_page('''
          const before = wheels(), rings = $("rings").kids.length;
          twice(node(OUT));
          await until("the second wheel", () => G.wheels.length === 2);
          const open = wheels(), last = asked.at(-1);
          fire(node(A1), "pointerenter");
          const across = dimmed();
          fire(G.origins.get("agents"), "dblclick");
          await until("the wheel to close", () => G.wheels.length === 1);
          return { before, open, last, across, after: wheels(), copy: !!node(OUT),
                   painted: [$("nodes").kids.length - G.els.size - G.origins.size, $("edges").kids.length - G.lines.length,
                             $("rings").kids.length - rings] };''')
        self.assertEqual(got['before'], ['trips'])
        self.assertEqual(got['open'], ['trips', 'agents'])
        self.assertIn('?open=', got['last'])
        self.assertNotIn('B one', got['across'])
        self.assertEqual(got['after'], ['trips'])
        self.assertTrue(got['copy'])
        self.assertEqual(got['painted'], [0, 0, 0])

    def test_the_drawer_lets_the_second_click_through_to_an_outside_node(self):
        self.assertEqual(self.run_page('''
          fire(node(A1), "click");
          const own = $("drawer").classList.contains("through");
          fire(node(OUT), "click");
          return [own, $("drawer").classList.contains("through")];'''), [False, True])

    def test_one_click_on_an_outside_node_pins_it_and_opens_nothing(self):
        self.assertEqual(self.run_page('''
          fire(node(OUT), "click");
          return [wheels(), asked.length, node(OUT).classList.contains("pinned"), query()];'''),
                         [['trips'], 1, True, ''])

    def test_a_double_click_on_an_outside_node_without_an_effort_opens_nothing(self):
        self.assertEqual(self.run_page('''
          twice(node("trips/50999"));
          return [asked.length, query()];'''), [1, ''])

    def test_a_drag_keeps_the_drawer_and_the_next_click_works(self):
        got = self.run_page('''
          fire(node(A1), "click");
          fire(svg, "pointerdown"); fire(svg, "pointermove", { clientX: 60 });
          fire(svg, "pointerup"); fire(svg, "click");
          const panned = $("drawer").hidden;
          fire(svg, "pointerdown"); fire(svg, "pointerup"); fire(svg, "click");
          return [panned, $("drawer").hidden];''')
        self.assertEqual(got, [False, True])

    def test_closing_one_wheel_leaves_the_others_open(self):
        self.assertEqual(self.run_page('''
          twice(node(OUT));
          await until("the second wheel", () => G.wheels.length === 2);
          twice(node([...G.els.keys()].find(id => (G.get(id) || {}).effort === "shell")));
          await until("the third wheel", () => G.wheels.length === 3);
          fire(G.origins.get("shell"), "dblclick");
          await until("a wheel to close", () => G.wheels.length < 3);
          return wheels();'''), ['trips', 'agents'])

    def test_a_double_click_elsewhere_opens_and_closes_nothing(self):
        self.assertEqual(self.run_page('''
          twice(node(A1)); fire(G.origins.get("trips"), "dblclick");
          return [wheels(), asked.length];'''), [['trips'], 1])

    def test_every_line_of_a_scoped_out_starter_is_cut(self):
        # 51591-AC4: its spoke to the centre too.
        looks = []
        for trail in ('', '\n    → 2026-12-23 scoped out: later'):
            chain = scan_notes([('efforts/works/trips.md', note(
                line('A four', done=True) + trail, line('A two', f'[after:: {A4}]')))])
            looks.append(self.run_page('''
              return G.lines.map(l => [l.a === null, [...l.el.names].sort().join(" ")]).sort();''',
                                       items=chain))
        self.assertEqual(looks, [[[False, 'e'], [True, 'e lit trunk']],
                                 [[False, 'cut e'], [True, 'cut e']]])


@unittest.skipUnless(modern_node(), 'node 18 or newer is not installed')
class LeftToDo(Page):
    """The list above the tree: every item still to do, and a way to each."""

    def test_it_lists_each_open_item_with_its_state_and_its_waits(self):
        got = self.run_page('return all($("rows"), "button").map(b => b.textContent);')
        self.assertEqual(got, ['▶ A one|ready · unassigned', '🔒 A two|waits on #50700 agents · B two',
                               '🔒 A three|waits on #50999 · not in the vault'])

    def test_what_can_start_comes_first_then_what_is_nearest_the_start(self):
        done, ready = ident('Zero'), ident('Ready', '50703')
        items = scan_notes([('efforts/works/trips.md', note(
            line('Late', f'[after:: {ready}]'), line('Early', '[status:: blocked]').replace(' [status:: open]', ''),
            line('Zero', done=True), line('Ready', f'[after:: {done}]', ticket='50703')))])
        got = self.run_page('return all($("rows"), "button").map(b => b.kids[0].textContent);', items=items)
        self.assertEqual(got, ['▶ Ready #50703', '👤 Early', '🔒 Late'])

    def test_a_row_is_one_line_and_five_and_a_half_show(self):
        # The stand-in has no layout, so this reads the rules that carry it.
        self.assertIn('--row: 28px; max-height: calc(var(--row) * 5.5); overflow-y: auto;', skill_tree.PAGE)
        self.assertRegex(skill_tree.PAGE, r'#rows button \{[^}]*height: var\(--row\)')
        self.assertRegex(skill_tree.PAGE, r'#rows button > \* \{[^}]*text-overflow: ellipsis; white-space: nowrap')

    def test_a_claimed_item_names_who_holds_it_and_what_it_still_waits_on(self):
        got = self.run_page('return row("A three").textContent;', claims={A3: 't3/other'})
        self.assertEqual(got, '◐ A three|claimed by t3/other · waits on #50999 · not in the vault')

    def test_with_more_wheels_open_each_row_names_its_effort(self):
        got = self.run_page('''
          twice(node(OUT)); await until("the second wheel", () => G.wheels.length === 2);
          return all($("rows"), "button").map(b => b.kids[0].textContent);''')
        self.assertIn('▶ A one · trips', got)
        self.assertTrue(any(r.endswith(' · agents') for r in got), got)

    def test_its_button_hides_it_and_brings_it_back(self):
        got = self.run_page('''
          const out = []; for (let i = 0; i < 2; i++) { $("leftb").onclick(); out.push($("left").hidden); }
          return out;''')
        self.assertEqual(got, [True, False])

    def test_every_blocked_item_says_what_it_waits_on(self):
        got = self.run_page('''
          twice(node(OUT)); await until("the second wheel", () => G.wheels.length === 2);
          return [...G.mine.values()].filter(n => n.kind === "blocked").map(n => n.waits.length);''')
        self.assertGreater(len(got), 2)
        self.assertNotIn(0, got)

    def test_a_redraw_keeps_the_scroll_and_the_focused_row_and_lets_go_of_the_hovered_one(self):
        # A redraw replaces the rows, so the one under the pointer never sees it leave.
        got = self.run_page('''
          await polls[0](); row("A two").focus(); $("rows").scrollTop = 40; row("A one").onpointerenter();
          const lit = dimmed().length > 0, old = row("A two");
          await polls[0](); await until("the redraw", () => G.get(A1).kind === "done");
          return [lit, dimmed(), old !== row("A two"), document.activeElement === row("A two"), $("rows").scrollTop];''',
          later=vault(a_done=True))
        self.assertEqual(got, [True, [], True, True, 40])

    def test_a_blocked_starter_carries_the_blocked_colour_too(self):
        items = scan_notes([('efforts/works/trips.md', note(
            line('First', '[blocked-by:: #50999]'), line('Next', f'[after:: {ident("First")}]')))])
        got = self.run_page('''
          return [...G.els.values()].flatMap(g => g.kids).filter(k => k.names.has("body"))
            .map(k => [k.tag, k.attrs.stroke]);''', items=items)
        self.assertIn(['rect', '#d08a4a'], got)
        self.assertIn(['circle', '#d08a4a'], got)

    def test_a_rows_tooltip_carries_what_a_narrow_panel_cuts(self):
        got = self.run_page('return row("A two").title;')
        self.assertEqual(got.split('\n')[:2], ['A two', 'waits on #50700 agents · B two'])

    def test_only_a_list_past_five_rows_is_cut_and_scrolls(self):
        for n, fits in ((5, True), (6, False)):
            with self.subTest(n):
                items = scan_notes([('efforts/works/trips.md', note(*(line(f'Item {i}') for i in range(n))))])
                got = self.run_page('return [$("rows").classList.contains("fits"), $("count").textContent];',
                                    items=items)
                self.assertEqual(got, [fits, f'Left to do: {n} of {n}'])

    def test_a_row_opens_its_drawer_and_lights_its_path(self):
        got = self.run_page('''
          row("A two").onpointerenter(); const over = dimmed();
          row("A two").onpointerleave(); const after = dimmed();
          row("A two").onclick();
          return [over.includes("A one"), after, node(pinned).classList.contains("pinned"),
                  $("drawer").hidden, frames];''')
        self.assertEqual(got, [True, [], True, False, 0])

    def test_pressing_a_row_twice_glides_to_the_node_above_the_drawer(self):
        got = self.run_page('''
          const start = box(); pressTwice(row("A one"));
          await until("the glide to begin", () => frames > 2); const midway = box();
          await until("the glide to end", () => seen(A1).join() === "300,200");
          return [start, midway, box()];''')
        start, midway, end = got
        self.assertNotIn(midway, (start, end))
        self.assertLess(end[2], start[2])

    def test_without_the_drawer_the_node_lands_in_the_middle_of_the_stage(self):
        got = self.run_page('calm = true; centre(A1); await until("a frame", () => frames); return seen(A1);')
        self.assertEqual(got, [300, 300])

    def test_a_reader_who_asked_for_less_motion_gets_one_jump(self):
        got = self.run_page('''
          calm = true; pressTwice(row("A one")); await until("a frame", () => frames);
          await new Promise(r => setTimeout(r, 50)); return [seen(A1), frames];''')
        self.assertEqual(got, [[300, 200], 1])

    def test_the_readers_own_move_stops_the_glide(self):
        for move in ('$("zout").onclick()', '$("fit").onclick()', 'fire(svg, "pointerdown")'):
            with self.subTest(move):
                got = self.run_page(f'''
                  pressTwice(row("A one")); await until("the glide to begin", () => frames > 2);
                  {move}; const held = box(), n = frames;
                  await new Promise(r => setTimeout(r, 50)); return [held, box(), frames - n];''')
                self.assertEqual(got[0], got[1])
                self.assertEqual(got[2], 0)

    def test_a_wide_stage_still_shows_the_nodes_neighbours(self):
        # Zoomed by width alone, a wide stage shows a few units above and below the node.
        got = self.run_page('''
          stageWidth = 2400; calm = true; fit(); pressTwice(row("A one"));
          await until("a frame", () => frames); return [seen(A1), box()[2] * 400 / stageWidth];''')
        self.assertEqual(got[0], [1200, 200])
        self.assertGreaterEqual(got[1], 3 * layout.RING_STEP - 1)

    def test_a_glide_starts_from_what_a_wide_stage_shows(self):
        # The viewBox is square there and the stage is not: starting from it would jump.
        got = self.run_page('''
          stageWidth = 2400; fit(); centre(A1); await until("a frame", () => frames);
          return box()[2] / box()[3];''')
        self.assertAlmostEqual(got, 4)

    def test_a_panel_too_low_to_show_the_tree_keeps_its_view(self):
        got = self.run_page('''
          const before = box(); flat = true; calm = true; centre(A1);
          await new Promise(r => setTimeout(r, 30)); return [before, box()];''')
        self.assertEqual(got[0], got[1])

    def test_centring_keeps_a_closer_zoom(self):
        got = self.run_page('''
          calm = true; for (let i = 0; i < 12; i++) $("zin").onclick(); const w = box()[2];
          centre(A1); await until("a frame", () => frames); return [w, box()[2]];''')
        self.assertAlmostEqual(*got)


@unittest.skipUnless(modern_node(), 'node 18 or newer is not installed')
class Drawing(Page):
    """The criteria the page itself carries, beyond the gestures."""

    def assertShows(self, view, wheels):
        x, y, w, h = view
        for cx, cy, radius in wheels:
            self.assertLessEqual(x, cx - radius + .01)
            self.assertLessEqual(y, cy - radius + .01)
            self.assertGreaterEqual(x + w, cx + radius - .01)
            self.assertGreaterEqual(y + h, cy + radius - .01)

    def test_the_centre_names_the_effort_and_a_starter_is_a_named_diamond(self):
        # 51591-AC1
        chain = scan_notes([('efforts/works/trips.md', note(
            line('A four', done=True), line('A two', f'[after:: {A4}]')))])
        got = self.run_page('''
          const [starter, next] = [node(A4), [...G.els].find(([id]) => id !== A4)[1]];
          return [G.origins.get("trips").textContent, all(starter, "rect").map(x => x.attrs.transform), starter.textContent,
                  all(next, "rect").length];''', items=chain)
        self.assertIn('trips|1/2', got[0])
        self.assertEqual(got[1], ['rotate(45)'])
        self.assertIn('A four', got[2])
        self.assertEqual(got[3], 0)

    def test_the_card_shows_title_type_state_and_assignee(self):
        # 51591-AC2
        items = scan_notes([('efforts/works/trips.md', note(
            line('A one', '[assignee:: sam]')))])
        self.assertEqual(self.run_page('''
          fire([...G.els.values()][0], "pointerenter");
          return $("card").textContent;''', items=items), 'A one|task · on the frontier, takeable · sam')
        self.assertTrue(self.run_page('''
          fire(node(A4), "pointerenter"); fire(node(A1), "pointerenter");
          return $("card").textContent;''').startswith('A one|'))

    def test_the_drawer_shows_the_whole_item_and_copies_its_claim(self):
        # 51591-AC3
        items = scan_notes([('efforts/works/trips.md', note(
            line('A one', ticket='50701') + '\n    → 2026-12-23 raised: by hand'
            '\n    → 2026-12-24 agreed: with Sam'))])
        got = self.run_page('''
          const [id, g] = [...G.els][0];
          fire(g, "click");
          const d = $("drawer"), link = all(d, "a")[0];
          await all(d, "button").find(b => b.textContent === "Copy claim command").onclick();
          return { id, desc: d.kids.find(k => k.names.has("desc")).textContent === G.get(id).desc,
                   text: G.get(id).desc, link: [link.textContent, link.href],
                   codes: all(d, "code").map(c => c.textContent), copied,
                   history: (all(d, "ul")[0] || { textContent: "" }).textContent };''', items=items)
        self.assertTrue(got['desc'])
        self.assertIn('Tracked as', got['text'])
        self.assertEqual(got['link'], ['#50701', 'https://x/50701'])
        claim = f'python3 aiOS/tools/vault/open-items.py --claim {got["id"]}'
        self.assertEqual(got['codes'][0], got['id'])
        self.assertIn('efforts/works/trips.md', got['codes'][1])
        self.assertEqual(got['codes'][2], claim)
        self.assertEqual(got['copied'], [claim])
        self.assertIn('2026-12-23 raised: by hand', got['history'])
        self.assertIn('2026-12-24 agreed: with Sam', got['history'])

    def test_a_line_is_gold_only_between_two_done_items(self):
        # 51591-AC4, on one wheel and on a bridge between two
        looks = []
        for both in (True, False):
            chain = scan_notes([('efforts/works/trips.md', note(
                line('A four', done=True), line('A two', f'[after:: {A4}]', done=both)))])
            looks.append(self.run_page('''
              return G.lines.filter(l => l.a !== null).map(l => l.el.classList.contains("lit"));''',
                                       items=chain))
        self.assertEqual(looks, [[True], [False]])
        for done in (True, False):
            self.assertEqual(self.run_page('''
              twice(node(OUT));
              await until("the second wheel", () => G.wheels.length === 2);
              return G.lines.find(l => l.a === B1 && l.b === A1).el.classList.contains("lit");''',
                                           items=vault(a_done=done)), done)

    def test_a_scoped_out_item_is_faded_with_a_cross(self):
        # 51591-AC4
        items = scan_notes([('efforts/works/trips.md', note(
            line('A four', done=True) + '\n    → 2026-12-23 scoped out: later'))])
        self.assertEqual(self.run_page('''
          return [node(A4).classList.contains("removed"), node(A4).textContent.includes("✗")];''',
                                       items=items), [True, True])

    def test_opening_a_wheel_zooms_to_show_every_one(self):
        # 51597-AC2
        before, after, wheels = self.run_page('''
          const box = () => svg.attrs.viewBox.split(" ").map(Number), before = box();
          twice(node(OUT));
          await until("the second wheel", () => G.wheels.length === 2);
          return [before, box(), G.wheels.map(w => [w.cx, w.cy, w.radius])];''')
        self.assertNotEqual(before, after)
        self.assertShows(after, wheels)

    def test_a_wheel_opened_while_a_poll_is_under_way_is_zoomed_to(self):
        # 51597-AC2: the older answer must not use up the zoom
        self.assertShows(*self.run_page('''
          const poll = polls[0]();
          twice(node(OUT));
          await poll;
          await until("the second wheel", () => G.wheels.length === 2);
          return [svg.attrs.viewBox.split(" ").map(Number), G.wheels.map(w => [w.cx, w.cy, w.radius])];'''))

    def test_an_opened_wheel_is_drawn_as_the_starting_one_is(self):
        # 51591-AC1 on a second wheel: its own centre, counts, starter and spoke, and a poll
        first, later = (scan_notes([
            ('efforts/works/trips.md', note(line('A one', f'[after:: {B1}]'))),
            ('efforts/works/agents.md', note(
                line('B one', done=True), line('A two', f'[after:: {B1}]', f'[assignee:: {who}]')))])
            for who in ('sam', 'kim'))
        centre, diamonds, spoke, at, who = self.run_page(f'''
          twice(node(OUT));
          await until("the second wheel", () => G.wheels.length === 2);
          const o = G.origins.get("agents"), spoke = G.lines.find(l => l.a === null && l.b === B1);
          const drawn = [o.textContent, all(node(B1), "rect").length, spoke && ends(spoke), [...spot(o), ...spot(node(B1))]];
          const was = G.get("{A2}").assignee;
          await polls[0]();
          return [...drawn, [was, G.get("{A2}").assignee]];''', items=first, later=later)
        self.assertIn('agents|1/2', centre)
        self.assertEqual(diamonds, 1)
        self.assertEqual(spoke, at)
        self.assertEqual(who, ['sam', 'kim'])

    def test_opening_and_closing_a_wheel_moves_nothing_on_the_others(self):
        # 51597-AC3
        first, second, third, closed = self.run_page('''
          const seen = [spots()];
          twice(node(OUT));
          await until("the second wheel", () => G.wheels.length === 2);
          seen.push(spots());
          twice(node([...G.els.keys()].find(id => (G.get(id) || {}).effort === "shell")));
          await until("the third wheel", () => G.wheels.length === 3);
          seen.push(spots());
          fire(G.origins.get("agents"), "dblclick");   // the one shell was opened from
          await until("a wheel to close", () => G.wheels.length < 3);
          return [...seen, spots()];''')
        for before, after in ((first, second), (second, third), (third, closed)):
            for key in before.keys() & after.keys():
                self.assertEqual(before[key], after[key], key)
        self.assertLessEqual({A1, 'trips', C1, 'shell'}, third.keys() & closed.keys())

    def test_a_link_between_open_wheels_ends_on_the_items_it_names(self):
        # 51597-AC4
        got = self.run_page('''
          twice(node(OUT));
          await until("the second wheel", () => G.wheels.length === 2);
          twice(node([...G.els.keys()].find(id => (G.get(id) || {}).effort === "shell")));
          await until("the third wheel", () => G.wheels.length === 3);
          return G.lines.filter(l => l.el.classList.contains("bridge"))
            .map(l => [G.whole.has(l.a), ends(l), [...place(l.a), ...place(l.b)]]);''')
        self.assertEqual(len(got), 4)
        self.assertEqual(sum(whole for whole, _, _ in got), 1)
        for _, drawn, items in got:
            for a, b in zip(drawn, items):
                self.assertAlmostEqual(a, b, places=1)

    def test_a_refresh_after_a_change_keeps_the_wheels_and_the_view(self):
        # 51591-AC5 and 51597-AC7
        got = self.run_page('''
          twice(node(OUT));
          await until("the second wheel", () => G.wheels.length === 2);
          zoom(.5);
          const seen = () => [wheels(), spots(), svg.attrs.viewBox], before = seen(), kind = G.get(A1).kind;
          await polls[0]();
          return { before, after: seen(), kinds: [kind, G.get(A1).kind] };''',
                            later=vault(a_done=True))
        self.assertEqual(got['kinds'][1], 'done')
        self.assertNotEqual(got['kinds'][0], 'done')
        self.assertEqual(got['before'], got['after'])

    def test_a_change_that_leaves_the_count_alone_is_drawn_too(self):
        # 51591-AC5
        first, later = (scan_notes([('efforts/works/trips.md', note(
            line('A one', f'[assignee:: {who}]')))]) for who in ('sam', 'kim'))
        self.assertEqual(self.run_page('''
          const who = () => G.get([...G.els.keys()][0]).assignee, seen = [who()];
          await polls[0](); await polls[0]();
          return [...seen, who()];''', items=first, later=later), ['sam', 'kim'])

    def test_hovering_keeps_what_the_item_unblocks(self):
        # 51591-AC2
        items = scan_notes([('efforts/works/trips.md', note(
            line('A four'), line('A two', f'[after:: {A4}]'), line('A three', f'[after:: {A2}]'),
            line('A one')))])
        self.assertEqual(self.run_page(f'''
          fire(node("{A2}"), "pointerenter");
          const middle = dimmed();
          fire(node("{A3}"), "pointerenter");
          return [middle, dimmed()];''', items=items), [['A one'], ['A one']])

    def test_hovering_dims_every_line_off_the_items_path(self):
        # 51591-AC2: two chains and the spokes to their starters
        items = scan_notes([('efforts/works/trips.md', note(
            line('A four'), line('A two', f'[after:: {A4}]'),
            line('A one'), line('A three', f'[after:: {A1}]')))])
        lit, dim = self.run_page(f'''
          fire(node("{A2}"), "pointerenter");
          const on = c => G.lines.filter(l => l.el.classList.contains(c)).map(l => [l.a, l.b]);
          return [on("hi"), on("dim")];''', items=items)
        self.assertCountEqual(lit, [[None, A4], [A4, A2]])
        self.assertCountEqual(dim, [[None, A1], [A1, A3]])

    def test_hovering_lights_the_lines_on_both_sides_of_an_item_in_a_fork(self):
        # 51591-AC2: A four forks into A two and A one, which meet again in A three
        items = scan_notes([('efforts/works/trips.md', note(
            line('A four'), line('A two', f'[after:: {A4}]'), line('A one', f'[after:: {A4}]'),
            line('A three', f'[after:: {A2}]', f'[after:: {A1}]')))])
        (lit, dim), (top, off) = self.run_page(f'''
          const on = c => G.lines.filter(l => l.el.classList.contains(c)).map(l => [l.a, l.b]);
          fire(node("{A2}"), "pointerenter");
          const middle = [on("hi"), on("dim")];
          fire(node("{A4}"), "pointerenter");
          return [middle, [dimmed(), on("dim")]];''', items=items)
        self.assertCountEqual(lit, [[None, A4], [A4, A2], [A2, A3]])
        self.assertCountEqual(dim, [[A4, A1], [A1, A3]])
        self.assertEqual((top, off), ([], []))

    def test_every_line_into_and_out_of_a_scoped_out_item_is_cut(self):
        # 51591-AC4: in its wheel, to an outside node, and on a bridge
        gone = '\n    → 2026-12-23 scoped out: later'
        items = scan_notes([
            ('efforts/works/trips.md', note(
                line('A four', done=True),
                line('A two', f'[after:: {A4}]', f'[after:: {B1}]', done=True) + gone,
                line('A three', f'[after:: {A2}]'))),
            ('efforts/works/agents.md', note(line('B one', done=True)))])
        got = self.run_page(f'''
          const cut = () => G.lines.filter(l => l.a === "{A2}" || l.b === "{A2}")
            .map(l => l.el.classList.contains("cut"));
          const closed = cut();
          twice(node(OUT));
          await until("the second wheel", () => G.wheels.length === 2);
          return [closed, cut()];''', items=items)
        self.assertEqual(got, [[True] * 3, [True] * 3])

    def test_every_line_ends_on_what_it_joins(self):
        # 51591-AC1 and AC4, on a wheel at the origin and one beside it
        got = self.run_page('''
          twice(node(OUT));
          await until("the second wheel", () => G.wheels.length === 2);
          return G.lines.map(l => [ends(l),
            [...(l.a === null ? spot(G.origins.get(G.get(l.b).wheel)) : place(l.a)), ...place(l.b)]]);''')
        self.assertGreater(len(got), 4)
        for drawn, items in got:
            for a, b in zip(drawn, items):
                self.assertAlmostEqual(a, b, places=1)

    def test_an_open_starter_is_a_diamond_its_spoke_reaches(self):
        # 51591-AC1
        items = scan_notes([('efforts/works/trips.md', note(
            line('A four'), line('A two', f'[after:: {A4}]')))])
        rects, text, drawn, at = self.run_page('''
          const spoke = G.lines.find(l => l.a === null && l.b === A4);
          return [all(node(A4), "rect").length, node(A4).textContent, ends(spoke),
                  [...spot(G.origins.get("trips")), ...spot(node(A4))]];''', items=items)
        self.assertEqual(rects, 1)
        self.assertIn('A four', text)
        self.assertEqual(drawn, at)

    def test_opening_from_an_opened_wheel_names_the_node_and_shows_all_three(self):
        # 51597-AC2
        asked, before, boxes, wheels = self.run_page('''
          const box = () => svg.attrs.viewBox.split(" ").map(Number), boxes = [box()];
          const first = G.wheels.map(w => [w.cx, w.cy, w.radius]);
          twice(node(OUT));
          const one = opened.at(-1);
          await until("the second wheel", () => G.wheels.length === 2);
          twice(node([...G.els.keys()].find(id => (G.get(id) || {}).effort === "shell")));
          const two = opened.at(-1);
          await until("the third wheel", () => G.wheels.length === 3);
          boxes.push(box());
          return [[one, two], first, boxes, G.wheels.map(w => [w.cx, w.cy, w.radius])];''')
        self.assertEqual(asked, [{'effort': 'agents', 'from': 'trips', 'node': B1},
                                 {'effort': 'shell', 'from': 'agents', 'node': 'shell'}])
        for view, shown in zip(boxes, (before, wheels)):
            self.assertShows(view, shown)

    def test_the_classes_carry_the_looks_the_criteria_name(self):
        # 51591-AC2 and AC4: gold, rust dashes, faded
        css = skill_tree.PAGE.split('</style>', 1)[0]
        for rule in (r'--gold: #e8c46a', r'--rust: #c0693c',
                     r'\.e\.lit {[^}]*var\(--gold\)',
                     r'\.e\.bridge\.lit {[^}]*var\(--gold\)',
                     r'\.e\.cut {[^}]*var\(--rust\)[^}]*stroke-dasharray',
                     r'\.e\.bridge\.cut {[^}]*var\(--rust\)', r'\.n\.removed {[^}]*opacity: \.\d',
                     r'\.dim {[^}]*opacity: \.\d'):
            self.assertRegex(css, rule)


if __name__ == '__main__':
    unittest.main()
