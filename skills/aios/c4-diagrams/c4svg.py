"""Primitives for the house C4 notation: hand-placed SVG, one call per box and per line.

Import it from a per-note script (see example_shop.py) and print each level's
`Svg.done()` into the note. Styles: person, system, container, component (ours, built),
designed (ours, not built: white, dashed orange), ext (every external, always grey; its type
tag gets ", external" so the difference survives black-and-white print and colour blindness).
The legend explains every shape the diagram used (data-store cylinder, boundary frame) and says
box size carries no meaning, per the c4model.com review checklist.
`edge(..., designed=True)` draws a dashed orange line for a relationship not built yet.
"""
import html

STY = {
    'person': ('#08427b', '#052e56', '#fff', '#d6e2f0', ''),
    'system': ('#1168bd', '#0b4884', '#fff', '#dce8f6', ''),
    'container': ('#438dd5', '#2e6295', '#fff', '#e3eefa', ''),
    'component': ('#85bbf0', '#5d82a8', '#0b2540', '#1f3a57', ''),
    'ext': ('#999999', '#6b6b6b', '#fff', '#f0f0f0', ''),
    'designed': ('#ffffff', '#d9822b', '#b5651d', '#c07a3a', ' stroke-dasharray="7 5"'),
}


def e(t):
    return html.escape(t, quote=False)


class Svg:
    def __init__(self, sid, w, h, label):
        self.sid, self.w, self.h = sid, w, h
        self.used_cyl = self.used_boundary = False
        self.used_styles = set()
        self.out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="100%" '
                    f'font-family="-apple-system, Helvetica, Arial, sans-serif" role="img" aria-label="{html.escape(label, quote=True)}">',
                    '<defs>',
                    f'<marker id="{sid}a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#2b2f36"/></marker>',
                    f'<marker id="{sid}d" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#d9822b"/></marker>',
                    '<style>',
                    f'.{sid}-e{{fill:none;stroke:#2b2f36;stroke-width:1.6;marker-end:url(#{sid}a)}}',
                    f'.{sid}-d{{fill:none;stroke:#d9822b;stroke-width:1.6;stroke-dasharray:7 5;marker-end:url(#{sid}d)}}',
                    f'.{sid}-l{{font-size:12px;fill:#2b2f36;paint-order:stroke;stroke:#fff;stroke-width:4px;stroke-linejoin:round}}',
                    f'.{sid}-ld{{font-size:12px;fill:#b5651d;paint-order:stroke;stroke:#fff;stroke-width:4px;stroke-linejoin:round}}',
                    f'.{sid}-tl{{font-size:10.5px;fill:#5b6370;paint-order:stroke;stroke:#fff;stroke-width:4px;stroke-linejoin:round}}',
                    f'.{sid}-tld{{font-size:10.5px;fill:#c07a3a;paint-order:stroke;stroke:#fff;stroke-width:4px;stroke-linejoin:round}}',
                    '</style>', '</defs>']

    def boundary(self, x, y, w, h, name, kind, lx, ly, anchor='start'):
        self.used_boundary = True
        self.out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="none" stroke="#9aa7b8" stroke-width="1.6" stroke-dasharray="6 5"/>')
        self.out.append(f'<text x="{lx}" y="{ly}" font-size="13" font-weight="700" fill="#4a5564" text-anchor="{anchor}">{e(name)}</text>')
        self.out.append(f'<text x="{lx}" y="{ly + 16}" font-size="10.5" fill="#5b6370" text-anchor="{anchor}">[{e(kind)}]</text>')

    def _text(self, cx, y, name, tag, desc, style):
        self.used_styles.add(style)
        fill, stroke, fg, tg, dash = STY[style]
        if style == 'ext':
            tag += ', external'
        self.out.append(f'<text x="{cx}" y="{y}" font-size="14" font-weight="700" fill="{fg}" text-anchor="middle">{e(name)}</text>')
        self.out.append(f'<text x="{cx}" y="{y + 16}" font-size="10.5" fill="{tg}" text-anchor="middle">[{e(tag)}]</text>')
        for i, line in enumerate(desc):
            self.out.append(f'<text x="{cx}" y="{y + 36 + 14 * i}" font-size="11.5" fill="{fg}" text-anchor="middle">{e(line)}</text>')

    def box(self, x, y, w, h, name, tag, desc, style):
        fill, stroke, fg, tg, dash = STY[style]
        self.out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="1.6"{dash}/>')
        self._text(x + w / 2, y + 26, name, tag, desc, style)

    def person(self, cx, y, w, h, name, desc):
        fill, stroke, *_ = STY['person']
        self.out.append(f'<rect x="{cx - w / 2}" y="{y}" width="{w}" height="{h}" rx="30" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>')
        self.out.append(f'<circle cx="{cx}" cy="{y - 12}" r="28" fill="{fill}" stroke="{stroke}" stroke-width="1.6"/>')
        self._text(cx, y + 36, name, 'Person', desc, 'person')

    def cyl(self, x, y, w, h, name, tag, desc, style):
        self.used_cyl = True
        fill, stroke, fg, tg, dash = STY[style]
        r = w / 2
        self.out.append(f'<path d="M{x},{y} L{x},{y + h} A{r},12 0 0 0 {x + w},{y + h} L{x + w},{y} A{r},12 0 0 0 {x},{y} Z" fill="{fill}" stroke="{stroke}" stroke-width="1.6"{dash}/>')
        self.out.append(f'<path d="M{x},{y} A{r},12 0 0 0 {x + w},{y}" fill="none" stroke="{stroke}" stroke-width="1.6"{dash}/>')
        self._text(x + w / 2, y + 32, name, tag, desc, style)

    def edge(self, pts, designed, labels, tech, lx, ly, anchor='middle'):
        d = 'M' + ' L'.join(f'{a},{b}' for a, b in pts)
        k = 'd' if designed else 'e'
        self.out.append(f'<path class="{self.sid}-{k}" d="{d}"/>')
        lc = f'{self.sid}-ld' if designed else f'{self.sid}-l'
        tc = f'{self.sid}-tld' if designed else f'{self.sid}-tl'
        y = ly
        for line in labels:
            self.out.append(f'<text class="{lc}" x="{lx}" y="{y}" text-anchor="{anchor}">{e(line)}</text>')
            y += 14
        if tech:
            self.out.append(f'<text class="{tc}" x="{lx}" y="{y}" text-anchor="{anchor}">[{e(tech)}]</text>')

    def legend(self, y, title, sub, swatch, designed_box=True):
        """`swatch` lists the level's own box kinds, as (style, text). Person, external and
        designed are added only when the level drew one (`designed_box=False` also drops
        designed), so the key never explains a shape the drawing lacks."""
        self.out.append(f'<text x="20" y="{y}" font-size="15" font-weight="700" fill="#1d2128">{e(title)}</text>')
        self.out.append(f'<text x="20" y="{y + 18}" font-size="12" fill="#5b6370">{e(sub)}</text>')
        self.out.append(f'<text x="20" y="{y + 34}" font-size="11" fill="#5b6370">Box size carries no meaning.</text>')
        x0 = self.w - 560
        self.out.append(f'<line x1="{x0}" y1="{y - 19}" x2="{x0 + 28}" y2="{y - 19}" stroke="#2b2f36" stroke-width="1.6"/>')
        self.out.append(f'<text x="{x0 + 36}" y="{y - 15}" font-size="11.5" fill="#2b2f36">built</text>')
        self.out.append(f'<line x1="{x0}" y1="{y - 1}" x2="{x0 + 28}" y2="{y - 1}" stroke="#d9822b" stroke-width="1.6" stroke-dasharray="7 5"/>')
        self.out.append(f'<text x="{x0 + 36}" y="{y + 3}" font-size="11.5" fill="#b5651d">designed, not built yet</text>')
        used = self.used_styles
        sw = ([('person', 'person')] if 'person' in used else []) + swatch \
            + ([('ext', 'external')] if 'ext' in used else []) \
            + ([('designed', 'designed')] if designed_box and 'designed' in used else [])
        if self.used_cyl:
            sw.append(('cyl', 'data store'))
        if self.used_boundary:
            sw.append(('boundary', 'boundary'))
        for i, (style, text) in enumerate(sw):
            col, row = divmod(i, 3)
            x = x0 + 186 + col * 125
            yy = y - 25 + row * 18
            tcol = '#b5651d' if style == 'designed' else '#2b2f36'
            if style == 'cyl':
                self.out.append(f'<path d="M{x},{yy + 2} L{x},{yy + 11} A8,2.5 0 0 0 {x + 16},{yy + 11} L{x + 16},{yy + 2} A8,2.5 0 0 0 {x},{yy + 2} Z M{x},{yy + 2} A8,2.5 0 0 0 {x + 16},{yy + 2}" fill="#fff" stroke="#2b2f36" stroke-width="1.2"/>')
            elif style == 'boundary':
                self.out.append(f'<rect x="{x}" y="{yy}" width="16" height="12" rx="3" fill="none" stroke="#9aa7b8" stroke-width="1.4" stroke-dasharray="3 2"/>')
            else:
                fill, stroke, _, _, dash = STY[style]
                self.out.append(f'<rect x="{x}" y="{yy}" width="16" height="12" rx="3" fill="{fill}" stroke="{stroke}" stroke-width="1.4"{dash}/>')
            self.out.append(f'<text x="{x + 24}" y="{yy + 10}" font-size="11.5" fill="{tcol}">{e(text)}</text>')

    def done(self):
        return '<div class="c4-diagram">\n' + '\n'.join(self.out + ['</svg>']) + '\n</div>'

