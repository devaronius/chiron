"""The open-items command line."""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import subprocess
import sys

# Layout comes from the Vault — one definition of where the vault is, so a move like
# aiOS/ going to the repo root is a one-file change rather than a hunt.
from aios.core.config import REPO_ROOT
from aios.core.git import Git, GitError
from aios.vault.open_items.build import render as render_build
from aios.vault.open_items.claims import claim, read_claims, release, release_claims
from aios.vault.open_items.dispatch import render as render_dispatch
from aios.vault.open_items.flow import (
    IDLE_SECONDS, make_server, panel, panel_file, show, render_coverage, render_flow,
    render_frontier, redraw_graphs, serve_until_idle)
from aios.vault.open_items.items import (assignee_for, dangling_after, path_roots, scan,
                                        unapproved_plans, unknown_efforts, untethered_stories)
from aios.vault.open_items.ledger import lane_json, ledger_path, render, render_lane
from aios.vault.vault_lib import Vault


def _git_email() -> str:
    # This repository's identity, not the directory's the command was run from.
    return Git(REPO_ROOT).try_run("config", "user.email")


def _me(vault: Vault) -> str | None:
    """Whose `mine` lane this run computes: the person at the keyboard, by git email.

    None — the owner's lane — when `assignees.people` maps nobody: a vault that names no
    people is one person's, and the person at the keyboard is its owner. Reading them as
    unmapped instead would leave the owner a digest of unrouted items only.
    """
    people = vault.config["assignees"].get("people") or {}
    if not people:
        return None
    return assignee_for(_git_email(), people)


def main(argv: list[str] | None = None, vault: Vault | None = None) -> int:
    vault = vault or Vault.default()
    ap = argparse.ArgumentParser(description="Compile the open-items ledger from the vault.")
    ap.add_argument("--today", help="ISO date to treat as today (for aging). Default: system date.")
    ap.add_argument("--include-done", action="store_true", help="Also list done items.")
    ap.add_argument("--lane", nargs="?", const="mine",
                    choices=["mine", "agent", "other", "unrouted"],
                    help="Print one lane instead of writing the ledger. Default: mine.")
    ap.add_argument("--all", action="store_true",
                    help="With --lane: the whole lane, not only the ripe items.")
    ap.add_argument("--json", action="store_true", help="With --lane: emit JSON.")
    ap.add_argument("--claim", metavar="ID",
                    help="Take the item with this id for this session (the ids the "
                         "digest prints). Machine-local, released by the next ledger "
                         "run, expires at end of day.")
    ap.add_argument("--frontier", metavar="EFFORT",
                    help="List what can be taken next in one effort (its note's "
                         "basename): open, every after:: done, unclaimed. With --json, "
                         "as JSON.")
    ap.add_argument("--dispatch", metavar="EFFORT",
                    help="Where each frontier item of one effort goes when handed off: "
                         "research to a researcher, a person's item to a thread, the "
                         f"queue's to the queue. Reads {vault.base_ref} unless --ref "
                         "says otherwise. With --json, as JSON.")
    ap.add_argument("--build", metavar="EFFORT",
                    help="List one effort's tickets in build order: what each waits on, its "
                         "flow and whether it completes it, and which release points are "
                         f"reached. Reads {vault.base_ref}, and the effort's own branch from "
                         "there. With --json, as JSON.")
    ap.add_argument("--coverage", metavar="EFFORT",
                    help="Check an effort note's ## Backbone: every step has a story "
                         "link or a waiver, no slug repeats. Exit 1 otherwise.")
    ap.add_argument("--serve", metavar="EFFORT",
                    help="Serve one effort's live task flow on 127.0.0.1 for an editor's side "
                         "panel. Read-only; stops after 10 minutes unpolled, or Ctrl-C.")
    ap.add_argument("--port", type=int, default=8765,
                    help="With --serve. Default: 8765; 0 lets the OS choose.")
    ap.add_argument("--panel", metavar="ID",
                    help="After a claim: serve the item's task flow, if it is a fog "
                         "question, and print the URL only when a new server started.")
    ap.add_argument("--show", metavar="EFFORT",
                    help="Print the URL of one effort's live task flow for an editor's side "
                         "panel, serving it first when this worktree does not yet.")
    ap.add_argument("--flow", metavar="EFFORT",
                    help="Print one effort's task flow as mermaid, drawn from after:: "
                         "edges. With --write, splice it into the effort note.")
    ap.add_argument("--write", action="store_true",
                    help="With --flow: write the task flow into the effort note.")
    ap.add_argument("--release", metavar="ID",
                    help="Hand back a claim on this machine before it expires. "
                         "Names the branch that held it.")
    ap.add_argument("--ref", metavar="REF",
                    help="With --lane or --dispatch: read the vault as committed at REF (e.g. "
                         f"{vault.base_ref}) instead of the working tree.")
    args = ap.parse_args(argv)
    if args.ref and not (args.lane or args.dispatch):
        ap.error("--ref only goes with --lane or --dispatch: the other modes write from "
                 "what they read")

    # The vault's owner, from config; see lane_of.
    self_handle = str(vault.config["assignees"].get("self", "")).strip().lower()
    today = dt.date.fromisoformat(args.today) if args.today else dt.date.today()
    ref = args.ref
    if args.build or args.dispatch and not ref:
        # Read as committed on the base branch: that is where a researcher reads its item
        # and where a new thread's worktree starts, so an item still uncommitted here
        # would be dispatched to an agent that cannot find it. A build is read there always:
        # an old checkout shows a finished ticket as ready, and what the base has is released.
        ref = vault.base_ref
    try:
        items = scan(today, vault.source, ref=ref, base=vault.base_ref, pushed=bool(args.build))
    except GitError as exc:
        # Loud, but a message rather than a traceback: an empty vault would read as
        # nothing being due, and a missing ref is a setup slip the user fixes.
        print(f"open-items: cannot read the vault at that ref: {exc}", file=sys.stderr)
        return 1

    if args.claim:
        return claim(items, args.claim, today, self_handle=self_handle, me=_me(vault))

    if args.release:
        return release(args.release, today)

    if args.coverage:
        code, text = render_coverage(items, args.coverage, vault.source)
        print(text)
        return code

    if args.serve:
        if not any(i.owner == args.serve for i in items):
            print(f"no item is owned by `{args.serve}` — check the note's basename")
            return 1
        server = make_server(args.serve, args.port, vault.source,
                             self_handle=self_handle, base=vault.base_ref)
        port = server.server_address[1]
        record = panel_file(vault.repo_root, args.serve)
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({"port": port, "pid": os.getpid()}), encoding="utf-8")
        print(f"task flow for {args.serve}: http://127.0.0.1:{port}/", flush=True)
        try:
            serve_until_idle(server, IDLE_SECONDS)
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
            # Only our own record: a newer server for this effort may have replaced it.
            with contextlib.suppress(OSError, ValueError):
                if json.loads(record.read_text(encoding="utf-8")).get("pid") == os.getpid():
                    record.unlink()
        return 0

    if args.panel or args.show:
        def spawn(effort: str) -> None:
            subprocess.Popen(
                [sys.executable, str(vault.aios_dir / "tools" / "vault" / "open-items.py"),
                 "--serve", effort, "--port", "0"],
                cwd=vault.repo_root, start_new_session=True, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        if args.show:
            return show(items, args.show, vault.repo_root, spawn=spawn)

        return panel(items, args.panel, vault.repo_root, spawn=spawn)

    if args.flow:
        code, text = render_flow(items, args.flow, args.write, vault.source)
        print(text)
        return code

    if args.dispatch:
        code, text = render_dispatch(items, args.dispatch, today, args.json,
                                     self_handle=self_handle, me=_me(vault),
                                     source_rel=vault.rel("vault"))
        print(text)
        return code

    if args.build:
        code, text = render_build(items, args.build, None, today, args.json,
                                  self_handle=self_handle, base=vault.base_ref)
        print(text, file=sys.stderr if code else sys.stdout)
        return code

    if args.frontier:
        code, text = render_frontier(items, args.frontier, today, args.json,
                                     self_handle=self_handle)
        print(text)
        return code

    if args.lane:
        me = _me(vault)
        if args.json:
            print(lane_json(items, args.lane, today, args.all,
                            self_handle=self_handle, me=me, roots=path_roots(vault)))
        else:
            text = render_lane(items, args.lane, today, args.all,
                               claims=read_claims(today), self_handle=self_handle, me=me)
            if text:
                print(text)
        return 0

    text = render(items, today, args.include_done, self_handle=self_handle,
                  dataview_source=vault.rel("vault"))

    ledger = ledger_path(vault)
    ledger.write_text(text, encoding="utf-8")
    release_claims(items, today, self_handle=self_handle, me=_me(vault))
    n_open = sum(1 for i in items if i.status in ("open", "blocked"))
    print(f"✓ {ledger.relative_to(vault.root)} — {n_open} open/blocked item(s) from {len(items)} tracked.")
    # Every holder, not only the digest's lanes: a reworded blocker strands a colleague's
    # item just as surely, and this run is wayfinder's charting done-test.
    for it, ref in dangling_after(items):
        if it.status != "done":
            print(f"  ⚠️  `after:: {ref}` names no item — {it.desc} [{it.src}]")
    for it, name in unknown_efforts(items):
        print(f"  ⚠️  `blocked-by:: [[{name}]]` names no effort note — {it.desc} [{it.src}]")
    for it in unapproved_plans(items):
        print(f"  ⚠️  plan done with no approval read (an indented `→ <date> approved: <person>` "
              f"directly under it): what waits on it stays held — {it.desc} [{it.src}]")
    # Wayfinder's hand-off done-test: every handed-off story placed in the task flow.
    for it, missing in untethered_stories(items):
        print(f"  ⚠️  ticketed item lacks {', '.join(missing)}: the task flow cannot "
              f"place it — {it.desc} [{it.src}]")
    # Every committed task flow this run's statuses moved, both sides of an effort blocker.
    for rel in redraw_graphs(items, vault.source, today):
        print(f"  ↻ redrew the task flow in {rel}")
    return 0
