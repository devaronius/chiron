---
name: "c4-diagrams"
description: "Draw C4 architecture diagrams — system context, container, component — in a vault note, in the house Structurizr notation as hand-placed SVG. Use when a note needs a C4, architecture or context/container/component diagram, or when redrawing one."
metadata:
  last_modified: "Fri, 04 Dec 2026 00:00:00 GMT"
---

# C4 diagrams

> **Project notes.** When `local/notes.md` exists beside this file, read it before acting. It holds this project's own names, examples and additions, and where it is more specific it wins.

Three levels, drawn by hand as inline SVG, each checked against one Structurizr DSL model. Worked example: [`example_shop.py`](example_shop.py), an invented web shop adding parcel tracking. The rules below follow c4model.com; the two places this house departs from it are marked **departure**, with the reason beside them.

## Steps

1. **Write the model first.** A Structurizr DSL workspace under the note's last heading, `## Appendix: diagram source {: .new-page }`, followed by one sentence: the drawings follow the model element for element and line for line; change the model first, then the drawings. Tag every element and relationship that is not built yet `"Designed"`; tag every external software system `"Existing"`. Done when every box and line you will draw is in the model, and nothing in the model is missing from a drawing.
2. **Decide what each level holds**, using the rules under *What sits on which level*. Done when each element has exactly one level as its home and a type.
3. **Lay each level out on paper first**, then in a per-note script that imports [`c4svg.py`](c4svg.py), with the box and line calls copied from `example_shop.py`'s shape. Done when **no line crosses another line or a box**. If one line cannot be placed without a crossing, leave it off that level only when another level draws it, and say so in a bullet under the diagram.
4. **Render and look.** Write each level to a file, wrap it in a plain HTML page, screenshot it with a headless browser (`--headless --screenshot`), and read the image. Fix overlapping labels, labels hanging off the edge and legend overflow. Then run c4model.com's review checklist on each image, which is listed under *Review checklist* below. Done when you have looked at all three images and every checklist answer is yes.
5. **Paste each level** into the note as its `<div class="c4-diagram">`, under `### Level 1 · System context`, `### Level 2 · …` and `### Level 3 · …`, with one bullet per element below it: what it is, and what is built versus designed. Then render the note with the **pdf-builder** skill.

## What sits on which level

- **Level 1 · System context:** people, the software system in scope, and every software system it talks to. **Every external on Level 2 or 3 is also on Level 1**, with a line from the system in scope that carries the same label: zooming in adds detail inside the boundary, never new neighbours outside it. Check this by comparing each view's `include` list in the model. No organisations without a system (a reseller, a vendor's sales team): one bullet under the diagram says why they are absent.
- **Level 2 · Containers:** zoom into the system in scope. A **container** is an application or a data store that must be running for the system to work: a web app, an API, a background worker, a database. **A library is not a container** (an SDK lives inside the app that links it), and **a package is not a container**.
  - **A data store whose contents we control is our container**, even when a vendor's library writes it. Example: a vendor SDK's offline cache on our device is our container when we choose what it holds.
  - A store another system owns and fills is external.
- **Level 3 · Components:** zoom into one container. A **component is one of our packages or modules** (the units `code.packageDir` in `aios.config.toml` names, where it is set); its type tag says what kind.
  - **Departure:** c4model.com's component is a grouping of code behind an interface. A package is the unit a reader can find in the repo and a reviewer sees in a diff, so the drawing names what exists.
  - Shared helper packages may be left off.
  - Draw Level 3 **only when it adds value**: a proposal whose package split is the decision, or a feature spread over several packages.
  - Classes and functions are code, which this house does not draw: **no level 4** (**departure**: code is read in the code).
- **Boundary:** a dashed grey rectangle around what is zoomed into, labelled with its name and `[Software System]` or `[Container: …]`, placed where no box covers it.

## Notation

| Element | Style in `c4svg.py` | Rule |
|---|---|---|
| Person | `person` | dark blue, round head |
| Our software system, container, component — built | `system`, `container`, `component` | blue, darkest to lightest by level |
| Ours, designed, not built yet | `designed` | white, dashed orange outline, orange text |
| **Every external** | `ext` | **always grey**, and its type reads `[…, external]` so the difference survives black-and-white print and colour blindness (`c4svg.py` adds it); even one that does not exist yet or that the app does not use yet: what is designed is our use of it, so its *lines* are dashed. A data store another system owns and fills is external too; one whose contents we control is our container |
| Line, built | `edge(..., designed=False)` | solid dark |
| Line, designed | `edge(..., designed=True)` | dashed orange |

- **Every box** carries a name, a `[type: technology]` tag and one to three lines on what it does. Data stores are cylinders (`cyl`).
- **Every line** points one way and names what happens. Never a bare "Uses". Orthogonal paths only: straight runs and right-angle turns.
- **Technology on lines.**
  - **Level 1 has none.**
  - On Levels 2 and 3, **every line between containers** names its technology (`HTTPS`, `SQL`, `gRPC`, `message queue`). An undecided one gets a question mark (`gRPC?`); none is not allowed.
  - Lines between components inside one container need none.
- **Spell out abbreviations** a product or QA reader may not know: "UK (Great Britain) region", not "GB region", which reads as gigabytes.
- **Every level** ends with `legend(...)`: a `[View type] Name` title, a one-line subtitle, and swatches only for the box kinds that level draws.
  - `c4svg.py` adds the *person*, *external*, *designed*, *data store* and *boundary* swatches only when the level draws one, and the line "Box size carries no meaning." Pass the level's own kinds (`system`, `container`, `component`) as `swatch`.
  - A diagram not built with `c4svg.py` needs the same three by hand.

## Review checklist

c4model.com's checklist; every answer must be yes, per level:

- **General:** it has a title; its type and scope are clear; it has a key.
- **Elements:**
  - Every element has a name, a type and a clear purpose.
  - Its technology is clear where it applies.
  - Every acronym, colour, shape, icon, border style and element size is explained or obvious.
- **Lines:**
  - Every arrow has a label of its intent.
  - The label matches the arrow's direction.
  - The technology is clear where it applies.
  - Every acronym, colour, arrowhead and line style is explained.
- **House additions:**
  - No line crosses another line or a box.
  - Every external on Level 2 or 3 is also on Level 1.
  - Level 1 carries no technology.
