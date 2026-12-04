---
generated: false
tags: [open-items, ledger]
---

# Open items

Every [[open_item]] still open or blocked, live from the owning notes in `{{VAULT_PREFIX}}vault/`. Edit an item in its owning note; this list follows.

```dataview
TASK
FROM "{{VAULT_PREFIX}}vault"
WHERE status = "open" OR status = "blocked"
SORT due ASC
GROUP BY status
```

**The full table** — deduplicated, every lane, with owner, assignee, due date and age — is generated, not committed:

```bash
python3 aiOS/tools/vault/open-items.py               # writes {{VAULT_PREFIX}}open-items.local.md (gitignored)
python3 aiOS/tools/vault/open-items.py --lane --all  # your lane, in the terminal
```

Why the table is not in git: [[open_item]] → *Decision — the ledger table is generated, not committed*.
