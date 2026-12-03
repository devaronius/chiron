"""Writing to an open item without rewording it.

An item's id is the hash of its description (`items.item_id`), and `after::` edges point
at that id, so the one edit a tool may never make is to the words. These functions touch
only the box, the inline fields and the trail of `→` lines under the item.
"""
from __future__ import annotations

import re

from aios.vault.open_items.items import (
    CALLOUT_RE,
    FENCE_RE,
    TASK_RE,
    clean_desc,
    item_id,
)

BOX_RE = re.compile(r'\[( )\]')
STATUS_RE = re.compile(r'\[status::\s*[^\]]*\]')
COMPLETED_RE = re.compile(r'\[completed::\s*[^\]]*\]')


class EditError(Exception):
    """The item is not in the text, or is in it more than once."""


def close(text: str, item: str, when: str, trail: str) -> str:
    """Tick `item` done on `when`, and add `→ <when> <trail>` under it."""
    lines = text.split('\n')
    at = _find(lines, item)
    line = BOX_RE.sub('[x]', lines[at], count=1)
    line = STATUS_RE.sub('[status:: done]', line, count=1)
    if COMPLETED_RE.search(line):
        line = COMPLETED_RE.sub(f'[completed:: {when}]', line, count=1)   # a re-close
    else:
        line = line.replace('[status:: done]', f'[status:: done] [completed:: {when}]', 1)
    lines[at] = line
    return _with_trail(lines, at, when, trail)


def append(text: str, item: str, when: str, trail: str) -> str:
    """Add `→ <when> <trail>` under `item`, leaving its status alone."""
    lines = text.split('\n')
    return _with_trail(lines, _find(lines, item), when, trail)


def _find(lines: list[str], item: str) -> int:
    """The index of the one task line whose description hashes to `item`.

    Read the way `items.scan` reads, so an item quoted inside a code fence is not the
    item, and a callout's `>` does not hide one.
    """
    found, in_fence = [], False
    for i, raw in enumerate(lines):
        if FENCE_RE.match(raw):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        task = TASK_RE.match(CALLOUT_RE.sub('', raw))
        if task and item_id(clean_desc(task.group(2))) == item:
            found.append(i)
    if len(found) != 1:
        raise EditError(f'item {item} is {"not in the note" if not found else "in it twice"}')
    return found[0]


def _with_trail(lines: list[str], at: int, when: str, trail: str) -> str:
    """Insert the trail line after the item and every line already under it.

    Measured inside the item's callout, if it has one: the `>` prefix is carried onto
    the new line, so the trail stays in the callout with the item.
    """
    quote = CALLOUT_RE.match(lines[at])
    prefix = quote.group(0) if quote else ''

    def depth(line: str) -> int | None:
        """Indent past the prefix, or None for a line that leaves the item."""
        if not line.startswith(prefix) or not line[len(prefix):].strip():
            return None
        body = line[len(prefix):]
        return len(body) - len(body.lstrip())

    indent = depth(lines[at]) or 0
    end = at + 1
    while end < len(lines) and (depth(lines[end]) or 0) > indent:
        end += 1
    lines.insert(end, f'{prefix}{" " * (indent + 2)}→ {when} {trail}')
    return '\n'.join(lines)
