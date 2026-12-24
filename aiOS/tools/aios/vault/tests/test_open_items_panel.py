#!/usr/bin/env python3
"""Tests for what the live panel does under the mouse: hover, click and double-click.

The page's own script runs in node over a small stand-in for the DOM, against the real
server, so a gesture goes the whole way: event → query → `flow_json` → redraw. The stand-in
has no layout and no paint; how the wheel looks is not tested here.

Run: python3 -m unittest discover -s aiOS/tools/aios/vault/tests -p test_open_items_panel.py
"""
from __future__ import annotations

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

from aios.vault.open_items import flow, skill_tree  # noqa: E402
from aios.vault.open_items.items import scan_notes  # noqa: E402
from test_open_items_connected import A1, A4, B1, line, note, vault  # noqa: E402

SCRIPT = skill_tree.PAGE.split('<script>', 1)[1].split('</script>', 1)[0]

#: The part of the DOM the page uses. Events bubble, so `stopPropagation` counts.
DOM = r'''
class El {
  constructor(tag) { this.tag = tag; this.attrs = {}; this.kids = []; this.on = {};
    this.style = {}; this.parent = null; this.own = ""; this.names = new Set();
    this.offsetWidth = this.offsetHeight = 10;
    const names = this.names;
    this.classList = { add: (...c) => c.forEach(x => names.add(x)),
      remove: (...c) => c.forEach(x => names.delete(x)), contains: c => names.has(c),
      toggle: (c, on) => { on ? names.add(c) : names.delete(c); } }; }
  set className(v) { this.names.clear(); v.split(/\s+/).filter(Boolean).forEach(c => this.names.add(c)); }
  setAttribute(k, v) { if (k === "class") this.className = v; else this.attrs[k] = String(v); }
  append(...xs) { for (const x of xs) { if (x instanceof El) x.parent = this; this.kids.push(x); } }
  appendChild(x) { this.append(x); return x; }
  replaceChildren(...xs) { this.kids = []; this.own = ""; this.append(...xs); }
  set textContent(v) { this.kids = []; this.own = String(v); }
  get textContent() { return this.own + this.kids.map(k => k instanceof El ? k.textContent : k).join("|"); }
  addEventListener(type, f) { (this.on[type] = this.on[type] || []).push(f); }
  getScreenCTM() { return null; }
}
const byId = {}, windowOn = new El("window");
const document = { createElement: t => new El(t), createElementNS: (_, t) => new El(t),
  createTextNode: t => { const e = new El("#text"); e.textContent = t; return e; },
  getElementById: id => byId[id] || (byId[id] = new El(id)) };
document.getElementById("drawer").hidden = true;
const addEventListener = (type, f) => windowOn.addEventListener(type, f);
const innerWidth = 1000, innerHeight = 800, setInterval = () => 0;
const realFetch = globalThis.fetch, asked = [];
const fetch = url => { asked.push(url); return realFetch(BASE + url); };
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


@unittest.skipUnless(modern_node(), 'node 18 or newer is not installed')
class Gestures(unittest.TestCase):
    def run_page(self, steps, items=None):
        """What [steps], the body of an async function, returns on the panel of `trips`."""
        items = items or vault()
        for name, value in (('scan', lambda *a, **k: items), ('read_claims', lambda d: {})):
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
          const before = wheels();
          twice(node(OUT));
          await until("the second wheel", () => G.wheels.length === 2);
          const open = wheels(), last = asked.at(-1);
          fire(node(A1), "pointerenter");
          const across = dimmed();
          fire(G.origins.get("agents"), "dblclick");
          await until("the wheel to close", () => G.wheels.length === 1);
          return { before, open, last, across, after: wheels(), copy: !!node(OUT) };''')
        self.assertEqual(got['before'], ['trips'])
        self.assertEqual(got['open'], ['trips', 'agents'])
        self.assertIn('?open=', got['last'])
        self.assertNotIn('B one', got['across'])
        self.assertEqual(got['after'], ['trips'])
        self.assertTrue(got['copy'])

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


if __name__ == '__main__':
    unittest.main()
