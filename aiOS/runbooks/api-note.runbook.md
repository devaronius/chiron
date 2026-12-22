---
up: []
tags: ["runbook", "api-note"]
related: ["[[api-note.template]]", "[[vault-map]]"]
created: 2026-10-08
updated: 2026-12-22
sources: []
aliases: ["API Note Runbook", "api-note"]
---

# API Note — Capture Runbook

> **Project notes.** When `local/api-note.md` exists in this folder, read it before acting. It holds this project's own names, sources and additions, and where it is more specific it wins.

How to document a backend API in the vault. This is the **runbook**; the output skeletons it fills live in [[api-note.template]].

An API note is **two paired artifacts** — keep the `<name>_api` / `<name>-api` naming so they pair up (and every basename is unique across the vault):

1. **Raw clipping** (source) → `vault/atlas/apis/<name>_api.md` — the full Swagger/OpenAPI dump, verbatim, for offline fidelity.
2. **Entity note** (compiled) → `wiki/entities/<name>-api.md` — a short, queryable summary that **cites the clipping** so it stays covered.

## Steps

1. **Fetch the spec:** `curl -s <swagger-json-url> -o /tmp/<name>.json`, then sanity-check — `title`, `version`, path count, controller `tags`: `jq '.info.title, .info.version, (.paths | length), [.tags[]?.name]' /tmp/<name>.json`.
2. **Write the clipping** (§A of [[api-note.template]]). Build it with a shell heredoc + `cat` rather than pasting the JSON by hand.
3. **Write the entity note** (§B of [[api-note.template]]) — summarise; do **not** restate the whole spec. Index the endpoints and inline only the contract(s) the app actually integrates against.
4. **Add a catalog row** for the entity note (`wiki/wiki.catalog.jsonl`): `type:"entity"`, `sources:["<name>_api"]`, and rich `aliases` (service slug, key endpoint names, controller tags) so lookups hit it. An identifier-shaped alias (`getTripsById`, `trip_service`) matches `wiki-find` only whole, so add a word form (`trips by id`) where part of it should find the note.
5. **Validate + coverage:** run `aiOS/tools/wiki/wiki-sync.py`. The clipping should appear under **NEW** but **never UNCOVERED** (the entity note cites it). `--update` to re-baseline only once *all* drift is reconciled — it is global and will mask unrelated drift.
6. **Report** — close with the five sections below.

## Report

Five sections, in this order, each present even when it is empty: write "none" rather than leaving one out, because a missing section reads as a pass.

1. **What was implemented.** The clipping's and the entity note's paths, the spec's `title`, `version` and path count, and the catalog row's `id` and aliases.
2. **What was left undone.** Everything you did not do, and why: a spec you could not fetch, a contract indexed but not inlined, drift left unreconciled, a check you skipped.
3. **Commands run and exit codes.** A table with one row per command, in the order you ran them:

   | # | Command (from where) | Exit | Decisive output |
   |---|---|---|---|
   | 1 | `curl -s <swagger-json-url> -o /tmp/<name>.json` (repo root) | 0 | none (writes the file) |
   | 2 | step 1's `jq` sanity check (repo root) | 0 | `"Trips API"`, `"v2"`, `48`, 6 tags |
   | 3 | `python3 aiOS/tools/wiki/wiki-sync.py` (repo root) | 1 | NEW `<name>_api`; no UNCOVERED |

   Include failed and refused commands; a refused one's Exit is `refused by hook`. Record each exit code as your harness reports it, when you run the command, not afterwards from memory. **Never pipe a command whose exit code you report** without `set -o pipefail && ` in front, because a pipe reports the last command's code.
4. **Issues discovered.** What the spec or the vault showed that is wrong or surprising, each with its path: an endpoint the app calls that the spec lacks, a schema that disagrees with the code or with an existing note, an UNCOVERED clipping, unrelated drift `wiki-sync` reported.
5. **Procedure followed.** `yes`, `no` or `n/a` for each of steps 1 to 5, with a note for every `no`. A `no` tells the reader which results to trust less.
