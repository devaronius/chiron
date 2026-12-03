"""The command line: main()."""
from __future__ import annotations

import argparse
import datetime as dt

from aios.vault.open_items.items import VAULT_DIR, scan
from aios.vault.open_items.ledger import LEDGER, lane_json, render, render_lane


def main() -> int:
    ap = argparse.ArgumentParser(description="Compile the open-items ledger from the vault.")
    ap.add_argument("--today", help="ISO date to treat as today (for aging). Default: system date.")
    ap.add_argument("--check", action="store_true", help="Print to stdout; don't write. Exit 1 if it differs.")
    ap.add_argument("--include-done", action="store_true", help="Also list done items.")
    ap.add_argument("--lane", nargs="?", const="mine",
                    choices=["mine", "agent", "other", "unrouted"],
                    help="Print one lane instead of writing the ledger. Default: mine.")
    ap.add_argument("--all", action="store_true",
                    help="With --lane: the whole lane, not only the ripe items.")
    ap.add_argument("--json", action="store_true", help="With --lane: emit JSON.")
    args = ap.parse_args()

    today = dt.date.fromisoformat(args.today) if args.today else dt.date.today()
    items = scan(today)

    if args.lane:
        if args.json:
            print(lane_json(items, args.lane, today, args.all))
        else:
            text = render_lane(items, args.lane, today, args.all)
            if text:
                print(text)
        return 0

    text = render(items, today, args.include_done)

    if args.check:
        print(text)
        existing = LEDGER.read_text(encoding="utf-8") if LEDGER.exists() else ""
        return 1 if existing != text else 0

    LEDGER.write_text(text, encoding="utf-8")
    n_open = sum(1 for i in items if i.status in ("open", "blocked"))
    print(f"✓ {LEDGER.relative_to(VAULT_DIR)} — {n_open} open/blocked item(s) from {len(items)} tracked.")
    return 0
