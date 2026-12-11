---
name: "pdf-builder"
description: "Generate a PDF from a vault markdown note with one command, paginated properly — headings never stranded at the foot of a page, tables never split with a lone row, mermaid diagrams rendered. Use whenever a note needs to become a PDF to send to someone (sprint notes, security documents, handoff briefs, UAT findings), or when a generated PDF paginates badly."
metadata:
  last_modified: "Sun, 17 Aug 2026 00:00:00 GMT"
---

# PDF Builder

> **Project notes.** When `local/notes.md` exists beside this file, read it before acting. It holds this project's own names, examples and additions, and where it is more specific it wins.

Renders a markdown note straight to PDF. **Obsidian is not involved** — the pipeline is markdown → HTML (python-markdown) → headless Chrome `--print-to-pdf`.

```bash
python3 .claude/skills/pdf-builder/md2pdf.py "docs/vault/calendar/sprints/2026 sprint 3.md"
#   docs/vault/calendar/sprints/2026 sprint 3.pdf
#   13 pages · 444 KB · 2 diagram(s)
```

| Flag | |
|---|---|
| `-o out.pdf` | output path (default: next to the source, same stem) |
| `--no-toc` | skip the contents list |
| `--no-references` | skip the References appendix built from `sources:` |
| `--strict` | exit non-zero if the render contains a blank page |
| `--no-mermaid` | skip diagram rendering; diagram source is boxed instead |
| `--keep-html` | leave the intermediate `.build.html` for inspection |

## What it handles

The vault's Obsidian dialect, all of which would otherwise leak into the PDF as raw text:

- **YAML frontmatter** — stripped. It would otherwise print as a wall of metadata on page 1. A `title:` field, if present, becomes the document title.
- **`[[wikilinks]]`** — flattened to their text (`[[a|b]]` → `b`). A PDF reader cannot follow them, so brackets are just noise.
- **`> [!warning]` callouts** — converted to styled boxes, colour-coded by kind, kept whole across page breaks.
- **References** — the note's `sources:` frontmatter, rendered before the first `## Appendix…` heading (else at the end) after [APA 7's reference-list rules](https://apastyle.apa.org/style-grammar-guidelines/paper-format/reference-list) where they fit a hand-out. Frontmatter is stripped, so without this a document handed outside the team carries no citations. Both YAML shapes are read: inline `sources: ["a", "b"]` and the block list.
  - **Alphabetized and unnumbered.** Nothing in a note cites by number, so a number only implied an order that meant nothing.
  - **One paragraph per entry, with a 0.5 in hanging indent.** APA's no-author order: what it is, then when it was read, then the link — `Pricing page. (fetched 2026-09-30). https://…`. An entry that is not a URL still renders, and a `[[wikilink]]` is flattened as in the body.
  - **A cited vault note is a book.** `[[note]]` as the first thing in an entry renders as APA's book reference: `Jansen, R. (2026). *Checkout flow*. Vault.` The author is the note's `author:` field (emails and a "with Claude" collaborator dropped, since APA lists no tool as an author), else everyone who committed to it, one entry per person across spellings. The year is from `updated:`, the title is the note's `# heading`, and the publisher is vault. Text beside the link becomes a bracketed description. A note the vault doesn't hold keeps the plain form. Several notes by the same author in the same year are ordered by title, ignoring a leading "A", "An" or "The", and lettered (2026a, 2026b; n.d.-a).
  - **Text straight after a URL that opens no description** (no bracket, dash or colon) continues the link, and the link takes the title's place: `https://…/permissions/ and /docs/plugins/. (fetched 2026-10-01).` A date written as "read …" or "called …" counts as when it was read, like "fetched …".
  - **Headed "Reference" for a single entry**, centred, on a page of its own.
  - **Not adopted:** APA's double spacing, and letting one entry break across pages. Both are manuscript rules; a hand-out reads better without them.
- **Code blocks wrap** rather than clip at the margin, and one of `LONG_CODE_LINES` (40) or more lines may break across pages. Kept whole, Chromium pushes a page-long block to a fresh page and splits it anyway, leaving its introduction alone on the page before.
- **Page numbers** — top right on every page, as APA asks, except the title page and the contents. They are the physical page number, so page 3 in the PDF reads 3 in the viewer. `pdf.css` names those two pages (`page: cover`, `page: contents`) and blanks their `@top-right` box; Chromium has supported page-margin boxes since 131.
- **Contents** — a list of `##` headings, inserted after the `<h1>` for notes past `TOC_MIN_HEADINGS` (6). Below that it is noise. Only level 2; deeper nesting makes a 20-page note unreadable.

  > **`toc_tokens` is a tree, not a list.** With an `# H1` present — which every vault note has — the `##` headings arrive as its *children*, so a flat scan for level 2 finds nothing and the contents list silently renders as empty. `flatten_toc` walks it depth-first; a regression test builds the nested shape explicitly. The References appendix worked while this was broken, so eyeballing one output would have passed it.
- **` ```mermaid ` fences** — rendered as real diagrams via a cached mermaid bundle.
- **`<div style="break-after: page;">`** — preserved, so the hard breaks authors place still work.
- **`{: .new-page }` on a heading** — `attr_list` is enabled, so `## Glossary {: .new-page }` starts a page. **Prefer this to an empty `<div class="page-break">`.** An empty block carrying `break-after` becomes a page of its own whenever it lands at the top of a fresh one, which is how a blank page 24 reached a document that had already been sent. `break-before` on the element that should lead the page cannot do that.
- **`h2#references`** — the generated citations always start a page.

## Every render is audited

After printing, the page tree is walked **in reading order** and each page's content stream decoded, so a page carrying no glyphs is reported:

```
  ! blank page(s): 24 — almost always an empty block carrying `break-after: page`
  · very light page(s): 3 (26 glyph runs)
```

**A blank page is indistinguishable from a real one by page count**, which is how one reached a document that had already been sent. Light pages are reported but never fail — a cover page is legitimately light. `--strict` exits 1 on a blank one, for a hook or a release step.

Alongside it a **structural audit** reports what renders fine but reads wrong:

- a **skipped heading level** — `##` then `####` is how a nine-part section collapsed to one contents line;
- **two headings reading the same** — their ids differ (`references`, `references_1`), so the damage is identical contents rows and a hand-written `#references` link reaching the first;
- **the contents pointing twice at one anchor**, or at no heading at all — the defect the audit was written after.

`--strict` keys on **blank pages only**; structural problems are reported and do not fail.

Page objects are **not** stored in page order, so the audit follows `/Kids`. Numbering the objects instead names the wrong page, and a test fixture with deliberately reversed object numbers holds that.

## The pagination rules — and which of them Chromium actually honours

In `pdf.css`. Both guarantees were **measured against headless Chrome on 2026-08-17**, because the obvious CSS for one of them silently does nothing:

**A heading never ends a page.** The intuitive rule — `break-after: avoid` on the heading — **does not work in Chromium**. Across 54 fixture configurations it never once changed where a heading landed; Chromium implements `break-inside: avoid` but effectively ignores `break-before/after: avoid`. What ships instead: each heading gets an `::after` that reserves `--pdf-heading-reserve` (5em) of space, cancelled by an equal negative margin so nothing shifts visually. That makes the heading's *box* tall, and `break-inside: avoid` is honoured — so a heading whose reserved block will not fit moves whole to the next page, carrying about four lines of its section with it. Verified: the tipping point moved 30 → 28 lines versus an unstyled control.

> Do not "simplify" that back to `break-after: avoid`. It reads as correct and silently regresses.

**A table is never split with a stranded row.** `break-inside: avoid` on the table, which Chromium *does* honour — a fixture whose table straddled the boundary went 2 → 3 pages with the rule on, i.e. the table moved whole rather than tearing. `tr { break-inside: avoid }` additionally guarantees no row is ever cut through the middle.

Alongside them: `orphans: 3 / widows: 3`, and `break-inside: avoid` on code blocks, callouts, images and diagrams.

**Tune `--pdf-heading-reserve` in `pdf.css`** if 5em is wrong for a document — larger keeps more of the section with its heading, at the cost of more whitespace at page feet.

## Limits worth knowing

- **A table taller than a page cannot be kept whole.** `break-inside: avoid` is best-effort; Chromium breaks it anyway. `thead` is set to repeat so the continuation keeps its column headers — but put a hard break before a long table so it starts at the top of a page and breaks once.
- **Hard breaks are still the author's judgement.** The CSS fixes local widows and orphans; it does not know that a section is a logical unit. A break before every `##` produces half-empty pages — break where a reader would want to turn.
- **Wide tables are clipped, not wrapped.** A table wider than the text column loses its right-hand edge. Shorten headers or split it.

## Requirements

- **Chrome, Chromium or Edge** — found automatically; edit `CHROME_CANDIDATES` in `md2pdf.py` for an unusual location.
- **python-markdown** — `pip3 install --user markdown`. Homebrew's Python refuses that as *externally managed* (PEP 668); add `--break-system-packages`, which with `--user` writes only to `~/Library/Python/<version>`. `brew install python-markdown` does not help: it installs the `markdown_py` command in its own virtualenv, which `python3` cannot import.
- **mermaid** — fetched once from jsdelivr and cached at `.claude/skills/pdf-builder/.mermaid.min.js` (gitignored, 3.3 MB). Offline with no cache, diagrams degrade to boxed source and the script says so rather than silently dropping them.

## Tests

The tests in `tests/` are stdlib `unittest`, **no network, no Chrome, no PDF written** — they cover the text pipeline, which is where the failures are invisible until someone opens the file.

```bash
python3 -m unittest discover -s .claude/skills/pdf-builder/tests
```

The suite ships **with** the skill, so a consumer can verify its own copy after an upgrade rather than trusting that a renderer change landed cleanly. It touches no network, launches no Chrome and writes no PDF: every impure step is stubbed. A repo that discovers test directories automatically picks it up with no further wiring.

What they pin down: frontmatter never reaching the page, `[[wikilinks]]` leaving no brackets behind, callouts surviving Obsidian's spacing and fold markers with their titles HTML-escaped, mermaid fences extracted in order while other code fences are left alone, author page-breaks preserved, the stylesheet inlined so the output is self-contained, and — the two that matter operationally — that the mermaid cache is used **without touching the network**, and that being offline degrades to visible diagram source rather than raising or silently dropping the diagram.

## Committed PDFs go stale

Prefer generating a PDF and sending it to committing it. Where one *is* committed beside its `.md`, nothing detects the two drifting apart, so **re-run this and commit both after editing the note** — otherwise the version people read is the old one. A stale committed PDF is the failure mode here, and it is silent: the note looks maintained, and the artefact everyone outside the team actually opens is months behind.
