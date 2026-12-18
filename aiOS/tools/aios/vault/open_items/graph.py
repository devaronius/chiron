"""
graph — renders an effort's task flow, and splices it into the effort note.

The pure half of the `graph` command. Everything here is a function of its arguments:
no network, no vault scan. `flow.flow_model` builds the model from an effort's open
items and hands it here; that split is what lets the rendering and the note surgery be
tested without a vault.

The model is a plain dict:

    {'map_id': int,
     'title':  str,                                        # map title, 'Wayfinder: ' stripped
     'nodes':  [{'id': int, 'title': str, 'type': str, 'kind': str}],   # the map's tickets
     'outside':[{'id': int, 'title': str, 'type': str, 'kind': 'outside'}],  # spun-out items
     'edges':  [(source_id, target_id, 'blocks' | 'carved' | 'spun' | 'holds')]}

`kind` is a key of GRAPH_STATES. A node shows **two** dimensions at once: its **fill is the
ticket type** (what kind of session it will be), while **stroke, dash and glyph are its
state** (whether anyone can take it). Fill dims when the ticket is blocked or resolved, so
the type recedes without disappearing. One mermaid class is emitted per (state, type) pair
actually present — `removed` and `outside` opt out, since a scoped-out ticket's type has
stopped mattering and items outside the map carry a work-item type instead.

Edge kinds render as three visually distinct arrows:
`blocks` is a real blocking link, `carved` is a ticket carved out of another's
answer, and `spun` leaves the box for work ruled beyond the destination. A fourth,
`holds`, leaves the box from the box itself (source `MAP_ID`): an item on another map
that waits on this whole effort (`[blocked-by:: [[effort]]]`).

One node is drawn that no work item backs: the **origin** — where the loose idea
arrived, before `/grill-with-docs` charted it into tickets. It is not an exception to
"the board is the authority", because it is not remembered either: it is projected from
the graph's own topology, pointing at exactly those tickets nothing inside the map points
at. Roots that descend from nothing read as arbitrary; roots that descend from the idea
read as the first thing charting produced. It carries a distinct shape and unlabelled
dotted edges so it is never mistaken for a ticket or for a real blocking link.
"""
from __future__ import annotations

import pathlib
import re

GRAPH_OPEN = '<!-- wayfinder:graph -->'
GRAPH_CLOSE = '<!-- /wayfinder:graph -->'
GRAPH_HEADING = '## Task flow'


class GraphError(ValueError):
    """A note whose graph block cannot be found safely; nothing was written."""
ANCHOR = '## Decisions so far'

# glyph, legend wording — iteration order is the legend's order
GRAPH_STATES = {
    'done': ('✓', 'resolved'),
    'review': ('⇡', 'answered, awaiting merge'),
    'removed': ('✗', 'scoped out'),
    'claimed': ('◐', 'claimed by a session'),
    'frontier': ('▶', 'on the frontier, takeable'),
    'blocked': ('🔒', 'blocked'),
    'outside': ('◇', 'outside the map'),
}

# Fill carries the ticket TYPE, stroke and dash carry its STATE, so one node shows both at
# a glance: what kind of session this is, and whether anyone can take it. State keeps the
# glyph too, which is what makes the pairing readable rather than a colour puzzle.
# (live fill, dimmed fill, stroke, the word the legend uses)
TYPE_STYLES = {
    'research': ('#8a6a12', '#4a3a0c', '#ffd166', 'amber'),
    'review': ('#8a3a52', '#4a1f2c', '#f2a0b6', 'rose'),
    'prototype': ('#6a3d7c', '#3d2449', '#d8b4e8', 'violet'),
    'plan': ('#1f6f6a', '#123f3c', '#7fd1c7', 'teal'),
    'grilling': ('#2d6a4f', '#1a3f2f', '#95d5b2', 'green'),
    'task': ('#1d4e89', '#14304f', '#8ecae6', 'blue'),
    'build': ('#5a4632', '#332820', '#e0b088', 'bronze'),
    '?': ('#4a4a4a', '#2e2e2e', '#9a9a9a', 'grey'),
}

# state -> (dim the fill, stroke override, extra style). Only these states are typed.
# Whatever is dimmed cannot be worked right now — blocked or already resolved — so the
# type recedes without vanishing; the rest stay at full strength.
STATE_STYLES = {
    'frontier': (False, None, 'stroke-width:3px'),
    'claimed': (False, '#ffd166', 'stroke-width:3px'),
    'review': (False, '#ffd166', 'stroke-dasharray: 4 3'),
    'blocked': (True, '#e0b088', 'stroke-dasharray: 4 3'),
    'done': (True, None, 'stroke-width:1px'),
}

# States that ignore type: a scoped-out ticket's type stopped mattering, and items outside
# the map are not wayfinder tickets, so they carry a work-item type instead.
FLAT_CLASSDEFS = {
    'removed': 'classDef removed fill:#4a4a4a,stroke:#9a9a9a,color:#d0d0d0',
    'outside': 'classDef outside fill:#403a4d,stroke:#b9a7d0,color:#ffffff,stroke-dasharray: 5 3',
}

ARROWS = {'blocks': '-->', 'carved': '-. carved out .->', 'spun': '== spun out ==>',
          'holds': '-. holds .->'}
# Edges drawn after the box closes: their target sits outside it.
OUTWARD = ('spun', 'holds')
# The subgraph's own id: a `holds` edge starts at the whole map, not at one ticket.
MAP_ID = 'MAP'

# The origin: the loose idea the map was charted from. Stadium-shaped and dotted so it
# reads as prior to the board rather than as a ticket on it.
ORIGIN_ID = 'ORIGIN'
ORIGIN_LABEL = '🌫 the loose idea<br/>/grill-with-docs'
ORIGIN_CLASSDEF = ('classDef origin fill:#2f3640,stroke:#7f8c8d,color:#dcdde1,'
                   'stroke-dasharray: 2 3')
ORIGIN_LEGEND = '`🌫` where the idea started, dotted to what charting it produced first'


def _wrap(text: str, width: int = 30) -> str:
    """Mermaid does not soft-wrap; long titles need explicit breaks."""
    lines, current = [], ''
    for word in text.split():
        if current and len(current) + 1 + len(word) > width:
            lines.append(current)
            current = word
        else:
            current = f'{current} {word}'.strip()
    if current:
        lines.append(current)
    return '<br/>'.join(lines)


def _label(text: str) -> str:
    """Quoted mermaid labels tolerate most punctuation; quotes and brackets still break them."""
    return text.replace('"', "'").replace('[', '(').replace(']', ')')


def _class_name(kind: str, type_: str) -> str:
    """One mermaid class per (state, type) pair; flat states keep their bare state name."""
    if kind not in STATE_STYLES:
        return kind
    return f'{kind}_{type_}'.replace('?', 'untyped')


def _classdef(kind: str, type_: str) -> str:
    if kind not in STATE_STYLES:
        return FLAT_CLASSDEFS[kind]
    live, dimmed_fill, stroke, _ = TYPE_STYLES.get(type_, TYPE_STYLES['?'])
    dim, stroke_override, extra = STATE_STYLES[kind]
    return (f'classDef {_class_name(kind, type_)} '
            f'fill:{dimmed_fill if dim else live},'
            f'stroke:{stroke_override or stroke},'
            f'color:{"#d0d0d0" if dim else "#ffffff"},{extra}')


def _node(item: dict, indent: str) -> str:
    glyph = GRAPH_STATES[item['kind']][0]
    return (f'{indent}N{item["id"]}["{glyph} {item["id"]} · {item["type"]}'
            f'<br/>{_wrap(_label(item["title"]))}"]')


def _roots(model: dict) -> list[int]:
    """Map tickets nothing inside the map points at — where charting the idea landed first.

    Satisfied edges count: a ticket whose only blocker is closed still descends from that
    blocker, not from the idea. `spun` edges do not, since their target is outside the box.
    """
    inside = {n['id'] for n in model['nodes']}
    pointed_at = {t for _, t, kind in model['edges'] if kind not in OUTWARD and t in inside}
    return [n['id'] for n in model['nodes'] if n['id'] not in pointed_at]


def _heading(model: dict) -> str:
    """The box label: an open-item effort names itself; a board map shows its number."""
    if model.get('heading'):
        return _label(model['heading'])
    return f'map {model["map_id"]} · {_label(model["title"])}'


def render(model: dict) -> str:
    """Mermaid source plus the one-line glyph legend — the two mechanical parts, nothing else."""
    everything = model['nodes'] + model['outside']
    out = ['```mermaid', 'flowchart TD',
           f'    subgraph {MAP_ID}["{_heading(model)}"]',
           # Without it mermaid ranks the box's content sideways, whatever the chart says.
           '        direction TB']
    out += [_node(n, '        ') for n in model['nodes']]

    roots = _roots(model)
    if roots:
        out.append(f'        {ORIGIN_ID}(["{ORIGIN_LABEL}"])')

    inside = [e for e in model['edges'] if e[2] not in OUTWARD]
    if roots or inside:
        out.append('')
        out += [f'        {ORIGIN_ID} -.-> N{r}' for r in roots]
        # Invisible links stack sibling roots in a column: top-down alone lays them out
        # side by side, and the side panel this is read in is tall, not wide.
        out += [f'        N{a} ~~~ N{b}' for a, b in zip(roots, roots[1:])]
        out += [f'        N{s} {ARROWS[kind]} N{t}' for s, t, kind in inside]
    out.append('    end')

    spun = [e for e in model['edges'] if e[2] in OUTWARD]
    if model['outside']:
        out.append('')
        out += [_node(n, '    ') for n in model['outside']]
    if spun:
        out.append('')
        out += [f'    {s if s == MAP_ID else f"N{s}"} {ARROWS[kind]} N{t}'
                for s, t, kind in spun]

    # Only the states actually present are declared or explained — a legend listing
    # glyphs that appear nowhere reads as a claim about the board.
    # A (state, type) pair per class, and only pairs actually on the board — a classDef for
    # a combination that appears nowhere reads as a claim about the board.
    groups = []
    for kind in GRAPH_STATES:
        if kind in STATE_STYLES:
            groups += [(kind, t) for t in TYPE_STYLES
                       if any(n['kind'] == kind and n['type'] == t for n in everything)]
        elif any(n['kind'] == kind for n in everything):
            groups.append((kind, ''))

    out.append('')
    out += [f'    {_classdef(kind, type_)}' for kind, type_ in groups]
    if roots:
        out.append(f'    {ORIGIN_CLASSDEF}')
    for kind, type_ in groups:
        ids = ','.join(f'N{n["id"]}' for n in everything
                       if n['kind'] == kind and (not type_ or n['type'] == type_))
        out.append(f'    class {ids} {_class_name(kind, type_)}')
    if roots:
        out.append(f'    class {ORIGIN_ID} origin')
    out.append('```')

    kinds = [k for k in GRAPH_STATES if any(n['kind'] == k for n in everything)]
    parts = [f'`{GRAPH_STATES[k][0]}` {GRAPH_STATES[k][1]}' for k in kinds]
    if roots:
        parts.append(ORIGIN_LEGEND)
    legend = ' · '.join(parts)

    typed = {type_ for _, type_ in groups if type_}
    if typed:
        words = ' · '.join(f'{"untyped" if t == "?" else t} {TYPE_STYLES[t][3]}'
                           for t in TYPE_STYLES if t in typed)
        legend += f'\n\nFill is the ticket type — {words} — dimmed once blocked or resolved.'
    return '\n'.join(out) + '\n\n' + legend


def _markers(text: str) -> tuple[int, int] | None:
    """(start of the open marker's line, end of the close marker's line, before its
    newline), or None when there is no open marker.

    An open marker with no close after it raises: appending a block there would pair the
    stray marker with the new close, and the next run would replace — delete — every line
    between them.
    """
    def alone(marker: str, line: str) -> bool:
        return line.lstrip(' \t>').rstrip() == marker
    pos, in_fence, start = 0, False, None
    for line in text.splitlines(keepends=True):
        if line.lstrip(' \t>').startswith('```'):
            in_fence = not in_fence
        elif not in_fence and start is None and alone(GRAPH_OPEN, line):
            start = pos
        elif not in_fence and start is not None and alone(GRAPH_CLOSE, line):
            return start, pos + len(line.rstrip('\r\n'))
        pos += len(line)
    if start is not None:
        line_no = text.count('\n', 0, start) + 1
        raise GraphError(f'line {line_no} opens a graph block ({GRAPH_OPEN}) that never closes '
                         f'— add {GRAPH_CLOSE} after it, or remove it, and run again')
    return None


def write(note: pathlib.Path, block: str) -> str:
    """Splice the block into the note between markers, and touch nothing else.

    Only what a script could have produced is replaced. The prose around it — the
    observations a human read off the shape, which no projection can regenerate —
    survives every run. Returns what it did, for the caller to report.
    """
    text = note.read_text()
    fenced = f'{GRAPH_OPEN}\n{block}\n{GRAPH_CLOSE}'

    # The markers in order, each on a line of its own (indent, a callout's `>` and
    # trailing space allowed), outside any code fence: a marker quoted in prose or in a
    # code sample is not the block, and splicing it lost text.
    found = _markers(text)
    if found:
        start, end = found
        note.write_text(text[:start] + fenced + text[end:])
        return 'replaced the graph block'

    if GRAPH_HEADING in text:
        head, rest = text.split(GRAPH_HEADING, 1)
        following = re.search(r'\n## ', rest)
        cut = following.start() if following else len(rest)
        body = rest[:cut].rstrip('\n')
        note.write_text(f'{head}{GRAPH_HEADING}{body}\n\n{fenced}\n{rest[cut:]}')
        return f'added markers under the existing {GRAPH_HEADING!r}'

    section = f'{GRAPH_HEADING}\n\n{fenced}\n\n'
    if ANCHOR in text:
        note.write_text(text.replace(ANCHOR, section + ANCHOR, 1))
        return f'created {GRAPH_HEADING!r} above {ANCHOR!r}'

    note.write_text(text.rstrip('\n') + f'\n\n{section}')
    return f'appended {GRAPH_HEADING!r}'
